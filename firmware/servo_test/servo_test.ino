// Single SG90 sweep test for ESP32.
// Wiring: signal -> GPIO 13, servo V+ -> external 5V, servo GND -> 5V supply GND AND ESP32 GND.
#include <ESP32Servo.h>

const int SERVO_PIN = 13;
// SG90 typical pulse range; tune per servo if it buzzes or doesn't reach 0/180.
const int MIN_US = 500;
const int MAX_US = 2400;

Servo servo;

void setup() {
  Serial.begin(115200);
  servo.setPeriodHertz(50);  // SG90 expects 50 Hz
  servo.attach(SERVO_PIN, MIN_US, MAX_US);
  Serial.println("servo_test ready");
}

void loop() {
  for (int a = 0; a <= 180; a += 2) { servo.write(a); delay(15); }
  delay(500);
  for (int a = 180; a >= 0; a -= 2) { servo.write(a); delay(15); }
  delay(500);
}
