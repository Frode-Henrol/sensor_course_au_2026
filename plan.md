# Project plan: material sorting with three sensors

Goal: detect whether an object is plastic. Metal is ruled out by a separate inductive sensor, so the hard case is plastic vs. other non-metals (paper, cardboard, wood, glass, textiles).

The course deliverable is a PowerPoint presentation, due **one week before the final exam**. It must meet the course's design and test requirements (at least three sensor types, static and dynamic characteristics, **sensor fusion**) and the presentation requirements **for each sensor**. Both are listed at the end of this document; the source is `course project discription and assignment- 2026 updated - Copy (1).pptx`. The detailed AS7263 experiments (1–3) are in `Sensor2026 experiments.pdf`.

| Sensor | Role | Status |
|---|---|---|
| Inductive sensor | Detect metal | Arduino sketch in `arduino_scripts/metalsensor/`; no data yet |
| AS7263 NIR spectral sensor (SparkFun AS726X board) | Detect plastic vs. non-plastic | Material data analysed; gain and integration-time tests done (see below) |
| Third sensor | **TBD** (the course asks for at least three sensor types) | Nothing in this repo yet |

---

## AS7263 spectral sensor: status per requirement

### 1. Measurement setup and steps
**Have**
- Signal chain: AS7263 (I²C) → Arduino → USB serial (115200 baud) → [serial_reader.py](python_scripts/serial_reader.py) → CSV in `data/` → analysis scripts.
- Sensor: 6 channels, R 610 / S 680 / T 730 / U 760 / V 810 / W 860 nm, each 20 nm wide. Lit by the onboard 5700 K white LED.
- Procedure: the reader asks for the material name and the number of measurements. One reading per second, 50 readings per object, sensor touching the object. Ctrl+C during a fixed-length series cancels it and saves nothing.
- Material survey: 46 objects with data in `data/prop_scans/` (42 from 19 Nov, 4 from 25 Nov; 2 further recordings were empty: the iPhone 16 Pro screen and a bottle lying down that only gave "Measurement failed").
- Current sketch: [ax_sensor_led_on_every_2nd.ino](arduino_scripts/ax_sensor_led_on_every_2nd/ax_sensor_led_on_every_2nd.ino). Settings at the top: gain (default 3 = 64×), integration (default 50 = 140 ms), bulb current 12.5 mA, one-shot mode, one reading per second, LED alternating ON/OFF or always ON. Prints `pair_id,led,time_ms,R,S,T,U,V,W,temp_C` with calibrated values.

**Missing**
- [ ] Photos of the setup (sensor, Arduino, skirt, how the object is placed).
- [ ] Block diagram of the signal chain.
- [x] ~~The current Arduino sketch is not in the repo.~~ Added.
- [ ] Note which gain and integration setting the 19 Nov material recordings used (they were made before the gain/integration tests).
- [ ] A written step-by-step procedure for the slides.

### 2. Calibration
**Have**
- Factory channel calibration on the chip (the sketch reads "calibrated" values). Datasheet sensitivity: typically 35 counts/(µW/cm²) per channel under incandescent light.
- **White reference:** white printer paper (`paper_white`). Every spectrum is divided by it, which cancels the LED's spectrum and the channel sensitivities.
- **Dark reference:** bulb-OFF readings. 19 Nov: 2.3 counts on R, 1.0 on S and 0 on T–W. 25 Nov gain and integration tests: 0.000 on every channel at every setting (two single readings of 1.05 on S, one resolution step). Negligible next to the signal.

**Missing**
- [ ] Explain that paper is only an approximate white reference (a PTFE reflectance standard would be better), and that the reference must be re-measured each session.
- [ ] Optional: convert counts to irradiance (µW/cm²) with the datasheet sensitivity, if the slides need physical units.

### 3. Characteristics (static and dynamic) and measurement errors
Course text: *"analyze the characteristics (static and dynamic) of each sensing system: resolution, sensitivity, bandwidth, accuracy (error), etc."*

**Static characteristics**

