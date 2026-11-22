# Project plan: material sorting with three sensors

Goal: detect whether an object is plastic. Metal is ruled out by a separate inductive sensor, so the hard case is plastic vs. other non-metals (paper, cardboard, wood, glass, textiles).

The course deliverable is a PowerPoint presentation that covers seven requirements **for each of our three sensors** (listed at the end of this document).

| Sensor | Role | Status |
|---|---|---|
| Inductive sensor | Detect metal | Nothing in this repo yet |
| AS7263 NIR spectral sensor (SparkFun AS726X board) | Detect plastic vs. non-plastic | Data collected and analysed (see below) |
| Third sensor | **TBD** | Nothing in this repo yet |

---

## AS7263 spectral sensor: status per requirement

### 1. Measurement setup and steps
**Have**
- Signal chain: AS7263 (I²C) → Arduino → USB serial (115200 baud) → [serial_reader.py](python_scripts/serial_reader.py) → CSV in `data/` → analysis scripts.
- Sensor: 6 channels, R 610 / S 680 / T 730 / U 760 / V 810 / W 860 nm, each 20 nm wide. Lit by the onboard 5700 K white LED.
- Procedure: the reader asks for the material name and the number of measurements. One reading per second, 50 readings per object, sensor touching the object. Ctrl+C during a fixed-length series cancels it and saves nothing.
- 44 recordings of 42 different objects (2 were empty: the iPhone 16 Pro screen and a bottle lying down that only gave "Measurement failed").

**Missing**
- [ ] Photos of the setup (sensor, Arduino, how the object is placed).
- [ ] Block diagram of the signal chain.
- [ ] **The current Arduino sketch is not in the repo.** `arduino_scripts/` only has an old version. Copy the version that prints `cycle,ON/OFF,millis,R,S,T,U,V,W,temp`.
- [ ] A written step-by-step procedure for the slides.

### 2. Calibration
**Have**
- Factory channel calibration on the chip (the sketch reads "calibrated" values). Datasheet sensitivity: typically 35 counts/(µW/cm²) per channel under incandescent light.
- **White reference:** white printer paper (`paper_white`). Every spectrum is divided by it, which cancels the LED's spectrum and the channel sensitivities.
- **Dark reference:** bulb-OFF readings, 2.3 counts on R, 1.0 on S and 0 on T–W, so negligible next to the signal.

**Missing**
- [ ] Explain that paper is only an approximate white reference (a PTFE reflectance standard would be better), and that the reference must be re-measured each session.
- [ ] Optional: convert counts to irradiance (µW/cm²) with the datasheet sensitivity, if the slides need physical units.

### 3. Characteristics (static and dynamic) and measurement errors
Course text: *"analyze the characteristics (static and dynamic) of each sensing system: resolution, sensitivity, bandwidth, accuracy (error), etc."*

**Static characteristics**

| Characteristic | AS7263 value / evidence | Status |
|---|---|---|
| Range (span) | Wavelength: 610–860 nm (6 channels). Amplitude: 16-bit converter; our readings span about 7–14,200 counts (lowest on U, highest on R) | Saturation not tested |
| Resolution: spectral | 6 separate channels, each 20 nm wide, with gaps between them. Not a continuous spectrum | Have (datasheet) |
| Resolution: amplitude | Readings move in steps of about 0.8–1.2 counts. Fine for bright objects (<0.01%), coarse for dark ones: black phone cover 28 steps (≈4%), black strap fabric 8 steps (≈12%) | Have |
| Sensitivity | Datasheet: typically 35 counts/(µW/cm²) per channel. Adjustable with gain (1×, 3.7×, 16×, 64×) and integration time. With the 5700 K LED, the near-infrared channels (T–W) get only about 5% of R's signal | Have; our gain setting is in the missing sketch |
| Linearity | Does the reading scale in proportion to the light? | **Not tested** |
| Offset (zero) | Dark readings: 2.3 counts on R, 1.0 on S, 0 on T–W. Datasheet: max 5 counts (gain 64, 25 °C) | Have |
| Precision (repeatability) | The 50 readings of one object vary by less than 1.3% for 39 of 42 objects. Exceptions: clear glass on black (11.8%), printed cardboard (5.4%), white pillow (2.4%) | Have |
| Accuracy | Wavelength ±5 nm (datasheet). White paper is only an approximate reference (PTFE would be better). Main errors are repeatable offsets from distance, angle and temperature (below) | Partly |
| Interfering inputs | **Distance:** 53 mm gave a 10× darker reading and a completely different shape. **Angle:** datasheet ±20° angle of incidence. **Room light:** see offset. **Temperature:** reported in whole °C only | Distance: one data point. Angle, temperature: not tested |
| Selectivity | Responds to surface colour, coating and shine, not to the material being plastic (see Results) | Have; this is the key limitation |

