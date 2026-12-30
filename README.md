# NODDY MK1

PC에서 재생되는 소리에 맞춰 움직이는 ESP32-S3 데스크톱 로봇 제작 키트입니다.

- [3D 조립 모델 · STEP](jukebox-mk1-kit/cad/NODDY_MK1.step) / [FreeCAD](jukebox-mk1-kit/cad/NODDY_MK1.FCStd)
- [ESP32-S3 펌웨어](jukebox-mk1-kit/firmware/jukebox_mk1.ino)
- [PC 비트 감지](jukebox-mk1-kit/desktop-app/beat_sender.py)
- [모션 프리셋](jukebox-mk1-kit/viewer/noddy-groove-reference.json)

뷰어를 쓰려면 저장소를 내려받고 `jukebox-mk1-kit/viewer/noddy-viewer.html`을 브라우저로 엽니다. **모션 JSON 미리보기**에서 같은 폴더의 `noddy-groove-reference.json`을 선택하면 목·몸통·팔 동작을 확인할 수 있습니다.

CAD는 상체 앞뒤, 목 끄덕임, 목 옆 기울기의 3축 배치 검토용입니다. 모터 체결 치수와 실물 제어는 하드웨어에 맞춘 보정이 필요합니다.