| Characteristic | AS7263 value / evidence | Status |
|---|---|---|
| Range (span) | Wavelength: 610–860 nm (6 channels). Amplitude: 16-bit converter. Highest reading R ≈ 48,200 counts (white paper, 64× / 560 ms, Experiment 2), still linear, so **no saturation** at any setting we use | Have |
| Resolution: spectral | 6 separate channels, each 20 nm wide, with gaps between them. Not a continuous spectrum | Have (datasheet) |
| Resolution: amplitude | Smallest step about 0.8–1.1 counts **at every gain**, so more signal gives finer relative resolution. Fine for bright objects (<0.01%), coarse for dark ones: black phone cover 28 steps (≈4%), black strap fabric 8 steps (≈12%). At gain 1× all 50 readings of white paper were identical (T, U only 6–9 counts) | Have |
| Sensitivity | Datasheet: typically 35 counts/(µW/cm²) per channel. Measured at 16×, bulb 12.5 mA (white paper assumed): R 22.8, S 4.4, V 1.5, W 1.2, T 0.96, U 0.71 counts per ms of integration. With the 5700 K LED, the near-infrared channels (T–W) get only about 5% of R's signal | Have |
| Gain accuracy | Real gain steps differ from nominal: 3.7× → 16× is +4.1%, 16× → 64× is −6.9% (×3.72 instead of ×4). Same on all channels. Measurements taken at different gains need a measured correction factor | Have ([gain_test.png](figures/gain_test.png)) |
| Linearity | Counts proportional to integration time (28–560 ms) on all channels: within ±1%, worst 1.2% (T at 28 ms), R² ≥ 0.999997, offset ≈ 0 (16×, Experiment 1). At 64× (Experiment 2 recordings): counts per ms constant within ±0.25% on all channels over 28–560 ms. Supports dividing by the white reference | Have ([integration_test.png](figures/integration_test.png)). Linearity across reflectance (grey cards) not tested |
| Offset (zero) | Dark readings: 2.3 counts on R, 1.0 on S, 0 on T–W (19 Nov); 0.000 on all channels (25 Nov). Datasheet: max 5 counts (gain 64, 25 °C) | Have |
| Precision (repeatability) | The 50 readings of one object vary by less than 1.3% for 39 of 42 objects. Exceptions: clear glass on black (11.8%), printed cardboard (5.4%), white pillow (2.4%) | Have |
| Accuracy | Wavelength ±5 nm (datasheet). White paper is only an approximate reference (PTFE would be better). Main errors are repeatable offsets from distance, angle and temperature (below) | Partly |
| Interfering inputs | **Distance:** 53 mm gave a 10× darker reading and a completely different shape. **Angle:** datasheet ±20° angle of incidence. **Room light:** see offset. **Temperature:** reported in whole °C only | Distance: one data point. Angle, temperature: not tested |
| Selectivity | Responds to surface colour, coating and shine, not to the material being plastic (see Results) | Have; this is the key limitation |

**Dynamic characteristics**