**Dynamic characteristics**

| Characteristic | AS7263 value / evidence | Status |
|---|---|---|
| Sampling interval | 1 reading per second (1000 ms between readings, from the Arduino timestamps) | Have |
| Conversion time | Integration time = setting × 2.8 ms (max 255 × 2.8 = 714 ms). Longer integration gives finer resolution but slower measurement | Setting is in the missing sketch |
| Bandwidth | At 1 reading/s the sensor can follow changes slower than about 2 s (Nyquist limit 0.5 Hz) | Have (calculated) |
| Response time | How many readings until the value is stable after an object is placed | **Not tested** |
| Short-term drift (within a 50 s series) | Median change from the first 5 to the last 5 readings: +0.04%; typical 0.7%. Larger only for objects that probably shifted: printed cardboard −4.9%, white pillow −3.0%, clear glass on black +10.3% | Have |
| Warm-up drift (from cold start) | An early recording (since deleted) rose about 8% over 20 readings | **Not tested properly** |
| Throughput (sorter) | 50 readings = 50 s per object, too slow for a sorting robot. Readings repeat within about 1%, so 2–3 readings (2–3 s) should be enough | Have (calculated) |

**Missing tests**
- [ ] **Linearity:** white paper at several integration times (for example settings 25, 50, 100, 200). The counts should scale in proportion to the setting.
- [ ] **Saturation:** white paper at the highest gain. Check whether R stops increasing.
- [ ] **Distance sweep:** white paper (and one plastic) at 0, 5, 10, 20, 30, 50 mm.
- [ ] **Angle test:** tilt the object 0°, 10°, 20°, 30°.
- [ ] **Warm-up drift:** about 5 minutes of readings on white paper from a cold start.
- [ ] **Response time:** record continuously while placing and removing an object, and count readings until the value is stable.
- [ ] **Room light:** bulb-OFF readings with room light on vs. off.
- [ ] One figure for the static characteristics and one for the dynamic ones.

**Same analysis for the other sensors.** Typical datasheet parameters for an inductive proximity sensor are rated sensing distance, hysteresis, switching frequency, repeat accuracy and correction factors for different metals. Measure at least the sensing distance for a few of our metal objects.

### 4. Signal conditioning (with calculations)
**Have**
- On-chip: 16-bit conversion with adjustable gain (1×, 3.7×, 16×, 64×) and integration time (integration time = setting × 2.8 ms), then factory calibration.
- Our processing in [analyze_materials.py](python_scripts/analyze_materials.py), per object:
  1. Average the 50 readings.
  2. Dark correction: `sample − dark` (when bulb-OFF readings exist).
  3. Relative reflectance: `rel = sample / white_paper`.
  4. Brightness: `b = exp(mean(log rel))`. Spectral shape: `log rel − mean(log rel)`.
  5. Deviation from paper-like shape: `d = std(shape)`.

**Missing**
- [ ] The gain and integration-time values the current sketch uses (needs the sketch, see requirement 1).
- [ ] A worked example on one object, from raw counts to `d`, for the slide.

### 5. Results converted into displacement at the end of the beam
- [ ] **Ask the teacher.** This looks like it comes from the standard bending-beam project and doesn't fit material sorting. Suggested alternative: convert every sensor's output into the same decision (metal / plastic / other) for each object, so the sensors can be compared.

