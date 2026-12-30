"""JUKE BOX NODDY MK1 - desktop beat sender v0.3

비트 감지는 PC에서만 한다. 펌웨어는 시리얼 줄만 실행한다.

핵심:
- 라이브/--simulate 모두 비트마다 기존 프로토콜 B<0-255>와 L<0-255>를 보낸다.
  L은 같은 세기에서 만들어 LED가 까딱과 같이 맞게 한다.
- 느린 프레이즈 엔벨로프로 구간이 바뀌면 L 레벨을 바꾸고, 짧은 S 미스트 펄스를 허용한다.
- --lead-ms: 비트 명령을 조금 일찍 보내기 위한 고정 선행값. 기본 40ms.
  서보 실측값이 아니다. 실제 목에서 재서 맞추기 전의 자리값이다.

Windows 시스템/loopback 캡처:
  --loopback 이면 PC에서 재생 중인 소리를 듣는다. Spotify, SoundCloud,
  YouTube Music 등 앱 API는 쓰지 않는다.
  우선 PyAudioWPatch WASAPI loopback, 안 되면 sounddevice loopback 장치.

사용:
  python beat_sender.py --list-devices
  python beat_sender.py --list-ports
  python beat_sender.py --simulate --bpm 92
  python beat_sender.py --simulate --bpm 92 --lead-ms 40
  python beat_sender.py --loopback --capture-test
  python beat_sender.py --loopback --port COM5 --lead-ms 40
  python beat_sender.py --device 12 --port COM5 --lead-ms 40
"""
import argparse
import math
import sys
import time
from collections import deque


DEFAULT_LEAD_MS = 40
MIST_PULSE_LEVEL = 35
MIST_PULSE_S = 0.40
PHRASE_WINDOW_S = 4.0
SECTION_LED = {"low": 80, "mid": 140, "high": 200}


class BeatDetector:
    """저역 에너지 온셋 감지기. 블록 단위 float 샘플(-1..1)을 먹는다."""

    def __init__(self, sample_rate=44100, block=1024, refractory_s=0.24):
        self.sr = sample_rate
        self.block = block
        self.refractory = refractory_s
        self.hist = deque(maxlen=max(8, int(sample_rate / block)))  # ~1초
        self.last_beat_t = -10.0
        self._lp = 0.0  # 1-pole lowpass state (~150Hz)
        self.last_energy = 0.0

    def _low_energy(self, samples):
        # 1-pole LPF: 킥/베이스만 남기고 보컬·하이햇을 눌러준다
        alpha = 1.0 - math.exp(-2.0 * math.pi * 150.0 / self.sr)
        acc = 0.0
        lp = self._lp
        for x in samples:
            lp += alpha * (x - lp)
            acc += lp * lp
        self._lp = lp
        return math.sqrt(acc / max(1, len(samples)))

    def feed(self, samples, t):
        """비트면 세기 0-255, 아니면 None."""
        e = self._low_energy(samples)
        self.last_energy = e
        avg = sum(self.hist) / len(self.hist) if self.hist else 0.0
        self.hist.append(e)
        if len(self.hist) < 8:
            return None
        # 적응 임계값 + 절대 하한(무음 구간 오탐 방지)
        if e > max(avg * 1.45, 0.012) and (t - self.last_beat_t) >= self.refractory:
            self.last_beat_t = t
            strength = int(min(255, max(40, (e / max(avg, 1e-6) - 1.0) * 160)))
            return strength
        return None