| Characteristic | AS7263 value / evidence | Status |
|---|---|---|
| Sampling interval | 1 reading per second (1000 ms between readings, from the Arduino timestamps) | Have |
| Conversion time | Integration time = setting × 2.8 ms (max 255 × 2.8 = 714 ms); sketch default 50 = 140 ms. Trade-off measured: at 28 ms the T channel gets ~27 counts (~3% per step), at 560 ms ~540 counts (~0.2% per step), but 560 ms doesn't fit the 1 s interval (see acquisition time) | Have |
| Conversion time, measured (one reading) | Experiment 2A, 27 Nov (C1–C5: white paper, 64×, settings 10 / 25 / 50 / 100 / 200 = 28–560 ms, ~20 ON + 20 OFF each). LED OFF / ON: 107 / 116, 193 / 202, **327 / 336**, 613 / 622, 1164 / 1173 ms. Fit: **conversion = 1.99 × integration time + 52 ms** (LED ON +9 ms for switching the LED), largest residual 4 ms. The slope of 2 confirms the six channels are converted in two integration cycles. Identical in every reading (SD 0), except setting 25, which alternates between two values 11 ms apart | Have ([experiment_2.ipynb](python_scripts/experiment_2_dynamic/experiment_2.ipynb)) |
| Read-out time | Reading the six values and the temperature over I²C after each conversion: **≈ 180 ms**, from setting 200, where the readings overran the schedule (interval 1348 ms = 1168 ms conversion + 180 ms read-out). So the longest integration that fits the 1 s schedule is ≈ 380 ms (setting ≈ 136) | Have |
| Step response / carry-over | The alternating LED is an ON→OFF step at every reading pair. The OFF reading straight after an ON reading is 0.000 at 28 and 70 ms and at most 2.3 counts at 560 ms (1–2 resolution steps, growing with integration time, so dark signal rather than carry-over). The step completes within one reading; **rise and fall times can't be resolved** at this sampling rate, upper bound = conversion time | Have |
| Bandwidth | At 1 reading/s the sensor can follow changes slower than about 2 s (Nyquist limit 0.5 Hz). Back to back, a reading takes 336 + 180 = 516 ms, i.e. 1.9 readings/s (Nyquist ≈ 1 Hz). The 140 ms integration time acts as a moving-average filter with its −3 dB point at 0.443 / 0.14 s ≈ 3.2 Hz, so the sampling rate is the actual limit | Have (calculated from measured times; not measured directly, see Test scope) |
| Response time | One-shot readings start a fresh integration, so nothing carries over from the previous object; the response time is conversion time + the wait until the next reading starts. Calculated from the measured 336 ms (Experiment 2B), best / mean / worst: **alternating LED (current) 0.34 / 1.34 / 2.34 s**, LED always on 0.34 / 0.84 / 1.34 s, **one-shot triggered on arrival 0.34 s** | Have (calculated from measured conversion time) |
| Short-term drift (within a 50 s series) | Median change from the first 5 to the last 5 readings: +0.04%; typical 0.7%. Larger only for objects that probably shifted: printed cardboard −4.9%, white pillow −3.0%, clear glass on black +10.3% | Have |
| Warm-up drift (from cold start) | An early recording (since deleted) rose about 8% over 20 readings | **Not tested properly** |
| Throughput (sorter) | 50 readings = 50 s per object, too slow for a sorting robot. Readings repeat within about 1%, so 2–3 readings (2–3 s) should be enough | Have (calculated) |

**Missing tests**
- [x] **Linearity:** done 25 Nov (b-files, gain 16×, settings 10 / 25 / 50 / 100 / 200). Linear within 1.2%.
- [x] **Gain steps:** done 25 Nov (a-files, gain 1× / 3.7× / 16× / 64×, setting 50).
- [x] **Conversion time at settings 10, 25, 50, 100, 200 (Experiment 2A, C1–C5):** done 27 Nov, `data/experiment 2/acq_3_*`. Five points are enough for a linear fit, so not every setting was needed. Also gave the read-out time, the step/carry-over check, linearity at 64× and a saturation check.
- [x] **Response time (Experiment 2B):** calculated from the measured acquisition time; no swap experiment needed, because one-shot readings don't carry over between objects.
- [ ] **Swap demonstration (Experiment 2C):** about 5 swaps of cardboard and PLA, one time plot showing the mixed reading. Optional, for a figure.
- [ ] **Accuracy as classification error (Experiment 3C):** confusion matrix on the validation pieces. **Must do.**
- [ ] **Distance sweep:** white paper (and one plastic) at 0, 5, 10, 20, 30 mm. Optional but recommended.
- [ ] **Warm-up drift:** about 5 minutes of readings on white paper from a cold start. Optional; can run as the start of Experiment 2.
- [ ] One figure for the static characteristics and one for the dynamic ones.
- [x] **Saturation:** covered by Experiment 2 (64× / 560 ms, R ≈ 48,200, still linear).
- ~~Angle test, room light~~: skipped, see Test scope below.

#### Test scope and justification
We were told we don't have to test every characteristic, as long as we can justify the ones we leave out. Deadline for both sensors: the week starting 30 Nov 2026.

**Already measured (present as is):** resolution (spectral and amplitude), sensitivity, linearity in integration time, gain error, offset, repeatability, short-term drift.

