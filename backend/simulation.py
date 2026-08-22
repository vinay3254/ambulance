"""
simulation.py — Async simulation engine for the Ambulance Dispatch System.

Maintains the live state of ambulances, hospitals, emergencies and traffic
signals, and runs a 2-second background loop that:
  1. Moves ambulances along their routes.
  2. Handles lifecycle transitions.
  3. Generates random emergencies.
  4. Updates signal preemptions.
  5. Broadcasts the updated state to all connected WebSocket clients.
"""

import asyncio
import json
import math
import random
import time
from typing import Any

from backend.data import get_initial_state, HOTSPOTS
from backend.dispatch_engine import (
    dispatch_emergency,
    generate_route,
    calculate_eta,
    haversine,
)
from backend.models import (
    Ambulance,
    AmbulanceStatus,
    AmbulanceType,
    Emergency,
    EmergencyStatus,
    EmergencyType,
    Hospital,
    NewEmergencyRequest,
    Severity,
    TrafficSignal,
    Waypoint,
)


# ---------------------------------------------------------------------------
# Random-emergency generation helpers
# ---------------------------------------------------------------------------

CALLER_NAMES = [
    "Raj Kumar",     "Priya Sharma",   "Mohammed Ali",  "Lakshmi Devi",
    "Venkat Rao",    "Sunita Reddy",   "Arjun Naidu",   "Kavitha Iyer",
    "Srinivas Goud", "Fatima Begum",   "Ramesh Babu",   "Deepa Nair",
    "Suresh Yadav",  "Ananya Singh",   "Ravi Teja",     "Meena Kumari",
    "Anil Kumar",    "Pooja Verma",    "Kiran Babu",    "Divya Reddy",
]

EMERGENCY_TYPES_WEIGHTED = [
    (EmergencyType.CARDIAC,       0.20),
    (EmergencyType.ROAD_ACCIDENT, 0.25),
    (EmergencyType.TRAUMA,        0.20),
    (EmergencyType.NEURO,         0.10),
    (EmergencyType.MATERNITY,     0.10),
    (EmergencyType.GENERAL,       0.15),
]

SEVERITY_WEIGHTED = [
    (Severity.CRITICAL, 0.20),
    (Severity.HIGH,     0.40),
    (Severity.MEDIUM,   0.30),
    (Severity.LOW,      0.10),
]

DESCRIPTIONS = {
    EmergencyType.CARDIAC:       "Chest pain and difficulty breathing reported.",
    EmergencyType.ROAD_ACCIDENT: "Multiple vehicle collision with injured persons.",
    EmergencyType.TRAUMA:        "Severe traumatic injury requiring immediate attention.",
    EmergencyType.NEURO:         "Sudden loss of consciousness / stroke symptoms.",
    EmergencyType.MATERNITY:     "Labour pain, immediate maternity assistance needed.",
    EmergencyType.NEONATAL:      "Newborn in distress, neonatal emergency.",
    EmergencyType.GENERAL:       "General medical emergency reported by caller.",
}

# Movement constants
SPEED_KMH = 40.0                          # average ambulance speed
STEP_SEC  = 2.0                           # simulation tick in seconds
STEP_KM   = SPEED_KMH * (STEP_SEC / 3600.0)   # km covered per tick
DEG_PER_KM = 1.0 / 111.0                  # approx degrees per km


def _weighted_choice(choices: list[tuple[Any, float]]) -> Any:
    """Pick an item from (value, weight) pairs."""
    total = sum(w for _, w in choices)
    r = random.random() * total
    cumulative = 0.0
    for value, weight in choices:
        cumulative += weight
        if r <= cumulative:
            return value
    return choices[-1][0]


def _make_phone() -> str:
    return f"9{random.randint(100000000, 999999999)}"


# ---------------------------------------------------------------------------
# SimulationEngine
# ---------------------------------------------------------------------------

