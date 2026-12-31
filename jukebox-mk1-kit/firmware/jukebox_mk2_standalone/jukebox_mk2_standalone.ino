// ============================================================================
//  JUKEBOX NODDY MK2 — 스탠드얼론 펌웨어 v0.3   (jukebox_mk2_standalone.ino)
//  원본: jukebox_mk1.ino v0.2  (github.com/Leechanyeop/JUKEBOX_NODDY)
//        jukebox-mk1-kit/firmware/jukebox_mk1/jukebox_mk1.ino
//
//  무엇이 바뀌었나 (요약)
//   1) 전원(5V)만 꽂으면 PC·Wi-Fi 없이 자동으로 STANDALONE 비트 감지 모드.
//      마이크/라인인 ADC → 저역 강조 엔벨로프 → 이동평균 노이즈 바닥 +
//      적응 임계값 → 비트 트리거(고개 끄덕임·LED 바이저·미스트) + BPM 추정.
//   2) PC가 시리얼 명령을 보내면 자동으로 HOST 모드.
//      원본 B/S/L/A 그대로 + MK2 확장 M(모드)/Y(Yaw)/P(Pitch).
//      호스트 명령이 5초 이상 끊기면 자동으로 STANDALONE 복귀.
//   3) 클럽 대음량 보호: adaptive noise floor, 감도 가변저항,
//      software AGC, ADC 포화(클리핑) 처리(연속 포화 블록 무시 + 게인 강제 하향),
//      비트/피크 쿨다운.
//   4) FastLED.show() 프레임 리미터(기본 40 Hz). 원본은 8ms마다 호출했다.
//   5) 안전: 서보 소프트 엔드스탑·각속도 제한·부팅 소프트 홈잉,
//      미스트 펄스 쿨다운·연속 켜짐 상한·분당 횟수 제한·20초 무명령 차단.
//
//  시리얼 프로토콜 (원본과 동일: 줄 단위, '\n' 종료, 115200 bps)
//     B<0-255>   비트 + 세기  (GROOVE 모드에서만 까딱 + LED 플래시)
//     S<0-100>   미스트 PWM % (호스트: 원본처럼 20초 무명령 시 OFF)
//     L<0-255>   LED 밝기 상한 (SPEAK 모드에서는 목소리 레벨로 사용)
//     A<5-45>    까닥 최대 각도 (nodMaxAngle)
//     M<0-3>     모드  0=IDLE 1=LISTEN 2=SPEAK 3=GROOVE   (기본 3)
//     Y<-60..60> Yaw 오프셋 도  (서보 90° 중심 기준)
//     P<-30..30> Pitch 오프셋 도 (서보 90° 중심 기준)
//
//  하드웨어 가정: ESP32-S3 (LOLIN S3 V1.0.0 등), MG90S 서보, WS2812B 30구,
//                5V 초음파 미스트 모듈 + MOSFET.  자세한 배선은 FIELD_WIRING_GUIDE.md
// ============================================================================
#include <ESP32Servo.h>
#include <FastLED.h>

// ===========================================================================
// 1. 핀 맵
// ===========================================================================
// ---- [원본 MK1 그대로 — jukebox_mk1.ino v0.2] ----
#define SERVO_PIN        12      // 목 까딱(Pitch) 서보 신호 (MG90S)
#define LED_PIN          13      // WS2812B DIN (330Ω 저항 권장)
#define MIST_PIN         14      // 미스트 MOSFET PWM (GPIO 직접 구동 금지)
#define NUM_LEDS         30      // WS2812B 1m 30구

// ---- [원본 대비 추가 가정 핀(배선 시 확인)] ----
//  실제 배선에 맞춰 이 4줄만 고치면 된다. ESP32-S3 사용 금지 핀:
//   GPIO0,3,45,46(스트래핑) · GPIO19,20(USB D-/D+) · GPIO26~37(플래시/PSRAM)
#define YAW_SERVO_PIN    15      // [원본 대비 추가 가정 핀(배선 시 확인)] MK2 목 좌우(Yaw) 서보 (MG90S)
#define AUDIO_ADC_PIN     4      // [원본 대비 추가 가정 핀(배선 시 확인)] ADC1_CH3 — 마이크 프리앰프 또는 3.5mm 라인인(분압)
#define SENS_POT_PIN      5      // [원본 대비 추가 가정 핀(배선 시 확인)] ADC1_CH4 — 감도 가변저항 10k (3V3 ↔ GND)
#define MODE_SW_PIN      16      // [원본 대비 추가 가정 핀(배선 시 확인)] 모드 스위치 INPUT_PULLUP, GND로 닫힘 = 스탠드얼론 고정

// ===========================================================================
// 2. 동작 설정
// ===========================================================================
#define STANDALONE_ONLY_SWITCH  1   // 1 = MODE_SW_PIN 닫힘(GND)이면 시리얼을 무시하고 스탠드얼론 고정
#define STANDALONE_YAW_SWAY     1   // 1 = 스탠드얼론 GROOVE에서 Yaw를 아주 천천히 좌우 스윕
#define STANDALONE_MIST_ENABLE  1   // 1 = 스탠드얼론에서 N비트마다 짧은 미스트 펄스
#define DEBUG_STATUS            1   // 1 = USB 시리얼이 열려 있을 때만 2초마다 상태 줄(#) 출력

