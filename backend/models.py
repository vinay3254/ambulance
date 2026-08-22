from pydantic import BaseModel
from typing import Optional
from enum import Enum
import time


class AmbulanceType(str, Enum):
    ALS = "ALS"
    BLS = "BLS"
    NEONATAL = "Neonatal"


class AmbulanceStatus(str, Enum):
    AVAILABLE = "available"
    DISPATCHED = "dispatched"          # heading to scene
    AT_SCENE = "at_scene"              # at emergency location
    EN_ROUTE_HOSPITAL = "en_route_hospital"
    AT_HOSPITAL = "at_hospital"


class EmergencyStatus(str, Enum):
    PENDING = "pending"
    DISPATCHED = "dispatched"
    AT_SCENE = "at_scene"
    EN_ROUTE_HOSPITAL = "en_route_hospital"
    COMPLETED = "completed"


class EmergencyType(str, Enum):
    CARDIAC = "cardiac"
    TRAUMA = "trauma"
    NEURO = "neuro"
    MATERNITY = "maternity"
    NEONATAL = "neonatal"
    ROAD_ACCIDENT = "road_accident"
    GENERAL = "general"


class Severity(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class Waypoint(BaseModel):
    lat: float
    lng: float


class Ambulance(BaseModel):
    id: str
    name: str
    type: AmbulanceType
    network: str                          # "108", "102", "private"
    status: AmbulanceStatus
    lat: float
    lng: float
    fuel: float                           # 0-100
    crew: int
    emergency_id: Optional[str] = None
    route: list[Waypoint] = []
    waypoint_idx: int = 0
    # internal timing
    scene_arrival_time: Optional[float] = None    # unix timestamp when reached scene
    hospital_arrival_time: Optional[float] = None


class Hospital(BaseModel):
    id: str
    name: str
    address: str
    lat: float
    lng: float
    icu_total: int
    icu_available: int
    trauma_total: int
    trauma_available: int
    specialists: list[str]    # "cardiac", "neuro", "trauma", "maternity", "neonatal"
    blood_bank: dict[str, int]
    contact: str


class Emergency(BaseModel):
    id: str
    type: EmergencyType
    severity: Severity
    status: EmergencyStatus
    lat: float
    lng: float
    caller_name: str
    caller_phone: str
    description: str
    ambulance_id: Optional[str] = None
    hospital_id: Optional[str] = None
    route: list[Waypoint] = []
    created_at: float          # unix timestamp
    dispatched_at: Optional[float] = None
    at_scene_at: Optional[float] = None
    at_hospital_at: Optional[float] = None
    eta_seconds: Optional[int] = None


class TrafficSignal(BaseModel):
    id: str
    lat: float
    lng: float
    preempted: bool = False
    emergency_id: Optional[str] = None


class NewEmergencyRequest(BaseModel):
    type: EmergencyType
    severity: Severity
    lat: float
    lng: float
    caller_name: str
    caller_phone: str
    description: str


class SMSRequest(BaseModel):
    phone: str
    message: str
