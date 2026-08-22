"""
server.py — FastAPI application for the AI-Powered Ambulance Dispatch System.

Endpoints:
  GET  /                          — Dashboard HTML
  GET  /citizen                   — Citizen portal HTML
  GET  /api/status                — Full state snapshot (JSON)
  POST /api/emergency             — Create a new emergency
  GET  /api/emergency/{id}        — Query a specific emergency
  POST /api/sms                   — SMS-triggered emergency ("HELP CARDIAC ...")
  WS   /ws                        — WebSocket live updates
"""

import asyncio
import json
import os
import pathlib
import time

from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from backend.models import EmergencyType, NewEmergencyRequest, Severity, SMSRequest
from backend.simulation import SimulationEngine


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

BASE_DIR     = pathlib.Path(__file__).parent.parent   # ambulance_siren/
FRONTEND_DIR = BASE_DIR / "frontend"
ASSETS_DIR   = FRONTEND_DIR / "assets"


# ---------------------------------------------------------------------------
# Application lifespan
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    sim  = SimulationEngine()
    task = asyncio.create_task(sim.run())
    app.state.sim = sim
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


# ---------------------------------------------------------------------------
# App creation
# ---------------------------------------------------------------------------

app = FastAPI(
    title="AI-Powered Ambulance Dispatch System",
    description="Real-time ambulance dispatch for Hyderabad, India",
    version="1.0.0",
    lifespan=lifespan,
)

# CORS — allow all origins for hackathon/demo use
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount static assets only if the directory exists
if ASSETS_DIR.exists():
    app.mount("/assets", StaticFiles(directory=str(ASSETS_DIR)), name="assets")


# ---------------------------------------------------------------------------
# Frontend routes
# ---------------------------------------------------------------------------

@app.get("/", include_in_schema=False)
async def dashboard():
    path = FRONTEND_DIR / "index.html"
    if path.exists():
        return FileResponse(str(path))
    return JSONResponse({"message": "Ambulance Dispatch API running. Frontend not found."})


@app.get("/citizen", include_in_schema=False)
async def citizen():
    path = FRONTEND_DIR / "citizen.html"
    if path.exists():
        return FileResponse(str(path))
    return JSONResponse({"message": "Citizen portal not found."})


# ---------------------------------------------------------------------------
# REST API
# ---------------------------------------------------------------------------

@app.get("/api/status", summary="Get full simulation state")
async def get_status(request: Request):
    sim: SimulationEngine = request.app.state.sim
    return sim.get_state_snapshot()


@app.post("/api/emergency", summary="Register a new emergency")
async def create_emergency(req: NewEmergencyRequest, request: Request):
    sim: SimulationEngine = request.app.state.sim
    emergency = await sim.add_emergency(req)
    return {
        "emergency_id":          emergency.id,
        "status":                emergency.status.value,
        "message":               "Emergency registered. Dispatching nearest ambulance.",
        "estimated_arrival_sec": emergency.eta_seconds or 300,
    }


@app.get("/api/emergency/{emergency_id}", summary="Get details of a specific emergency")
async def get_emergency(emergency_id: str, request: Request):
    sim: SimulationEngine = request.app.state.sim

    # Check active emergencies
    em = sim.emergencies.get(emergency_id)
    if em:
        amb  = sim.ambulances.get(em.ambulance_id)  if em.ambulance_id  else None
        hosp = sim.hospitals.get(em.hospital_id)    if em.hospital_id   else None
        return {
            "id":              em.id,
            "type":            em.type.value,
            "severity":        em.severity.value,
            "status":          em.status.value,
            "lat":             em.lat,
            "lng":             em.lng,
            "caller_name":     em.caller_name,
            "caller_phone":    em.caller_phone,
            "description":     em.description,
            "ambulance":       {
                "id":          amb.id,
                "name":        amb.name,
                "lat":         amb.lat,
                "lng":         amb.lng,
                "eta_seconds": em.eta_seconds,
            } if amb else None,
            "hospital": {
                "id":      hosp.id,
                "name":    hosp.name,
                "address": hosp.address,
            } if hosp else None,
            "created_at":       em.created_at,
            "eta_to_scene_sec": em.eta_seconds,
        }

    # Check completed emergencies
    async with sim._lock:
        for c in sim.completed_emergencies:
            if c.get("id") == emergency_id:
                return c

    return JSONResponse({"error": "Emergency not found."}, status_code=404)


