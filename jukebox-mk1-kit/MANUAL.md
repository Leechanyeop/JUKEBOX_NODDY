# NODDY MK1 연결·실행 매뉴얼

현재 키트 기준. 연결은 **USB 시리얼**이다. Wi-Fi로 붙지 않는다.

## 1. PC와 ESP32-S3가 각각 하는 일

| 쪽 | 파일 | 하는 일 |
|---|---|---|
| PC | `desktop-app/beat_sender.py` | 소리에서 비트를 찾고, USB 시리얼로 명령을 보낸다 |
| ESP32-S3 | `firmware/jukebox_mk1.ino` | 시리얼 줄을 받아 목 서보, LED 30구, 미스트를 움직인다 |

비트 감지는 PC에서만 한다. ESP32-S3는 받은 줄을 실행한다.

시리얼 명령 (줄 단위, `\n` 종료, 115200):

- `B<0-255>` : 비트 + 세기. 고개 까딱
- `L<0-255>` : LED 밝기 상한
- `S<0-100>` : 미스트량. 20초 동안 명령이 없으면 펌웨어가 끈다
- `A<5-45>` : 까딱 최대 각도

라이브와 `--simulate`는 비트마다 `B`와 `L`을 같이 보낸다. 구간이 바뀌면 `L`과 짧은 `S` 펄스를 보낸다.

## 2. USB-C 연결

1. ESP32-S3 보드를 USB-C 케이블로 PC에 꽂는다.
2. 보드 전원/데이터용 USB-C를 쓴다. 충전 전용 케이블이면 포트가 안 잡힐 수 있다.
3. Windows에서 포트가 안 보이면 보드에 맞는 USB 드라이버가 필요하다. ESP32-S3 네이티브 USB는 VID `303A`, 일부 보드는 CP210x(`10C4`) 또는 CH340(`1A86`)이다.
4. Arduino IDE 시리얼 모니터가 포트를 열고 있으면 앱이 같은 포트를 못 연다. 모니터를 닫는다.

포트 확인:

```
python beat_sender.py --list-ports
```

`ESP32 후보`로 표시된 `COMx`를 쓴다. 후보가 여러 개면 `--port COMx`로 지정한다.

오디오 입력 장치 확인 (`--list-devices`)은 시리얼 포트 목록이 아니다.

```
python beat_sender.py --list-devices
```

## 3. 펌웨어 업로드 설정

`BUILD.md`에 적힌 설정만 쓴다.

- Arduino IDE, ESP32 보드 패키지
- 파일: `firmware/jukebox_mk1.ino`
- 보드: **ESP32S3 Dev Module**
- **USB CDC On Boot** 활성화
- 라이브러리: ESP32Servo, FastLED

이 매뉴얼 작성 중에는 업로드하지 않았다.

## 4. Python 패키지와 실행

코드에 적힌 패키지:

```
py -3 -m pip install sounddevice numpy pyserial
py -3 -m pip install PyAudioWPatch
```

`--simulate`와 `--list-ports`는 로봇 없이 된다. Windows 라이브 캡처는 `PyAudioWPatch`로 WASAPI loopback을 연다. `sounddevice`는 장치 목록과 예비 loopback 경로에 쓴다.

`desktop-app` 폴더에서:

```
python beat_sender.py --list-ports
python beat_sender.py --list-devices
python beat_sender.py --simulate --bpm 92
python beat_sender.py --simulate --bpm 92 --lead-ms 40
python beat_sender.py --loopback --capture-test
python beat_sender.py --loopback --port COM5 --lead-ms 40
python beat_sender.py --device 12 --port COM5 --lead-ms 40
```

- `--simulate` : 합성 킥으로 감지와 전송 줄을 확인. 시리얼을 열지 않는다
- `--list-devices` : sounddevice 입력과 WASAPI loopback 목록
- `--list-ports` : 시리얼 포트 목록
- `--loopback` : PC에서 재생 중인 소리를 듣는다. 음악 앱 API를 쓰지 않는다
- `--capture-test` : 로봇 없이 loopback을 약 3초 연다
- `--device` : sounddevice 입력 장치 번호. `--loopback`이 우선한다
- `--port` : `COMx` 강제 지정. 생략하면 ESP32 후보가 하나일 때만 자동 선택
- `--lead-ms` : 비트 명령을 조금 일찍 보내는 고정 선행값. 기본 40. 서보 실측값이 아니다

