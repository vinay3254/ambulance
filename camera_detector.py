"""
camera_detector.py
==================
Camera-based ambulance detection module for the hackathon ambulance siren
detection system.

This module captures frames from a webcam or video file and uses three
complementary techniques to decide whether an ambulance is visible:

1. **OCR** (via pytesseract) – looks for the mirrored text 'ECNALUBMA'
   (or its un-mirrored form 'AMBULANCE') that is painted on the front
   bonnet of most ambulances so that drivers ahead can read it in their
   rear-view mirrors.

2. **Color detection** – identifies the characteristic red/blue flashing
   lights and white body of an ambulance using HSV color-space thresholds.

3. **Shape / contour detection** – finds large rectangular contours that
   match the rough aspect ratio of a vehicle front face.

Each technique contributes a partial score; the scores are combined into a
single 0.0–1.0 confidence value.  A confidence ≥ 0.6 is considered a
positive detection.

Dependencies
------------
- opencv-python   (cv2)
- numpy           (np)
- pytesseract     (OCR; requires Tesseract binary on PATH)

Both cv2 and pytesseract are imported inside try/except blocks so that the
module can still be imported even when the packages are not installed
(useful for unit-testing the data-structures without a full CV environment).
"""

import threading
import time
import random
import logging
from typing import Callable, Optional

import numpy as np

# ---------------------------------------------------------------------------
# Optional heavy dependencies – degrade gracefully when missing
# ---------------------------------------------------------------------------

try:
    import cv2
    _CV2_AVAILABLE = True
except ImportError:
    cv2 = None  # type: ignore
    _CV2_AVAILABLE = False
    logging.warning("opencv-python (cv2) not found. Camera capture will not work.")

try:
    import pytesseract
    _TESSERACT_AVAILABLE = True
except ImportError:
    pytesseract = None  # type: ignore
    _TESSERACT_AVAILABLE = False
    logging.warning("pytesseract not found. OCR-based detection will be disabled.")

# ---------------------------------------------------------------------------
# Module-level logger
# ---------------------------------------------------------------------------

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# HSV color ranges used by the color-detection stage
# ---------------------------------------------------------------------------

# Red in HSV wraps around 0°/360°, so we need two ranges.
_RED_LOWER_1 = np.array([0,   120, 70],  dtype=np.uint8)
_RED_UPPER_1 = np.array([10,  255, 255], dtype=np.uint8)
_RED_LOWER_2 = np.array([170, 120, 70],  dtype=np.uint8)
_RED_UPPER_2 = np.array([180, 255, 255], dtype=np.uint8)

# Blue (emergency lights / ambulance livery)
_BLUE_LOWER  = np.array([100, 100, 70],  dtype=np.uint8)
_BLUE_UPPER  = np.array([130, 255, 255], dtype=np.uint8)

# White ambulance body (low saturation, high value)
_WHITE_LOWER = np.array([0,   0,   200], dtype=np.uint8)
_WHITE_UPPER = np.array([180, 40,  255], dtype=np.uint8)

# Minimum fraction of frame pixels that must match each color to count
_COLOR_PIXEL_THRESHOLD = 0.02   # 2 % of frame area