#define HOST_TIMEOUT_MS         5000UL  // 호스트 명령이 이 시간 넘게 없으면 STANDALONE 복귀
#define LED_FPS                 40      // FastLED.show() 최대 호출 횟수 (30~50 권장)
#define LED_FADE_START_MS       120UL   // 원본 유지: 비트 후 120ms부터 페이드
#define LED_FADE_TAIL_MS        800UL   // 페이드 추가 진행 후에는 show 정지(꺼짐 상태)
#define LED_MAX_BRIGHTNESS      200     // 전원 보호용 절대 밝기 상한 (원본처럼 255까지 허용하려면 255)
#define LED_DEFAULT_CAP         160     // 원본 ledCap 초기값

#define YAW_INVERT              0       // 1 = Y 명령 방향 반전
#define PITCH_INVERT            0       // 1 = P 명령 방향 반전
#define YAW_SWAY_DEG            10.0f   // 스탠드얼론 Yaw 스윕 진폭 (± 도)
#define YAW_SWAY_HZ             0.12f   // 스탠드얼론 Yaw 스윕 주기 (Hz)

// ---- 서보 각도 제한 (소프트 엔드스탑) ----
//  Original: nodCenter = 90, nodMaxAngle = 25, A 명령 5..45.
//  Pitch는 center±45(PITCH_SERVO_MIN/MAX)를 절대 넘지 못하게 clamp 한다.
static const int nodCenter            = 90;   // 원본 유지
static const int yawCenter            = 90;   // Yaw 중심 (추가 가정)
static const int NOD_MAX_ANGLE_DEFAULT = 25;  // 원본 nodMaxAngle 초기값
static const int NOD_MAX_ANGLE_LIMIT   = 45;  // 원본 A 명령 상한
static const int PITCH_SERVO_MIN      = 45;   // 90 - 45
static const int PITCH_SERVO_MAX      = 135;  // 90 + 45
static const int PITCH_OFFSET_MAX     = 30;   // P 명령 입력 범위 ±30 (serial_bridge.py)
static const int YAW_SERVO_MIN        = 30;   // 90 - 60
static const int YAW_SERVO_MAX        = 150;  // 90 + 60
static const int YAW_OFFSET_MAX       = 60;   // Y 명령 입력 범위 ±60 (serial_bridge.py)
static const int PITCH_MAX_SLEW_DPS   = 420;  // 정상 동작 Pitch 최대 각속도 (도/초)
static const int YAW_MAX_SLEW_DPS     = 240;  // 정상 동작 Yaw 최대 각속도 (도/초)
static const int HOMING_SLEW_DPS      = 45;   // 부팅 소프트 홈잉 각속도 (도/초)
static const uint32_t HOMING_MS       = 700;  // 소프트 홈잉 최대 시간
static const int HOME_START_OFFSET_PITCH = 12; // 부팅 시작 위치 = center - 12°
static const int HOME_START_OFFSET_YAW   = 10; // 부팅 시작 위치 = center - 10°

// ===========================================================================
// 3. 스탠드얼론 오디오 비트 감지 설정 (추가 가정 하드웨어: AUDIO_ADC_PIN)
// ===========================================================================
#define AUDIO_SAMPLE_HZ         4000        // 목표 ADC 샘플링 (analogRead가 느리면 자동으로 느려짐)
#define AUDIO_BLOCK_SAMPLES     64          // 1블록 = 16ms @4kHz
#define AUDIO_SAMPLE_PERIOD_US  (1000000UL / AUDIO_SAMPLE_HZ)
#define AUDIO_LP_K              0.12f       // 저역(약 90Hz) 강조 1-pole LPF 계수 — 킥 위주
#define AUDIO_DC_K              0.002f      // DC 바이어스 제거 계수
#define AUDIO_CLIP_RAW_LO       2           // 0..2 = ADC 포화로 간주
#define AUDIO_CLIP_RAW_HI       4093        // 4093..4095 = ADC 포화로 간주
#define AUDIO_CLIP_SKIP_SAMPLES 4           // 한 블록에 포화 샘플이 이 이상이면 포화 블록(연속 포화 블록은 무시, 첫 포화 블록=어택만 후보)
#define AGC_TARGET_ENV          240.0f      // 12-bit 기준 목표 저역 엔벨로프
#define AGC_MIN_GAIN            0.25f       // 과음량 억제 상한 (게인 최소)
#define AGC_MAX_GAIN            8.0f        // 조용한 입력 보상 상한 (게인 최대)
#define AGC_TRACK_BLOCKS        60.0f       // 약 1초(16ms×60) 시정수
#define FLOOR_DOWN_K            0.10f       // 노이즈 바닥: 내려갈 때 빠르게
#define FLOOR_UP_K              0.004f      // 노이즈 바닥: 올라갈 때 아주 천천히 (이동평균)
#define FLOOR_WARMUP_BLOCKS     12          // 시작(또는 호스트 복귀) 후 12블록(약 190ms) 동안 최소값으로 바닥 초기화
#define ENV_HIST_N              16          // 최근 평균 창 (16블록 = 256ms)
#define SENS_MULT_MIN           1.15f       // 감도 최대(가변저항 3V3 쪽): 임계 = 바닥×1.15
#define SENS_MULT_MAX           3.00f       // 감도 최소(GND 쪽): 임계 = 바닥×3.0
#define ONSET_MARGIN            10.0f       // AGC 적용 후 최소 상승분
#define BEAT_RATIO_GATE         1.12f       // 최근 256ms 평균 대비 최소 배율
#define BEAT_HOLDOFF_MS         180UL       // 비트 재트리거 최소 간격 (최대 약 333 BPM)
#define PEAK_RELEASE_RATIO      0.60f       // 피크가 이 값 아래로 떨어지면 다음 비트 대기
#define PEAK_MAX_WAIT_MS        180UL       // 피크 대기 최대 시간
#define IDLE_AFTER_MS           8000UL      // 이 시간 동안 비트가 없으면 스탠드얼론 IDLE
#define BPM_MIN                 70
#define BPM_MAX                 200
#define BPM_HISTORY             8

