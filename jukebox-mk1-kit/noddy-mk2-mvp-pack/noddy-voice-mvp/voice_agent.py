"""NODDY MK2 real-time voice agent (OpenAI Realtime API WebSocket).

Low-latency speech-to-speech loop with hipster rapper persona, barge-in
interrupt support, and live LED visor brightness syncing via SerialBridge.

Install:
    pip install websocket-client sounddevice numpy pyserial

Run (without ESP32 connected):
    set OPENAI_API_KEY=sk-...
    python voice_agent.py --dry-run

Run (with ESP32-S3 on COM5):
    python voice_agent.py --port COM5
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import queue
import sys
import threading
import time

import numpy as np
import sounddevice as sd
import websocket

from serial_bridge import (
    MODE_IDLE,
    MODE_LISTEN,
    MODE_SPEAK,
    PRIORITY_VOICE,
    SerialBridge,
)

MODEL = os.environ.get("NODDY_REALTIME_MODEL", "gpt-realtime-2.1")
REALTIME_URL = f"wss://api.openai.com/v1/realtime?model={MODEL}"
SAMPLE_RATE = 24000
CHANNELS = 1
BLOCK_SAMPLES = 1200  # 50 ms at 24 kHz

SYSTEM_PROMPT = (
    "너는 데스크톱 뮤직 로봇 NODDY MK1이다. "
    "언더그라운드 힙합과 DJ 씬에 정통한 힙스터 래퍼 친구처럼 말해라. "
    "말은 짧고 리듬감 있는 한국어 구어체로, 상대를 잘 듣고 자연스럽게 받아쳐라. "
    "억지로 매번 라임을 우겨넣지 말고, 진짜 잘 맞을 때만 슬쩍 한 줄 재치 있게 던져라. "
    "실시간 음성 대화이므로 이모지나 마크다운 없이 바로 말할 문장만 자연스럽게 출력해라."
)


def pcm16_rms_to_led(pcm_bytes: bytes) -> int:
    if not pcm_bytes:
        return 0
    arr = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
    rms = float(np.sqrt(np.mean(np.square(arr))))
    return int(max(40, min(255, rms * 1400)))


class AudioPlayer:
    """Thread-safe PCM16 output buffer that supports instant barge-in clear."""

    def __init__(self, bridge: SerialBridge) -> None:
        self.bridge = bridge
        self._q: queue.Queue[bytes] = queue.Queue()
        self._buf = bytearray()
        self._lock = threading.Lock()
        self._stream: sd.RawOutputStream | None = None

    def start(self) -> None:
        self._stream = sd.RawOutputStream(
            samplerate=SAMPLE_RATE,
            channels=CHANNELS,
            dtype="int16",
            blocksize=BLOCK_SAMPLES,
            callback=self._callback,
        )
        self._stream.start()

    def stop(self) -> None:
        if self._stream:
            self._stream.stop()
            self._stream.close()
            self._stream = None

    def push(self, pcm_bytes: bytes) -> None:
        if pcm_bytes:
            self._q.put(pcm_bytes)

    def clear(self) -> None:
        while True:
            try:
                self._q.get_nowait()
            except queue.Empty:
                break
        with self._lock:
            self._buf.clear()

    def _callback(self, outdata, frames, time_info, status) -> None:  # noqa: ANN001
        needed = frames * 2  # int16 mono = 2 bytes/sample
        with self._lock:
            while len(self._buf) < needed:
                try:
                    self._buf.extend(self._q.get_nowait())
                except queue.Empty:
                    break
            if len(self._buf) >= needed:
                chunk = bytes(self._buf[:needed])
                del self._buf[:needed]
            else:
                chunk = bytes(self._buf) + b"\x00" * (needed - len(self._buf))
                self._buf.clear()
        outdata[:] = chunk
        if any(chunk):
            self.bridge.send_led(pcm16_rms_to_led(chunk), priority=PRIORITY_VOICE, min_interval_s=0.05)


class NoddyVoiceAgent:
    def __init__(self, bridge: SerialBridge, voice: str = "ash") -> None:
        self.bridge = bridge
        self.voice = voice
        self.player = AudioPlayer(bridge)
        self.ws: websocket.WebSocketApp | None = None
        self._mic_stream: sd.RawInputStream | None = None
        self._stop = threading.Event()
        self._speaking = False

    def _send_json(self, ws: websocket.WebSocketApp, payload: dict) -> None:
        ws.send(json.dumps(payload))

    def _on_open(self, ws: websocket.WebSocketApp) -> None:
        print(f"[WS] connected ({MODEL})")
        self._send_json(
            ws,
            {
                "type": "session.update",
                "session": {
                    "type": "realtime",
                    "instructions": SYSTEM_PROMPT,
                    "audio": {
                        "input": {
                            "format": {"type": "audio/pcm", "rate": SAMPLE_RATE},
                            "turn_detection": {"type": "server_vad"},
                        },
                        "output": {
                            "format": {"type": "audio/pcm", "rate": SAMPLE_RATE},
                            "voice": self.voice,
                        },
                    },
                },
            },
        )
        self.bridge.send_mode(MODE_IDLE)
        self._start_mic(ws)
        print("[NODDY] 준비 완료. 말 걸어 보세요! (종료: Ctrl+C)")

    def _start_mic(self, ws: websocket.WebSocketApp) -> None:
        def mic_cb(indata, frames, time_info, status) -> None:  # noqa: ANN001
            if self._stop.is_set():
                return
            audio_b64 = base64.b64encode(bytes(indata)).decode("ascii")
            try:
                ws.send(
                    json.dumps(
                        {
                            "type": "input_audio_buffer.append",
                            "audio": audio_b64,
                        }
                    )
                )
            except Exception:
                pass

        self._mic_stream = sd.RawInputStream(
            samplerate=SAMPLE_RATE,
            channels=CHANNELS,
            dtype="int16",
            blocksize=BLOCK_SAMPLES,
            callback=mic_cb,
        )
        self._mic_stream.start()

    def _on_message(self, ws: websocket.WebSocketApp, raw: str) -> None:
        event = json.loads(raw)
        etype = event.get("type", "")

        if etype == "input_audio_buffer.speech_started":
            # User started speaking -> instant barge-in interrupt
            self.player.clear()
            self._speaking = False
            self.bridge.send_mode(MODE_LISTEN)
            self.bridge.send_led(120, priority=PRIORITY_VOICE, min_interval_s=0.0)
            print("[LISTEN]")

        elif etype == "response.output_audio.delta":
            delta_b64 = event.get("delta", "")
            if delta_b64:
                if not self._speaking:
                    self._speaking = True
                    self.bridge.send_mode(MODE_SPEAK)
                    self.bridge.send("B140", priority=PRIORITY_VOICE)
                self.player.push(base64.b64decode(delta_b64))

        elif etype == "response.output_audio.done":
            self._speaking = False
            self.bridge.send_mode(MODE_IDLE)
            self.bridge.send_led(90, priority=PRIORITY_VOICE, min_interval_s=0.0)

        elif etype == "response.output_audio_transcript.done":
            text = event.get("transcript", "")
            if text:
                print(f"[NODDY] {text}")

        elif etype == "error":
            print(f"[ERR] {event.get('error', event)}")

    def _on_error(self, ws: websocket.WebSocketApp, err: Exception) -> None:
        print(f"[WS-ERR] {err}")

    def _on_close(self, ws: websocket.WebSocketApp, code: int | None, msg: str | None) -> None:
        print(f"[WS] closed ({code}) {msg or ''}")

    def run(self) -> None:
        api_key = os.environ.get("OPENAI_API_KEY")
        if not api_key:
            sys.exit("OPENAI_API_KEY 환경변수를 먼저 설정하세요.")

        self.bridge.start()
        self.player.start()
        self.ws = websocket.WebSocketApp(
            REALTIME_URL,
            header=[f"Authorization: Bearer {api_key}"],
            on_open=self._on_open,
            on_message=self._on_message,
            on_error=self._on_error,
            on_close=self._on_close,
        )
        try:
            self.ws.run_forever()
        except KeyboardInterrupt:
            pass
        finally:
            self._stop.set()
            if self._mic_stream:
                self._mic_stream.stop()
                self._mic_stream.close()
            self.player.stop()
            self.bridge.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="NODDY MK2 Realtime voice agent")
    parser.add_argument("--port", default=None, help="ESP32-S3 serial port (e.g. COM5)")
    parser.add_argument("--dry-run", action="store_true", help="Print serial commands without ESP32")
    parser.add_argument("--mk2", action="store_true", help="Also emit M/Y/P MK2 serial commands")
    parser.add_argument("--voice", default="ash", help="Realtime voice name (default: ash)")
    args = parser.parse_args()

    bridge = SerialBridge(port=args.port, dry_run=args.dry_run, enable_mk2_cmds=args.mk2)
    agent = NoddyVoiceAgent(bridge=bridge, voice=args.voice)
    agent.run()


if __name__ == "__main__":
    main()
