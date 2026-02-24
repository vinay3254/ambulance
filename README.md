# 🚑 Ambulance Emergency Detection System

> **Hackathon Prototype v1.0** — Smart traffic light control that automatically
> clears a path for approaching ambulances using real-time audio and vision detection.

---

## 📖 What It Does

When an ambulance approaches an intersection, every second counts. This system
listens for a siren **and** watches for the ambulance visually, then automatically
switches the relevant traffic light to green — no human operator required.

The system only triggers when **both** detectors agree, drastically reducing false
positives caused by car alarms, movie sirens, or look-alike vehicles.

---

## 🔧 How It Works — Three Components

### 1. 🔊 Audio Detector (`audio_detector.py`)
Captures live audio from a microphone, applies a bandpass filter tuned to the
frequency range of ambulance sirens (~700 Hz – 2 000 Hz), and computes a
confidence score using FFT-based peak detection.

### 2. 📷 Camera Detector (`camera_detector.py`)
Reads frames from a connected camera (or a video file in simulation mode) and
looks for two visual cues:
- The **mirror-reversed "ECNALUBMA"** text printed on the ambulance bonnet (hood),
  which reads correctly in a driver's rear-view mirror. OCR (Tesseract) is used
  to detect this after flipping the image horizontally.
- The distinctive **red-and-white colour pattern** and bounding-box shape of an
  ambulance body.

### 3. 🚦 Traffic Controller (`traffic_controller.py`)
Manages a set of virtual (or GPIO-connected) traffic lights. When an emergency
is triggered it:
1. Turns the emergency lane green.
2. Turns all other lanes red.
3. Holds that state until both detectors report all-clear for 5 consecutive
   polling cycles (~2.5 s), then restores normal operation.

---

## 📐 System Architecture

```
                         ┌──────────────────────────┐
  🎙️  Microphone          │                          │
      │                  │   AmbulanceEmergencySystem│        🚦 Traffic Lights
      ▼                  │                          │              │
  ┌──────────────┐       │  • Polls detectors       │   ┌─────────────────────┐
  │ SirenDetector│──────▶│    every 0.5 s           │──▶│  TrafficController  │
  │ (audio FFT)  │       │  • Triggers emergency    │   │  (GPIO / simulated) │
  └──────────────┘       │    when BOTH fire        │   └─────────────────────┘
                         │  • Clears after 5×       │
  📷  Camera             │    all-clear cycles      │
      │                  │                          │
      ▼                  └──────────────────────────┘
  ┌──────────────┐                  ▲
  │ Ambulance    │                  │
  │ Detector     │──────────────────┘
  │ (OCR + CV)   │
  └──────────────┘
```

---

## ⚙️ Installation

> Python 3.8 or newer is recommended.

```bash
# 1. Clone the repo
git clone https://github.com/your-team/ambulance-siren.git
cd ambulance-siren/ambulance_siren

# 2. (Optional) create a virtual environment
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Install Tesseract OCR engine (system package)
#    Ubuntu/Debian:  sudo apt install tesseract-ocr
#    macOS:          brew install tesseract
#    Windows:        https://github.com/UB-Mannheim/tesseract/wiki
```

---

## 🚀 How to Run

### Simulation mode (no hardware needed)
```bash
python main.py --simulate
```

### Live hardware mode
```bash
python main.py
```

### Full options
```bash
python main.py --help

# Example: prioritise the northbound lane with custom thresholds
python main.py --simulate --lane LANE_N --siren-threshold 0.70 --camera-threshold 0.65
```

| Flag | Default | Description |
|---|---|---|
| `--simulate` | `True` | Use mock sensors instead of real hardware |
| `--lane` | `LANE_N` | Lane to clear on emergency (`LANE_N/S/E/W`) |
| `--siren-threshold` | `0.65` | Min siren confidence to count as detected |
| `--camera-threshold` | `0.60` | Min camera confidence to count as detected |

---

## 🔠 What is "ECNALUBMA"?

Look at the front of any ambulance and you will see the word **ECNALUBMA** — the
mirror image of AMBULANCE — printed in large letters on the bonnet (hood).

```
Normal text  →   AMBULANCE
Mirror text  →   ECNALUBMA
```

This is intentional: a driver glancing in their **rear-view mirror** sees the
reflected text and instantly reads it as AMBULANCE, prompting them to pull over.

Our camera detector exploits this by horizontally flipping each video frame and
running Tesseract OCR to search for the string `"AMBULANCE"` — a reliable,
hardware-free visual cue that works even when the vehicle is partially obscured.

---

## 🏆 Team & Hackathon Context

> **Event:** _[Your Hackathon Name Here]_
> **Team:** _[Your Team Name Here]_
> **Members:** _[Name 1, Name 2, Name 3, …]_
> **Date:** _[Event Date]_

Built in under 24 hours as a proof-of-concept for AI-assisted smart city
infrastructure. All components support a `simulate=True` mode so the full
pipeline can be demonstrated without any specialist hardware.

---

## 🔮 Future Improvements

- **Multi-lane simultaneous detection** — currently one emergency lane at a time;
  extend `TrafficController` to handle overlapping routes.
- **Direction estimation** — use microphone arrays (time-difference of arrival)
  to determine which direction the ambulance is approaching from.
- **ML-based siren classifier** — replace the FFT heuristic with a small CNN
  trained on labelled siren / non-siren audio clips (e.g. YAMNet fine-tune).
- **YOLO vehicle detection** — swap the colour-heuristic camera detector for a
  YOLO v8 model fine-tuned on ambulance images for higher accuracy.
- **Cloud dashboard** — stream events to a central dashboard so city operators
  can monitor all intersections in real time.
- **V2X integration** — receive GPS coordinates directly from the ambulance via
  Vehicle-to-Everything (V2X) radio to pre-clear lights blocks ahead.
- **Raspberry Pi / Jetson Nano deployment** — package the system as a
  systemd service for edge deployment on low-cost single-board computers.

---

## 📄 License

MIT — free to use, modify, and build upon.