// ===========================================================================
// 4. 미스트 안전 설정
// ===========================================================================
#define MIST_STANDALONE_LEVEL   35          // 원본 beat_sender MIST_PULSE_LEVEL(35%)와 동일
#define MIST_PULSE_MS           400UL       // 원본 MIST_PULSE_S(0.40 s)와 동일
#define MIST_COOLDOWN_MS        3500UL      // 스탠드얼론: 펄스 시작 간 최소 간격 (과분사 방지)
#define MIST_EVERY_N_BEATS      4           // 스탠드얼론: 몇 비트마다 한 번 분사 (쿨다운이 실질 상한)
#define MIST_MAX_PULSES_PER_MIN 10          // 스탠드얼론: 최근 60초 펄스 횟수 상한
#define MIST_HOST_TIMEOUT_MS    20000UL     // 원본 유지: 호스트 S 명령 20초 없으면 OFF
#define MIST_MAX_ON_MS          1500UL      // 연속 켜짐 절대 상한 (건조·과분사 방지)

// ===========================================================================
// 5. 상태 변수
// ===========================================================================
Servo neck;                              // Pitch (원본 Servo neck)
Servo yaw;                               // Yaw (MK2 추가 가정)
CRGB leds[NUM_LEDS];

enum SysMode : uint8_t { MODE_IDLE = 0, MODE_LISTEN = 1, MODE_SPEAK = 2, MODE_GROOVE = 3 };

// --- 호스트(시리얼) ---
bool     hostActive = false;             // 지금 호스트가 제어 중인가
uint32_t hostLastCmdMs = 0;              // 마지막 유효 호스트 명령 시각
uint8_t  hostMode = MODE_GROOVE;         // 원본 호스트(beat_sender)는 M을 안 보내므로 기본 GROOVE
bool     forceStandalone = false;        // 모드 스위치로 스탠드얼론 고정
uint32_t beatCount = 0;

// --- 현재 모드 ---
SysMode activeMode = MODE_IDLE;
SysMode prevLedMode = (SysMode)255;      // LED 렌더러가 본 마지막 모드
bool    standaloneGroove = false;        // 스탠드얼론에서 최근에 비트가 있었다

// --- 서보 ---
float neckPos = (float)nodCenter;
float yawPos  = (float)yawCenter;
float pitchOffsetCmd = 0.0f;             // P 명령 목표 (도, 서보 중심 기준)
float yawOffsetCmd   = 0.0f;             // Y 명령 목표 (도, 서보 중심 기준)
float nodOffset = 0.0f;                  // 비트 까닥 성분 (도)
int   nodMaxAngle = NOD_MAX_ANGLE_DEFAULT;
bool  nodDown = false;
bool  homingActive = true;
uint32_t bootMs = 0;
uint32_t lastServoTickMs = 0;

// --- LED ---
uint8_t  ledCap = LED_DEFAULT_CAP;
uint8_t  speakLevel = 0;
bool     ledLit = false;                 // GROOVE 페이드 진행 중
bool     ledNeedsShow = true;
uint32_t lastLedShowMs = 0;
int      fadeAmount = 88;
uint32_t lastBeatMs = 0;

// --- 미스트 ---
int      mistLevel = 0;                  // 현재 PWM % (0..100)
bool     mistFromHost = false;
bool     mistPulseActive = false;
uint32_t mistPulseEndMs = 0;
uint32_t lastMistPulseStartMs = 0;
uint32_t lastMistCmdMs = 0;
uint32_t mistOnSinceMs = 0;
int      mistBeatsSincePulse = 0;
uint32_t mistPulseStamps[MIST_MAX_PULSES_PER_MIN];
uint8_t  mistPulseStampIdx = 0;
uint8_t  mistPulseStampCount = 0;

// --- 오디오 감지 ---
uint32_t nextSampleUs = 0;
uint32_t audioBlockIdx = 0;
float audioDc = 2048.0f;
float audioLp = 0.0f;
float audioSumLp2 = 0.0f;
int   audioClipCount = 0;
int   floorWarmup = FLOOR_WARMUP_BLOCKS;
float floorMin = 0.0f;
int   agcWarmup = FLOOR_WARMUP_BLOCKS;
float agcMax = 0.0f;
bool  histInit = false;
float floorEnv = 0.0f;
float agcLevel = 0.0f;
float agcGain = 1.0f;
float envHist[ENV_HIST_N];
uint8_t envHistIdx = 0;
bool     inPeak = false;
bool     prevClipped = false;
float    peakVal = 0.0f;
uint32_t lastBeatDetectMs = 0;
bool     haveDetect = false;
float    beatIntervals[BPM_HISTORY];
uint8_t  beatIvIdx = 0, beatIvCount = 0;
float    bpmSmooth = 0.0f;
float    potFiltered = 2048.0f;
float    sensMult = 2.0f;
uint32_t lastSlowMs = 0;
uint32_t lastStatusMs = 0;

// --- 시리얼 버퍼 ---
char    lineBuf[24];
uint8_t lineLen = 0;

// ===========================================================================
// 6. 작은 도우미
// ===========================================================================
static inline float clampf(float v, float lo, float hi) {
  return (v < lo) ? lo : ((v > hi) ? hi : v);
}

static inline float moveToward(float cur, float target, float maxStep) {
  float d = target - cur;
  if (d > maxStep) return cur + maxStep;
  if (d < -maxStep) return cur - maxStep;
  return target;
}

