"""
Ambulance Emergency Detection System - Main Integration Script
Hackathon Prototype v1.0

Ties together audio (siren) detection, camera (visual) detection,
and traffic light control into a unified emergency response loop.
"""

import sys
import io
import time
import argparse

# Set UTF-8 encoding for console output on Windows
if sys.platform == 'win32':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8')

from audio_detector import SirenDetector
from camera_detector import AmbulanceDetector
from traffic_controller import TrafficController

BANNER = """
╔══════════════════════════════════════════════════════╗
║     🚑 AMBULANCE EMERGENCY DETECTION SYSTEM 🚑      ║
║          Smart Traffic Light Controller              ║
║              Hackathon Prototype v1.0                ║
╚══════════════════════════════════════════════════════╝
"""

# How many consecutive "all-clear" cycles before we lift the emergency
CLEAR_THRESHOLD = 5

# How many characters wide the confidence bar should be
BAR_WIDTH = 20


def _confidence_bar(score: float, width: int = BAR_WIDTH) -> str:
    """Return a visual ASCII progress bar for a 0–1 confidence score."""
    filled = int(round(score * width))
    bar = "█" * filled + "░" * (width - filled)
    return f"[{bar}] {score:.2f}"


class AmbulanceEmergencySystem:
    """
    Central integration class that coordinates siren detection, camera
    detection, and traffic light control.

    Parameters
    ----------
    simulate : bool
        When True every subsystem runs in simulation/mock mode so the
        prototype works without real hardware.
    emergency_lane : str
        The traffic lane identifier to clear when an ambulance is detected
        (e.g. ``'LANE_N'``).
    """

    def __init__(self, simulate: bool = True, emergency_lane: str = "LANE_N"):
        self.simulate = simulate
        self.emergency_lane = emergency_lane

        # --- Initialise subsystems ---
        self.siren_detector = SirenDetector(simulate=simulate)
        self.camera_detector = AmbulanceDetector(simulate=simulate)
        self.traffic_controller = TrafficController()

        # --- Internal state ---
        self._emergency_active = False
        self._all_clear_count = 0  # consecutive cycles with nothing detected
        self._running = False

        print(f"[INIT] AmbulanceEmergencySystem ready "
              f"(simulate={simulate}, lane={emergency_lane})")

    # ------------------------------------------------------------------
    # Lifecycle helpers
    # ------------------------------------------------------------------

    def start(self):
        """Start all subsystems."""
        print("[START] Starting subsystems…")
        self.siren_detector.start()
        self.camera_detector.start()
        self.traffic_controller.start_normal_cycle()
        self._running = True
        print("[START] All subsystems running.")

    def stop(self):
        """Stop all subsystems cleanly."""
        print("\n[STOP] Shutting down subsystems…")
        self._running = False
        self.siren_detector.stop()
        self.camera_detector.stop()
        self.traffic_controller.stop()
        print("[STOP] All subsystems stopped. Goodbye!")

    # ------------------------------------------------------------------
    # Status display
    # ------------------------------------------------------------------

    def print_status(self):
        """Print a live status dashboard to the terminal."""
        siren_conf = self.siren_detector.get_confidence()
        camera_conf = self.camera_detector.get_confidence()
        intersection = self.traffic_controller.get_intersection_status()
        emergency_status = "🚨 EMERGENCY ACTIVE" if self._emergency_active else "✅  Normal"

        print("\n" + "─" * 56)
        print("  📊  SYSTEM STATUS DASHBOARD")
        print("─" * 56)
        print(f"  🔊 Siren  : {_confidence_bar(siren_conf)}")
        print(f"  📷 Camera : {_confidence_bar(camera_conf)}")
        print("─" * 56)
        print("  🚦 Traffic Lights:")
        for lane, info in intersection["lanes"].items():
            print(f"      {lane:10s}  →  {info['state']}")
        print("─" * 56)
        print(f"  ⚡ Emergency : {emergency_status}")
        print("─" * 56)

    # ------------------------------------------------------------------
    # Main loop
    # ------------------------------------------------------------------

    def run(self):
        """
        Main event loop.

        * Polls detectors every 0.5 s.
        * Triggers / clears emergency based on combined detection.
        * Prints a status dashboard every 2 s (every 4th poll cycle).
        """
        self.start()

        loop_count = 0
        last_status_time = time.time()

        print("[RUN] Entering main detection loop. Press Ctrl+C to quit.\n")

        try:
            while self._running:
                loop_start = time.time()

                # --- Poll detectors ---
                siren_detected = self.siren_detector.is_siren_detected()
                ambulance_detected = self.camera_detector.is_ambulance_detected()

                # --- Emergency logic ---
                if siren_detected and ambulance_detected:
                    self._all_clear_count = 0  # reset clear counter
                    if not self._emergency_active:
                        self._emergency_active = True
                        self.traffic_controller.trigger_emergency(self.emergency_lane)
                        print(
                            f"\n🚨  [ALERT] Ambulance confirmed on {self.emergency_lane}! "
                            f"Emergency protocol ACTIVATED."
                        )
                else:
                    if self._emergency_active:
                        self._all_clear_count += 1
                        if self._all_clear_count >= CLEAR_THRESHOLD:
                            self._emergency_active = False
                            self._all_clear_count = 0
                            self.traffic_controller.clear_emergency()
                            print(
                                "\n✅  [CLEAR] No ambulance detected for "
                                f"{CLEAR_THRESHOLD} consecutive checks. "
                                "Emergency CLEARED."
                            )

                # --- Status dashboard (every 2 s) ---
                now = time.time()
                if now - last_status_time >= 2.0:
                    self.print_status()
                    last_status_time = now

                loop_count += 1

                # --- Sleep for the remainder of the 0.5 s cycle ---
                elapsed = time.time() - loop_start
                sleep_time = max(0.0, 0.5 - elapsed)
                time.sleep(sleep_time)

        except KeyboardInterrupt:
            print("\n[RUN] KeyboardInterrupt received.")
        finally:
            self.stop()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def _parse_args():
    parser = argparse.ArgumentParser(
        description="Ambulance Emergency Detection System — Hackathon Prototype v1.0",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--simulate",
        action="store_true",
        default=True,
        help="Run in simulation mode (no real hardware required)",
    )
    parser.add_argument(
        "--lane",
        type=str,
        default="LANE_N",
        metavar="LANE",
        help="Emergency lane to prioritise (e.g. LANE_N, LANE_S, LANE_E, LANE_W)",
    )
    parser.add_argument(
        "--siren-threshold",
        type=float,
        default=0.65,
        metavar="THRESHOLD",
        dest="siren_threshold",
        help="Confidence threshold (0–1) for siren detection",
    )
    parser.add_argument(
        "--camera-threshold",
        type=float,
        default=0.60,
        metavar="THRESHOLD",
        dest="camera_threshold",
        help="Confidence threshold (0–1) for camera-based ambulance detection",
    )
    return parser.parse_args()


if __name__ == "__main__":
    print(BANNER)

    args = _parse_args()

    print(f"  Mode          : {'SIMULATION' if args.simulate else 'LIVE HARDWARE'}")
    print(f"  Priority Lane : {args.lane}")
    print(f"  Siren thresh  : {args.siren_threshold}")
    print(f"  Camera thresh : {args.camera_threshold}")
    print()

    system = AmbulanceEmergencySystem(
        simulate=args.simulate,
        emergency_lane=args.lane,
    )

    # Pass thresholds down to the detectors (if they support it)
    if hasattr(system.siren_detector, "set_threshold"):
        system.siren_detector.set_threshold(args.siren_threshold)
    if hasattr(system.camera_detector, "set_threshold"):
        system.camera_detector.set_threshold(args.camera_threshold)

    try:
        system.run()
    except Exception as exc:  # pragma: no cover
        print(f"\n[ERROR] Unexpected error: {exc}")
        system.stop()
        raise
