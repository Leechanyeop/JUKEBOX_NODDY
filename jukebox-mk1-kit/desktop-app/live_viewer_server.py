"""NODDY MK1 live virtual viewer server.

ESP32 없이 PC에서 돈다. 기존 WASAPI loopback 경로로 재생음을 듣고,
Windows 미디어 세션과 시리얼 포트 목록만 읽는다. 보드에 쓰지 않고 플래시하지 않는다.
BPM은 librosa.beat.beat_track으로만 계산한다. 템포를 못 읽으면 unknown.
장르는 세션에서 읽히지 않으면 unknown.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from collections import deque
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.dirname(HERE)
VIEWER = os.path.join(KIT, "viewer")
HOST = "127.0.0.1"
PORT = 8765

sys.path.insert(0, HERE)
import beat_sender as bs  # noqa: E402


state_lock = threading.Lock()
state = {
    "loopback_ok": False,
    "loopback_name": "",
    "peak": 0.0,
    "beat_id": 0,
    "beat_strength": 0,
    "beat_t": 0.0,
    "bpm": None,
    "bpm_source": "unknown",
    "genre": "unknown",
    "genre_source": "unknown",
    "platform": "unknown",
    "app": "",
    "media_status": "unknown",
    "title": "",
    "artist": "",
    "robot_connected": False,
    "robot_port": "",
    "robot_ports": [],
    "error": "",
}
audio_lock = threading.Lock()
audio_chunks = deque()
audio_samples = 0
audio_rate = 0
ANALYZE_SR = 22050
WINDOW_S = 10.0
MIN_WINDOW_S = 6.0
ANALYZE_EVERY_S = 1.5
SILENCE_RMS = 0.004
tempo_hist = deque(maxlen=3)


def platform_from_app(app_id):
    a = (app_id or "").lower()
    if "spotify" in a:
        return "Spotify"
    if "chrome" in a:
        return "Chrome"
    if "msedge" in a or "edge" in a:
        return "Edge"
    if "firefox" in a:
        return "Firefox"
    if "soundcloud" in a:
        return "SoundCloud"
    if not app_id:
        return "unknown"
    return app_id


def read_media_sessions():
    ps = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime | Out-Null
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($WinRtTask, $ResultType) {
  $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
  $netTask = $asTask.Invoke($null, @($WinRtTask))
  $netTask.Wait(-1) | Out-Null
  $netTask.Result
}
[Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager,Windows.Media.Control,ContentType=WindowsRuntime] | Out-Null
$mgr = Await ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager])
$out = @()
foreach ($s in $mgr.GetSessions()) {
  $info = Await ($s.TryGetMediaPropertiesAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties])
  $pb = $s.GetPlaybackInfo()
  $genre = $null
  try { $genre = $info.Genre } catch { $genre = $null }
  $out += [PSCustomObject]@{
    app = $s.SourceAppUserModelId
    status = [string]$pb.PlaybackStatus
    title = [string]$info.Title
    artist = [string]$info.Artist
    genre = $genre
  }
}
$out | ConvertTo-Json -Compress
"""
    try:
        raw = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", ps],
            stderr=subprocess.DEVNULL,
            timeout=8,
        )
        text = raw.decode("utf-8", errors="replace").strip()
        if not text:
            return []
        data = json.loads(text)
        if isinstance(data, dict):
            return [data]
        return data
    except Exception:
        return []


def pick_media(sessions):
    playing = [s for s in sessions if str(s.get("status", "")).lower() == "playing"]
    pool = playing or sessions
    if not pool:
        return {
            "platform": "unknown",
            "app": "",
            "media_status": "none",
            "title": "",
            "artist": "",
            "genre": "unknown",
            "genre_source": "unknown",
        }
    chosen = pool[0]
    genre = chosen.get("genre")
    if isinstance(genre, list):
        genre = ", ".join(str(x) for x in genre if x)
    genre = str(genre).strip() if genre else ""
    return {
        "platform": platform_from_app(chosen.get("app")),
        "app": chosen.get("app") or "",
        "media_status": chosen.get("status") or "unknown",
        "title": chosen.get("title") or "",
        "artist": chosen.get("artist") or "",
        "genre": genre if genre else "unknown",
        "genre_source": "media-session" if genre else "unknown",
    }


def read_robot():
    ports = []
    connected = False
    chosen = ""
    try:
        for p in bs.iter_serial_ports():
            vid = f"{p.vid:04X}" if p.vid is not None else ""
            item = {
                "port": p.device,
                "description": p.description,
                "vid": vid,
                "esp32": p.vid in bs.ESP32_VIDS if p.vid is not None else False,
            }
            ports.append(item)
            if item["esp32"] and not chosen:
                chosen = p.device
                connected = True
    except Exception as exc:
        return False, "", [], str(exc)
    return connected, chosen, ports, ""