**Experiment 2 done (27 Nov):** conversion time and read-out time are our measured dynamic characteristics, and the LED ON/OFF pairs give the step response (complete within one reading, no carry-over). Response time and bandwidth are calculated from these instead of being measured by swapping objects, since one-shot readings have no memory of the previous object.

**Testing this week:** classification accuracy and, if time allows, the distance sweep and warm-up drift (see checklist above). Distance is the largest error source we know of (53 mm gave a 10× darker reading) but we have only one data point.

**Left out, with reasons.** Each item is either not relevant to the sorting task, already controlled by the setup, or needs equipment we don't have.

| Characteristic | Why it is not tested |
|---|---|
| Bandwidth (measured) | The sensor integrates and then samples, so it has no continuous frequency response to measure, and a sinusoidally varying reflectance can't be produced without special equipment. We give the calculated value instead: Nyquist limit 0.5 Hz at 1 reading/s; the 140 ms integration acts as a moving-average filter with −3 dB at ≈ 3.2 Hz. Objects stand still during a measurement, so response time matters more for the sorter. |
| Absolute accuracy (µW/cm², wavelength) | Needs a calibrated light source or monochromator. Dividing by the white reference cancels these errors, and the sorter only uses relative reflectance. Datasheet: wavelength ±5 nm. |
| Angle | The holder and skirt fix the angle. Datasheet: ±20° angle of incidence. |
| Room light | The skirt blocks it; bulb-OFF readings of ≈ 0 counts show no measurable stray light. |
| Temperature | The sensor reports only whole °C, sessions are short, and a controlled test needs a climate chamber. We handle it by warming up the sensor before measuring (cold-start drift ≈ 8%). |
| Hysteresis | A photodiode has no mechanism that causes hysteresis. (The inductive sensor does; measure it there.) |
| Linearity across reflectance | No grey-standard cards. Linearity in integration time combined with an offset of ≈ 0 supports it indirectly. |

**Same analysis for the other sensors.** Typical datasheet parameters for an inductive proximity sensor are rated sensing distance, hysteresis, switching frequency, repeat accuracy and correction factors for different metals. Measure at least the sensing distance for a few of our metal objects.

### 4. Signal conditioning (with calculations)
**Have**
- On-chip: 16-bit conversion with adjustable gain (1×, 3.7×, 16×, 64×) and integration time (integration time = setting × 2.8 ms), then factory calibration.
- Our processing in [analyze_materials.py](python_scripts/material_survey/analyze_materials.py), per object:
  1. Average the 50 readings.
  2. Dark correction: `sample − dark` (when bulb-OFF readings exist).
  3. Relative reflectance: `rel = sample / white_paper`.
  4. Brightness: `b = exp(mean(log rel))`. Spectral shape: `log rel − mean(log rel)`.
  5. Deviation from paper-like shape: `d = std(shape)`.

- Choosing settings: signal ∝ gain × integration time. Integration time scales exactly; gain steps are off by up to 7%. So adjust signal level with integration time, and keep the gain fixed within a measurement series. Gain 16× covers integration 28–560 ms without saturation; 1× and 3.7× are too coarse.

**Missing**
- [x] ~~The gain and integration-time values the current sketch uses.~~ In the sketch: default 64×, setting 50 (140 ms).
- [ ] A worked example on one object, from raw counts to `d`, for the slide.

### 5. Comparison between sensors, with explanation
**Have (AS7263 side)**
- The spectral sensor responds to surface appearance (colour, coating, shine), not to the material itself. Plastics' distinctive absorption bands lie beyond 860 nm (industrial sorters use about 900–1700 nm).
- The inductive sensor works by eddy currents, so it only responds to conductive materials (metal).

**Missing**
- [ ] Decide on the third sensor.
- [ ] Measure the **same objects** with all three sensors, so the results can be compared directly.
- [ ] A comparison table or figure: which sensor gets which material right, and why.

### 6. Figures, photos and videos
**Have**
- [figures/flatness_map.png](figures/flatness_map.png): brightness vs. deviation from paper-like shape, all objects.
- [figures/spectral_shapes.png](figures/spectral_shapes.png): spectral shape per material group.
- [figures/gain_test.png](figures/gain_test.png): signal vs. gain, and real vs. nominal gain steps.
- [figures/integration_test.png](figures/integration_test.png): counts vs. integration time, and deviation from a straight line.
- [plot_data.py](python_scripts/plot_data.py): time plot of any recording with toggleable channels.
- [presentation/test_plan.pptx](presentation/test_plan.pptx): two-slide test plan (skirt test and characteristic tests).