static inline uint8_t minU8(uint8_t a, uint8_t b) { return (a < b) ? a : b; }

const char* modeName(SysMode m) {
  switch (m) {
    case MODE_IDLE:   return "IDLE";
    case MODE_LISTEN: return "LISTEN";
    case MODE_SPEAK:  return "SPEAK";
    case MODE_GROOVE: return "GROOVE";
    default:          return "?";
  }
}

// ===========================================================================
// 7. 미스트
// ===========================================================================
void mistSetLevel(int level) {
  level = (int)constrain((long)level, 0L, 100L);
  if (level > 0 && mistLevel == 0) mistOnSinceMs = millis();
  mistLevel = level;
  analogWrite(MIST_PIN, mistLevel * 255 / 100);   // 원본과 동일한 PWM 식
}

int mistPulsesLastMinute(uint32_t now) {
  int n = 0;
  for (int i = 0; i < (int)mistPulseStampCount; i++) {
    if ((uint32_t)(now - mistPulseStamps[i]) < 60000UL) n++;
  }
  return n;
}

void standaloneMistOnBeat(uint32_t now) {
  if (!STANDALONE_MIST_ENABLE) return;
  mistBeatsSincePulse++;
  if (mistBeatsSincePulse < MIST_EVERY_N_BEATS) return;
  if ((uint32_t)(now - lastMistPulseStartMs) < MIST_COOLDOWN_MS) return;
  if (mistPulsesLastMinute(now) >= MIST_MAX_PULSES_PER_MIN) return;

  mistBeatsSincePulse = 0;
  mistPulseStamps[mistPulseStampIdx] = now;
  mistPulseStampIdx = (uint8_t)((mistPulseStampIdx + 1) % MIST_MAX_PULSES_PER_MIN);
  if (mistPulseStampCount < MIST_MAX_PULSES_PER_MIN) mistPulseStampCount++;

  mistFromHost = false;
  mistSetLevel(MIST_STANDALONE_LEVEL);
  mistPulseActive = true;
  mistPulseEndMs = now + MIST_PULSE_MS;
  lastMistPulseStartMs = now;
}

void mistTask(uint32_t now) {
  // 스탠드얼론 펄스 종료
  if (mistPulseActive && (int32_t)(now - mistPulseEndMs) >= 0) {
    mistPulseActive = false;
    mistSetLevel(0);
  }
  if (mistLevel > 0) {
    // 원본: 호스트 S 명령 20초 없으면 OFF
    if (mistFromHost && hostActive && (uint32_t)(now - lastMistCmdMs) > MIST_HOST_TIMEOUT_MS) {
      mistFromHost = false;
      mistPulseActive = false;
      mistSetLevel(0);
    }
    // 추가 안전: 연속 켜짐 절대 상한 (과분사·건조 방지)
    else if ((uint32_t)(now - mistOnSinceMs) > MIST_MAX_ON_MS) {
      mistPulseActive = false;
      mistSetLevel(0);
    }
  }
}

// ===========================================================================
// 8. 모드 / 호스트
// ===========================================================================
void setHostMode(uint8_t m) {
  if (m > 3) m = 3;
  hostMode = m;
  if (hostMode != MODE_GROOVE) nodOffset = 0.0f;
  ledNeedsShow = true;
}

void updateMode(uint32_t now) {
  SysMode m;
  if (hostActive) {
    m = (SysMode)hostMode;
  } else {
    if (standaloneGroove && (uint32_t)(now - lastBeatMs) >= IDLE_AFTER_MS) standaloneGroove = false;
    m = standaloneGroove ? MODE_GROOVE : MODE_IDLE;
  }
  if (m != activeMode) {
    activeMode = m;
    if (activeMode != MODE_GROOVE) nodOffset = 0.0f;
  }
}

void releaseHost(uint32_t now) {
  hostActive = false;
  hostMode = MODE_GROOVE;       // 다음 호스트(레거시 beat_sender 포함)를 위한 기본값
  pitchOffsetCmd = 0.0f;
  yawOffsetCmd = 0.0f;
  nodOffset = 0.0f;
  standaloneGroove = false;
  inPeak = false;
  prevClipped = false;
  // 호스트 때문에 켜져 있던 미스트는 즉시 끈다
  mistPulseActive = false;
  mistFromHost = false;
  mistSetLevel(0);
  // 스탠드얼론 감지기 재초기화 (바닥·AGC를 빠르게 재학습)
  floorWarmup = FLOOR_WARMUP_BLOCKS;
  agcWarmup = FLOOR_WARMUP_BLOCKS;
  histInit = false;
  beatIvIdx = 0;
  beatIvCount = 0;
  bpmSmooth = 0.0f;
  haveDetect = false;
  audioBlockIdx = 0;
  audioSumLp2 = 0.0f;
  audioClipCount = 0;
  (void)now;
}

void hostWatchdog(uint32_t now) {
  if (hostActive && (uint32_t)(now - hostLastCmdMs) > HOST_TIMEOUT_MS) {
    releaseHost(now);
    if (DEBUG_STATUS && Serial) Serial.println(F("# host timeout -> STANDALONE"));
  }
}

