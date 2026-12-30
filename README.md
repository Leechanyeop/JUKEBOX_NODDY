# NODDY MK1

음악에 맞춰 고개를 끄덕이는 해골 데스크톱 로봇입니다. 시제품 개발 단계이며, 아래 이미지는 콘셉트와 3D 렌더링입니다. 실물 사진이 아닙니다.

![NoBBY V2 조립 렌더링](jukebox-mk1-kit/cad/NoBBY_V2_assembly.png)

## 먼저 볼 것

| 내용 | 위치 |
|---|---|
| 최신 3D 모델 (STEP) | [NoBBY_V2.step](jukebox-mk1-kit/cad/NoBBY_V2.step) |
| 움직이는 모습 | [NoBBY_V2_loop.webp](jukebox-mk1-kit/cad/NoBBY_V2_loop.webp) |
| 목 구동부 / 상체 구동부 | [목](jukebox-mk1-kit/cad/NoBBY_V2_neck.png) · [상체](jukebox-mk1-kit/cad/NoBBY_V2_torso.png) |
| 목표 외형 콘셉트 | [콘셉트](images/noddy-mk1-concept.png) · [분해도](images/noddy-assembly-poster.png) |
| 제작 키트와 조립 안내 | [README](jukebox-mk1-kit/README.md) · [BUILD](jukebox-mk1-kit/BUILD.md) · [BOM](jukebox-mk1-kit/BOM.md) |
| 가상 뷰어와 모션 프리셋 | [뷰어](jukebox-mk1-kit/viewer/noddy-viewer.html) · [모션](jukebox-mk1-kit/viewer/noddy-groove-reference.json) |
| 음성 대화·비전 시험 코드 | [noddy-voice-mvp](jukebox-mk1-kit/noddy-mk2-mvp-pack/noddy-voice-mvp/README.md) |

뷰어는 저장소를 내려받아 `jukebox-mk1-kit/viewer/noddy-viewer.html`을 브라우저로 엽니다. **모션 JSON 미리보기**에서 같은 폴더의 `noddy-groove-reference.json`을 고르면 동작을 볼 수 있습니다.

코드: [ESP32-S3 펌웨어](jukebox-mk1-kit/firmware/jukebox_mk1/jukebox_mk1.ino) · [PC 비트 감지](jukebox-mk1-kit/desktop-app/beat_sender.py)

## V2 크기 (STEP 실측)

- 전체 높이 480 mm
- 몸체 프레임 202 × 156 × 154 mm
- 베이스 240 × 200 × 42 mm

## 진행 상황

- 펌웨어와 제작 문서는 1세대(ESP32-S3, 목 1축) 기준입니다.
- V2 CAD는 상체 숙임, 목 끄덕임, 목 갸웃의 3축입니다.
- 다음 버전은 RDK X5 + RP2040과 4축 서보로 설계하고 있습니다. 아직 이 저장소에 없습니다.
- 실물 제작과 하드웨어 시험은 하지 않았습니다.