class SimulationEngine:

    def __init__(self) -> None:
        state = get_initial_state()
        self.ambulances:  dict[str, Ambulance]      = state["ambulances"]
        self.hospitals:   dict[str, Hospital]        = state["hospitals"]
        self.signals:     dict[str, TrafficSignal]   = state["signals"]
        self.emergencies: dict[str, Emergency]       = {}
        self.completed_emergencies: list[dict]       = []
        self.clients: set                            = set()
        self._lock = asyncio.Lock()
        self._emergency_counter: int                 = 0
        self._next_event_time: float                 = time.time() + random.uniform(20, 40)
        self._emergencies_today: int                 = 0

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def add_emergency(self, req: NewEmergencyRequest) -> Emergency:
        async with self._lock:
            self._emergency_counter += 1
            self._emergencies_today += 1
            eid = f"E{self._emergency_counter:03d}"

            emergency = Emergency(
                id=eid,
                type=req.type,
                severity=req.severity,
                status=EmergencyStatus.PENDING,
                lat=req.lat,
                lng=req.lng,
                caller_name=req.caller_name,
                caller_phone=req.caller_phone,
                description=req.description,
                created_at=time.time(),
            )

            self.emergencies[eid] = emergency
            self._dispatch(emergency)
            return emergency

    def get_state_snapshot(self) -> dict:
        now = time.time()

        amb_list = []
        for a in self.ambulances.values():
            amb_list.append({
                "id":           a.id,
                "name":         a.name,
                "type":         a.type.value,
                "network":      a.network,
                "status":       a.status.value,
                "lat":          a.lat,
                "lng":          a.lng,
                "fuel":         a.fuel,
                "crew":         a.crew,
                "emergency_id": a.emergency_id,
                "route":        [{"lat": w.lat, "lng": w.lng} for w in a.route],
            })

        hosp_list = []
        for h in self.hospitals.values():
            occupied = h.icu_total - h.icu_available
            occ_pct  = int((occupied / h.icu_total * 100)) if h.icu_total > 0 else 0
            if occ_pct < 70:
                hstatus = "normal"
            elif occ_pct <= 90:
                hstatus = "busy"
            else:
                hstatus = "full"
            hosp_list.append({
                "id":               h.id,
                "name":             h.name,
                "address":          h.address,
                "lat":              h.lat,
                "lng":              h.lng,
                "icu_available":    h.icu_available,
                "icu_total":        h.icu_total,
                "trauma_available": h.trauma_available,
                "trauma_total":     h.trauma_total,
                "specialists":      h.specialists,
                "occupancy_pct":    occ_pct,
                "status":           hstatus,
                "blood_bank":       h.blood_bank,
                "contact":          h.contact,
            })

        em_list = []
        for e in self.emergencies.values():
            em_list.append({
                "id":           e.id,
                "type":         e.type.value,
                "severity":     e.severity.value,
                "status":       e.status.value,
                "lat":          e.lat,
                "lng":          e.lng,
                "caller_name":  e.caller_name,
                "caller_phone": e.caller_phone,
                "description":  e.description,
                "ambulance_id": e.ambulance_id,
                "hospital_id":  e.hospital_id,
                "eta_seconds":  e.eta_seconds,
                "created_ago_sec": int(now - e.created_at),
                "route":        [{"lat": w.lat, "lng": w.lng} for w in e.route],
            })

        sig_list = []
        for s in self.signals.values():
            sig_list.append({
                "id":           s.id,
                "lat":          s.lat,
                "lng":          s.lng,
                "preempted":    s.preempted,
                "emergency_id": s.emergency_id,
            })

        # Metrics
        active    = len(self.emergencies)
        available = sum(1 for a in self.ambulances.values() if a.status == AmbulanceStatus.AVAILABLE)
        total     = len(self.ambulances)
        util_pct  = int(((total - available) / total) * 100) if total > 0 else 0

        if self.completed_emergencies:
            response_times = []
            for c in self.completed_emergencies:
                if c.get("dispatched_at") and c.get("created_at"):
                    response_times.append(c["dispatched_at"] - c["created_at"])
            avg_rt = int(sum(response_times) / len(response_times)) if response_times else 387
        else:
            avg_rt = 387

        metrics = {
            "active_emergencies":    active,
            "available_ambulances":  available,
            "avg_response_time_sec": avg_rt,
            "emergencies_today":     self._emergencies_today,
            "improvement_pct":       34,
            "utilization_pct":       util_pct,
        }

        return {
            "type":        "update",
            "ts":          now,
            "ambulances":  amb_list,
            "hospitals":   hosp_list,
            "emergencies": em_list,
            "signals":     sig_list,
            "metrics":     metrics,
            "hotspots":    HOTSPOTS,
        }

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _dispatch(self, emergency: Emergency) -> None:
        """Select best ambulance + hospital and wire everything up.
        Must be called while holding self._lock."""
        best_amb, best_hosp = dispatch_emergency(
            emergency, self.ambulances, self.hospitals
        )

        if best_amb is None:
            # No ambulance available — leave as PENDING
            return

        now = time.time()
        dist_to_scene = haversine(best_amb.lat, best_amb.lng, emergency.lat, emergency.lng)
        eta = calculate_eta(dist_to_scene)
        route_dicts = generate_route(best_amb.lat, best_amb.lng, emergency.lat, emergency.lng)
        route_waypoints = [Waypoint(lat=w["lat"], lng=w["lng"]) for w in route_dicts]

        # Update ambulance
        best_amb.status       = AmbulanceStatus.DISPATCHED
        best_amb.emergency_id = emergency.id
        best_amb.route        = route_waypoints
        best_amb.waypoint_idx = 0

        # Update emergency
        emergency.status       = EmergencyStatus.DISPATCHED
        emergency.ambulance_id = best_amb.id
        emergency.hospital_id  = best_hosp.id if best_hosp else None
        emergency.eta_seconds  = eta
        emergency.dispatched_at = now
        emergency.route        = route_waypoints

    def _move_ambulance(self, amb: Ambulance) -> bool:
        """
        Advance ambulance one simulation tick along its route.
        Returns True if the ambulance has reached the final waypoint.
        """
        if not amb.route or amb.waypoint_idx >= len(amb.route):
            return True

        target = amb.route[amb.waypoint_idx]
        dlat   = target.lat - amb.lat
        dlng   = target.lng - amb.lng

        # Distance in km to next waypoint
        dist_km = haversine(amb.lat, amb.lng, target.lat, target.lng)

        if dist_km <= STEP_KM:
            # Snap to waypoint and advance
            amb.lat = target.lat
            amb.lng = target.lng
            amb.waypoint_idx += 1
            if amb.waypoint_idx >= len(amb.route):
                return True
        else:
            # Move STEP_KM toward target
            step_deg = STEP_KM * DEG_PER_KM
            angle    = math.atan2(dlat, dlng)
            amb.lat += step_deg * math.sin(angle)
            amb.lng += step_deg * math.cos(angle)

        return False

    def _update_signals(self) -> None:
        """Preempt signals within 0.8 km of any active ambulance on its route."""
        # First clear all preemptions
        for sig in self.signals.values():
            sig.preempted    = False
            sig.emergency_id = None

        # Preempt near ambulances that are DISPATCHED or AT_SCENE-bound
        active_statuses = {AmbulanceStatus.DISPATCHED, AmbulanceStatus.EN_ROUTE_HOSPITAL}
        for amb in self.ambulances.values():
            if amb.status not in active_statuses:
                continue
            for sig in self.signals.values():
                d = haversine(amb.lat, amb.lng, sig.lat, sig.lng)
                if d <= 0.8:
                    sig.preempted    = True
                    sig.emergency_id = amb.emergency_id

    def _generate_random_emergency(self) -> None:
        """Create and dispatch a random emergency. Caller holds lock."""
        etype    = _weighted_choice(EMERGENCY_TYPES_WEIGHTED)
        severity = _weighted_choice(SEVERITY_WEIGHTED)
        lat      = random.uniform(17.33, 17.50)
        lng      = random.uniform(78.38, 78.55)
        name     = random.choice(CALLER_NAMES)

        self._emergency_counter += 1
        self._emergencies_today += 1
        eid = f"E{self._emergency_counter:03d}"

        emergency = Emergency(
            id=eid,
            type=etype,
            severity=severity,
            status=EmergencyStatus.PENDING,
            lat=lat,
            lng=lng,
            caller_name=name,
            caller_phone=_make_phone(),
            description=DESCRIPTIONS.get(etype, "Emergency reported."),
            created_at=time.time(),
        )
        self.emergencies[eid] = emergency
        self._dispatch(emergency)

    # ------------------------------------------------------------------
    # Main simulation loop
    # ------------------------------------------------------------------

    async def run(self) -> None:
        """Infinite simulation loop — runs every 2 seconds."""
        while True:
            try:
                await asyncio.sleep(STEP_SEC)
                async with self._lock:
                    now = time.time()

                    # 1. Move ambulances + handle lifecycle transitions
                    for amb in self.ambulances.values():

                        if amb.status == AmbulanceStatus.DISPATCHED:
                            arrived = self._move_ambulance(amb)
                            if arrived:
                                # Ambulance reached the emergency scene
                                amb.status             = AmbulanceStatus.AT_SCENE
                                amb.route              = []
                                amb.waypoint_idx       = 0
                                amb.scene_arrival_time = now

                                em = self.emergencies.get(amb.emergency_id or "")
                                if em:
                                    em.status     = EmergencyStatus.AT_SCENE
                                    em.at_scene_at = now

                        elif amb.status == AmbulanceStatus.AT_SCENE:
                            # Wait ~60 seconds at scene, then head to hospital
                            if amb.scene_arrival_time and (now - amb.scene_arrival_time) >= 60:
                                em = self.emergencies.get(amb.emergency_id or "")
                                if em and em.hospital_id:
                                    hosp = self.hospitals.get(em.hospital_id)
                                    if hosp:
                                        route_dicts = generate_route(
                                            amb.lat, amb.lng,
                                            hosp.lat, hosp.lng
                                        )
                                        route_wp = [Waypoint(lat=w["lat"], lng=w["lng"]) for w in route_dicts]
                                        dist_km  = haversine(amb.lat, amb.lng, hosp.lat, hosp.lng)
                                        eta      = calculate_eta(dist_km)

                                        amb.status       = AmbulanceStatus.EN_ROUTE_HOSPITAL
                                        amb.route        = route_wp
                                        amb.waypoint_idx = 0

                                        em.status      = EmergencyStatus.EN_ROUTE_HOSPITAL
                                        em.eta_seconds = eta
                                        em.route       = route_wp

                        elif amb.status == AmbulanceStatus.EN_ROUTE_HOSPITAL:
                            arrived = self._move_ambulance(amb)
                            if arrived:
                                em = self.emergencies.get(amb.emergency_id or "")
                                hosp = self.hospitals.get(
                                    em.hospital_id if em else ""
                                ) if em else None

                                # Decrement hospital capacity
                                if hosp:
                                    hosp.icu_available     = max(0, hosp.icu_available - 1)
                                    hosp.trauma_available  = max(0, hosp.trauma_available - 1)

                                # Complete the emergency
                                if em:
                                    em.status        = EmergencyStatus.COMPLETED
                                    em.at_hospital_at = now
                                    # Archive
                                    self.completed_emergencies.append({
                                        "id":           em.id,
                                        "type":         em.type.value,
                                        "severity":     em.severity.value,
                                        "status":       "completed",
                                        "lat":          em.lat,
                                        "lng":          em.lng,
                                        "caller_name":  em.caller_name,
                                        "caller_phone": em.caller_phone,
                                        "description":  em.description,
                                        "ambulance_id": em.ambulance_id,
                                        "hospital_id":  em.hospital_id,
                                        "created_at":   em.created_at,
                                        "dispatched_at": em.dispatched_at,
                                        "at_scene_at":  em.at_scene_at,
                                        "at_hospital_at": now,
                                        "eta_seconds":  em.eta_seconds,
                                    })
                                    del self.emergencies[em.id]

                                # Transition ambulance
                                amb.status               = AmbulanceStatus.AT_HOSPITAL
                                amb.route                = []
                                amb.waypoint_idx         = 0
                                amb.hospital_arrival_time = now

                        elif amb.status == AmbulanceStatus.AT_HOSPITAL:
                            # After 120 seconds, return to available
                            if amb.hospital_arrival_time and (now - amb.hospital_arrival_time) >= 120:
                                # Look up hospital to restore one bed
                                em_id = amb.emergency_id
                                # Try to find the completed emergency for hospital ref
                                hosp_id = None
                                for c in self.completed_emergencies:
                                    if c.get("ambulance_id") == amb.id and c.get("hospital_id"):
                                        hosp_id = c["hospital_id"]
                                if hosp_id:
                                    hosp = self.hospitals.get(hosp_id)
                                    if hosp:
                                        hosp.icu_available    = min(hosp.icu_total,    hosp.icu_available + 1)
                                        hosp.trauma_available = min(hosp.trauma_total, hosp.trauma_available + 1)

                                amb.status                = AmbulanceStatus.AVAILABLE
                                amb.emergency_id          = None
                                amb.route                 = []
                                amb.waypoint_idx          = 0
                                amb.scene_arrival_time    = None
                                amb.hospital_arrival_time = None
                                # Slight fuel consumption
                                amb.fuel = max(10.0, amb.fuel - random.uniform(2, 5))

                    # 2. Generate random emergency?
                    if now >= self._next_event_time:
                        self._generate_random_emergency()
                        self._next_event_time = now + random.uniform(20, 40)

                    # 3. Update signal preemptions
                    self._update_signals()

                    # 4. Build snapshot and broadcast
                    snapshot = self.get_state_snapshot()

            except asyncio.CancelledError:
                raise
            except Exception as exc:
                # Never crash the loop
                import traceback
                traceback.print_exc()
                continue

            # Broadcast outside the lock to avoid holding it during I/O
            await self.broadcast(snapshot)

    # ------------------------------------------------------------------
    # WebSocket broadcast
    # ------------------------------------------------------------------

    async def broadcast(self, message: dict) -> None:
        if not self.clients:
            return
        text = json.dumps(message)
        dead: set = set()
        for ws in list(self.clients):
            try:
                await ws.send_text(text)
            except Exception:
                dead.add(ws)
        if dead:
            async with self._lock:
                self.clients -= dead