def push_audio(samples, rate):
    global audio_samples, audio_rate
    chunk = np.asarray(samples, dtype=np.float32)
    if chunk.size == 0:
        return
    with audio_lock:
        audio_rate = int(rate)
        audio_chunks.append(chunk)
        audio_samples += int(chunk.size)
        max_samples = int(audio_rate * WINDOW_S)
        while audio_samples > max_samples and audio_chunks:
            dropped = audio_chunks.popleft()
            audio_samples -= int(dropped.size)


def snapshot_audio():
    with audio_lock:
        rate = audio_rate
        if not audio_chunks or rate <= 0:
            return None, 0
        y = np.concatenate(list(audio_chunks))
    return y, rate


def tempo_to_float(tempo):
    arr = np.atleast_1d(tempo).astype(float)
    if arr.size == 0:
        return None
    value = float(arr[0])
    if not np.isfinite(value) or value <= 0:
        return None
    return value


def analyze_bpm_loop():
    try:
        import librosa
    except Exception as exc:
        with state_lock:
            state["error"] = f"librosa 없음: {exc}"
            state["bpm"] = None
            state["bpm_source"] = "unknown"
        return

    try:
        librosa.beat.beat_track(y=np.zeros(ANALYZE_SR, dtype=np.float32), sr=ANALYZE_SR)
    except Exception as exc:
        with state_lock:
            state["error"] = f"librosa warmup 실패: {exc}"
        return

    while True:
        y, rate = snapshot_audio()
        bpm = None
        if y is not None and rate > 0 and y.size >= int(rate * MIN_WINDOW_S):
            rms = float(np.sqrt(np.mean(np.square(y))))
            if rms >= SILENCE_RMS:
                try:
                    if rate != ANALYZE_SR:
                        y_an = librosa.resample(y, orig_sr=rate, target_sr=ANALYZE_SR)
                    else:
                        y_an = y
                    tempo, beats = librosa.beat.beat_track(y=y_an, sr=ANALYZE_SR)
                    raw = tempo_to_float(tempo)
                    nbeats = int(np.atleast_1d(beats).size)
                    if raw is not None and nbeats >= 4:
                        tempo_hist.append(raw)
                        bpm = round(float(np.median(list(tempo_hist))), 1)
                    else:
                        tempo_hist.clear()
                except Exception as exc:
                    with state_lock:
                        if not state["error"]:
                            state["error"] = f"librosa 분석 실패: {exc}"
                    bpm = None
            else:
                tempo_hist.clear()
        with state_lock:
            state["bpm"] = bpm
            state["bpm_source"] = "librosa" if bpm is not None else "unknown"
        time.sleep(ANALYZE_EVERY_S)


def capture_loop():
    try:
        source = bs.resolve_loopback()
    except SystemExit as exc:
        with state_lock:
            state["error"] = str(exc)
        return
    except Exception as exc:
        with state_lock:
            state["error"] = str(exc)
        return

    with state_lock:
        state["loopback_ok"] = True
        state["loopback_name"] = source["name"]

    det = bs.BeatDetector(sample_rate=source["rate"])
    try:
        import pyaudiowpatch as pyaudio
        pa = pyaudio.PyAudio()
        stream = pa.open(
            format=pyaudio.paFloat32,
            channels=source["channels"],
            rate=source["rate"],
            frames_per_buffer=1024,
            input=True,
            input_device_index=source["index"],
        )
    except Exception as exc:
        with state_lock:
            state["loopback_ok"] = False
            state["error"] = str(exc)
        return

    try:
        while True:
            data = stream.read(1024, exception_on_overflow=False)
            samples = bs._mono_from_float_bytes(data, source["channels"])
            peak = max((abs(x) for x in samples), default=0.0)
            now = time.time()
            push_audio(samples, source["rate"])
            strength = det.feed(samples, now)
            with state_lock:
                state["peak"] = max(peak, state["peak"] * 0.85)
                if strength is not None:
                    state["beat_id"] += 1
                    state["beat_strength"] = int(strength)
                    state["beat_t"] = now
    finally:
        stream.stop_stream()
        stream.close()
        pa.terminate()


def poll_side_info():
    while True:
        media = pick_media(read_media_sessions())
        connected, port, ports, err = read_robot()
        with state_lock:
            state.update(media)
            state["robot_connected"] = connected
            state["robot_port"] = port
            state["robot_ports"] = ports
            if err and not state["error"]:
                state["error"] = err
        time.sleep(1.0)


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=VIEWER, **kwargs)

    def log_message(self, fmt, *args):
        return

    def do_GET(self):
        if self.path.split("?", 1)[0] == "/api/state":
            with state_lock:
                payload = dict(state)
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            self.path = "/noddy-viewer.html"
        return SimpleHTTPRequestHandler.do_GET(self)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


def main():
    threading.Thread(target=capture_loop, daemon=True).start()
    threading.Thread(target=analyze_bpm_loop, daemon=True).start()
    threading.Thread(target=poll_side_info, daemon=True).start()
    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"NODDY live viewer http://{HOST}:{PORT}/")
    print("ESP32 불필요. loopback 청취. 플래시 없음.")
    httpd.serve_forever()


if __name__ == "__main__":
    main()