// ===========================================================================
// 9. 비트 적용 (원본 onBeat + 모드)
// ===========================================================================
void applyBeat(int strength, bool fromHost) {
  uint32_t now = millis();
  if (fromHost) {
    if (hostMode != MODE_GROOVE) return;     // IDLE/LISTEN/SPEAK: 까닥하지 않음
    activeMode = MODE_GROOVE;
  } else {
    standaloneGroove = true;
    activeMode = MODE_GROOVE;
  }

  strength = (int)constrain((long)strength, 0L, 255L);
  beatCount++;

  // 원본 onBeat 로직 그대로
  nodDown = !nodDown;
  float amp = nodMaxAngle * (0.45f + 0.55f * strength / 255.0f);
  nodOffset = nodDown ? amp : -amp * 0.5f;
  uint8_t v = (uint8_t)(90 + (165 * strength) / 255);
  fill_solid(leds, NUM_LEDS, CRGB(v, v / 6, 0));   // 언더그라운드 레드-오렌지
  ledLit = true;
  ledNeedsShow = true;
  lastBeatMs = now;
  homingActive = false;                            // 첫 비트가 오면 홈잉 종료

  if (!fromHost) standaloneMistOnBeat(now);
}

// ===========================================================================
// 10. 서보 (원본 이징 → 각속도 제한 슬루 + 소프트 홈잉 + 소프트 엔드스탑)
// ===========================================================================
void servoTask(uint32_t now) {
  if ((uint32_t)(now - lastServoTickMs) < 8) return;   // 원본 8ms 주기 유지
  float dt = (float)(now - lastServoTickMs) / 1000.0f;
  lastServoTickMs = now;
  if (dt > 0.05f) dt = 0.05f;

  if (homingActive && (uint32_t)(now - bootMs) >= HOMING_MS) homingActive = false;

  // Pitch 목표 = 중심 + 호스트 P 오프셋 + (GROOVE일 때만) 비트 까닥
  float pitchTarget = (float)nodCenter + pitchOffsetCmd;
  if (activeMode == MODE_GROOVE) pitchTarget += nodOffset;
  pitchTarget = clampf(pitchTarget, (float)PITCH_SERVO_MIN, (float)PITCH_SERVO_MAX);

  // Yaw 목표 = 중심 + 호스트 Y 오프셋 (+ 스탠드얼론 GROOVE 느린 스윕)
  float yawTarget = (float)yawCenter + yawOffsetCmd;
  if (STANDALONE_YAW_SWAY && !hostActive && activeMode == MODE_GROOVE) {
    float sec = (float)now * 0.001f;
    yawTarget += YAW_SWAY_DEG * sinf(sec * 6.2831853f * YAW_SWAY_HZ);
  }
  yawTarget = clampf(yawTarget, (float)YAW_SERVO_MIN, (float)YAW_SERVO_MAX);

  if (homingActive) {
    neckPos = moveToward(neckPos, pitchTarget, (float)HOMING_SLEW_DPS * dt);
    yawPos  = moveToward(yawPos,  yawTarget,   (float)HOMING_SLEW_DPS * dt);
  } else {
    neckPos = moveToward(neckPos, pitchTarget, (float)PITCH_MAX_SLEW_DPS * dt);
    yawPos  = moveToward(yawPos,  yawTarget,   (float)YAW_MAX_SLEW_DPS * dt);
  }

  int nw = constrain((int)(neckPos + 0.5f), PITCH_SERVO_MIN, PITCH_SERVO_MAX);
  int yw = constrain((int)(yawPos  + 0.5f), YAW_SERVO_MIN,  YAW_SERVO_MAX);
  neck.write(nw);
  yaw.write(yw);
}

// ===========================================================================
// 11. LED 렌더러 (프레임 리미터 + 모드별 패턴)
// ===========================================================================
void ledTask(uint32_t now) {
  // 모드 전환 감지 → 상태 정리
  if (activeMode != prevLedMode) {
    if (activeMode != MODE_GROOVE) {
      fill_solid(leds, NUM_LEDS, CRGB::Black);
      ledLit = false;
    } else {
      fill_solid(leds, NUM_LEDS, CRGB::Black);
      ledLit = false;
    }
    if (activeMode == MODE_SPEAK) speakLevel = 0;
    prevLedMode = activeMode;
    ledNeedsShow = true;
  }

  // 프레임 레이트 제한: 이 주기 안에서는 절대 FastLED.show() 하지 않음
  if ((uint32_t)(now - lastLedShowMs) < (1000UL / (uint32_t)LED_FPS)) return;

  bool needShow = ledNeedsShow;

  switch (activeMode) {
    case MODE_GROOVE: {
      // 원본: 비트 후 120ms부터 페이드. 8ms→프레임 주기에 맞춰 fadeAmount를 보정했다.
      if (ledLit && (uint32_t)(now - lastBeatMs) > LED_FADE_START_MS) {
        fadeToBlackBy(leds, NUM_LEDS, fadeAmount);
        needShow = true;
        if ((uint32_t)(now - lastBeatMs) > LED_FADE_START_MS + LED_FADE_TAIL_MS) {
          ledLit = false;
          fill_solid(leds, NUM_LEDS, CRGB::Black);
        }
      }
      FastLED.setBrightness(ledCap);
      break;
    }
    case MODE_IDLE: {                                   // 은은한 숯불 호흡 (4초 주기)
      float ph = (float)(now % 4000UL) / 4000.0f * 6.2831853f;
      float b = 0.5f - 0.5f * cosf(ph);
      fill_solid(leds, NUM_LEDS, CRGB(150, 40, 6));
      uint8_t br = (uint8_t)(4.0f + b * 26.0f);
      FastLED.setBrightness(minU8(br, ledCap));
      needShow = true;
      break;
    }
    case MODE_LISTEN: {                                 // 듣는 중 펄스 (약 0.8Hz)
      float ph = (float)(now % 1250UL) / 1250.0f * 6.2831853f;
      float b = 0.5f - 0.5f * cosf(ph);
      fill_solid(leds, NUM_LEDS, CRGB(210, 96, 16));
      uint8_t br = (uint8_t)(24.0f + b * 60.0f);
      FastLED.setBrightness(minU8(br, ledCap));
      needShow = true;
      break;
    }
    case MODE_SPEAK: {                                  // L<40-255>(ledCap) = 목소리 레벨
      float k = (ledCap > speakLevel) ? 0.65f : 0.22f; // 빠른 어택, 느린 릴리즈
      uint8_t nls = (uint8_t)((float)speakLevel + ((float)ledCap - (float)speakLevel) * k + 0.5f);
      if (nls != speakLevel) needShow = true;
      speakLevel = nls;
      fill_solid(leds, NUM_LEDS, CRGB(255, 58, 0));
      FastLED.setBrightness(speakLevel);
      if (speakLevel > 2 || ledCap > 2) needShow = true;
      break;
    }
    default: break;
  }

  if (!needShow) return;              // 상태 변화·애니메이션 없으면 show 생략
  FastLED.show();
  lastLedShowMs = now;
  ledNeedsShow = false;
}