class AmbulanceDetector:
    """
    Captures video frames and analyses them for ambulance presence.

    Parameters
    ----------
    camera_index : int
        Index passed to ``cv2.VideoCapture`` when using a live webcam.
        Ignored when *video_path* or *simulate* is set.
    video_path : str or None
        Path to a video file.  When provided, frames are read from the
        file instead of a webcam.
    simulate : bool
        When ``True`` the detector generates synthetic frames internally
        (no camera or file required).  Useful for demos and CI testing.
    """

    # ------------------------------------------------------------------
    # Construction / teardown
    # ------------------------------------------------------------------

    def __init__(
        self,
        camera_index: int = 0,
        video_path: Optional[str] = None,
        simulate: bool = True,
    ) -> None:
        self.camera_index: int = camera_index
        self.video_path: Optional[str] = video_path
        self.simulate: bool = simulate

        # Detection state (updated by the background thread)
        self._confidence: float = 0.0
        self._latest_frame: Optional[np.ndarray] = None
        self._detection_details: dict = {
            "ecnalubma_found": False,
            "color_match": False,
            "shape_match": False,
            "confidence": 0.0,
            "detected_text": "",
        }

        # Threading primitives
        self._running: bool = False
        self._thread: Optional[threading.Thread] = None
        self._lock: threading.Lock = threading.Lock()

        # Optional user callback – called each time a detection fires
        self.on_detection_callback: Optional[Callable[[], None]] = None

        # Internal: VideoCapture handle (real camera / file mode only)
        self._cap = None

        # Frame counter used by the simulator to cycle the synthetic scene
        self._sim_frame_count: int = 0

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def start(self) -> None:
        """Start the background capture-and-analysis thread."""
        if self._running:
            logger.warning("AmbulanceDetector.start() called while already running.")
            return

        if not self.simulate:
            if not _CV2_AVAILABLE:
                raise RuntimeError(
                    "cv2 is not available. Install opencv-python or use simulate=True."
                )
            # Open the video source
            source = self.video_path if self.video_path else self.camera_index
            self._cap = cv2.VideoCapture(source)
            if not self._cap.isOpened():
                raise RuntimeError(f"Could not open video source: {source!r}")
            logger.info("Opened video source: %s", source)

        self._running = True
        self._thread = threading.Thread(target=self._capture_loop, daemon=True)
        self._thread.start()
        logger.info("AmbulanceDetector started (simulate=%s).", self.simulate)

    def stop(self) -> None:
        """Stop the background capture thread and release the camera."""
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None

        if self._cap is not None:
            self._cap.release()
            self._cap = None

        logger.info("AmbulanceDetector stopped.")

    def get_confidence(self) -> float:
        """
        Return the current detection confidence in the range [0.0, 1.0].

        The value is a weighted combination of the three sub-detectors:
        - OCR text match  : 0.50 weight
        - Color match     : 0.30 weight
        - Shape match     : 0.20 weight
        """
        with self._lock:
            return self._confidence

    def is_ambulance_detected(self) -> bool:
        """Return ``True`` when confidence is at or above the 0.6 threshold."""
        return self.get_confidence() >= 0.6

    def get_latest_frame(self) -> Optional[np.ndarray]:
        """
        Return the most recently processed frame with annotations overlaid.

        Returns ``None`` if no frame has been captured yet.
        The returned array is a *copy* so the caller may modify it freely.
        """
        with self._lock:
            if self._latest_frame is None:
                return None
            return self._latest_frame.copy()

    def get_detection_details(self) -> dict:
        """
        Return a snapshot of the latest detection details.

        Keys
        ----
        ecnalubma_found : bool   – OCR found 'ECNALUBMA' or 'AMBULANCE'
        color_match     : bool   – characteristic ambulance colors detected
        shape_match     : bool   – large rectangular contour detected
        confidence      : float  – overall confidence (0.0–1.0)
        detected_text   : str    – raw OCR string from the latest frame
        """
        with self._lock:
            return dict(self._detection_details)

    # ------------------------------------------------------------------
    # Internal – capture loop (runs in background thread)
    # ------------------------------------------------------------------

    def _capture_loop(self) -> None:
        """Main loop: grab a frame, analyse it, update shared state."""
        while self._running:
            try:
                frame = self._get_frame()
                if frame is None:
                    # End of file or camera error – wait briefly then retry
                    time.sleep(0.05)
                    continue

                # Run all three detectors
                text, ecnalubma_found = self._detect_text(frame)
                color_match           = self._detect_colors(frame)
                shape_match, rects    = self._detect_shapes(frame)

                # Compute weighted confidence
                confidence = self._compute_confidence(
                    ecnalubma_found, color_match, shape_match
                )

                # Annotate a copy of the frame for display
                annotated = self._annotate_frame(
                    frame.copy(),
                    confidence,
                    ecnalubma_found,
                    color_match,
                    shape_match,
                    text,
                    rects,
                )

                # Update shared state (under lock)
                with self._lock:
                    self._confidence = confidence
                    self._latest_frame = annotated
                    self._detection_details = {
                        "ecnalubma_found": ecnalubma_found,
                        "color_match":     color_match,
                        "shape_match":     shape_match,
                        "confidence":      confidence,
                        "detected_text":   text,
                    }

                # Fire the user callback if a detection just occurred
                if confidence >= 0.6 and self.on_detection_callback is not None:
                    try:
                        self.on_detection_callback()
                    except Exception as cb_exc:  # noqa: BLE001
                        logger.error("on_detection_callback raised: %s", cb_exc)

            except Exception as exc:  # noqa: BLE001
                logger.error("Error in capture loop: %s", exc, exc_info=True)
                time.sleep(0.1)

            # Cap to ~20 FPS to avoid burning the CPU
            time.sleep(0.05)

    # ------------------------------------------------------------------
    # Internal – frame acquisition
    # ------------------------------------------------------------------

    def _get_frame(self) -> Optional[np.ndarray]:
        """
        Obtain the next raw BGR frame.

        - Simulation mode: synthesise a frame programmatically.
        - Camera / file mode: read from the OpenCV VideoCapture.
        """
        if self.simulate:
            return self._generate_synthetic_frame()

        # Real camera / video file
        ret, frame = self._cap.read()
        if not ret:
            if self.video_path:
                # Loop the video file back to the beginning
                self._cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                ret, frame = self._cap.read()
            if not ret:
                return None
        return frame

    # ------------------------------------------------------------------
    # Internal – simulation frame generator
    # ------------------------------------------------------------------

    def _generate_synthetic_frame(self) -> np.ndarray:
        """
        Create a synthetic 480×640 BGR frame that mimics an ambulance front.

        Every ~60 frames the frame cycles between:
        - An 'ambulance present' scene: blue background + white 'ECNALUBMA'
          text + simulated red/blue flashing lights + noise.
        - A 'clear road' scene: grey background + random noise.

        This is intentionally simple so that the module's detection logic
        can be exercised without real hardware.
        """
        if not _CV2_AVAILABLE:
            # Without cv2 we cannot create proper images; return a blank array
            return np.zeros((480, 640, 3), dtype=np.uint8)

        self._sim_frame_count += 1
        height, width = 480, 640

        # Decide whether this frame represents an ambulance
        ambulance_present = (self._sim_frame_count % 120) < 60  # alternates every 60 frames

        if ambulance_present:
            # --- Ambulance scene ---
            # Blue background to represent ambulance livery
            frame = np.full((height, width, 3), (180, 60, 0), dtype=np.uint8)  # BGR blue

            # Draw a white rectangle representing the ambulance body
            cv2.rectangle(frame, (80, 100), (560, 380), (255, 255, 255), -1)

            # Draw the mirrored 'ECNALUBMA' text in dark blue on the white body
            font       = cv2.FONT_HERSHEY_SIMPLEX
            text_scale = 2.0
            thickness  = 4
            text       = "ECNALUBMA"
            # Measure text so we can centre it
            (tw, th), baseline = cv2.getTextSize(text, font, text_scale, thickness)
            tx = (width - tw) // 2
            ty = (height + th) // 2
            cv2.putText(frame, text, (tx, ty), font, text_scale, (30, 30, 180), thickness)

            # Simulate alternating red/blue emergency lights in the top corners
            flash_red  = (self._sim_frame_count % 10) < 5   # 5-frame on/off
            flash_blue = not flash_red
            if flash_red:
                cv2.circle(frame, (120, 60), 30, (0, 0, 220), -1)   # red (BGR)
            if flash_blue:
                cv2.circle(frame, (520, 60), 30, (220, 60, 0), -1)  # blue (BGR)

        else:
            # --- Clear-road scene ---
            frame = np.full((height, width, 3), (80, 80, 80), dtype=np.uint8)
            cv2.putText(
                frame, "No ambulance", (200, 240),
                cv2.FONT_HERSHEY_SIMPLEX, 1.5, (200, 200, 200), 2
            )

        # Add Gaussian noise to make the synthetic image more realistic
        noise = np.random.normal(0, 8, frame.shape).astype(np.int16)
        frame = np.clip(frame.astype(np.int16) + noise, 0, 255).astype(np.uint8)

        return frame

    # ------------------------------------------------------------------
    # Internal – detection sub-modules
    # ------------------------------------------------------------------

    def _detect_text(self, frame: np.ndarray):
        """
        Use Tesseract OCR to extract text from *frame* and check for
        'ECNALUBMA' or 'AMBULANCE'.

        Pre-processing pipeline applied before OCR:
        1. Convert to greyscale.
        2. Apply a bilateral filter to reduce noise while preserving edges.
        3. Threshold with Otsu's method to get a clean black-and-white image.

        Returns
        -------
        tuple[str, bool]
            (raw_ocr_text, ecnalubma_found)
        """
        if not _TESSERACT_AVAILABLE or not _CV2_AVAILABLE:
            return ("", False)

        try:
            # Convert to greyscale
            grey = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)

            # Denoise while keeping text edges sharp
            filtered = cv2.bilateralFilter(grey, d=9, sigmaColor=75, sigmaSpace=75)

            # Binarise with Otsu's global threshold
            _, binary = cv2.threshold(
                filtered, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU
            )

            # Run Tesseract; PSM 6 = treat image as a single uniform block of text
            config = "--psm 6 --oem 3"
            raw_text = pytesseract.image_to_string(binary, config=config)

            # Normalise: upper-case, strip whitespace
            normalised = raw_text.upper().replace(" ", "").replace("\n", "")

            found = ("ECNALUBMA" in normalised) or ("AMBULANCE" in normalised)

            if found:
                logger.debug("OCR found ambulance text: %r", raw_text.strip())

            return (raw_text.strip(), found)

        except Exception as exc:  # noqa: BLE001
            logger.debug("OCR error (non-fatal): %s", exc)
            return ("", False)

    def _detect_colors(self, frame: np.ndarray) -> bool:
        """
        Analyse HSV color distribution to decide if ambulance colors are present.

        Detection logic
        ---------------
        The frame is converted to HSV and three masks are computed:
        - **Red mask**   : union of two hue ranges (0–10° and 170–180°).
        - **Blue mask**  : hue range 100–130°.
        - **White mask** : low saturation + high value.

        A color is considered *present* when its mask covers at least
        ``_COLOR_PIXEL_THRESHOLD`` (2 %) of the total frame area.

        The function returns ``True`` when **both**:
        - (red OR blue) is detected  → suggests emergency lights
        - white is detected          → suggests vehicle body
        """
        if not _CV2_AVAILABLE:
            return False

        try:
            # Scale down for speed before color analysis
            small = cv2.resize(frame, (320, 240))
            hsv   = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)

            total_pixels = small.shape[0] * small.shape[1]  # 320×240 = 76 800

            # -- Red mask (two hue segments joined) --
            red_mask1 = cv2.inRange(hsv, _RED_LOWER_1, _RED_UPPER_1)
            red_mask2 = cv2.inRange(hsv, _RED_LOWER_2, _RED_UPPER_2)
            red_mask  = cv2.bitwise_or(red_mask1, red_mask2)

            # -- Blue mask --
            blue_mask = cv2.inRange(hsv, _BLUE_LOWER, _BLUE_UPPER)

            # -- White mask --
            white_mask = cv2.inRange(hsv, _WHITE_LOWER, _WHITE_UPPER)

            # Compute coverage fractions
            red_frac   = cv2.countNonZero(red_mask)  / total_pixels
            blue_frac  = cv2.countNonZero(blue_mask) / total_pixels
            white_frac = cv2.countNonZero(white_mask)/ total_pixels

            lights_present = (
                red_frac  >= _COLOR_PIXEL_THRESHOLD or
                blue_frac >= _COLOR_PIXEL_THRESHOLD
            )
            body_present = white_frac >= _COLOR_PIXEL_THRESHOLD

            color_match = lights_present and body_present

            logger.debug(
                "Color fractions – red: %.3f  blue: %.3f  white: %.3f  match: %s",
                red_frac, blue_frac, white_frac, color_match,
            )
            return color_match

        except Exception as exc:  # noqa: BLE001
            logger.debug("Color detection error (non-fatal): %s", exc)
            return False

    def _detect_shapes(self, frame: np.ndarray):
        """
        Use edge and contour analysis to find large rectangular shapes.

        Pipeline
        --------
        1. Convert to greyscale and apply Gaussian blur.
        2. Canny edge detection.
        3. Find external contours.
        4. Approximate each contour as a polygon; keep those with 4 vertices
           (quadrilaterals) whose area is ≥ 5 % of the frame area and whose
           aspect ratio is between 1.0 and 4.0 (plausible vehicle front).

        Returns
        -------
        tuple[bool, list[np.ndarray]]
            (shape_match, list_of_matching_rectangles)
        """
        if not _CV2_AVAILABLE:
            return (False, [])

        try:
            grey     = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            blurred  = cv2.GaussianBlur(grey, (5, 5), 0)
            edges    = cv2.Canny(blurred, threshold1=50, threshold2=150)

            contours, _ = cv2.findContours(
                edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
            )

            frame_area  = frame.shape[0] * frame.shape[1]
            min_area    = frame_area * 0.05   # at least 5 % of frame

            matching_rects = []
            for cnt in contours:
                area = cv2.contourArea(cnt)
                if area < min_area:
                    continue

                # Approximate the contour as a polygon
                perimeter = cv2.arcLength(cnt, True)
                approx    = cv2.approxPolyDP(cnt, 0.02 * perimeter, True)

                if len(approx) == 4:
                    # It's a quadrilateral; check the aspect ratio
                    x, y, w, h = cv2.boundingRect(approx)
                    if h > 0:
                        aspect = w / h
                        if 1.0 <= aspect <= 4.0:
                            matching_rects.append((x, y, w, h))

            shape_match = len(matching_rects) > 0
            logger.debug("Shape detection: %d matching rect(s).", len(matching_rects))
            return (shape_match, matching_rects)

        except Exception as exc:  # noqa: BLE001
            logger.debug("Shape detection error (non-fatal): %s", exc)
            return (False, [])

    # ------------------------------------------------------------------
    # Internal – confidence fusion
    # ------------------------------------------------------------------

    @staticmethod
    def _compute_confidence(
        ecnalubma_found: bool,
        color_match: bool,
        shape_match: bool,
    ) -> float:
        """
        Compute a scalar confidence value from the three boolean sub-scores.

        Weights
        -------
        - OCR text match  : 0.50  (strongest single indicator)
        - Color match     : 0.30  (medium weight)
        - Shape match     : 0.20  (weakest – many non-ambulance rectangles)

        The weights sum to 1.0, so the result is naturally in [0.0, 1.0].
        """
        score  = 0.0
        score += 0.50 if ecnalubma_found else 0.0
        score += 0.30 if color_match     else 0.0
        score += 0.20 if shape_match     else 0.0
        return round(score, 4)

    # ------------------------------------------------------------------
    # Internal – frame annotation
    # ------------------------------------------------------------------

    def _annotate_frame(
        self,
        frame: np.ndarray,
        confidence: float,
        ecnalubma_found: bool,
        color_match: bool,
        shape_match: bool,
        detected_text: str,
        rects: list,
    ) -> np.ndarray:
        """
        Draw informational overlays on *frame* (in-place) and return it.

        Overlays
        --------
        - A green (detected) or red (not detected) border around the frame.
        - Bounding boxes around any large rectangular contours.
        - Status panel in the top-left corner showing all sub-detector states.
        - Confidence bar at the bottom.
        """
        if not _CV2_AVAILABLE:
            return frame

        height, width = frame.shape[:2]
        detected = confidence >= 0.6

        # ---- Border colour ----
        border_color = (0, 220, 0) if detected else (0, 0, 220)  # green vs red (BGR)
        cv2.rectangle(frame, (0, 0), (width - 1, height - 1), border_color, 4)

        # ---- Bounding boxes for detected shapes ----
        for (x, y, w, h) in rects:
            cv2.rectangle(frame, (x, y), (x + w, y + h), (0, 255, 255), 2)
            cv2.putText(
                frame, "vehicle?", (x, y - 6),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 1
            )

        # ---- Status panel (semi-transparent dark background) ----
        panel_h = 110
        overlay = frame.copy()
        cv2.rectangle(overlay, (5, 5), (310, panel_h), (20, 20, 20), -1)
        cv2.addWeighted(overlay, 0.55, frame, 0.45, 0, frame)

        font  = cv2.FONT_HERSHEY_SIMPLEX
        fs    = 0.48   # font scale
        lh    = 20     # line height in pixels
        green = (0, 230, 0)
        red   = (0, 0, 230)
        white = (230, 230, 230)

        def _tick(val: bool) -> str:
            return "YES" if val else "NO "

        def _col(val: bool):
            return green if val else red

        lines = [
            (f"OCR 'ECNALUBMA': {_tick(ecnalubma_found)}", _col(ecnalubma_found)),
            (f"Color match:     {_tick(color_match)}",     _col(color_match)),
            (f"Shape match:     {_tick(shape_match)}",     _col(shape_match)),
            (f"Confidence:      {confidence:.2f}",          white),
        ]
        for i, (line_text, line_color) in enumerate(lines):
            cv2.putText(
                frame, line_text,
                (10, 25 + i * lh),
                font, fs, line_color, 1, cv2.LINE_AA,
            )

        # ---- Main detection label ----
        label      = "AMBULANCE DETECTED!" if detected else "No ambulance"
        label_col  = (0, 220, 0)           if detected else (0, 0, 220)
        label_fs   = 0.8
        (lw, lh2), _ = cv2.getTextSize(label, font, label_fs, 2)
        lx = (width - lw) // 2
        cv2.putText(frame, label, (lx, height - 20), font, label_fs, label_col, 2)

        # ---- Confidence bar (bottom strip) ----
        bar_y      = height - 12
        bar_total  = width - 20
        bar_filled = int(bar_total * confidence)
        cv2.rectangle(frame, (10, bar_y - 6), (10 + bar_total, bar_y), (60, 60, 60), -1)
        if bar_filled > 0:
            cv2.rectangle(
                frame,
                (10, bar_y - 6), (10 + bar_filled, bar_y),
                (0, int(220 * confidence), int(220 * (1.0 - confidence))),
                -1,
            )

        return frame