**Missing**
- [ ] Setup photos and a short video of a measurement.
- [ ] Block diagram (requirement 1) and error figure (requirement 3).

---

## Sensor fusion (course design requirement 4)
Course text: *"employ sensor fusion technology to finalize the measurement, and investigate whether combining information from different sensing modalities can improve the measurement compared with using a single sensor."*

**Status: not planned yet. `Sensor2026 experiments.pdf` covers the AS7263 alone, and the inductive sensor alone.**

**Proposed approach: decision-level fusion.** Each sensor answers the part it's good at, and fixed rules combine them:

```
inductive says metal?                  → METAL
AS7263 reading invalid (too dark, unstable)? → re-measure
AS7263 above threshold?                → BROWN CARDBOARD
otherwise                              → BLACK PLA
(third sensor: add where the first two are weak)
```

**Proposed fusion experiment (Experiment 4)**
- [ ] One test set measured by **all sensors at the same station**: brown cardboard, black PLA and metal objects. Include a few cases that fool one sensor, for example black-painted metal, aluminium foil on cardboard, and a dark cardboard.
- [ ] Classify every object four ways: AS7263 alone, inductive alone, third sensor alone, and fused.
- [ ] Compare accuracy with a confusion matrix for each approach. Expected: fused beats any single sensor, because the sensors cover each other's blind spots (the AS7263 can't see metal; the inductive sensor can't tell cardboard from plastic).
- [ ] Use independent samples: different pieces and positions, random order, as in Experiment 3C.

## AS7263 results so far

| Group | Objects | Called "plastic" by the flatness rule (d > 0.10) |
|---|---|---|
| Plastic | 16 | 13 (missed: the matte packing foam, the white plastic disc and the grey trash can) |
| Matte paper / wood | 6 | 0 |
| Shiny or printed cardboard | 3 | 3 |
| Glass | 3 | 3 |
| Textile (fibre unknown) | 5 | 2 (the coloured ones) |
| Metal | 4 | 3 |

- Plain, matte, uncoloured surfaces have a spectrum like white paper whatever they are made of. Colour, print and shine change it. So the sensor measures **surface appearance, not plastic**.
- Trained classifiers (logistic regression, nearest neighbours), tested by leaving one object out at a time, get 17 and 18 of 28 right. Always answering "plastic" gets 16 of 28.
- The 25 Nov scans confirm the prediction: matte white and grey plastic (white disc, trash can) read paper-like. A second white-paper scan (25 Nov) matches the 19 Nov reference within 2% in shape.
- Using only the near-infrared channels (T–W) to reduce colour effects gives the same picture.
- **What the sensor can do:** repeatable measurements, checking that an object is placed correctly (brightness, stability), and telling plain matte paper/cardboard/wood apart from coloured, coated or shiny surfaces. A spectrum that differs from paper rules out plain paper/wood; the reverse does not hold.

## Gain and integration-time tests (25 Nov)
Bulb current 12.5 mA, 50 ON + 50 OFF readings per setting. Target assumed to be white paper with the skirt on. **Confirm and correct here if not.** Figures: [gain_test.png](figures/gain_test.png), [integration_test.png](figures/integration_test.png) (made by [experiment_1.ipynb](python_scripts/experiment_1_settings/experiment_1.ipynb), which also has the noise, CV, offset, SNR and timing tables).

| Test | Files | Main result |
|---|---|---|
| Gain | `a1_0_50` … `a4_3_50` (gain 1× / 3.7× / 16× / 64×, setting 50 = 140 ms) | All channels scale together, so gain doesn't change the spectral shape. Real steps: 3.7× → 16× is +4.1%, 16× → 64× is −6.9% vs. nominal. 1× too coarse to use |
| Integration time | `b1_2_10` … `b5_2_200` (gain 16×, 28 / 70 / 140 / 280 / 560 ms) | Counts proportional to integration time within ±1% (worst 1.2%), R² ≥ 0.999997. No saturation |
| Session repeatability | b3 vs. a3 (both 16×, 140 ms, ~25 min apart) | Within 1% on all channels |

