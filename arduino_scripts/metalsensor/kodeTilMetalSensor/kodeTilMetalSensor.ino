const int sensorPin = 2; // Sort ledning tilsluttet Pin 2 via 1k ohm modstand

void setup() {
  // Start den serielle kommunikation ved 115200 baud for hurtig opdatering
  Serial.begin(115200);
  pinMode(sensorPin, INPUT_PULLUP);
}

void loop() {
  int sensorState = digitalRead(sensorPin);

  // Udskriv til Serial Plotter & Monitor
  // High (1) = Intet metal, Low (0) = Metal detekteret
  Serial.print("Sensor_Signal:");
  Serial.println(sensorState);

  // Lille forsinkelse for at gøre signalet stabilt og læsbart (100 Hz opdatering)
  delay(10);
}