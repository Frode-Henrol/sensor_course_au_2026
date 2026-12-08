#include <Wire.h>
#include <AS726X.h>

const int INDUCTIVE_PIN = 2;
const int TRIG_PIN = 12;
const int ECHO_PIN = 11;
const int ENB_PIN = 5;
const int IN3_PIN = 7;
const int IN4_PIN = 6;

// Provisional bench-test settings; calibrate before gripping objects.
const int OPEN_PWM = 180;
const int CLOSE_PWM = 180;
const unsigned long OPEN_MS = 500;
const unsigned long CLOSE_MS = 500;
const bool REVERSE_DIRECTION = false;

AS726X spectralSensor;
bool spectralReady = false;
bool motorRunning = false;
bool opening = false;
unsigned long motorStarted = 0;
unsigned long motorDuration = 0;
char command[64];
size_t commandLength = 0;
bool overflow = false;

void stopMotor() {
  analogWrite(ENB_PIN, 0);
  digitalWrite(IN3_PIN, LOW);
  digitalWrite(IN4_PIN, LOW);
  motorRunning = false;
}

void serviceMotor() {
  if (motorRunning && millis() - motorStarted >= motorDuration) {
    stopMotor();
    Serial.println(opening ? "OK,GRIPPER_OPEN_DONE" : "OK,GRIPPER_CLOSE_DONE");
  }
}

void startMotor(bool open) {
  opening = open;
  bool forward = open != REVERSE_DIRECTION;
  stopMotor();
  digitalWrite(IN3_PIN, forward ? HIGH : LOW);
  digitalWrite(IN4_PIN, forward ? LOW : HIGH);
  motorDuration = open ? OPEN_MS : CLOSE_MS;
  motorStarted = millis();
  motorRunning = true;
  analogWrite(ENB_PIN, open ? OPEN_PWM : CLOSE_PWM);
  Serial.println(open ? "ACK,GRIPPER_OPEN" : "ACK,GRIPPER_CLOSE");
}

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

void readInductive() {
  Serial.print("INDUCTIVE,");
  Serial.println(digitalRead(INDUCTIVE_PIN) == LOW ? 1 : 0);
}

void readNir() {
  if (!spectralReady) {
    spectralReady = spectralSensor.begin(Wire1);
  }
  if (!spectralReady) { Serial.println("ERROR,SPECTRAL_NOT_CONNECTED"); return; }
  uint8_t version = spectralSensor.getVersion();
  float v[6];
  if (version == SENSORTYPE_AS7262) {
    spectralSensor.takeMeasurements();
    v[0] = spectralSensor.getCalibratedViolet();
    v[1] = spectralSensor.getCalibratedBlue();
    v[2] = spectralSensor.getCalibratedGreen();
    v[3] = spectralSensor.getCalibratedYellow();
    v[4] = spectralSensor.getCalibratedOrange();
    v[5] = spectralSensor.getCalibratedRed();
    Serial.print("NIR,AS7262");
  } else if (version == SENSORTYPE_AS7263) {
    spectralSensor.takeMeasurements();
    v[0] = spectralSensor.getCalibratedR();
    v[1] = spectralSensor.getCalibratedS();
    v[2] = spectralSensor.getCalibratedT();
    v[3] = spectralSensor.getCalibratedU();
    v[4] = spectralSensor.getCalibratedV();
    v[5] = spectralSensor.getCalibratedW();
    Serial.print("NIR,AS7263");
  } else { Serial.println("ERROR,SPECTRAL_UNKNOWN_MODEL"); return; }
  for (int i = 0; i < 6; ++i) { Serial.print(','); Serial.print(v[i], 3); }
  Serial.println();
}

void handleCommand(const char* cmd) {
  if (!strcmp(cmd, "MOTOR_STOP")) {
    stopMotor(); Serial.println("OK,MOTOR_STOP");
  } else if (!strcmp(cmd, "PING")) {
    Serial.println("PONG");
  } else if (!strcmp(cmd, "STATUS")) {
    Serial.print("STATUS,SPECTRAL="); Serial.print(spectralReady ? "READY" : "NOT_READY");
    Serial.print(",MOTOR="); Serial.println(motorRunning ? "RUNNING" : "STOPPED");
  } else if (motorRunning) {
    Serial.println("ERROR,MOTOR_BUSY");
  } else if (!strcmp(cmd, "READ_ULTRASONIC")) {
    readUltrasonic();
  } else if (!strcmp(cmd, "READ_NIR")) {
    readNir();
  } else if (!strcmp(cmd, "READ_INDUCTIVE")) {
    readInductive();
  } else if (!strcmp(cmd, "READ_ALL")) {
    readUltrasonic(); readNir(); readInductive(); Serial.println("END,READ_ALL");
  } else if (!strcmp(cmd, "GRIPPER_OPEN")) {
    startMotor(true);
  } else if (!strcmp(cmd, "GRIPPER_CLOSE")) {
    startMotor(false);
  } else {
    Serial.println("ERROR,UNKNOWN_COMMAND");
  }
}

void setup() {
  pinMode(ENB_PIN, OUTPUT);
  digitalWrite(ENB_PIN, LOW);
  pinMode(IN3_PIN, OUTPUT);
  pinMode(IN4_PIN, OUTPUT);
  stopMotor();
  pinMode(INDUCTIVE_PIN, INPUT_PULLUP);
  pinMode(TRIG_PIN, OUTPUT);
  pinMode(ECHO_PIN, INPUT);
  digitalWrite(TRIG_PIN, LOW);
  Serial.begin(115200);
  while (!Serial && millis() < 3000) {}
  Wire1.begin();
  delay(1500);
  for (int attempt = 0; attempt < 5; attempt++) {
    spectralReady = spectralSensor.begin(Wire1);
    if (spectralReady) break;
    delay(500);
  }
  Serial.println("READY,BIN_PICKING");
}

void loop() {
  serviceMotor();
  while (Serial.available()) {
    serviceMotor();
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