이 PC에서는 `python`이 PATH에 없고 `py -3 beat_sender.py ...`로 실행된다.

## 5. 연결됐는지 확인

1. `--list-ports`에 ESP32 후보 `COMx`가 보인다.
2. 라이브 실행 후 콘솔에 `NODDY 연결: COMx`가 나온다.
3. 음악을 재생하면 `send L...` / `send B...` 줄이 비트마다 찍힌다.
4. 로봇이 그 줄에 맞춰 까딱이고 LED가 반응하면 USB 시리얼 왕복이 된 것이다.

포트가 안 보이면 케이블, USB CDC On Boot, 드라이버, 시리얼 모니터 점유를 확인한다. 후보는 보이는데 자동 선택이 안 되면 `--port COMx`를 붙인다.

## 6. 지원하지 않는 것

- **Wi-Fi / 폰 웹 제어.** 펌웨어에 Wi-Fi 코드가 없다. 설명서 PDF의 `JUKEBOX-MK1-XXXX`, `192.168.4.1`은 현재 키트 동작이 아니다.
- **노브.** 시제품 1대는 노브 없음. 조절은 PC 앱이다.
- **마이크.** 시제품 1대는 INMP441을 넣지 않는다. 펌웨어에도 마이크 경로가 없다. PC가 시스템 오디오를 듣는다.

## 7. 음악 앱 라이브 캡처

Spotify, SoundCloud, YouTube Music, 그 밖의 PC 플레이어는 앱 API로 붙지 않는다. PC 스피커로 나가는 소리를 `--loopback`으로 듣는다. 어떤 앱이 재생하든 같은 경로다.

1. 음악을 PC에서 재생한다. 소리는 기본 출력 스피커/헤드폰으로 나가야 한다.
2. 장치 확인:
   ```
   py -3 beat_sender.py --list-devices
   ```
   `WASAPI loopback`에 `[Loopback]` 장치가 보이면 된다. 이 PC에서는 `스피커(2- Realtek(R) Audio) [Loopback]`가 잡혔다.
3. 로봇 없이 확인:
   ```
   py -3 beat_sender.py --loopback --capture-test
   ```
   피크가 낮으면 재생 중이 아니거나 다른 출력으로 나간 것이다.
4. 로봇에 보내기:
   ```
   py -3 beat_sender.py --loopback --port COMx --lead-ms 40
   ```
   Windows에서 `--loopback` 없이 라이브를 켜도 기본 입력을 마이크가 아니라 loopback으로 연다.

`--device`는 특정 입력 번호를 강제로 쓸 때만 쓴다. Stereo Mix가 보이면 예비 경로가 될 수 있다.

Spotify Web API, SoundCloud API, YouTube Music API는 쓰지 않는다. 곡 제목/BPM 메타데이터도 가져오지 않는다.

## 8. 네트워크 커넥터 스텁

네트워크 서버는 아직 없다. 미래 네트워크가 호출할 로컬 자리만 있다.
파일: `desktop-app/network_connector.py`
서버에 접속하지 않는다. AI API와 API 키도 없다.

`desktop-app` 폴더에서:

```
py -3 network_connector.py --status
py -3 network_connector.py --market
py -3 network_connector.py --submit .\track.wav --title demo
py -3 network_connector.py --deal local-track
```

로컬 인터페이스:

| 함수 | 하는 일 | 서버 |
|---|---|---|
| `get_status()` | 스텁 상태. `connected: false` | 접속 안 함 |
| `submit_track(local_path, title=None, artist=None)` | 로컬 파일 존재만 확인 | 업로드 안 함 |
| `list_market(query=None)` | 빈 시장 목록 | 조회 안 함 |
| `request_deal(track_id, dealer_id=None)` | 딜 자리. `deal: null` | 매칭 안 함 |

모든 응답에 `server_contacted: false`, `mode: local-stub`가 들어 있다.
제품 방향은 `PRODUCT.md`, 딜러 말투는 `AI-DEALER.md`.
