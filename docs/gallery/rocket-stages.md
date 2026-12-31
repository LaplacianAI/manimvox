---
description: "Why rockets drop their stages: Apollo 11's Saturn V as a budget of kilograms, with a lift-off, a look inside and a falling stage rendered in Blender."
image: assets/rocket-stages-poster.jpg
---

# Why rockets drop their stages

<video controls preload="metadata" width="100%" poster="../../assets/rocket-stages-poster.jpg">
  <source src="https://github.com/LaplacianAI/manimvox/releases/download/gallery/rocket-stages.mp4" type="video/mp4">
  <track kind="subtitles" srclang="en" label="English" src="../../assets/rocket-stages.vtt">
  <a href="https://github.com/LaplacianAI/manimvox/releases/download/gallery/rocket-stages.mp4">Download the video</a>.
</video>

A two-minute explainer for curious adults. A Saturn V weighs nearly three thousand tonnes on the pad, and less than a twentieth of that can reach orbit. The rest is burned, or dropped. Why does a rocket throw so much of itself away?

!!! info "Made by Claude Code with manimvox 0.14.0"
    This video was made by [Claude Code](https://claude.com/claude-code) (Opus 5.6) with manimvox: the brief, three storylines, the facts, the script, the models, the code, drafts and the render. A person chose the topic and the amount of footage, and reviewed the drafts. They sent the lift-off back because its smoke did not look real: it should come from under the rocket, as in film of real launches.

## What it shows

1. **The weight.** The rocket leaves the pad, and becomes a drawing of itself. All but its tip goes dim.
2. **The tanks.** Its skin goes see-through: it is nearly all tanks. Of every hundred kilograms, ninety-two are propellant, and a rocket burns propellant to lift its own propellant.
3. **The drop.** In 2 minutes and 42 seconds the first stage burns 2,100 tonnes and leaves 130 tonnes of empty metal. So the rocket lets go of it.
4. **Two flights.** The same rocket with the same fuel, flown twice. Keeping every empty tank gains 8.1 km/s on paper. Dropping each empty stage gains 11.5. Orbit takes about 9.5.
5. **The answer.** Whatever it keeps, it has to keep lifting.

## Realistic shots, where they help

Three [realistic 3D shots](../shots.md), an experimental feature, are rendered by Blender and timed to the narration. They last 20 seconds together. Everything with a number in it is drawn by Manim.

- **Lift-off** uses simulated smoke. It is given off by small parts that run outward along the ground, the way a launch pad's trench throws the exhaust out on both sides.
- **The look inside** uses the X-ray effect on the rocket's skin, with the tanks modelled underneath.
- **Letting go** uses a simulated fall for the empty stage.

The rocket is a simplified model built to NASA's dimensions, and the video says so on screen. The smoke, the flame and the fall are there for their look and are not measurements.

The 609 frames took 5.2 hours on an Apple M1, 3.9 of them for the lift-off.

## Sources

- NASA SP-4029, *Apollo by the Numbers*, Apollo 11: [ground ignition weights](https://www.nasa.gov/wp-content/uploads/static/history/SP-4029/Apollo_18-19_Ground_Ignition_Weights.htm), [propellant usage](https://www.nasa.gov/wp-content/uploads/static/history/SP-4029/Apollo_18-23b_Launch_Vehicle_Propellant_Use.htm), [ascent data](https://www.nasa.gov/wp-content/uploads/static/history/SP-4029/Apollo_18-20_Ascent_Data.htm) and [stage impacts](https://www.nasa.gov/wp-content/uploads/static/history/SP-4029/Apollo_18-22_Saturn_Stage_Earth_Impact.htm).
- NASA SP-4012, *NASA Historical Data Book*, vol. III: [Saturn V characteristics](https://www.nasa.gov/wp-content/uploads/static/history/SP-4012/vol3/table1.24.htm).
- NASA Glenn, [Ideal Rocket Equation](https://www1.grc.nasa.gov/beginners-guide-to-aeronautics/ideal-rocket-equation).
- Dresia et al., 2020, [Multidisciplinary Design Optimization of Reusable Launch Vehicles](https://arxiv.org/abs/2009.01664) (the speed needed for orbit).

## Source project

The brief, the direction, the facts, the script, the episode, the shots and the scripts that build the models are in [`examples/gallery/rocket-stages`](https://github.com/LaplacianAI/manimvox/tree/main/examples/gallery/rocket-stages).

**Credits:** made by Claude Code with manimvox. Rocket, pad and sky made for this video (CC0). Voice: Kokoro (`af_heart`).