@app.post("/api/sms", summary="Handle SMS-triggered emergency")
async def sms_dispatch(req: SMSRequest, request: Request):
    """
    Parse a simple SMS format: "HELP <TYPE> <description>"
    Types: CARDIAC, TRAUMA, NEURO, MATERNITY, NEONATAL, ACCIDENT
    """
    sim: SimulationEngine = request.app.state.sim
    msg_upper = req.message.upper()

    etype: EmergencyType = EmergencyType.GENERAL
    keyword_map = {
        "CARDIAC":   EmergencyType.CARDIAC,
        "TRAUMA":    EmergencyType.TRAUMA,
        "NEURO":     EmergencyType.NEURO,
        "MATERNITY": EmergencyType.MATERNITY,
        "NEONATAL":  EmergencyType.NEONATAL,
        "ACCIDENT":  EmergencyType.ROAD_ACCIDENT,
        "ACCIDENT":  EmergencyType.ROAD_ACCIDENT,
    }
    for keyword, mapped_type in keyword_map.items():
        if keyword in msg_upper:
            etype = mapped_type
            break

    new_req = NewEmergencyRequest(
        type=etype,
        severity=Severity.HIGH,
        lat=17.3850,
        lng=78.4867,
        caller_name="SMS Caller",
        caller_phone=req.phone,
        description=f"SMS Emergency: {req.message}",
    )

    emergency = await sim.add_emergency(new_req)
    return {
        "emergency_id": emergency.id,
        "status":       "dispatched",
        "message":      f"Emergency received. Ambulance dispatched. ID: {emergency.id}",
    }


@app.get("/api/hospitals", summary="List all hospitals with current capacity")
async def list_hospitals(request: Request):
    sim: SimulationEngine = request.app.state.sim
    result = []
    for h in sim.hospitals.values():
        occupied = h.icu_total - h.icu_available
        occ_pct  = int((occupied / h.icu_total * 100)) if h.icu_total > 0 else 0
        result.append({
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
            "blood_bank":       h.blood_bank,
            "contact":          h.contact,
        })
    return result


@app.get("/api/ambulances", summary="List all ambulances with current status")
async def list_ambulances(request: Request):
    sim: SimulationEngine = request.app.state.sim
    result = []
    for a in sim.ambulances.values():
        result.append({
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
        })
    return result


@app.get("/api/metrics", summary="Get system performance metrics")
async def get_metrics(request: Request):
    sim: SimulationEngine = request.app.state.sim
    snapshot = sim.get_state_snapshot()
    return snapshot["metrics"]


@app.get("/api/hotspots", summary="Get accident hotspots")
async def get_hotspots(request: Request):
    from data import HOTSPOTS
    return HOTSPOTS


# ---------------------------------------------------------------------------
# WebSocket endpoint
# ---------------------------------------------------------------------------

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    sim: SimulationEngine = websocket.app.state.sim

    async with sim._lock:
        sim.clients.add(websocket)

    try:
        # Send initial state immediately upon connection
        snapshot = sim.get_state_snapshot()
        await websocket.send_text(json.dumps(snapshot))

        # Listen for incoming messages (e.g. new_emergency from citizen portal)
        while True:
            try:
                raw = await asyncio.wait_for(websocket.receive_text(), timeout=1.0)
                msg: dict = json.loads(raw)
                msg_type  = msg.get("type")

                if msg_type == "new_emergency":
                    payload = {k: v for k, v in msg.items() if k != "type"}
                    req = NewEmergencyRequest(**payload)
                    await sim.add_emergency(req)

                elif msg_type == "ping":
                    await websocket.send_text(json.dumps({"type": "pong", "ts": time.time()}))

            except asyncio.TimeoutError:
                # No message received — that's normal, just loop
                pass
            except json.JSONDecodeError:
                pass  # Ignore malformed JSON

    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        async with sim._lock:
            sim.clients.discard(websocket)


# ---------------------------------------------------------------------------
# Health check
# ---------------------------------------------------------------------------

@app.get("/health", include_in_schema=False)
async def health():
    return {"status": "ok", "ts": time.time()}


# ---------------------------------------------------------------------------
# Entry point (for direct `python server.py` execution)
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "server:app",
        host="0.0.0.0",
        port=8000,
        reload=False,
        log_level="info",
    )
