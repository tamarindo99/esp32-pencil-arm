// Serial-driven 4-servo arm controller for ESP32 (115200 baud).
// GPIO 18 base, 19 shoulder, 21 elbow, 22 claw. Nothing moves until a command arrives;
// a servo is attached (and jumps to its first commanded angle) only on first use, because
// hobby servos can't report where they are.
//
// Commands (newline-terminated), each answered with "OK ..." when the motion finishes,
// or "ERR ..." on bad input:
//   M <pin>:<deg> [<pin>:<deg> ...]   move listed servos together, interpolated
//   V <ms_per_deg>                    speed (default 15 ms per degree of the largest move)
//   D [pin]                           detach one servo, or all if no pin (servos go limp)
//   P                                 print current angles ("(off)" = not powered)
//   B                                 clear trajectory buffer
//   A <i> <base> <shoulder> <elbow>   set trajectory sample i (0 <= i <= count; degrees,
//                                     floats); count becomes i+1. Re-sending is harmless.
//   R <ms>                            glide to sample 0, then play all samples <ms> apart
//                                     (constant-rate playback = smooth motion, no
//                                     per-point serial round-trips)
//
// Claw (pin 22) has no force sensing, so grip force is limited by angle: it can never be
// commanded tighter (lower) than GRIP_MIN. Lower angle = tighter. At 30 deg it stalled
// on a pencil and overheated.
#include <ESP32Servo.h>

const int NUM = 4;
const int PINS[NUM] = {18, 19, 21, 22};
const int MIN_US = 500;
const int MAX_US = 2400;

Servo servos[NUM];
float cur[NUM] = {90, 90, 90, 90};
bool attached[NUM] = {false, false, false, false};
int msPerDeg = 15;
const int GRIP_PIN = 22;
const float GRIP_MIN = 40;  // tightest allowed claw angle

// Trajectory buffer for pins 18, 19, 21 (indices 0..2).
const int TRAJ_MAX = 6000;
float traj[TRAJ_MAX][3];
int trajLen = 0;

int idxOf(int pin) {
  for (int i = 0; i < NUM; i++) if (PINS[i] == pin) return i;
  return -1;
}

void printAngles() {
  Serial.print("OK");
  for (int i = 0; i < NUM; i++) {
    Serial.printf(" %d:%d%s", PINS[i], (int)lround(cur[i]), attached[i] ? "" : "(off)");
  }
  Serial.println();
}

// Microseconds, not write(degrees): ~0.1 degree resolution instead of whole degrees.
void writeServo(int i) {
  servos[i].writeMicroseconds(MIN_US + (int)lround(cur[i] * (MAX_US - MIN_US) / 180.0f));
}

void moveTo(float target[NUM], bool want[NUM]) {
  float start[NUM];
  float maxDelta = 0;
  for (int i = 0; i < NUM; i++) {
    if (!want[i]) continue;
    if (!attached[i]) {
      servos[i].setPeriodHertz(50);
      servos[i].attach(PINS[i], MIN_US, MAX_US);
      servos[i].write((int)lround(target[i]));  // unknown start pose: go directly
      cur[i] = target[i];
      attached[i] = true;
    }
    start[i] = cur[i];
    maxDelta = max(maxDelta, fabsf(target[i] - cur[i]));
  }
  // Same duration as before (msPerDeg per degree of the largest move), but sampled once per
  // servo frame (20 ms) with fractional angles and a minimum-jerk profile: the arm eases in
  // and out instead of stepping 1 degree at a time at constant speed and stopping dead.
  const uint32_t FRAME_MS = 20;
  int frames = max(1, (int)ceilf(maxDelta * msPerDeg / FRAME_MS));
  uint32_t t0 = millis();
  for (int k = 1; k <= frames; k++) {
    float u = (float)k / frames;
    float sigma = u * u * u * (10 - 15 * u + 6 * u * u);
    for (int i = 0; i < NUM; i++) {
      if (!want[i]) continue;
      cur[i] = start[i] + (target[i] - start[i]) * sigma;
      writeServo(i);
    }
    int32_t wait = (int32_t)(t0 + (uint32_t)k * FRAME_MS - millis());
    if (wait > 0) delay(wait);
  }
}

