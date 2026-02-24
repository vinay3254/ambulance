"""
audio_detector.py
=================
Ambulance siren detection module for a hackathon project.

This module provides real-time audio capture and analysis to detect the
characteristic wailing/oscillating frequency pattern of ambulance sirens
(typically sweeping between ~700 Hz and ~1800 Hz).

Dependencies:
    - pyaudio  : real-time microphone input
    - numpy    : numerical signal processing
    - scipy    : bandpass filtering and spectrogram analysis

Usage:
    detector = SirenDetector(simulate=True)
    detector.start()
    print(detector.get_confidence())
    detector.stop()
"""

import threading
import time
import math

# ---------------------------------------------------------------------------
# Optional import guard: numpy
# ---------------------------------------------------------------------------
try:
    import numpy as np
except ImportError:
    raise ImportError(
        "numpy is required but not installed. "
        "Install it with:  pip install numpy"
    )

# ---------------------------------------------------------------------------
# Optional import guard: scipy
# ---------------------------------------------------------------------------
try:
    from scipy.signal import butter, sosfilt, spectrogram
except ImportError:
    raise ImportError(
        "scipy is required but not installed. "
        "Install it with:  pip install scipy"
    )

# ---------------------------------------------------------------------------
# Optional import guard: pyaudio (not needed in simulation mode)
# ---------------------------------------------------------------------------
try:
    import pyaudio
    PYAUDIO_AVAILABLE = True
except ImportError:
    PYAUDIO_AVAILABLE = False
    print(
        "[audio_detector] WARNING: pyaudio is not installed. "
        "Real microphone input will be unavailable. "
        "You can still use simulate=True for testing.\n"
        "Install pyaudio with:  pip install pyaudio"
    )


# ---------------------------------------------------------------------------
# Module-level constants
# ---------------------------------------------------------------------------

# Frequency band considered characteristic of ambulance sirens (Hz)
SIREN_LOW_HZ  = 500    # lower edge of bandpass filter
SIREN_HIGH_HZ = 2000   # upper edge of bandpass filter

# Tighter band for the actual oscillation sweep detection
SWEEP_LOW_HZ  = 700    # lowest point of siren wail
SWEEP_HIGH_HZ = 1800   # highest point of siren wail

# Number of historical frames kept for oscillation pattern analysis
HISTORY_FRAMES = 30

# Minimum RMS amplitude (normalised 0–1) to consider a signal non-silent
AMPLITUDE_FLOOR = 0.01

# How many direction reversals in dominant-frequency history constitute a
# convincing oscillating (wailing) pattern
MIN_REVERSALS = 2


# ---------------------------------------------------------------------------
# Helper: design a Butterworth bandpass filter
# ---------------------------------------------------------------------------

def _make_bandpass_sos(low_hz: float, high_hz: float, sample_rate: int,
                       order: int = 4):
    """Return a second-order-sections (SOS) Butterworth bandpass filter.

    Args:
        low_hz      : Lower cutoff frequency in Hz.
        high_hz     : Upper cutoff frequency in Hz.
        sample_rate : Audio sample rate in Hz.
        order       : Filter order (higher = steeper roll-off).

    Returns:
        numpy ndarray: SOS representation suitable for ``scipy.signal.sosfilt``.
    """
    # Nyquist frequency is half the sample rate
    nyquist = sample_rate / 2.0
    # Normalise cutoff frequencies to [0, 1] relative to Nyquist
    low  = low_hz  / nyquist
    high = high_hz / nyquist
    # Clamp to valid range to avoid numerical issues
    low  = max(1e-4, min(low,  0.9999))
    high = max(1e-4, min(high, 0.9999))
    sos = butter(order, [low, high], btype="band", output="sos")
    return sos


# ---------------------------------------------------------------------------
# Main class
# ---------------------------------------------------------------------------

