"""
traffic_controller.py
---------------------
Smart Traffic Light Controller for the Ambulance Siren Detection System.

Simulates a 4-lane intersection that can force a green light for an ambulance
lane upon receiving an emergency trigger.
"""

import threading
import time
from datetime import datetime

# ---------------------------------------------------------------------------
# Traffic light state constants
# ---------------------------------------------------------------------------
RED = "RED"
YELLOW = "YELLOW"
GREEN = "GREEN"

# Emoji representations for each state
_STATE_EMOJI = {
    RED: "🔴 RED",
    YELLOW: "🟡 YELLOW",
    GREEN: "🟢 GREEN",
}

# Normal cycle timings (seconds)
_GREEN_DURATION = 10
_YELLOW_DURATION = 2


# ---------------------------------------------------------------------------
# TrafficLight
# ---------------------------------------------------------------------------
class TrafficLight:
    """Represents a single traffic light for one lane of an intersection."""

    def __init__(self, lane_id: str, direction: str) -> None:
        """
        Parameters
        ----------
        lane_id   : Unique identifier for the lane (e.g. 'LANE_N').
        direction : Human-readable direction label (e.g. 'North').
        """
        self.lane_id = lane_id
        self.direction = direction
        self.state: str = RED

    def set_state(self, state: str) -> None:
        """Change the current light state.

        Parameters
        ----------
        state : One of the module-level constants RED, YELLOW, or GREEN.
        """
        if state not in (RED, YELLOW, GREEN):
            raise ValueError(f"Invalid state '{state}'. Must be RED, YELLOW, or GREEN.")
        self.state = state

    def __str__(self) -> str:
        """Return a coloured emoji representation of the current state."""
        return _STATE_EMOJI.get(self.state, self.state)