- **One line for the slides:** the response is linear and predictable in integration time, while the gain settings are only approximate and need calibrating if we switch between them.
- File names were checked against the data: every file's signal level matches its setting. The material column in `b2_2_25` and `a1_0_50` was corrected after renaming.

## Open questions
- [ ] Which is the third sensor? Needed for the "at least three types" requirement and for the fusion experiment.
- [ ] Plan the sensor fusion experiment (see above) and add it to `Sensor2026 experiments.pdf`.
- [ ] Check the material labels in `LABELS` in [analyze_materials.py](python_scripts/material_survey/analyze_materials.py), especially the textiles, the packing foam, the shiny cardboard and the light wood floor (real wood or laminate?).
- [ ] Optional test: a halogen bulb instead of the onboard LED on about 6 objects, to see whether more near-infrared light changes the result.

## Repo overview
| Path | Purpose |
|---|---|
| [python_scripts/serial_reader.py](python_scripts/serial_reader.py) | Records measurements to `data/` (move them into the experiment's data folder afterwards). `--from-raw` rebuilds a CSV from a raw log |
| [python_scripts/plot_data.py](python_scripts/plot_data.py) | Plots one recording over time (default: newest CSV anywhere under `data/`) |
| [python_scripts/common.py](python_scripts/common.py) | Shared helpers for the notebooks: loading, ON−OFF correction, noise/CV/offset/SNR, timing |
| [python_scripts/material_survey/](python_scripts/material_survey/) | `material_survey.ipynb` + `analyze_materials.py` · data: `data/prop_scans/` |
| [python_scripts/experiment_1_settings/](python_scripts/experiment_1_settings/) | `experiment_1.ipynb`: gain and integration plots, characteristics tables · data: `data/experiment 1/` |
| [python_scripts/experiment_2_dynamic/](python_scripts/experiment_2_dynamic/) | `experiment_2.ipynb`: 2A acquisition time per integration setting, 2B calculated response time, 2C optional swap plot · data: `data/experiment 2/` (`acq_<gain>_<setting>_…`, `swap_…`) |
| [python_scripts/experiment_3_classification/](python_scripts/experiment_3_classification/) | `experiment_3.ipynb`: spectra, separation (d′), threshold, validation · data: `data/experiment 3/` (+ `validation/`) |
| [python_scripts/archive/](python_scripts/archive/) | Obsolete early scripts |
| `data/` | Recordings (ignored by git), one folder per experiment |
| `arduino_scripts/` | Current AS7263 sketch (`ax_sensor_led_on_every_2nd`), old sketch, inductive sensor sketch (`metalsensor`) |
| `presentation/` | Test plan slides |

Notebooks: open them in VS Code and pick a Python kernel; both conda's Python and Python 3.12 have the needed packages. Each notebook runs top to bottom; `SAVE_FIGURES = True` also writes its figures to `figures/`.

## Course requirements
Source: `course project discription and assignment- 2026 updated - Copy (1).pptx` (Xuping Zhang). Our sorter is a robotics-course project, so the design and test requirements of the listed projects apply.

**Design and test requirements**
1. Select appropriate sensors.
2. Use different sensors to set up a sensing system; at least three types.
3. Analyse the characteristics (static and dynamic) of each sensing system: resolution, sensitivity, bandwidth, accuracy (error), etc.
4. Use sensor fusion to finalise the measurement, and investigate whether combining sensors improves the result compared with a single sensor.

**Presentation requirements (for each sensor)** — the course slide's item about "displacements at the end of the beam" is an error in the template and is ignored.
1. Measurement setup and steps, with pictures, schematics or block diagrams.
2. Calibration procedure (if needed).
3. Analysis of the measurement errors.
4. Signal conditioning, with calculations (if necessary).
5. Comparison between the sensors, with theoretical or experimental explanation of the differences.
6. Good videos, photos, schematics and figures of the setup and testing.

**Deadline:** one week before the final exam.
