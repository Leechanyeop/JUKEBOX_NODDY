# 소프트웨어 구조

## 전체 흐름
컴퓨터 오디오(스포티파이/유튜브 뮤직) → 데스크톱 앱 비트 분석 → USB 시리얼 → ESP32-S3 펌웨어 → 서보/LED/미스트

비트 감지는 PC에서만 한다. Antigravity, Gemini, MuJoCo는 쓰지 않는다.

## 펌웨어 (ESP32-S3, Arduino)
- 파일: `firmware/jukebox_mk1.ino` (v0.2, 이번 리듬 작업에서 수정하지 않음)
- 시리얼 명령 프로토콜 (줄 단위, `\n` 종료):
  - `B<0-255>` : 비트 + 세기. 고개 까딱, 세기에 따라 각도/LED 섬광
  - `S<0-100>` : 미스트량 PWM. 20초 무명령 시 펌웨어가 자동 OFF
  - `L<0-255>` : LED 밝기 상한
  - `A<5-45>` : 까딱 최대 각도
- 핀: 서보 GPIO12, WS2812B GPIO13, 미스트 GPIO14
- 라이브러리: ESP32Servo, FastLED
- 시제품 1대는 INMP441 독립 모드를 쓰지 않는다. 펌웨어에도 마이크 경로가 없다.

## 데스크톱 앱 (Python)
- 파일: `desktop-app/beat_sender.py` (v0.3)
- 시스템 오디오 캡처: Windows는 `--loopback`으로 WASAPI loopback(PyAudioWPatch). 앱 API/키는 쓰지 않는다. sounddevice는 장치 목록과 예비 loopback 경로.
- 비트 감지: 저음 에너지 임계값 + 이동평균
- 시리얼 전송: pyserial

### 리듬 동작
- 라이브와 `--simulate` 모두 감지된 비트마다 `B<0-255>`와 `L<0-255>`를 보낸다. `L`은 같은 비트 세기에서 만든다. LED가 까딱과 같이 맞게 하려는 것이다.
- 느린 프레이즈 엔벨로프(약 4초 저역 평균)가 구간(`low`/`mid`/`high`)을 바꾼다. 구간이 바뀌면 그 구간 LED 레벨로 `L`을 보내고, 짧은 미스트 펄스 `S35` 후 0.40초 뒤 `S0`을 보낸다. 미스트는 짧게 유지한다.
- `--lead-ms` : 다음 비트 명령을 조금 일찍 보내기 위한 고정 선행값. 기본 **40**. 서보 실측값이 아니다. 실제 로봇에서 까딱과 박자를 보고 맞춘다.
- 첫 비트와 간격이 아직 없을 때는 감지 즉시 보낸다. 간격이 잡히면 다음 명령을 `예상 비트 시각 - lead`에 보낸다.

### 실행
```
python beat_sender.py --list-devices
python beat_sender.py --simulate --bpm 92
python beat_sender.py --simulate --bpm 92 --lead-ms 40
python beat_sender.py --loopback --capture-test
python beat_sender.py --loopback --port COM5 --lead-ms 40
```

의존성 안내(코드에 적힌 것):
```
py -3 -m pip install sounddevice numpy pyserial
py -3 -m pip install PyAudioWPatch
```

- Spotify, SoundCloud, YouTube Music, 기타 PC 플레이어: 앱 API 없음. `--loopback`으로 PC 재생음을 듣는다.
- 앱 UI는 아직 없다.

## 네트워크 확장 (사업)
- 래퍼 작업물 MP3/WAV 업로드 → 서버 분석(BPM/키/무드) → 딜러(프로듀서) 매칭
- 로봇은 미리듣기 연출 장치이자 네트워크 입구
- 수익: 매칭 수수료, 멤버십, 기기 판매, 행사 대여

## 개발 순서
1. 펌웨어 단독 테스트 (시리얼로 B 보내서 까딱 확인)
2. 데스크톱 앱 비트 감지와 리듬 전송 확인 (`--simulate`, 이후 실제 로봇)
3. `--lead-ms`를 실제 목 움직임에 맞춰 조정
4. 앱 UI (패턴/연기량 조절)
5. 매칭 네트워크 서버
