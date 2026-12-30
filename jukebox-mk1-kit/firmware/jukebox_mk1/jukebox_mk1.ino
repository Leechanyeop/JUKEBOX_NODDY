// JUKE BOX NODDY MK1 - ESP32-S3 firmware v0.2
// USB serial protocol (줄 단위, \n 종료):
//   B<0-255>  비트 + 세기 (세기 따라 까딱 각도/LED 세기 연동)
//   S<0-100>  미스트량 (PWM, 20초 무명령 시 자동 OFF - 물 넘침/과열 방지)
//   L<0-255>  LED 밝기 상한
//   A<5-45>   까딱 최대 각도
// v0.1 수정: Serial.parseInt() 블로킹 제거(비트 놓침 방지),
//            서보 즉시 점프 -> 이징 이동(기계 충격/소음 감소),
//            미스트 PWM + 자동 차단, LED 페이드 타이머 정리
#include <ESP32Servo.h>
#include <FastLED.h>

#define SERVO_PIN 12
#define LED_PIN   13
#define MIST_PIN  14
#define NUM_LEDS  30

Servo neck;
CRGB leds[NUM_LEDS];

int nodMaxAngle = 25;
const int nodCenter = 90;
int ledCap = 160;

float servoPos = nodCenter;     // 현재 각도 (이징용 float)
float servoTarget = nodCenter;
bool nodDown = false;
unsigned long lastBeatMs = 0;
unsigned long lastMistCmdMs = 0;
int mistLevel = 0;

String line;

void onBeat(int strength) {
  nodDown = !nodDown;
  float amp = nodMaxAngle * (0.45f + 0.55f * strength / 255.0f);
  servoTarget = nodCenter + (nodDown ? amp : -amp * 0.5f);
  uint8_t v = 90 + (165 * strength) / 255;
  fill_solid(leds, NUM_LEDS, CRGB(v, v / 6, 0));  // 언더그라운드 레드-오렌지
  FastLED.setBrightness(ledCap);
  FastLED.show();
  lastBeatMs = millis();
}

void handleLine(const String& s) {
  if (s.length() == 0) return;
  char c = s[0];
  int v = s.substring(1).toInt();
  if (c == 'B') onBeat(constrain(v, 0, 255));
  else if (c == 'S') {
    mistLevel = constrain(v, 0, 100);
    lastMistCmdMs = millis();
    analogWrite(MIST_PIN, mistLevel * 255 / 100);
  } else if (c == 'L') {
    ledCap = constrain(v, 0, 255);
    FastLED.setBrightness(ledCap);
    FastLED.show();
  } else if (c == 'A') {
    nodMaxAngle = constrain(v, 5, 45);
  }
}

void setup() {
  Serial.begin(115200);
  neck.attach(SERVO_PIN);
  neck.write(nodCenter);
  FastLED.addLeds<WS2812B, LED_PIN, GRB>(leds, NUM_LEDS);
  FastLED.setBrightness(ledCap);
  FastLED.clear(true);
  pinMode(MIST_PIN, OUTPUT);
  analogWrite(MIST_PIN, 0);
}

void loop() {
  // 논블로킹 줄 단위 파싱
  while (Serial.available()) {
    char ch = (char)Serial.read();
    if (ch == '\n') { handleLine(line); line = ""; }
    else if (ch != '\r' && line.length() < 16) line += ch;
  }

  // 서보 이징: 목표각으로 부드럽게 (비트 간격 안에 도착하는 속도)
  servoPos += (servoTarget - servoPos) * 0.35f;
  neck.write((int)servoPos);

  // LED 페이드 (비트 후 120ms부터)
  if (millis() - lastBeatMs > 120) {
    fadeToBlackBy(leds, NUM_LEDS, 32);
    FastLED.show();
  }

  // 미스트 안전 차단: 20초간 S 명령 없으면 OFF
  if (mistLevel > 0 && millis() - lastMistCmdMs > 20000) {
    mistLevel = 0;
    analogWrite(MIST_PIN, 0);
  }

  delay(8);
}
