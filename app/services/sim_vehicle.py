"""Vehículo simulado (mini-SITL) para validar el flujo completo sin hardware.

TODO PRUEBAS — REVERTIR antes de producción: mientras no exista un dron
físico enlazado por MAVLink, ``DroneService`` instancia esta clase (flag
``DRONES_SIMULATE_VEHICLE``) para recorrer misiones reales contra la BD y
alimentar la telemetría con una trayectoria plausible.

Implementa la superficie de DroneKit que consume el backend:
``location.global_relative_frame``, ``mode.name``, ``armed``, ``is_armable``,
``last_heartbeat``, ``simple_takeoff``, ``simple_goto``, ``parameters``,
``battery``, ``gps_0``, ``attitude``, ``groundspeed``, ``heading``, ``close``.
"""

import math
import threading
import time
from types import SimpleNamespace

from app.core.patrol_routes import BASE_2_COORDS

_TICK_S = 0.25
_GROUND_SPEED_MS = 10.0
_VERTICAL_SPEED_MS = 3.0
_RTL_CRUISE_M = 15.0
_M_PER_DEG_LAT = 111320.0


def _distance_m(lat1, lon1, lat2, lon2):
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2
    )
    return 2 * 6371000 * math.asin(math.sqrt(min(1.0, a)))


def _bearing_deg(lat1, lon1, lat2, lon2):
    dy = math.radians(lat2 - lat1) * _M_PER_DEG_LAT
    dx = math.radians(lon2 - lon1) * _M_PER_DEG_LAT * math.cos(math.radians(lat1))
    return math.degrees(math.atan2(dx, dy)) % 360


class _SimMode:
    """Equivalente mínimo de dronekit.VehicleMode (solo se lee ``.name``)."""

    __slots__ = ("name",)

    def __init__(self, name):
        self.name = name


class SimulatedVehicle:
    """Interpola posición y altitud hacia el objetivo activo en un hilo daemon."""

    def __init__(self, home=BASE_2_COORDS):
        self._lock = threading.Lock()
        self._home = (float(home[0]), float(home[1]))
        self._target = None
        self._closed = False
        self.location = SimpleNamespace(
            global_relative_frame=SimpleNamespace(
                lat=self._home[0], lon=self._home[1], alt=0.0
            )
        )
        self.home_location = SimpleNamespace(
            lat=self._home[0], lon=self._home[1], alt=0.0
        )
        self.mode = _SimMode("STABILIZE")
        self.armed = False
        self.is_armable = True
        self.last_heartbeat = 0.2
        self.groundspeed = 0.0
        self.heading = 0
        self.battery = SimpleNamespace(level=100.0, voltage=12.6)
        self.gps_0 = SimpleNamespace(fix_type=3, satellites_visible=14)
        self.attitude = SimpleNamespace(pitch=0.0)
        self.parameters = {}
        self._thread = threading.Thread(target=self._run, name="sim-vehicle", daemon=True)
        self._thread.start()

    # --- API consumida por DroneService ------------------------------------

    def simple_takeoff(self, alt):
        with self._lock:
            frame = self.location.global_relative_frame
            self._target = (frame.lat, frame.lon, float(alt))

    def simple_goto(self, target):
        with self._lock:
            self._target = (float(target.lat), float(target.lon), float(target.alt))

    def close(self):
        self._closed = True

    # --- Dinámica de vuelo --------------------------------------------------

    def _run(self):
        while not self._closed:
            self._step(_TICK_S)
            time.sleep(_TICK_S)

    def _step(self, dt):
        with self._lock:
            frame = self.location.global_relative_frame
            mode = getattr(self.mode, "name", "") or ""
            self.last_heartbeat = 0.2
            if not self.armed:
                self.groundspeed = 0.0
                frame.alt = max(0.0, frame.alt)
                return
            self._drain_battery(dt)
            if mode == "LAND":
                self._descend(dt)
            elif mode == "RTL":
                self._rtl_step(dt)
            elif mode == "GUIDED" and self._target is not None:
                self._move_toward(*self._target, dt)
            else:
                self.groundspeed = 0.0
                self.attitude.pitch = 0.0

    def _drain_battery(self, dt):
        self.battery.level = max(5.0, self.battery.level - 0.015 * dt)
        self.battery.voltage = 10.5 + 2.1 * self.battery.level / 100.0

    def _move_toward(self, lat, lon, alt, dt):
        frame = self.location.global_relative_frame
        dist = _distance_m(frame.lat, frame.lon, lat, lon)
        step = _GROUND_SPEED_MS * dt
        if dist <= max(step, 1e-9):
            frame.lat, frame.lon = lat, lon
            self.groundspeed = 0.0
            self.attitude.pitch = 0.0
        else:
            ratio = step / dist
            self.heading = _bearing_deg(frame.lat, frame.lon, lat, lon)
            frame.lat += (lat - frame.lat) * ratio
            frame.lon += (lon - frame.lon) * ratio
            self.groundspeed = _GROUND_SPEED_MS
            self.attitude.pitch = math.radians(-3.0)
        dv = float(alt) - frame.alt
        climb = _VERTICAL_SPEED_MS * dt
        frame.alt += max(-climb, min(climb, dv))

    def _rtl_step(self, dt):
        frame = self.location.global_relative_frame
        if _distance_m(frame.lat, frame.lon, *self._home) > 3.0:
            self._move_toward(self._home[0], self._home[1], max(frame.alt, _RTL_CRUISE_M), dt)
        else:
            self._descend(dt)

    def _descend(self, dt):
        frame = self.location.global_relative_frame
        frame.alt = max(0.0, frame.alt - _VERTICAL_SPEED_MS * dt)
        self.groundspeed = 0.0
        self.attitude.pitch = 0.0
        if frame.alt <= 0.0:
            self.armed = False
