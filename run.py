#!/usr/bin/env python3
"""
AI-Powered Ambulance Dispatch System
=====================================
Start the full web server and open the dashboard.

Usage:
    python run.py

Then open:
    Dashboard  ->  http://localhost:8000
    Citizen    ->  http://localhost:8000/citizen
    API docs   ->  http://localhost:8000/docs
"""
import sys
import io
import os

# Fix Windows console encoding
if sys.platform == "win32":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8")

# Ensure the project root is on the path
sys.path.insert(0, os.path.dirname(__file__))

import uvicorn

if __name__ == "__main__":
    print("=" * 66)
    print("  AI-Powered Ambulance Dispatch & Priority Routing System")
    print("  Smart Hospital Allocation  |  Hyderabad, India")
    print("=" * 66)
    print("  Dashboard  ->  http://localhost:8000")
    print("  Citizen    ->  http://localhost:8000/citizen")
    print("  API Docs   ->  http://localhost:8000/docs")
    print("  Health     ->  http://localhost:8000/health")
    print("=" * 66)
    print()
    print("  Starting simulation:")
    print("    15 ambulances (ALS / BLS / Neonatal) across Hyderabad")
    print("    8 hospitals with live ICU/trauma capacity")
    print("    20 traffic signal preemption points")
    print("    Auto-dispatch AI running every 2 seconds")
    print("    Random emergencies every 20-40 seconds")
    print()
    print("  Press Ctrl+C to stop.")
    print()
    uvicorn.run(
        "backend.server:app",
        host="0.0.0.0",
        port=8000,
        reload=False,
        log_level="warning",
    )
