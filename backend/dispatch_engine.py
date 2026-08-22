import math
import random
from backend.models import Ambulance, AmbulanceStatus, Hospital, Emergency, Waypoint


# ---------------------------------------------------------------------------
# Haversine distance (returns km)
# ---------------------------------------------------------------------------

def haversine(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    R = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlng = math.radians(lng2 - lng1)
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(math.radians(lat1))
        * math.cos(math.radians(lat2))
        * math.sin(dlng / 2) ** 2
    )
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


# ---------------------------------------------------------------------------
# Type-match scoring table
# ---------------------------------------------------------------------------

TYPE_MATCH: dict[str, dict[str, float]] = {
    "cardiac":       {"ALS": 1.0, "BLS": 0.5,  "Neonatal": 0.1},
    "trauma":        {"ALS": 1.0, "BLS": 0.65, "Neonatal": 0.05},
    "neuro":         {"ALS": 1.0, "BLS": 0.5,  "Neonatal": 0.05},
    "maternity":     {"ALS": 0.7, "BLS": 0.6,  "Neonatal": 1.0},
    "neonatal":      {"ALS": 0.5, "BLS": 0.2,  "Neonatal": 1.0},
    "road_accident": {"ALS": 1.0, "BLS": 0.7,  "Neonatal": 0.1},
    "general":       {"ALS": 0.8, "BLS": 1.0,  "Neonatal": 0.4},
}

# ---------------------------------------------------------------------------
# Specialist mapping for hospital scoring
# ---------------------------------------------------------------------------

SPECIALIST_MAP: dict[str, str | None] = {
    "cardiac":       "cardiac",
    "trauma":        "trauma",
    "neuro":         "neuro",
    "maternity":     "maternity",
    "neonatal":      "neonatal",
    "road_accident": "trauma",
    "general":       None,
}


# ---------------------------------------------------------------------------
# Score a single ambulance for an emergency
# Returns 0-1 or -1 if ineligible
# ---------------------------------------------------------------------------

def score_ambulance(
    ambulance: Ambulance,
    emergency_lat: float,
    emergency_lng: float,
    emergency_type: str,
) -> float:
    if ambulance.status != AmbulanceStatus.AVAILABLE:
        return -1.0

    dist_km = haversine(ambulance.lat, ambulance.lng, emergency_lat, emergency_lng)
    distance_score = max(0.0, 1.0 - dist_km / 15.0)

    type_row = TYPE_MATCH.get(emergency_type, TYPE_MATCH["general"])
    type_score = type_row.get(ambulance.type.value, 0.5)

    fuel_score = ambulance.fuel / 100.0

    return 0.5 * distance_score + 0.3 * type_score + 0.2 * fuel_score


# ---------------------------------------------------------------------------
# Score a single hospital for an emergency
# Returns 0-1 or -1 if ineligible
# ---------------------------------------------------------------------------

def score_hospital(
    hospital: Hospital,
    ambulance_lat: float,
    ambulance_lng: float,
    emergency_type: str,
) -> float:
    if hospital.icu_available == 0 and hospital.trauma_available == 0:
        return -1.0

    dist_km = haversine(ambulance_lat, ambulance_lng, hospital.lat, hospital.lng)
    distance_score = max(0.0, 1.0 - dist_km / 20.0)

    if hospital.icu_total > 0:
        capacity_score = hospital.icu_available / hospital.icu_total
    else:
        capacity_score = 0.0

    needed_specialist = SPECIALIST_MAP.get(emergency_type)
    if needed_specialist is None:
        specialist_score = 1.0
    elif needed_specialist in hospital.specialists:
        specialist_score = 1.0
    else:
        specialist_score = 0.2

    return 0.3 * distance_score + 0.4 * capacity_score + 0.3 * specialist_score


# ---------------------------------------------------------------------------
# Route generation
# ---------------------------------------------------------------------------

def generate_route(
    start_lat: float,
    start_lng: float,
    end_lat: float,
    end_lng: float,
    num_points: int = 12,
) -> list[dict]:
    """Interpolate a route with slight random deviation for realism."""
    waypoints = []
    for i in range(num_points + 1):
        t = i / num_points
        lat = start_lat + t * (end_lat - start_lat)
        lng = start_lng + t * (end_lng - start_lng)
        if 0 < t < 1:
            lat += random.gauss(0, 0.001)
            lng += random.gauss(0, 0.001)
        waypoints.append({"lat": lat, "lng": lng})
    return waypoints


# ---------------------------------------------------------------------------
# ETA calculation
# ---------------------------------------------------------------------------

def calculate_eta(dist_km: float) -> int:
    """Return ETA in seconds assuming 40 km/h average speed."""
    return int((dist_km / 40.0) * 3600)


# ---------------------------------------------------------------------------
# Main dispatch function
# ---------------------------------------------------------------------------

def dispatch_emergency(
    emergency: Emergency,
    ambulances: dict[str, Ambulance],
    hospitals: dict[str, Hospital],
) -> tuple[Ambulance | None, Hospital | None]:
    """
    Select the best available ambulance and best matching hospital for an
    emergency.  Returns (None, None) if no ambulance is available.
    """
    # --- Find best ambulance ---
    best_amb: Ambulance | None = None
    best_amb_score = -1.0

    for amb in ambulances.values():
        s = score_ambulance(amb, emergency.lat, emergency.lng, emergency.type.value)
        if s > best_amb_score:
            best_amb_score = s
            best_amb = amb

    if best_amb is None or best_amb_score < 0:
        return None, None

    # --- Find best hospital (distance measured from ambulance position) ---
    best_hosp: Hospital | None = None
    best_hosp_score = -1.0

    for hosp in hospitals.values():
        s = score_hospital(hosp, best_amb.lat, best_amb.lng, emergency.type.value)
        if s > best_hosp_score:
            best_hosp_score = s
            best_hosp = hosp

    return best_amb, best_hosp