void handle(String line) {
  line.trim();
  if (line.length() == 0) return;
  char cmd = toupper(line.charAt(0));
  String rest = line.substring(1);
  rest.trim();

  if (cmd == 'M') {
    float target[NUM];
    bool want[NUM] = {false, false, false, false};
    for (int i = 0; i < NUM; i++) target[i] = cur[i];
    int pos = 0;
    while (pos < (int)rest.length()) {
      int sp = rest.indexOf(' ', pos);
      if (sp < 0) sp = rest.length();
      String tok = rest.substring(pos, sp);
      pos = sp + 1;
      if (tok.length() == 0) continue;
      int colon = tok.indexOf(':');
      if (colon < 0) { Serial.println("ERR bad token " + tok); return; }
      int i = idxOf(tok.substring(0, colon).toInt());
      float deg = tok.substring(colon + 1).toFloat();
      if (i < 0 || deg < 0 || deg > 180) { Serial.println("ERR bad pin/angle " + tok); return; }
      if (PINS[i] == GRIP_PIN && deg < GRIP_MIN) deg = GRIP_MIN;
      target[i] = deg;
      want[i] = true;
    }
    moveTo(target, want);
    printAngles();
  } else if (cmd == 'V') {
    msPerDeg = constrain(rest.toInt(), 1, 100);
    Serial.printf("OK speed %d ms/deg\n", msPerDeg);
  } else if (cmd == 'D') {
    int only = rest.length() ? idxOf(rest.toInt()) : -1;
    for (int i = 0; i < NUM; i++) {
      if (only >= 0 && i != only) continue;
      servos[i].detach();
      attached[i] = false;
    }
    printAngles();
  } else if (cmd == 'B') {
    trajLen = 0;
    Serial.println("OK cleared");
  } else if (cmd == 'A') {
    // "A <i> <b> <s> <e>" writes slot i (i <= trajLen) and makes it the last one, so a
    // sender whose reply got lost can send the same line again without duplicating it.
    float f[4];
    char extra;
    if (sscanf(rest.c_str(), "%f %f %f %f %c", &f[0], &f[1], &f[2], &f[3], &extra) != 4) {
      Serial.println("ERR bad sample");
      return;
    }
    int idx = (int)f[0];
    if (idx != f[0] || idx < 0 || idx > trajLen) { Serial.println("ERR bad index"); return; }
    if (idx >= TRAJ_MAX) { Serial.println("ERR buffer full"); return; }
    for (int j = 0; j < 3; j++) {
      if (f[j + 1] < 0 || f[j + 1] > 180) { Serial.println("ERR angle out of range"); return; }
    }
    for (int j = 0; j < 3; j++) traj[idx][j] = f[j + 1];
    trajLen = idx + 1;
    Serial.printf("OK %d\n", trajLen);
  } else if (cmd == 'R') {
    int ms = constrain(rest.toInt(), 5, 200);
    if (trajLen == 0) { Serial.println("ERR empty"); return; }
    float target[NUM]; bool want[NUM] = {true, true, true, false};
    for (int j = 0; j < 3; j++) target[j] = traj[0][j];
    target[3] = cur[3];
    moveTo(target, want);
    delay(300);
    uint32_t t0 = millis();
    for (int k = 0; k < trajLen; k++) {
      int32_t wait = (int32_t)(t0 + (uint32_t)k * ms - millis());
      if (wait > 0) delay(wait);  // yields to RTOS; no watchdog risk on long drawings
      for (int j = 0; j < 3; j++) {
        cur[j] = traj[k][j];
        writeServo(j);
      }
    }
    printAngles();
  } else if (cmd == 'P') {
    printAngles();
  } else {
    Serial.println("ERR unknown command");
  }
}

void setup() {
  Serial.begin(115200);
  ESP32PWM::allocateTimer(0);
  ESP32PWM::allocateTimer(1);
  Serial.println("READY arm_serial");
}

void loop() {
  static String buf;
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n' || c == '\r') { handle(buf); buf = ""; }
    else buf += c;
  }
}