# ---------------------------------------------------------------------------
# TrafficController
# ---------------------------------------------------------------------------
class TrafficController:
    """Manages a 4-lane (North/South/East/West) smart intersection.

    Normal operation
    ----------------
    Each lane cycles through GREEN → YELLOW → RED in a round-robin fashion.
    Exactly one lane is green at a time during normal operation.

    Emergency operation
    -------------------
    When ``trigger_emergency`` is called the specified lane is immediately
    forced to GREEN, every other lane is forced to RED, and the normal
    rotation is paused until ``clear_emergency`` is called.
    """

    # Lane definitions: (lane_id, direction)
    _LANE_DEFS = [
        ("LANE_N", "North"),
        ("LANE_S", "South"),
        ("LANE_E", "East"),
        ("LANE_W", "West"),
    ]

    def __init__(self) -> None:
        # Build the lane dictionary
        self.lanes: dict[str, TrafficLight] = {
            lane_id: TrafficLight(lane_id, direction)
            for lane_id, direction in self._LANE_DEFS
        }

        self.emergency_active: bool = False
        self.emergency_lane: str | None = None

        # Internal synchronisation
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()   # set   → running, clear → paused
        self._pause_event.set()

        self._event_log: list[dict] = []
        self._log_lock = threading.Lock()

        self.normal_cycle_thread: threading.Thread | None = None

    # ------------------------------------------------------------------
    # Logging helpers
    # ------------------------------------------------------------------
    def _log(self, message: str) -> None:
        """Append a timestamped event to the internal event log."""
        entry = {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "message": message,
        }
        with self._log_lock:
            self._event_log.append(entry)
        print(f"[{entry['timestamp']}] {message}")

    def get_event_log(self) -> list:
        """Return a copy of all logged events with timestamps."""
        with self._log_lock:
            return list(self._event_log)

    # ------------------------------------------------------------------
    # Normal traffic cycle
    # ------------------------------------------------------------------
    def start_normal_cycle(self) -> None:
        """Start the background thread that rotates green through all lanes."""
        if self.normal_cycle_thread and self.normal_cycle_thread.is_alive():
            return  # already running

        self._stop_event.clear()
        self._pause_event.set()

        self.normal_cycle_thread = threading.Thread(
            target=self._cycle_loop,
            name="NormalCycleThread",
            daemon=True,
        )
        self.normal_cycle_thread.start()
        self._log("Normal traffic cycle started.")

    def _cycle_loop(self) -> None:
        """Internal: round-robin green rotation across all four lanes."""
        lane_ids = list(self.lanes.keys())
        index = 0

        while not self._stop_event.is_set():
            # Block here while paused (emergency active)
            self._pause_event.wait()

            if self._stop_event.is_set():
                break

            current_id = lane_ids[index % len(lane_ids)]

            # --- GREEN phase ---
            self._set_all_red(exclude=None)
            if self._stop_event.is_set() or not self._pause_event.is_set():
                continue
            self.lanes[current_id].set_state(GREEN)
            self._log(f"Normal cycle → {self.lanes[current_id].direction} [{current_id}] GREEN")

            if not self._interruptible_sleep(_GREEN_DURATION):
                continue  # interrupted — restart loop

            # --- YELLOW phase ---
            if not self._pause_event.is_set():
                continue
            self.lanes[current_id].set_state(YELLOW)
            self._log(f"Normal cycle → {self.lanes[current_id].direction} [{current_id}] YELLOW")

            if not self._interruptible_sleep(_YELLOW_DURATION):
                continue  # interrupted — restart loop

            # --- RED phase (handled at top of next iteration) ---
            index += 1

    def _interruptible_sleep(self, duration: float) -> bool:
        """Sleep for *duration* seconds, returning False if interrupted."""
        deadline = time.monotonic() + duration
        while time.monotonic() < deadline:
            if self._stop_event.is_set() or not self._pause_event.is_set():
                return False
            time.sleep(0.1)
        return True

    def _set_all_red(self, exclude: str | None = None) -> None:
        """Force all lanes to RED, optionally skipping one lane."""
        for lane_id, light in self.lanes.items():
            if lane_id != exclude:
                light.set_state(RED)

    # ------------------------------------------------------------------
    # Emergency controls
    # ------------------------------------------------------------------
    def trigger_emergency(self, lane_id: str) -> None:
        """Force an emergency green for the specified lane.

        Parameters
        ----------
        lane_id : The lane that should receive an immediate GREEN signal
                  (e.g. 'LANE_N').
        """
        if lane_id not in self.lanes:
            raise ValueError(f"Unknown lane_id '{lane_id}'.")

        self.emergency_active = True
        self.emergency_lane = lane_id

        # Pause the normal cycle immediately
        self._pause_event.clear()

        # Force lights
        self._set_all_red(exclude=lane_id)
        self.lanes[lane_id].set_state(GREEN)

        direction = self.lanes[lane_id].direction
        self._log(
            f"🚨 EMERGENCY TRIGGERED — Ambulance detected on {direction} [{lane_id}]. "
            f"Forcing GREEN for {direction}, RED for all others."
        )
        self.display_intersection()

    def clear_emergency(self) -> None:
        """Clear the active emergency and resume the normal traffic cycle."""
        if not self.emergency_active:
            self._log("clear_emergency called but no emergency is active.")
            return

        cleared_lane = self.emergency_lane
        self.emergency_active = False
        self.emergency_lane = None

        self._log(
            f"✅ EMERGENCY CLEARED — Resuming normal cycle. "
            f"(Was: {self.lanes[cleared_lane].direction} [{cleared_lane}])"
        )

        # Resume the normal cycle
        self._pause_event.set()
        self.display_intersection()

    # ------------------------------------------------------------------
    # Status & display
    # ------------------------------------------------------------------
    def get_intersection_status(self) -> dict:
        """Return a snapshot of the current intersection status.

        Returns
        -------
        dict with keys:
            - ``emergency_active`` (bool)
            - ``emergency_lane``   (str | None)
            - ``lanes``            (dict lane_id → dict with direction & state)
        """
        return {
            "emergency_active": self.emergency_active,
            "emergency_lane": self.emergency_lane,
            "lanes": {
                lane_id: {
                    "direction": light.direction,
                    "state": light.state,
                }
                for lane_id, light in self.lanes.items()
            },
        }

    def display_intersection(self) -> None:
        """Print a formatted ASCII-art intersection status panel."""
        width = 34  # inner width (between ║ chars)

        def row(content: str = "") -> str:
            # Left-pad with one space, right-pad to fill width
            inner = f"  {content}"
            return f"║{inner:<{width}}║"

        border_top    = f"╔{'═' * width}╗"
        border_sep    = f"╠{'═' * width}╣"
        border_bottom = f"╚{'═' * width}╝"

        title = "SMART INTERSECTION STATUS"
        title_line = f"║{title:^{width}}║"

        lines = [
            border_top,
            title_line,
            border_sep,
        ]

        # Lane rows
        direction_labels = {
            "LANE_N": "NORTH",
            "LANE_S": "SOUTH",
            "LANE_E": "EAST ",
            "LANE_W": "WEST ",
        }
        for lane_id, light in self.lanes.items():
            label = direction_labels.get(lane_id, lane_id)
            lines.append(row(f"{label} [{lane_id}]:  {light}"))

        lines.append(row())  # blank line

        # Emergency status
        if self.emergency_active and self.emergency_lane:
            direction = self.lanes[self.emergency_lane].direction.upper()
            lines.append(row("⚠️  EMERGENCY ACTIVE"))
            lines.append(row(f"Ambulance Lane: {direction}"))
        else:
            lines.append(row("✅ Normal Operation"))

        lines.append(border_bottom)

        print("\n".join(lines))

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def stop(self) -> None:
        """Stop the normal cycle thread gracefully."""
        self._stop_event.set()
        self._pause_event.set()  # unblock if paused
        if self.normal_cycle_thread:
            self.normal_cycle_thread.join(timeout=5)
        self._log("Traffic controller stopped.")


# ---------------------------------------------------------------------------
# Demo / __main__
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    print("=" * 50)
    print("  Ambulance Siren Detection — Traffic Controller")
    print("=" * 50)

    controller = TrafficController()
    controller.start_normal_cycle()

    print("\n[DEMO] Running normal traffic cycle for 15 seconds…\n")
    # Display status every ~5 seconds during normal operation
    for _ in range(3):
        time.sleep(5)
        controller.display_intersection()

    # --- Trigger emergency on LANE_N ---
    print("\n[DEMO] 🚨 Ambulance siren detected on NORTH lane! Triggering emergency…\n")
    controller.trigger_emergency("LANE_N")

    # Hold emergency for 10 seconds, refreshing display halfway through
    time.sleep(5)
    controller.display_intersection()
    time.sleep(5)

    # --- Clear emergency ---
    print("\n[DEMO] ✅ Ambulance has passed. Clearing emergency…\n")
    controller.clear_emergency()

    # Let normal cycle run for a few more seconds to confirm resumption
    time.sleep(6)
    controller.display_intersection()

    print("\n[DEMO] Shutting down controller…")
    controller.stop()

    print("\n--- Event Log ---")
    for event in controller.get_event_log():
        print(f"  [{event['timestamp']}] {event['message']}")

    print("\nDemo complete.")
