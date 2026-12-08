// Ultrasonic-only sketch for calibrating the bin picker's distance sensor.
//
// Same pins, timing, distance formula and serial protocol as BinPickingArduino_v2,
// so a reading taken here matches what the bin picker reports. No libraries needed.
//
// Serial: 115200 baud, one command per line (newline-terminated):
//   PING             -> PONG
//   READ_ULTRASONIC  -> ULTRASONIC,<distance in mm>   or   ERROR,ULTRASONIC_OUT_OF_RANGE
// Use python_scripts/ultrasonic_calibration/measure_ultrasonic.py to take readings.

const int TRIG_PIN = 12;
const int ECHO_PIN = 11;

// Gripper motor driver pins from BinPickingArduino_v2: held LOW so the motor stays off
// if it is still wired up.
const int ENB_PIN = 5;
const int IN3_PIN = 7;
const int IN4_PIN = 6;

char command[64];
size_t commandLength = 0;
bool overflow = false;

// Identical to readUltrasonic() in BinPickingArduino_v2.
void readUltrasonic() {
  digitalWrite(TRIG_PIN, LOW);
  delayMicroseconds(2);
  digitalWrite(TRIG_PIN, HIGH);
  delayMicroseconds(10);
  digitalWrite(TRIG_PIN, LOW);
  unsigned long duration = pulseIn(ECHO_PIN, HIGH, 30000);
  if (!duration) { Serial.println("ERROR,ULTRASONIC_OUT_OF_RANGE"); return; }
  Serial.print("ULTRASONIC,");
  Serial.println(duration * 0.343f / 2.0f, 2);
}

void handleCommand(const char* cmd) {
  if (!strcmp(cmd, "PING")) {
    Serial.println("PONG");
  } else if (!strcmp(cmd, "READ_ULTRASONIC")) {
    readUltrasonic();
  } else {
    Serial.println("ERROR,UNKNOWN_COMMAND");
  }
}

void setup() {
  pinMode(ENB_PIN, OUTPUT);
  pinMode(IN3_PIN, OUTPUT);
  pinMode(IN4_PIN, OUTPUT);
  digitalWrite(ENB_PIN, LOW);
  digitalWrite(IN3_PIN, LOW);
  digitalWrite(IN4_PIN, LOW);
  pinMode(TRIG_PIN, OUTPUT);
  pinMode(ECHO_PIN, INPUT);
  digitalWrite(TRIG_PIN, LOW);
  Serial.begin(115200);
  while (!Serial && millis() < 3000) {}
  Serial.println("READY,ULTRASONIC_CALIBRATION");
}

void loop() {
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      if (overflow) Serial.println("ERROR,COMMAND_TOO_LONG");
      else if (commandLength) { command[commandLength] = '\0'; handleCommand(command); }
      commandLength = 0;
      overflow = false;
    } else if (!overflow) {
      if (commandLength < sizeof(command) - 1) command[commandLength++] = c;
      else overflow = true;
    }
  }
}