// ===========================================================================
// 12. 스탠드얼론 오디오 비트 감지
// ===========================================================================
void computeBpm() {
  if (beatIvCount < 2) return;
  int n = (int)beatIvCount;
  float tmp[BPM_HISTORY];
  for (int i = 0; i < n; i++) tmp[i] = beatIntervals[i];
  // 삽입 정렬
  for (int i = 1; i < n; i++) {
    float key = tmp[i];
    int j = i - 1;
    while (j >= 0 && tmp[j] > key) { tmp[j + 1] = tmp[j]; j--; }
    tmp[j + 1] = key;
  }
  float med = tmp[n / 2];
  if (med < (float)BEAT_HOLDOFF_MS) return;

  float sum = 0.0f;
  int cnt = 0;
  for (int i = 0; i < n; i++) {
    float iv = beatIntervals[i];
    float adj = iv;
    if (iv > med * 1.55f) adj = iv * 0.5f;            // 2배 길이 → 반으로 (텀포 옥타브 보정)
    else if (iv < med * 0.65f) adj = iv * 2.0f;
    float miss = fabsf(adj - med) / med;
    if (miss <= 0.30f) { sum += adj; cnt++; }
  }
  if (cnt == 0) return;
  float bpm = 60000.0f / (sum / (float)cnt);
  if (bpm < (float)BPM_MIN || bpm > (float)BPM_MAX) return;
  if (bpmSmooth <= 0.0f) bpmSmooth = bpm;
  else bpmSmooth += (bpm - bpmSmooth) * 0.35f;
}

void beatDetected(uint32_t now, int strength) {
  if (haveDetect) {
    uint32_t dt = now - lastBeatDetectMs;
    if (dt >= BEAT_HOLDOFF_MS && dt <= 1200UL) {
      beatIntervals[beatIvIdx] = (float)dt;
      beatIvIdx = (uint8_t)((beatIvIdx + 1) % BPM_HISTORY);
      if (beatIvCount < BPM_HISTORY) beatIvCount++;
      computeBpm();
    }
  }
  lastBeatDetectMs = now;
  haveDetect = true;
  applyBeat(strength, false);
}

// 한 블록(16ms)의 저역 엔벨로프로 비트를 판정한다.
void processAudioBlock(float env, int clips, uint32_t now) {
  // 1) 이동평균 배경 노이즈 바닥 (시작 후 FLOOR_WARMUP_BLOCKS 동안은 최소값으로 초기화)
  if (floorWarmup > 0) {
    if (floorWarmup == FLOOR_WARMUP_BLOCKS || env < floorMin) floorMin = env;
    floorWarmup--;
    floorEnv = floorMin;
  } else if (env < floorEnv) {
    floorEnv += (env - floorEnv) * FLOOR_DOWN_K;
  } else {
    floorEnv += (env - floorEnv) * FLOOR_UP_K;
  }

  // 2) software AGC: 장기 엔벨로프 추적 → 게인 역보정 (시작 후 최대값으로 초기화)
  if (agcWarmup > 0) {
    if (agcWarmup == FLOOR_WARMUP_BLOCKS || env > agcMax) agcMax = env;
    agcWarmup--;
    agcLevel = agcMax;
  } else {
    agcLevel += (env - agcLevel) / AGC_TRACK_BLOCKS;
  }
  if (clips >= AUDIO_CLIP_SKIP_SAMPLES) {
    // ADC 포화: 실제 음량은 이보다 크므로 레벨을 강제로 올려 게인을 낮춘다
    if (agcLevel < AGC_TARGET_ENV * 4.0f) agcLevel = AGC_TARGET_ENV * 4.0f;
  }
  if (agcLevel < 1.0f) agcLevel = 1.0f;
  agcGain = clampf(AGC_TARGET_ENV / agcLevel, AGC_MIN_GAIN, AGC_MAX_GAIN);

  // 3) 최근 평균 (256ms)
  float envAvg;
  if (!histInit) {
    for (int i = 0; i < ENV_HIST_N; i++) envHist[i] = env;
    histInit = true;
    envAvg = env;
  } else {
    float s = 0.0f;
    for (int i = 0; i < ENV_HIST_N; i++) s += envHist[i];
    envAvg = s / (float)ENV_HIST_N;
    envHist[envHistIdx] = env;
    envHistIdx = (uint8_t)((envHistIdx + 1) % ENV_HIST_N);
  }

  if (hostActive) { inPeak = false; return; }   // 호스트 제어 중에는 로컬 비트 무시

  // 4) 정규화 + 적응 임계값
  float nenv   = env * agcGain;
  float nfloor = floorEnv * agcGain;
  float navg   = envAvg * agcGain;
  float thr    = nfloor * sensMult + ONSET_MARGIN;
  float thr2   = navg * BEAT_RATIO_GATE;
  if (thr2 > thr) thr = thr2;

  bool clipped = (clips >= AUDIO_CLIP_SKIP_SAMPLES);
  if (clipped && prevClipped) return;           // 연속 포화 블록은 판정하지 않음
  prevClipped = clipped;                        // 첫 포화 블록(어택)은 후보로 인정 (포화 = 강한 어택)

  if (!inPeak) {
    if (nenv > thr && (!haveDetect || (uint32_t)(now - lastBeatDetectMs) >= BEAT_HOLDOFF_MS)) {
      float over = nenv / ((thr > 0.001f) ? thr : 0.001f);
      int strength = (int)(80.0f + (over - 1.0f) * 120.0f);
      strength = (int)constrain((long)strength, 60L, 255L);
      beatDetected(now, strength);
      inPeak = true;
      peakVal = nenv;
    }
  } else {
    if (nenv > peakVal) peakVal = nenv;
    if (nenv < peakVal * PEAK_RELEASE_RATIO ||
        (uint32_t)(now - lastBeatDetectMs) >= PEAK_MAX_WAIT_MS) {
      inPeak = false;
    }
  }
}

