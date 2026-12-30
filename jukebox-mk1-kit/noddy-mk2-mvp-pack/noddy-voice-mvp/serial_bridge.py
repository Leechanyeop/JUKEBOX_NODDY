"""Thread-safe serial bridge for NODDY MK1/MK2.

Keeps one COM port open so beat_sender.py, voice_agent.py, and a future
vision_tracker.py do not fight over the ESP32-S3 USB serial port.

Existing v0.2 firmware commands:
  B<0-255>   beat + strength
  L<0-255>   LED brightness cap
  S<0-100>   mist level (PWM)
  A<5-45>    nod max angle

Optional MK2 extension commands (ignored by v0.2 firmware unless added):
  M<0-3>     mode (0=IDLE, 1=LISTEN, 2=SPEAK, 3=GROOVE)
  Y<-60..60> neck yaw angle offset
  P<-30..30> neck pitch angle offset
"""
from __future__ import annotations

import itertools
import queue
import threading
import time
from typing import Optional

# Lower number = higher priority
PRIORITY_VOICE = 0
PRIORITY_VISION = 1
PRIORITY_BEAT = 2

MODE_IDLE = 0
MODE_LISTEN = 1
MODE_SPEAK = 2
MODE_GROOVE = 3


class SerialBridge:
    """Priority-queued single-writer bridge to ESP32-S3."""

    def __init__(
        self,
        port: Optional[str] = None,
        baud: int = 115200,
        dry_run: bool = False,
        enable_mk2_cmds: bool = False,
    ) -> None:
        self.port = port
        self.baud = baud
        self.dry_run = dry_run or not port
        self.enable_mk2_cmds = enable_mk2_cmds
        self._q: queue.PriorityQueue[tuple[int, int, str]] = queue.PriorityQueue()
        self._seq = itertools.count()
        self._stop = threading.Event()
        self._ser = None
        self._thread: Optional[threading.Thread] = None
        self._last_led_t = 0.0

    def start(self) -> None:
        if not self.dry_run:
            import serial  # type: ignore

            self._ser = serial.Serial(self.port, self.baud, timeout=0)
            time.sleep(1.5)  # allow ESP32-S3 auto-reset on connect
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=1.0)
        if self._ser:
            try:
                self._ser.close()
            finally:
                self._ser = None

    def send(self, line: str, priority: int = PRIORITY_BEAT) -> None:
        clean = line.strip()
        if not clean:
            return
        if not self.enable_mk2_cmds and clean[0] in ("M", "Y", "P"):
            return
        self._q.put((priority, next(self._seq), clean))

    def send_led(self, value: int, priority: int = PRIORITY_VOICE, min_interval_s: float = 0.03) -> None:
        now = time.monotonic()
        if now - self._last_led_t < min_interval_s:
            return
        self._last_led_t = now
        v = max(0, min(255, int(value)))
        self.send(f"L{v}", priority=priority)

    def send_beat(self, strength: int) -> None:
        v = max(0, min(255, int(strength)))
        self.send(f"L{v}", priority=PRIORITY_BEAT)
        self.send(f"B{v}", priority=PRIORITY_BEAT)

    def send_mist(self, level: int, priority: int = PRIORITY_VOICE) -> None:
        v = max(0, min(100, int(level)))
        self.send(f"S{v}", priority=priority)

    def send_mode(self, mode: int) -> None:
        self.send(f"M{int(mode)}", priority=PRIORITY_VOICE)

    def send_gaze(self, yaw_deg: int, pitch_deg: int) -> None:
        y = max(-60, min(60, int(yaw_deg)))
        p = max(-30, min(30, int(pitch_deg)))
        self.send(f"Y{y}", priority=PRIORITY_VISION)
        self.send(f"P{p}", priority=PRIORITY_VISION)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                _, _, line = self._q.get(timeout=0.05)
            except queue.Empty:
                continue
            if self.dry_run:
                print(f"[SERIAL-DRY] {line}")
            elif self._ser is not None:
                try:
                    self._ser.write(f"{line}\n".encode("ascii"))
                except Exception as exc:
                    print(f"[SERIAL-ERR] {exc}")
