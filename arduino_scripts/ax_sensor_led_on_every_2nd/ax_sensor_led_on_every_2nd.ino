
#include <Wire.h>
#include "AS726X.h"

AS726X sensor;

// ==========================================
// Measurement settings
// ==========================================

// true  = All measurements with LED ON
// false = Alternate LED ON / OFF
const bool ALWAYS_LED_ON = false;

const byte GAIN = 3;              // 3 = 64x gain 0, 1, 2, 3
const byte MEASUREMENT_MODE = 3;  // One-Shot
const byte INTEGRATION_TIME = 50; // 280 ms for all channels 10, 25, 50, 100, 200

const unsigned long SAMPLE_INTERVAL_MS = 1000;

unsigned long nextSample = 0;
unsigned long sampleNumber = 0;

void setup() {
  Serial.begin(115200);
  Wire1.begin();

  if (!sensor.begin(Wire1, GAIN, MEASUREMENT_MODE)) {
    Serial.println("# Sensor setup failed.");
    while (true) {
      delay(100);
    }
  }

  if (sensor.getVersion() != SENSORTYPE_AS7263) {
    Serial.println("# Expected AS7263 sensor.");
    while (true) {
      delay(100);
    }
  }

  sensor.setIntegrationTime(INTEGRATION_TIME);
  sensor.setBulbCurrent(0); // 12.5 mA
  sensor.disableBulb();

  // CSV header (acq_ms = duration of the measurement call itself)
  Serial.println("pair_id,led,time_ms,R,S,T,U,V,W,temp_C,acq_ms");
}

void loop() {

  // Schedule one measurement every second
  if ((long)(millis() - nextSample) < 0) {
    return;
  }

  unsigned long startTime = millis();
  nextSample = startTime + SAMPLE_INTERVAL_MS;

  // ==========================================
  // Determine LED state
  // ==========================================

  bool ledOn = ALWAYS_LED_ON || (sampleNumber % 2 == 0);

  int result;

  // Time only the measurement itself (LED switching included for ON readings)
  unsigned long acqStart = millis();

  if (ledOn) {
    // LED ON during measurement
    result = sensor.takeMeasurementsWithBulb();
  } else {
    // Measurement with LED OFF
    sensor.disableBulb();
    result = sensor.takeMeasurements();
  }

  unsigned long acquisitionMs = millis() - acqStart;

  if (result != 0) {
    sensor.disableBulb();
    Serial.println("# Measurement failed");
    return;
  }

  // ==========================================
  // CSV output
  // ==========================================

  // Each measurement gets its own ID in LED-only mode.
  // In alternating mode, ON/OFF readings share a pair ID.
  unsigned long pairID = ALWAYS_LED_ON
                             ? sampleNumber
                             : sampleNumber / 2;

  Serial.print(pairID);
  Serial.print(",");

  Serial.print(ledOn ? "ON" : "OFF");
  Serial.print(",");

  Serial.print(millis());
  Serial.print(",");

  // Calibrated NIR spectral readings
  Serial.print(sensor.getCalibratedR(), 3);
  Serial.print(",");
  Serial.print(sensor.getCalibratedS(), 3);
  Serial.print(",");
  Serial.print(sensor.getCalibratedT(), 3);
  Serial.print(",");
  Serial.print(sensor.getCalibratedU(), 3);
  Serial.print(",");
  Serial.print(sensor.getCalibratedV(), 3);
  Serial.print(",");
  Serial.print(sensor.getCalibratedW(), 3);
  Serial.print(",");

  Serial.print(sensor.getTemperature());
  Serial.print(",");

  Serial.println(acquisitionMs);

  sampleNumber++;
}