// ADC를 논블로킹으로 샘플링하고 블록이 차면 판정한다.
void audioTask() {
  uint32_t nowUs = micros();
  int guard = 0;
  while ((int32_t)(nowUs - nextSampleUs) >= 0 && guard < 4) {
    int raw = analogRead(AUDIO_ADC_PIN);
    audioDc += ((float)raw - audioDc) * AUDIO_DC_K;
    float x = (float)raw - audioDc;
    audioLp += (x - audioLp) * AUDIO_LP_K;       // 저역 강조
    audioSumLp2 += audioLp * audioLp;
    if (raw <= AUDIO_CLIP_RAW_LO || raw >= AUDIO_CLIP_RAW_HI) audioClipCount++;
    guard++;
    nextSampleUs += AUDIO_SAMPLE_PERIOD_US;
    audioBlockIdx++;
    if (audioBlockIdx >= AUDIO_BLOCK_SAMPLES) {
      float env = sqrtf(audioSumLp2 / (float)AUDIO_BLOCK_SAMPLES);
      processAudioBlock(env, audioClipCount, millis());
      audioBlockIdx = 0;
      audioSumLp2 = 0.0f;
      audioClipCount = 0;
    }
  }
  // 루프가 오래 막혀 많이 뒤처지면 기준 시각을 지금으로 리셋
  if ((int32_t)(nowUs - nextSampleUs) > (int32_t)(AUDIO_SAMPLE_PERIOD_US * 32UL)) {
    nextSampleUs = nowUs;
  }
}

// ===========================================================================
// 13. 시리얼 (원본 B/S/L/A + MK2 M/Y/P)
// ===========================================================================
void handleLine(const char* s) {
  if (forceStandalone) return;                  // 모드 스위치: 스탠드얼론 고정
  char c = s[0];
  if (c != 'B' && c != 'S' && c != 'L' && c != 'A' && c != 'M' && c != 'Y' && c != 'P') return;

  char* endp = nullptr;
  long v = strtol(s + 1, &endp, 10);
  if (endp == s + 1) return;                    // 숫자가 없으면 무시

  uint32_t now = millis();
  hostActive = true;
  hostLastCmdMs = now;

  switch (c) {
    case 'B':
      applyBeat((int)constrain(v, 0L, 255L), true);
      break;
    case 'S': {
      int lv = (int)constrain(v, 0L, 100L);
      mistFromHost = true;
      mistPulseActive = false;
      mistSetLevel(lv);
      lastMistCmdMs = now;
      break;
    }
    case 'L':
      ledCap = (uint8_t)constrain(v, 0L, (long)LED_MAX_BRIGHTNESS);
      ledNeedsShow = true;
      break;
    case 'A':
      nodMaxAngle = (int)constrain(v, 5L, (long)NOD_MAX_ANGLE_LIMIT);
      break;
    case 'M':
      setHostMode((uint8_t)constrain(v, 0L, 3L));
      break;
    case 'Y': {
      float off = (float)constrain(v, -(long)YAW_OFFSET_MAX, (long)YAW_OFFSET_MAX);
      yawOffsetCmd = YAW_INVERT ? -off : off;
      break;
    }
    case 'P': {
      float off = (float)constrain(v, -(long)PITCH_OFFSET_MAX, (long)PITCH_OFFSET_MAX);
      pitchOffsetCmd = PITCH_INVERT ? -off : off;
      break;
    }
    default: break;
  }
}

void pollSerial() {
  while (Serial.available() > 0) {
    int c = Serial.read();
    if (c < 0) break;
    char ch = (char)c;
    if (ch == '\n') {
      lineBuf[lineLen] = '\0';
      if (lineLen > 0) handleLine(lineBuf);
      lineLen = 0;
    } else if (ch != '\r') {
      if (lineLen < (uint8_t)(sizeof(lineBuf) - 1)) lineBuf[lineLen++] = ch;
    }
  }
}

