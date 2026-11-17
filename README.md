# sensor_course_au_2026

## Project focus: sorting materials by NIR spectral fingerprint

We use the SparkFun AS726X board with the **AS7263** near-infrared sensor. It has 6 channels: R 610, S 680, T 730, U 760, V 810 and W 860 nm, each about 20 nm wide. The goal is to tell materials such as plastics, fabrics and papers apart from how they reflect near-infrared light.

### 1. Fix the measurement setup (this matters most)

- Keep the sensor at the same distance and angle every time. A simple 3D-printed or cardboard holder works.
- Block out room light and use only the onboard bulb.
- Let the bulb and sensor warm up for a minute first. Temperature changes shift the readings.

### 2. Calibrate each session

- Take a **white reference** (white PTFE or a stack of plain printer paper) and a **dark reference** (sensor covered).
- Convert each reading to reflectance: `(sample − dark) / (white − dark)`. Sessions and days then become comparable.

### 3. Normalize so the shape counts, not the brightness

- Divide each spectrum by its sum, or use channel ratios such as T/R or W/S.
- A thick and a thin sample of the same plastic then look alike, while different plastics look different.

### 4. Collect labelled data

- Use about 5–10 material classes, for example PET, PP, PE, PVC, cotton, polyester, and paper vs. cardboard.
- Take 20+ readings per material, moving the sample slightly between readings.
- Use several different pieces of each material if you can, so the model doesn't just learn one sample.

### 5. Classify

- Start simple: nearest-centroid or kNN on the 6 normalized values.
- Use PCA or LDA plots to show how well the materials separate. That makes a good figure for the report.
- Test on pieces that weren't used for training.

### What to expect

- Black or dark plastics absorb nearly all NIR, so they all look alike. That's a known limit of NIR sorting.
- Clear and thin samples need a consistent background behind them.
- Strong separations to expect: paper and cotton (cellulose) vs. synthetics, and coloured vs. white versions of the same material.
- Some plastics that are hard to tell apart (PE vs. PP) may only be separable at the margin with 6 channels. Industrial NIR sorters use 900–1700 nm, so this is a fair result to discuss rather than a failure.