class PhraseEnvelope:
    """수 초짜리 느린 저역 엔벨로프. 구간이 바뀔 때만 LED 레벨과 짧은 미스트를 연다."""

    def __init__(self, window_s=PHRASE_WINDOW_S, block_s=1024 / 44100):
        self.hist = deque(maxlen=max(8, int(window_s / block_s)))
        self.section = None
        self.led_level = SECTION_LED["mid"]

    def _classify(self, env):
        current = self.section
        if current == "low":
            if env > 0.020:
                return "mid" if env < 0.045 else "high"
            return "low"
        if current == "high":
            if env < 0.038:
                return "mid" if env > 0.016 else "low"
            return "high"
        if env < 0.014:
            return "low"
        if env > 0.050:
            return "high"
        return "mid"

    def feed(self, energy):
        self.hist.append(energy)
        if len(self.hist) < self.hist.maxlen:
            return None
        env = sum(self.hist) / len(self.hist)
        section = self._classify(env)
        if section == self.section:
            return None
        self.section = section
        self.led_level = SECTION_LED[section]
        return section


class RhythmOutput:
    """B/L/S 줄을 만든다. 라이브는 시리얼, simulate는 목록/출력."""

    def __init__(self, lead_ms=DEFAULT_LEAD_MS, writer=None, printer=None):
        self.lead_s = max(0.0, lead_ms / 1000.0)
        self.writer = writer
        self.printer = printer
        self.phrase = PhraseEnvelope()
        self.intervals = deque(maxlen=6)
        self.last_beat_t = None
        self.last_strength = 120
        self.pending_send_t = None
        self.pending_strength = None
        self.awaiting_detect = False
        self.mist_off_t = None
        self.sent = []

    def _emit(self, t, line):
        self.sent.append((t, line))
        if self.printer:
            self.printer(t, line)
        if self.writer:
            self.writer(line)

    def _send_beat(self, t, strength):
        strength = int(max(0, min(255, strength)))
        self._emit(t, f"L{strength}")
        self._emit(t, f"B{strength}")

    def _send_phrase(self, t):
        self._emit(t, f"L{self.phrase.led_level}")
        self._emit(t, f"S{MIST_PULSE_LEVEL}")
        self.mist_off_t = t + MIST_PULSE_S

    def feed_block(self, energy, t):
        if self.phrase.feed(energy) is not None:
            self._send_phrase(t)
        self.tick(t)

    def on_beat(self, t, strength):
        self.last_strength = strength
        if self.last_beat_t is not None:
            gap = t - self.last_beat_t
            if 0.28 <= gap <= 1.20:
                self.intervals.append(gap)
        self.last_beat_t = t

        if self.awaiting_detect:
            self.awaiting_detect = False
        else:
            self._send_beat(t, strength)

        if len(self.intervals) >= 2:
            interval = sum(self.intervals) / len(self.intervals)
            send_at = t + interval - self.lead_s
            if send_at > t:
                self.pending_send_t = send_at
                self.pending_strength = strength

    def tick(self, t):
        if self.pending_send_t is not None and t >= self.pending_send_t:
            self._send_beat(t, self.pending_strength or self.last_strength)
            self.pending_send_t = None
            self.pending_strength = None
            self.awaiting_detect = True
        if self.mist_off_t is not None and t >= self.mist_off_t:
            self._emit(t, "S0")
            self.mist_off_t = None

    def finish(self, t):
        self.tick(t + self.lead_s + 0.05)
        if self.mist_off_t is not None:
            self._emit(t, "S0")
            self.mist_off_t = None