### 6. Comparison between sensors, with explanation
**Have (AS7263 side)**
- The spectral sensor responds to surface appearance (colour, coating, shine), not to the material itself. Plastics' distinctive absorption bands lie beyond 860 nm (industrial sorters use about 900–1700 nm).
- The inductive sensor works by eddy currents, so it only responds to conductive materials (metal).

**Missing**
- [ ] Decide on the third sensor.
- [ ] Measure the **same objects** with all three sensors, so the results can be compared directly.
- [ ] A comparison table or figure: which sensor gets which material right, and why.

### 7. Figures, photos and videos
**Have**
- [figures/flatness_map.png](figures/flatness_map.png): brightness vs. deviation from paper-like shape, all objects.
- [figures/spectral_shapes.png](figures/spectral_shapes.png): spectral shape per material group.
- [plot_data.py](python_scripts/plot_data.py): time plot of any recording with toggleable channels.

**Missing**
- [ ] Setup photos and a short video of a measurement.
- [ ] Block diagram (requirement 1) and error figure (requirement 3).

---

## AS7263 results so far

| Group | Objects | Called "plastic" by the flatness rule (d > 0.10) |
|---|---|---|
| Plastic | 13 | 12 (the matte packing foam is missed) |
| Matte paper / wood | 5 | 0 |
| Shiny or printed cardboard | 3 | 3 |
| Glass | 3 | 3 |
| Textile (fibre unknown) | 5 | 2 (the coloured ones) |
| Metal | 4 | 3 |

- Plain, matte, uncoloured surfaces have a spectrum like white paper whatever they are made of. Colour, print and shine change it. So the sensor measures **surface appearance, not plastic**.
- Trained classifiers (logistic regression, nearest neighbours), tested by leaving one object out at a time, get 15 of 24 right. Always answering "plastic" gets 13 of 24.
- Using only the near-infrared channels (T–W) to reduce colour effects gives the same picture.
- **What the sensor can do:** repeatable measurements, checking that an object is placed correctly (brightness, stability), and telling plain matte paper/cardboard/wood apart from coloured, coated or shiny surfaces. A spectrum that differs from paper rules out plain paper/wood; the reverse does not hold.

## Open questions
- [ ] Does requirement 5 (beam displacement) apply to our project?
- [ ] Which is the third sensor?
- [ ] Check the material labels in `LABELS` in [analyze_materials.py](python_scripts/analyze_materials.py), especially the textiles, the packing foam, the shiny cardboard and the light wood floor (real wood or laminate?).
- [ ] Optional test: a halogen bulb instead of the onboard LED on about 6 objects, to see whether more near-infrared light changes the result.

## Repo overview
| Path | Purpose |
|---|---|
| [python_scripts/serial_reader.py](python_scripts/serial_reader.py) | Records measurements to `data/`. `--from-raw` rebuilds a CSV from a raw log |
| [python_scripts/plot_data.py](python_scripts/plot_data.py) | Plots one recording over time |
| [python_scripts/analyze_materials.py](python_scripts/analyze_materials.py) | Analysis across all objects; writes `figures/` |
| [python_scripts/compare_metal_plastic.py](python_scripts/compare_metal_plastic.py) | Early one-off script. Obsolete: its `metal.csv` / `plastic.csv` no longer exist |
| `data/` | Recordings (ignored by git) |
| `arduino_scripts/` | Arduino sketch (old version; needs updating) |

## The seven presentation requirements (for each sensor)
1. Measurement setup and steps, with pictures, schematics or block diagrams.
2. Calibration procedure (if needed).
3. Analysis of the measurement errors; per the course description: static and dynamic characteristics (resolution, sensitivity, bandwidth, accuracy/error, etc.).
4. Signal conditioning, with calculations (if necessary).
5. Results converted into the displacement at the end of the beam.
6. Comparison between the sensors, with theoretical or experimental explanation of the differences.
7. Good videos, photos, schematics and figures of the setup and testing.
