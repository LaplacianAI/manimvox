# Facts: why rockets drop their stages

One flight throughout: Apollo 11's Saturn V (AS-506). NASA's tables are in pounds; kilograms are converted here (1 lb = 0.45359237 kg).

## Sources

- **[W]** NASA SP-4029, *Apollo by the Numbers*, [Ground Ignition Weights](https://www.nasa.gov/wp-content/uploads/static/history/SP-4029/Apollo_18-19_Ground_Ignition_Weights.htm), Apollo 11 column
- **[P]** SP-4029, [Launch Vehicle Propellant Usage](https://www.nasa.gov/wp-content/uploads/static/history/SP-4029/Apollo_18-23b_Launch_Vehicle_Propellant_Use.htm), Apollo 11
- **[A]** SP-4029, [Ascent Data](https://www.nasa.gov/wp-content/uploads/static/history/SP-4029/Apollo_18-20_Ascent_Data.htm), Apollo 11
- **[I]** SP-4029, [Saturn Stage Earth Impact](https://www.nasa.gov/wp-content/uploads/static/history/SP-4029/Apollo_18-22_Saturn_Stage_Earth_Impact.htm), Apollo 11 (theoretical impacts)
- **[C]** NASA SP-4012 vol. III, [Table 1-24, Saturn V Characteristics](https://www.nasa.gov/wp-content/uploads/static/history/SP-4012/vol3/table1.24.htm)
- **[R]** NASA Glenn, [Ideal Rocket Equation](https://www1.grc.nasa.gov/beginners-guide-to-aeronautics/ideal-rocket-equation)
- **[D]** Dresia et al., 2020, [Multidisciplinary Design Optimization of Reusable Launch Vehicles](https://arxiv.org/abs/2009.01664), section 3.1 and table 3

## The rocket on the pad

- [SOURCE] Total vehicle at ground ignition: 6,477,875 lb = 2,938 t. — W
- [SOURCE] Propellant: S-IC 4,730,675 lb, S-II 977,166 lb, S-IVB 236,105 lb (192,497 + 43,608); together 5,943,946 lb, **91.8%** of the vehicle. The spacecraft's own propellant is not counted. — W, P
- [SOURCE] Payload capacity to a 195 km Earth orbit: 129,248 kg, **4.4%** of 2,938 t: "less than a twentieth". — C, W
- [SOURCE] Heights 42.1, 24.9 and 17.9 m for the three stages, 111 m in all; diameters 10.1, 10.1 and 6.6 m; engines 5, 5 and 1. The model is built to these. — C

## The first stage

- [SOURCE] Burn ends 161.63 s after range zero: 2 minutes 42 seconds. — P
- [SOURCE] Propellant used: 4,660,140 lb = 2,114 t, 72% of the vehicle's weight. — P, W
- [SOURCE] Dry weight 287,531 lb = 130 t. — W
- [SOURCE] What flies on after it is dropped, with its interstage: 1,442,750 lb = 654 t, **22%** of the weight at ignition: "less than a quarter". Worked out from W and P.
- [SOURCE] It coasts on to 62.1 nautical miles = 115 km, then falls 357.1 nautical miles = 661 km down range, in the Atlantic (30.2° N, 74.0° W). — A, I (the impact is theoretical)

## The two flights

- [SOURCE] Change in speed = exhaust speed × ln(mass before / mass after), ignoring gravity and air. — R
- [SOURCE] A reasonable specific impulse for hydrogen and oxygen is about 350 s, an exhaust speed of 3.43 km/s. — R
- [SOURCE] Worked out from W and P with that one exhaust speed for every stage:
  - keep every empty stage: 6,477,875 / 618,818 = 10.5 times lighter → **8.1 km/s**
  - drop each empty stage: 3.56, 3.01 and 2.68 times lighter → **11.5 km/s**
  - With the F-1's and J-2's own figures (263 to 304 s, and 421 s) the two come to 7.7 to 8.2 and 11.9 to 12.4, so the answer does not hang on the 350.
- [SOURCE] A 200 km orbit takes about 9.5 km/s in all, with gravity (1 to 1.5 km/s) and drag (0.1 to 0.15 km/s). — D

## Said on screen

- The rocket is a simplified model built to NASA's dimensions. The fire, the smoke and the fall are simulated for the look, and the drop is shown in seconds, not in real time.
- "On paper" goes with 8.1 and 11.5: one exhaust speed for all stages, without gravity or air.

## Not used

- How much of the propellant is spent lifting propellant: no source found, so it is not said as a number.
- That the first stage "never reaches space": it coasts to 115 km, so it would be wrong.

## Assets

- [EXTERNAL] `research/assets/inside.glb` — research/models/inside.json. Licence: CC0-1.0 (stated in research/models/inside.json). Credit on screen: "Simplified Saturn V, built for this video to NASA's dimensions". Made 2026-12-30, sha256 b057075f1392.
- [EXTERNAL] `research/assets/launch.glb` — research/models/launch.json. Licence: CC0-1.0 (stated in research/models/launch.json). Credit on screen: "Simplified Saturn V, built for this video to NASA's dimensions". Made 2026-12-30, sha256 bcdc9bd9a7fe.
- [EXTERNAL] `research/assets/pad.glb` — research/models/pad.json. Licence: CC0-1.0 (stated in research/models/pad.json). Credit on screen: "Launch pad, simplified, built for this video". Made 2026-12-30, sha256 57c15a3bbeb8.
- [EXTERNAL] `research/assets/first.glb` — research/models/first.json. Licence: CC0-1.0 (stated in research/models/first.json). Credit on screen: "Simplified Saturn V, built for this video to NASA's dimensions". Made 2026-12-30, sha256 11db86cedc03.
- [EXTERNAL] `research/assets/upper.glb` — research/models/upper.json. Licence: CC0-1.0 (stated in research/models/upper.json). Credit on screen: "Simplified Saturn V, built for this video to NASA's dimensions". Made 2026-12-30, sha256 df2f1a7c7295.
- [EXTERNAL] `research/assets/sky.exr` — local:sky.exr. Licence: CC0-1.0 (stated by the agent). Credit on screen: "Sky drawn for this video". Fetched 2026-12-30, sha256 dfa3a4a13014.
- [EXTERNAL] `research/assets/blast.glb` — research/models/blast.json. Licence: CC0-1.0 (stated in research/models/blast.json). Credit on screen: "Launch pad, simplified, built for this video". Made 2026-12-30, sha256 6908e5eacc9e.