class SirenDetector:
    """
    Real-time ambulance siren detector.

    The detector can operate in two modes:

    **Live mode** (``simulate=False``, default):
        Opens the system's default microphone via PyAudio, captures audio
        chunks in a background thread, and continuously analyses them.

    **Simulation mode** (``simulate=True``):
        Synthesises a sweeping sine wave (700 – 1800 Hz) using numpy so that
        the full detection pipeline can be exercised without a microphone.

    Args:
        sample_rate (int):
            Audio sample rate in Hz. Default: 44100.
        chunk_size (int):
            Number of audio samples captured per analysis frame. Default: 1024.
        threshold (float):
            Confidence score (0.0 – 1.0) above which ``is_siren_detected``
            returns True. Default: 0.65.
        simulate (bool):
            When True, use synthesised siren audio instead of a microphone.
        on_detection_callback (callable | None):
            Optional zero-argument callable invoked on the background thread
            the first time (and each subsequent time) the detector transitions
            into a "siren detected" state.
    """

    def __init__(
        self,
        sample_rate: int = 44100,
        chunk_size: int = 1024,
        threshold: float = 0.65,
        simulate: bool = True,
        on_detection_callback=None,
    ):
        self.sample_rate = sample_rate
        self.chunk_size  = chunk_size
        self.threshold   = threshold
        self.simulate    = simulate
        self.on_detection_callback = on_detection_callback

        # ------------------------------------------------------------------
        # Internal state (protected by a threading.Lock for thread safety)
        # ------------------------------------------------------------------
        self._lock             = threading.Lock()
        self._confidence       = 0.0          # current confidence score
        self._dominant_freq    = 0.0          # dominant frequency (Hz)
        self._running          = False        # True while background thread is alive
        self._prev_detected    = False        # tracks detection state for callback edge

        # Ring-buffer of dominant frequencies from the last HISTORY_FRAMES frames.
        # Used to detect the oscillating wail pattern.
        self._freq_history: list[float] = []

        # ------------------------------------------------------------------
        # Pre-compute the bandpass filter (wide band: 500 – 2000 Hz)
        # ------------------------------------------------------------------
        self._sos = _make_bandpass_sos(SIREN_LOW_HZ, SIREN_HIGH_HZ, sample_rate)

        # ------------------------------------------------------------------
        # Simulation state
        # ------------------------------------------------------------------
        # Phase accumulator for the synthesised sine wave
        self._sim_phase       = 0.0
        # Phase accumulator for the low-frequency sweep modulation (~0.5 Hz)
        self._sim_sweep_phase = 0.0

        # ------------------------------------------------------------------
        # PyAudio objects (live mode only)
        # ------------------------------------------------------------------
        self._pa     = None   # PyAudio instance
        self._stream = None   # PyAudio stream

        # ------------------------------------------------------------------
        # Background worker thread
        # ------------------------------------------------------------------
        self._thread = threading.Thread(target=self._run, daemon=True)

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    def start(self):
        """Start the background audio-capture and analysis thread.

        In live mode a microphone stream is opened via PyAudio.
        In simulation mode the thread generates synthetic audio internally.

        Raises:
            RuntimeError: If pyaudio is not installed and simulate=False.
            RuntimeError: If the detector is already running.
        """
        if self._running:
            raise RuntimeError("SirenDetector is already running.")

        if not self.simulate:
            # Live mode requires pyaudio
            if not PYAUDIO_AVAILABLE:
                raise RuntimeError(
                    "pyaudio is not installed. Either install it "
                    "(pip install pyaudio) or use simulate=True."
                )
            # Open microphone stream
            self._pa = pyaudio.PyAudio()
            self._stream = self._pa.open(
                format=pyaudio.paInt16,      # 16-bit signed integers
                channels=1,                  # mono
                rate=self.sample_rate,
                input=True,
                frames_per_buffer=self.chunk_size,
            )
            print("[SirenDetector] Microphone stream opened.")
        else:
            print("[SirenDetector] Running in SIMULATION MODE (no microphone).")

        self._running = True
        self._thread.start()

    def stop(self):
        """Stop the background thread and release audio resources."""
        self._running = False
        # Wait for the thread to finish (up to 2 seconds)
        if self._thread.is_alive():
            self._thread.join(timeout=2.0)

        # Close PyAudio stream if open
        if self._stream is not None:
            self._stream.stop_stream()
            self._stream.close()
            self._stream = None
        if self._pa is not None:
            self._pa.terminate()
            self._pa = None

        print("[SirenDetector] Stopped.")

    def get_confidence(self) -> float:
        """Return the current siren confidence score in the range [0.0, 1.0].

        Thread-safe: can be called from any thread.
        """
        with self._lock:
            return self._confidence

    def is_siren_detected(self) -> bool:
        """Return True if the current confidence score meets or exceeds the threshold.

        Thread-safe: can be called from any thread.
        """
        with self._lock:
            return self._confidence >= self.threshold

    def get_dominant_frequency(self) -> float:
        """Return the dominant frequency (Hz) detected in the latest audio frame.

        Thread-safe: can be called from any thread.
        """
        with self._lock:
            return self._dominant_freq

    # ------------------------------------------------------------------
    # Private: background thread entry point
    # ------------------------------------------------------------------

    def _run(self):
        """Main loop executed on the background thread.

        Continuously reads (or generates) audio chunks, analyses them, and
        updates the shared state variables.
        """
        while self._running:
            # ----------------------------------------------------------------
            # Step 1: Acquire one chunk of audio samples as a float32 array
            #         normalised to the range [-1.0, 1.0].
            # ----------------------------------------------------------------
            if self.simulate:
                audio_chunk = self._generate_simulated_chunk()
            else:
                audio_chunk = self._read_microphone_chunk()

            if audio_chunk is None:
                # Read error – wait briefly and retry
                time.sleep(0.01)
                continue

            # ----------------------------------------------------------------
            # Step 2: Analyse the chunk and compute a confidence score
            # ----------------------------------------------------------------
            confidence, dominant_freq = self._analyse(audio_chunk)

            # ----------------------------------------------------------------
            # Step 3: Update shared state (under lock)
            # ----------------------------------------------------------------
            with self._lock:
                self._confidence    = confidence
                self._dominant_freq = dominant_freq
                detected_now        = confidence >= self.threshold

            # ----------------------------------------------------------------
            # Step 4: Fire callback on rising edge (not-detected → detected)
            # ----------------------------------------------------------------
            if detected_now and not self._prev_detected:
                if self.on_detection_callback is not None:
                    try:
                        self.on_detection_callback()
                    except Exception as exc:
                        print(f"[SirenDetector] Callback error: {exc}")
            self._prev_detected = detected_now

    # ------------------------------------------------------------------
    # Private: audio acquisition helpers
    # ------------------------------------------------------------------

    def _read_microphone_chunk(self):
        """Read one chunk from the PyAudio microphone stream.

        Returns:
            numpy.ndarray of float32 in [-1.0, 1.0], or None on error.
        """
        try:
            # Read raw bytes from the stream (non-blocking would raise on
            # underflow; exception_on_overflow=False keeps things robust)
            raw = self._stream.read(self.chunk_size, exception_on_overflow=False)
        except Exception as exc:
            print(f"[SirenDetector] Microphone read error: {exc}")
            return None

        # Convert raw 16-bit PCM bytes to a numpy int16 array, then normalise
        # to float32 in the range [-1.0, 1.0]
        samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32)
        samples /= 32768.0  # int16 max value
        return samples

    def _generate_simulated_chunk(self):
        """Synthesise one chunk of a sweeping siren sine wave.

        The siren is modelled as a sine wave whose instantaneous frequency
        sweeps between SWEEP_LOW_HZ (700 Hz) and SWEEP_HIGH_HZ (1800 Hz)
        at a modulation rate of ~0.5 Hz – mimicking a real ambulance wail.

        Returns:
            numpy.ndarray of float32 in [-1.0, 1.0].
        """
        # Duration of one chunk in seconds
        dt = 1.0 / self.sample_rate

        # We generate sample-by-sample to accumulate phase correctly
        # (avoids phase discontinuities at chunk boundaries)
        samples = np.zeros(self.chunk_size, dtype=np.float32)

        # Sweep modulation frequency (Hz) – controls how fast the wail cycles
        sweep_rate = 0.5

        for i in range(self.chunk_size):
            # Advance sweep-modulation phase
            self._sim_sweep_phase += 2.0 * math.pi * sweep_rate * dt
            if self._sim_sweep_phase > 2.0 * math.pi:
                self._sim_sweep_phase -= 2.0 * math.pi

            # Compute instantaneous siren frequency using a sine-based sweep
            # Maps [-1, 1] → [SWEEP_LOW_HZ, SWEEP_HIGH_HZ]
            sweep_norm = (math.sin(self._sim_sweep_phase) + 1.0) / 2.0  # [0, 1]
            inst_freq  = SWEEP_LOW_HZ + sweep_norm * (SWEEP_HIGH_HZ - SWEEP_LOW_HZ)

            # Advance carrier phase and generate sample
            self._sim_phase += 2.0 * math.pi * inst_freq * dt
            if self._sim_phase > 2.0 * math.pi:
                self._sim_phase -= 2.0 * math.pi

            samples[i] = math.sin(self._sim_phase)

        # Scale to 80 % amplitude so the signal is strong but not clipping
        samples *= 0.8
        return samples

    # ------------------------------------------------------------------
    # Private: signal analysis pipeline
    # ------------------------------------------------------------------

    def _analyse(self, audio_chunk: np.ndarray):
        """Analyse one audio chunk and return a confidence score.

        Pipeline:
            1. Amplitude gate  – reject silence.
            2. Bandpass filter – keep only 500 – 2000 Hz energy.
            3. FFT             – find dominant frequency in the siren band.
            4. Energy ratio    – fraction of total energy in siren band.
            5. Sweep detection – detect oscillating frequency pattern over time.
            6. Score fusion    – combine sub-scores into final confidence.

        Args:
            audio_chunk: float32 array of normalised audio samples.

        Returns:
            tuple(float, float): (confidence [0–1], dominant_frequency_hz).
        """
        # ----------------------------------------------------------------
        # 1. Amplitude gate
        #    Compute the RMS (root-mean-square) amplitude of the raw chunk.
        #    If it is below AMPLITUDE_FLOOR the signal is essentially silent;
        #    return zero confidence immediately to avoid processing noise.
        # ----------------------------------------------------------------
        rms = float(np.sqrt(np.mean(audio_chunk ** 2)))
        if rms < AMPLITUDE_FLOOR:
            # Update frequency history with a zero to "cool down" the pattern
            self._update_freq_history(0.0)
            return 0.0, 0.0

        # ----------------------------------------------------------------
        # 2. Bandpass filter (500 – 2000 Hz)
        #    Attenuate frequencies outside the siren band so that energy
        #    calculations and FFT peaks are not dominated by low-frequency
        #    rumble or high-frequency hiss.
        # ----------------------------------------------------------------
        filtered = sosfilt(self._sos, audio_chunk)

        # ----------------------------------------------------------------
        # 3. FFT – find dominant frequency
        #    Apply a Hann window before the FFT to reduce spectral leakage.
        #    Only examine the positive-frequency half of the spectrum.
        # ----------------------------------------------------------------
        window     = np.hanning(len(filtered))
        windowed   = filtered * window
        fft_vals   = np.fft.rfft(windowed)                   # real-input FFT
        fft_mag    = np.abs(fft_vals)                        # magnitude spectrum
        freqs      = np.fft.rfftfreq(len(filtered), d=1.0 / self.sample_rate)

        # Find the index (and hence frequency) with the highest magnitude
        peak_idx      = int(np.argmax(fft_mag))
        dominant_freq = float(freqs[peak_idx])

        # ----------------------------------------------------------------
        # 4. Energy ratio in the siren band
        #    Compare total spectral energy to energy in [SIREN_LOW, SIREN_HIGH].
        #    A high ratio means most of the signal's energy sits in the
        #    frequency range where ambulance sirens operate.
        # ----------------------------------------------------------------
        total_energy = float(np.sum(fft_mag ** 2)) + 1e-10   # avoid /0

        # Boolean mask: which FFT bins fall in the siren band?
        siren_mask    = (freqs >= SIREN_LOW_HZ) & (freqs <= SIREN_HIGH_HZ)
        siren_energy  = float(np.sum(fft_mag[siren_mask] ** 2))
        energy_ratio  = siren_energy / total_energy           # [0, 1]

        # ----------------------------------------------------------------
        # 5. Oscillating / sweep pattern detection
        #    Track the dominant frequency over the last HISTORY_FRAMES frames.
        #    A real siren sweeps up and down repeatedly; we detect this by
        #    counting direction reversals in the frequency history.
        #
        #    We also check that the dominant frequency falls within the tight
        #    sweep band [SWEEP_LOW_HZ, SWEEP_HIGH_HZ].
        # ----------------------------------------------------------------
        in_sweep_band = SWEEP_LOW_HZ <= dominant_freq <= SWEEP_HIGH_HZ

        # Add current dominant frequency to rolling history
        self._update_freq_history(dominant_freq if in_sweep_band else 0.0)

        # Count direction reversals to detect the wailing oscillation
        reversal_score = self._compute_reversal_score()

        # ----------------------------------------------------------------
        # 6. Score fusion
        #    Combine three sub-scores into a single confidence value:
        #      a) energy_ratio   – spectral energy in siren band (weight 0.4)
        #      b) in_sweep_band  – dominant freq within sweep range  (weight 0.3)
        #      c) reversal_score – oscillation pattern detected      (weight 0.3)
        #
        #    The amplitude check is used as a hard gate (already done above).
        # ----------------------------------------------------------------
        band_score     = 1.0 if in_sweep_band else 0.0
        confidence     = (
            0.40 * energy_ratio
            + 0.30 * band_score
            + 0.30 * reversal_score
        )
        # Clamp to [0, 1] to guard against floating-point edge cases
        confidence = float(np.clip(confidence, 0.0, 1.0))

        return confidence, dominant_freq

    # ------------------------------------------------------------------
    # Private: frequency history helpers
    # ------------------------------------------------------------------

    def _update_freq_history(self, freq: float):
        """Append a frequency sample to the rolling history buffer.

        The buffer is capped at HISTORY_FRAMES entries (oldest dropped first).

        Args:
            freq: Dominant frequency in Hz for the current frame.
        """
        self._freq_history.append(freq)
        if len(self._freq_history) > HISTORY_FRAMES:
            self._freq_history.pop(0)

    def _compute_reversal_score(self) -> float:
        """Score the oscillation pattern in the current frequency history.

        Counts the number of times the trend of dominant-frequency changes
        direction (i.e. switches from rising to falling or vice versa).
        A convincing siren wail produces several reversals per second.

        Returns:
            float in [0.0, 1.0]: 0 means no oscillation, 1 means strong.
        """
        history = self._freq_history

        # Need at least 3 frames to detect a reversal
        if len(history) < 3:
            return 0.0

        # Compute finite differences between consecutive frames
        diffs = [history[i + 1] - history[i] for i in range(len(history) - 1)]

        # Count sign changes in the difference sequence
        # (positive → negative or negative → positive = one reversal)
        reversals = 0
        for i in range(len(diffs) - 1):
            # Ignore flat segments (diff ≈ 0) to avoid spurious reversals
            if diffs[i] * diffs[i + 1] < 0:
                reversals += 1

        # Normalise: MIN_REVERSALS → 0.5 score, 2×MIN_REVERSALS → 1.0 score
        # This provides a smooth ramp rather than a hard threshold.
        score = min(reversals / (2.0 * MIN_REVERSALS), 1.0)
        return float(score)