// ===========================================================================
// 14. 느린 작업 (50ms): 감도 가변저항, 모드 스위치
// ===========================================================================
void slowTask(uint32_t now) {
  if ((uint32_t)(now - lastSlowMs) < 50) return;
  lastSlowMs = now;

  // 감도 가변저항: 3V3 쪽(값 큼) = 민감(임계 배율 낮음)
  potFiltered += ((float)analogRead(SENS_POT_PIN) - potFiltered) * 0.15f;
  float p = clampf(potFiltered / 4095.0f, 0.0f, 1.0f);
  sensMult = SENS_MULT_MAX - p * (SENS_MULT_MAX - SENS_MULT_MIN);

  // 모드 스위치 (INPUT_PULLUP, 닫힘 = LOW)
  if (STANDALONE_ONLY_SWITCH) {
    bool closed = (digitalRead(MODE_SW_PIN) == LOW);
    if (closed != forceStandalone) {
      forceStandalone = closed;
      if (forceStandalone && hostActive) {
        releaseHost(now);
        if (DEBUG_STATUS && Serial) Serial.println(F("# switch -> STANDALONE only"));
      }
    }
  }
}

// ===========================================================================
// 15. 상태 출력 (USB 시리얼이 열려 있을 때만, 2초 주기)
// ===========================================================================
void statusTask(uint32_t now) {
  if ((uint32_t)(now - lastStatusMs) < 2000UL) return;
  lastStatusMs = now;
  if (!Serial) return;            // 호스트 미연결이면 아무것도 쓰지 않음 (블로킹 방지)
  Serial.printf("# %s mode=%s bpm=%d env=%d floor=%d gain=%.2f sens=%.2f cap=%u beats=%lu mist=%d\n",
                hostActive ? "HOST" : "STANDALONE",
                modeName(activeMode),
                (int)(bpmSmooth + 0.5f),
                (int)agcLevel,
                (int)floorEnv,
                agcGain,
                sensMult,
                (unsigned)ledCap,
                (unsigned long)beatCount,
                mistLevel);
}

// ===========================================================================
// 16. setup / loop
// ===========================================================================
void setup() {
  bootMs = millis();

  Serial.begin(115200);          // PC 미연결이어도 막히지 않음 (보드 설정: USB CDC On Boot 권장)

  // --- 핀 초기화 ---
  pinMode(MIST_PIN, OUTPUT);
  analogWrite(MIST_PIN, 0);
  pinMode(MODE_SW_PIN, INPUT_PULLUP);
  pinMode(AUDIO_ADC_PIN, INPUT);
  pinMode(SENS_POT_PIN, INPUT);

  analogReadResolution(12);      // 0..4095 (ESP32-S3 ADC 기본 감쇠 최대 ≈ 0~3.1V 가정)

  // --- 서보: 부팅 시작 위치로 두고 loop에서 천천히 중앙으로 (소프트 홈잉) ---
  neckPos = (float)(nodCenter - HOME_START_OFFSET_PITCH);
  yawPos  = (float)(yawCenter - HOME_START_OFFSET_YAW);
  homingActive = true;
  neck.attach(SERVO_PIN);
  yaw.attach(YAW_SERVO_PIN);
  neck.write((int)neckPos);
  yaw.write((int)yawPos);
  lastServoTickMs = millis();

  // --- LED ---
  FastLED.addLeds<WS2812B, LED_PIN, GRB>(leds, NUM_LEDS);
  ledCap = minU8((uint8_t)LED_DEFAULT_CAP, (uint8_t)LED_MAX_BRIGHTNESS);
  FastLED.setBrightness(ledCap);
  FastLED.clear(true);
  // 원본 "32/8ms" 감쇠와 같은 속도가 되도록 LED_FPS 기준 페이드량 계산
  fadeAmount = 255 - (int)(255.0f * powf(223.0f / 255.0f, (1000.0f / (float)LED_FPS) / 8.0f) + 0.5f);
  if (fadeAmount < 1) fadeAmount = 1;
  if (fadeAmount > 255) fadeAmount = 255;

  // --- 오디오 감지 초기화 ---
  audioDc = (float)analogRead(AUDIO_ADC_PIN);
  potFiltered = (float)analogRead(SENS_POT_PIN);
  nextSampleUs = micros();
  floorWarmup = FLOOR_WARMUP_BLOCKS;
  agcWarmup = FLOOR_WARMUP_BLOCKS;
  histInit = false;
  inPeak = false;
  prevClipped = false;
  haveDetect = false;
  beatIvIdx = 0;
  beatIvCount = 0;
  bpmSmooth = 0.0f;
  audioBlockIdx = 0;
  audioSumLp2 = 0.0f;
  audioClipCount = 0;
  activeMode = MODE_IDLE;
  prevLedMode = (SysMode)255;
  lastLedShowMs = millis() - (1000UL / (uint32_t)LED_FPS);   // 첫 프레임 즉시 표시

  if (DEBUG_STATUS && Serial) {
    Serial.println(F("# NODDY MK2 standalone v0.3 boot — STANDALONE 대기 (호스트 명령 들어오면 HOST 자동 전환)"));
  }
}

void loop() {
  pollSerial();        // 1) 호스트 명령 (있으면 hostActive = true)
  uint32_t now = millis();   // pollSerial 이후 시각을 다시 읽음 (명령 시각보다 앞서지 않게)
  slowTask(now);       // 2) 50ms: 감도 가변저항, 모드 스위치
  hostWatchdog(now);   // 3) 5초 무명령 → STANDALONE 복귀
  updateMode(now);     // 4) 현재 모드 확정

  audioTask();         // 5) ADC 샘플링 → 블록 → (STANDALONE이면) 비트 감지

  servoTask(now);      // 6) 서보 8ms 슬루
  ledTask(now);        // 7) LED 최대 LED_FPS
  mistTask(now);       // 8) 미스트 안전 타이머

  if (DEBUG_STATUS) statusTask(now);
}