# ---------------------------------------------------------------------------
# Stand-alone demo / smoke-test
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import sys

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    print("=" * 60)
    print("  Ambulance Camera Detector – Simulation Demo")
    print("=" * 60)
    print("Running in SIMULATION MODE for 10 seconds …")
    print("(Press Ctrl+C to exit early)")
    print()

    # Detection callback
    def _on_detection():
        print(">>> AMBULANCE DETECTED! (callback fired)")

    detector = AmbulanceDetector(simulate=True)
    detector.on_detection_callback = _on_detection
    detector.start()

    start_time = time.time()
    try:
        while time.time() - start_time < 10.0:
            details = detector.get_detection_details()
            frame   = detector.get_latest_frame()

            print(
                f"\rConfidence: {details['confidence']:.2f} | "
                f"OCR: {'YES' if details['ecnalubma_found'] else 'NO ':3s} | "
                f"Color: {'YES' if details['color_match'] else 'NO ':3s} | "
                f"Shape: {'YES' if details['shape_match'] else 'NO ':3s} | "
                f"Detected: {'YES' if detector.is_ambulance_detected() else 'NO ':3s}",
                end="",
                flush=True,
            )

            # If cv2 is available, show the annotated frame in a window
            if _CV2_AVAILABLE and frame is not None:
                cv2.imshow("Ambulance Detector (simulation)", frame)
                key = cv2.waitKey(50)
                if key == ord("q"):
                    print("\nUser pressed 'q' – exiting.")
                    break
            else:
                time.sleep(0.1)

    except KeyboardInterrupt:
        print("\nInterrupted by user.")

    finally:
        detector.stop()
        if _CV2_AVAILABLE:
            cv2.destroyAllWindows()

    print()
    print("Final detection details:")
    for key, value in detector.get_detection_details().items():
        print(f"  {key:20s}: {value}")
    print("Demo complete.")