# ---------------------------------------------------------------------------
# Standalone demonstration / smoke test
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    print("=" * 60)
    print("  Ambulance Siren Detector – Simulation Mode Demo")
    print("=" * 60)
    print(f"  Sample rate : 44100 Hz")
    print(f"  Chunk size  : 1024 samples")
    print(f"  Threshold   : 0.65")
    print(f"  Duration    : 10 seconds")
    print("=" * 60)
    print()

    # Callback invoked when a siren is first detected
    def on_siren_found():
        print("  >>> CALLBACK FIRED: Ambulance siren detected! <<<")

    # Create detector in simulation mode so no microphone is required
    detector = SirenDetector(
        sample_rate=44100,
        chunk_size=1024,
        threshold=0.65,
        simulate=True,
        on_detection_callback=on_siren_found,
    )

    # Start the background analysis thread
    detector.start()

    print(f"{'Time (s)':>8}  {'Confidence':>10}  {'Dom. Freq (Hz)':>14}  {'Detected?':>9}")
    print("-" * 50)

    start_time = time.time()
    try:
        while time.time() - start_time < 10.0:
            elapsed    = time.time() - start_time
            confidence = detector.get_confidence()
            dom_freq   = detector.get_dominant_frequency()
            detected   = detector.is_siren_detected()

            print(
                f"{elapsed:>8.2f}  "
                f"{confidence:>10.3f}  "
                f"{dom_freq:>14.1f}  "
                f"{'YES' if detected else 'no':>9}"
            )
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\n[main] Interrupted by user.")
    finally:
        detector.stop()

    print()
    print("Demo complete.")
