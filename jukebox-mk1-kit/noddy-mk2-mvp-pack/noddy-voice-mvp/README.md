# NODDY Voice MVP (OpenAI Realtime API)

`jukebox-mk1-kit/desktop-app/`에 바로 복사해서 테스트하는 초저지연 음성 대화 프로토타입입니다.

## 설치
```bash
pip install websocket-client sounddevice numpy pyserial
```

## 실행 (ESP32 없이 테스트)
```powershell
$env:OPENAI_API_KEY="sk-..."
python voice_agent.py --dry-run
```

## 실행 (ESP32-S3 연결)
```powershell
$env:OPENAI_API_KEY="sk-..."
python voice_agent.py --port COM5
```

## 참고
- 현재 `jukebox_mk1.ino` v0.2는 `B`/`L`/`S`/`A` 명령만 처리하므로 `--mk2` 옵션은 꺼진 상태가 기본입니다.
- 말할 때 음량(RMS)에 맞춰 `L<40-255>`를 보내서 빨간 LED 바이저가 목소리에 반응합니다.
- 사용자가 말을 시작하면(`speech_started`) 재생 버퍼를 즉시 비워 바지인(말 끊기)이 동작합니다.
- 추후 Yaw 서보와 비전 추적을 추가할 때 펌웨어에 `M<0-3>`, `Y<-60..60>`, `P<-30..30>` 파서를 넣고 `--mk2`를 켜면 됩니다.
- 이어폰/헤드셋 없이 스피커로 테스트할 때는 마이크가 로봇 목소리를 다시 듣지 않도록 에코 캔슬링 또는 헤드셋 사용을 권장합니다.

## 비전 추적 & 동작 학습 (`vision_tracker.py`)
```bash
pip install opencv-python mediapipe numpy pyserial
python vision_tracker.py --dry-run
```
- 웹캠 프리뷰에서 **`r`** 키를 눌러 녹화를 시작/종료하면 `recorded_motions/` 폴더에 `noddy-groove-reference.json`과 **동일한 `version: 1` 포맷**으로 저장됩니다.
- 저장된 JSON은 `jukebox-mk1-kit/viewer/noddy-viewer.html`의 **모션 JSON 미리보기**에서 바로 열어 확인할 수 있습니다.
