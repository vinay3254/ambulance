"""
ambulance_siren
===============
Hackathon prototype for real-time ambulance detection and smart traffic
light control.

Subsystems
----------
- :class:`audio_detector.SirenDetector`   — microphone-based siren detection
- :class:`camera_detector.AmbulanceDetector` — vision-based ambulance detection
- :class:`traffic_controller.TrafficController` — traffic light management
- :class:`main.AmbulanceEmergencySystem`  — top-level integration class
"""

__version__ = "1.0.0"
__author__ = "Hackathon Team"

from .main import AmbulanceEmergencySystem          # noqa: F401  top-level system
from .audio_detector import SirenDetector           # noqa: F401
from .camera_detector import AmbulanceDetector      # noqa: F401
from .traffic_controller import TrafficController   # noqa: F401

__all__ = [
    "AmbulanceEmergencySystem",
    "SirenDetector",
    "AmbulanceDetector",
    "TrafficController",
    "__version__",
]