def synth_kick_track(bpm=92, seconds=8, sr=44100, block=1024):
    """합성 킥 트랙을 블록 단위로 생성. (블록, 시각, 정답 비트 시각 목록)"""
    beat_times = []
    t = 0.5
    while t < seconds - 0.2:
        beat_times.append(t)
        t += 60.0 / bpm
    total = int(seconds * sr)
    buf = [0.0] * total
    for bt in beat_times:
        start = int(bt * sr)
        for i in range(int(0.22 * sr)):  # 55Hz 킥, 감쇠 엔벨로프
            if start + i >= total:
                break
            env = math.exp(-i / (0.055 * sr))
            buf[start + i] += 0.9 * env * math.sin(2 * math.pi * 55 * i / sr)
        # 하이햇 흉내: 비트 사이 8분음표에 고역 틱 (감지기가 무시해야 함)
        hat = start + int((30.0 / bpm) * sr)
        for i in range(int(0.03 * sr)):
            if hat + i < total:
                buf[hat + i] += 0.25 * math.exp(-i / (0.008 * sr)) * (
                    1 if (i // 12) % 2 else -1)
    blocks = [(buf[i:i + block], i / sr) for i in range(0, total - block, block)]
    return blocks, beat_times


def run_simulate(bpm, lead_ms):
    blocks, truth = synth_kick_track(bpm=bpm)
    det = BeatDetector()
    hits = []
    lines = []

    def printer(t, line):
        lines.append((t, line))
        print(f"  send t={t:.2f}s {line}")

    rhythm = RhythmOutput(lead_ms=lead_ms, printer=printer)
    print(f"simulate lead-ms={lead_ms} (고정 선행값, 서보 실측 아님)")
    last_t = 0.0
    for samples, t in blocks:
        last_t = t
        strength = det.feed(samples, t)
        rhythm.feed_block(det.last_energy, t)
        if strength is not None:
            hits.append((t, strength))
            rhythm.on_beat(t, strength)
    rhythm.finish(last_t)

    matched = sum(1 for bt in truth if any(abs(h[0] - bt) < 0.12 for h in hits))
    b_cmds = [line for _, line in lines if line.startswith("B")]
    l_cmds = [line for _, line in lines if line.startswith("L")]
    s_cmds = [line for _, line in lines if line.startswith("S")]
    print(f"BPM {bpm}: 정답 비트 {len(truth)}개, 감지 {len(hits)}개, "
          f"일치 {matched}개, 오탐 {len(hits) - matched}개")
    print(f"전송 줄: B {len(b_cmds)}개, L {len(l_cmds)}개, S {len(s_cmds)}개")
    for t, s in hits:
        print(f"  beat t={t:.2f}s strength={s}")
    return matched, len(truth), len(hits)


ESP32_VIDS = (0x303A, 0x10C4, 0x1A86)  # S3 native USB, CP210x, CH340


def iter_serial_ports():
    try:
        from serial.tools import list_ports
    except ImportError:
        sys.exit("pyserial 없음: pip install pyserial")
    return list(list_ports.comports())


def list_serial_ports():
    ports = iter_serial_ports()
    if not ports:
        print("시리얼 포트 없음. ESP32-S3를 USB-C로 연결했는지 확인")
        return
    for p in ports:
        vid = f"{p.vid:04X}" if p.vid is not None else "----"
        pid = f"{p.pid:04X}" if p.pid is not None else "----"
        mark = "  <-- ESP32 후보" if p.vid in ESP32_VIDS else ""
        print(f"{p.device}: {p.description}  VID={vid} PID={pid}{mark}")
    print("\n후보가 여러 개면 --port COMx 로 지정")


def find_esp32_port():
    ports = iter_serial_ports()
    native = [p for p in ports if p.vid == 0x303A]
    uart = [p for p in ports if p.vid in (0x10C4, 0x1A86)]
    pool = native or uart
    if len(pool) == 1:
        return pool[0].device
    if len(pool) > 1:
        print("ESP32 후보 포트가 여러 개다. --list-ports 확인 후 --port COMx 로 지정")
        for p in pool:
            print(f"  {p.device}: {p.description}")
        return None
    return None


def _is_loopback_name(name):
    n = name.lower()
    return any(k in n for k in (
        "loopback", "monitor", "cable", "blackhole", "stereo mix", "스테레오 믹스",
    ))


def list_wasapi_loopbacks():
    try:
        import pyaudiowpatch as pyaudio
    except ImportError:
        print("PyAudioWPatch 없음: py -3 -m pip install PyAudioWPatch")
        return []
    pa = pyaudio.PyAudio()
    found = []
    try:
        print("WASAPI loopback:")
        for info in pa.get_loopback_device_info_generator():
            found.append(info)
            print(f"  [{info['index']}] {info['name']}  "
                  f"in={int(info['maxInputChannels'])}  "
                  f"rate={int(info['defaultSampleRate'])}")
        if not found:
            print("  (없음)")
    finally:
        pa.terminate()
    return found


def find_default_wasapi_loopback():
    import pyaudiowpatch as pyaudio
    pa = pyaudio.PyAudio()
    try:
        wasapi = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
        speakers = pa.get_device_info_by_index(wasapi["defaultOutputDevice"])
        if speakers.get("isLoopbackDevice"):
            chosen = speakers
        else:
            chosen = None
            for loopback in pa.get_loopback_device_info_generator():
                if speakers["name"] in loopback["name"]:
                    chosen = loopback
                    break
            if chosen is None:
                raise RuntimeError("기본 출력의 WASAPI loopback 장치를 못 찾음")
        return {
            "backend": "pyaudiowpatch",
            "index": int(chosen["index"]),
            "name": chosen["name"],
            "channels": max(1, int(chosen["maxInputChannels"])),
            "rate": int(chosen["defaultSampleRate"]),
        }
    finally:
        pa.terminate()


def find_sounddevice_loopback():
    import sounddevice as sd
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] > 0 and _is_loopback_name(d["name"]):
            return {
                "backend": "sounddevice",
                "index": i,
                "name": d["name"],
                "channels": 1,
                "rate": 44100,
            }
    return None


def resolve_loopback():
    try:
        return find_default_wasapi_loopback()
    except Exception as exc:
        print(f"PyAudioWPatch loopback 실패: {exc}")
    try:
        found = find_sounddevice_loopback()
    except ImportError:
        found = None
    if found:
        print(f"sounddevice loopback 사용: {found['name']}")
        return found
    sys.exit("loopback 장치를 열 수 없음. --list-devices 확인 후 --device 번호 지정")


def list_devices():
    try:
        import sounddevice as sd
        print("sounddevice 입력:")
        for i, d in enumerate(sd.query_devices()):
            if d["max_input_channels"] > 0:
                tag = "  <-- loopback/monitor 후보" if _is_loopback_name(d["name"]) else ""
                print(f"  {i}: {d['name']} (in={d['max_input_channels']}){tag}")
    except ImportError:
        print("sounddevice 없음: py -3 -m pip install sounddevice")
    print()
    list_wasapi_loopbacks()
    print("\nPC 재생음을 들으려면: python beat_sender.py --loopback --port COMx")


def _mono_from_float_bytes(data, channels):
    import array
    samples = array.array("f")
    samples.frombytes(data)
    if channels <= 1:
        return [float(x) for x in samples]
    mono = []
    for i in range(0, len(samples), channels):
        chunk = samples[i:i + channels]
        mono.append(float(sum(chunk) / len(chunk)))
    return mono


def run_live(device, port, lead_ms, loopback=False, capture_test=False, capture_seconds=3.0):
    try:
        import numpy as np  # noqa: F401
        import serial
    except ImportError:
        if not capture_test:
            sys.exit("의존성 없음: pip install sounddevice numpy pyserial")

    source = None
    if loopback or (device is None and capture_test):
        source = resolve_loopback()
        loopback = True
    elif device is None and sys.platform == "win32":
        # Windows 라이브 기본값: 마이크가 아니라 PC 재생음
        source = resolve_loopback()
        loopback = True

    ser = None
    if not capture_test:
        try:
            import serial
        except ImportError:
            sys.exit("pyserial 없음: pip install pyserial")
        port = port or find_esp32_port()
        if not port:
            print("ESP32 시리얼 포트 못 찾음. USB 연결 확인 후 --port COMx 로 지정")
            list_serial_ports()
            sys.exit(1)
        ser = serial.Serial(port, 115200, timeout=0)

    rate = source["rate"] if source else 44100
    det = BeatDetector(sample_rate=rate)
    pending = deque()
    peak = 0.0
    beats = 0

    def writer(line):
        if ser is not None:
            ser.write(f"{line}\n".encode())

    def printer(t, line):
        print(f"  send {line}")

    rhythm = RhythmOutput(lead_ms=lead_ms, writer=writer, printer=printer)
    if source:
        print(f"입력: loopback / {source['backend']} / {source['name']}")
    else:
        print(f"입력 장치: {device if device is not None else '기본값(마이크일 수 있음!)'}")
    if ser is not None:
        print(f"NODDY 연결: {port}")
    elif capture_test:
        print(f"캡처 테스트 {capture_seconds:.0f}초. 시리얼 전송 없음")
    print(f"비트마다 B<세기>와 L<세기>. lead-ms={lead_ms} (고정 선행값, 서보 실측 아님). Ctrl+C 종료")

    def handle_samples(samples):
        nonlocal peak, beats
        if samples:
            peak = max(peak, max(abs(x) for x in samples))
        now = time.time()
        strength = det.feed(samples, now)
        pending.append((now, det.last_energy, strength))
        if strength is not None:
            beats += 1

    def drain():
        while pending:
            now, energy, strength = pending.popleft()
            rhythm.feed_block(energy, now)
            if strength is not None:
                rhythm.on_beat(now, strength)
        rhythm.tick(time.time())

    started = time.time()

    def timed_out():
        return capture_test and (time.time() - started) >= capture_seconds

    try:
        if source and source["backend"] == "pyaudiowpatch":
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
            try:
                while not timed_out():
                    data = stream.read(1024, exception_on_overflow=False)
                    handle_samples(_mono_from_float_bytes(data, source["channels"]))
                    drain()
            finally:
                stream.stop_stream()
                stream.close()
                pa.terminate()
        else:
            import sounddevice as sd

            def callback(indata, frames, time_info, status):
                mono = indata[:, 0] if indata.ndim > 1 else indata
                handle_samples([float(x) for x in mono])

            sd_device = source["index"] if source else device
            with sd.InputStream(samplerate=44100, blocksize=1024, channels=1,
                                device=sd_device, callback=callback):
                while not timed_out():
                    drain()
                    time.sleep(0.005)
    except KeyboardInterrupt:
        pass
    rhythm.finish(time.time())
    if capture_test:
        print(f"캡처 피크: {peak:.4f}  감지 비트: {beats}")
        if peak < 0.01:
            print("재생 중인 소리가 거의 없거나 무음이다. Spotify/SoundCloud/YouTube Music을 PC에서 재생한 뒤 다시 캡처하면 된다.")
        else:
            print("loopback 캡처에 소리가 들어왔다. 앱 종류와 관계없이 PC 재생음 경로다.")
    print("종료")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--simulate", action="store_true")
    ap.add_argument("--bpm", type=float, default=92)
    ap.add_argument("--list-devices", action="store_true")
    ap.add_argument("--list-ports", action="store_true")
    ap.add_argument("--device", type=int, default=None)
    ap.add_argument("--port", default=None)
    ap.add_argument("--loopback", action="store_true",
                    help="PC 재생음(WASAPI loopback)을 듣는다. 음악 앱 API를 쓰지 않는다.")
    ap.add_argument("--capture-test", action="store_true",
                    help="로봇 없이 loopback을 짧게 열어 본다.")
    ap.add_argument("--capture-seconds", type=float, default=3.0)
    ap.add_argument(
        "--lead-ms",
        type=float,
        default=DEFAULT_LEAD_MS,
        help="비트 명령을 일찍 보내는 고정 선행값(ms). 기본 40. 서보 실측값이 아님.",
    )
    a = ap.parse_args()
    if a.list_ports:
        list_serial_ports()
    elif a.list_devices:
        list_devices()
    elif a.simulate:
        run_simulate(a.bpm, a.lead_ms)
    else:
        run_live(a.device, a.port, a.lead_ms, loopback=a.loopback,
                 capture_test=a.capture_test, capture_seconds=a.capture_seconds)
