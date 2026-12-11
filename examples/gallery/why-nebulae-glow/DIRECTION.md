# Direction: Why nebulae glow

Brief: `BRIEF.md`. Facts: `FACTS.md`.

## Three storylines

### A. One atom's round trip (recommended)
Device: follow one hydrogen atom through the whole cycle (whole, stripped, caught, falling, whole again) and let that one atom stand for the sky. Form: one continuous zoom. The camera goes from the nebula to one atom, stays with it through the middle chapters, and comes back out along the same path.
- First 2 seconds: the GPU nebula drifting, with a few stars; the question types itself over it: "Nothing here is burning. So why does it glow?"
- Last shot: the same nebula at the same framing; one red photon leaves an atom at the centre and the view pulls back until the atom is a point in the glow, labelled "656 nm, hydrogen-alpha".

### B. Reading the light
Device: the nebula's light is a clue. Split it and read off what made it. Form: a spectrum strip along the bottom fills one line per chapter (red, then the other Balmer lines, then oxygen, then dust's smooth blue).
- First 2 seconds: the nebula, with a thin slit of its light bending through a prism into an empty strip.
- Last shot: the full strip with every line labelled, under the nebula.

### C. The staircase
Device: energy as a staircase the electron is kicked off and falls down. Form: one staircase on the right from frame 0 to the end; every chapter happens on it. Bold choice: no zoom and no nebula in the middle; the sky returns only at the end.
- First 2 seconds: a bare staircase and one bright dot at the top.
- Last shot: the staircase with each step's colour, and the nebula behind it.

Recommendation: **A**, because the brief's angle is "the whole sky through one atom": the round trip is the cycle itself, and the zoom out pays off the opening question on the same picture.

## Direction (for A)

**Look: a night sky seen through a telescope.** Ground `bg` #07090F with light grain (0.2); ink #E9ECF5, muted #8D96AB. One accent, hydrogen red #E8506A, only on hydrogen-alpha (the 3→2 fall, its photon, its label, and the nebula). Teal #4FD1C5 only for oxygen, blue #6FA8FF only for dust-scattered light, warm white for starlight and ultraviolet shown as violet #9C8CF0. Title 40 pt, body 26, labels 18. `CHROME = ()`.

**Realism (second pass, at the person's request).** The nebula is a raymarched GPU simulation (`shaders/orion.wgsl`) rather than flat clouds: emission, absorption by dust, blue scattering near the stars, and stars with diffraction spikes that dim behind dust. The Trapezium's stars have blooms and spikes. The proton and electron are light sources with blooms, and photons are glowing wave packets. The spectrum uses the real colours of each wavelength, with hydrogen's line shown bright, as a spectrograph shows an emission line. Chapter 5 shows Hubble's real image when the voice names it.

**Motion by role.** Calm: entrances 1.0 s, moves 0.8 s, exits 0.5 s, at most 3 things moving at once. Electrons move on arcs, photons as short wave packets that travel in straight lines. Titles land and hold still.

**Opening shot.** Frame 0 is the GPU nebula (nebula-bg, rendered on the renderer `manimvox gpu status` picks), stars, the Trapezium as four bright points, a small corner note "illustration: drawn by a GPU shader, not a photograph". `intro(card=False)`.

**Ending.** The same nebula and framing; `outro([], ..., answer=..., keep=[nebula])`, then a built end card with the sources.

**Seams.**
1. Opening → "The light from the stars": zoom into the Trapezium.
2. → "One atom": zoom through the gas into one atom (the camera pushes; the atom grows out of a point).
3. → "The fall": a flash as the electron is caught (cause: recombination).
4. → "Why red": the 3→2 photon flies left and the spectrum strip slides in after it (whip in its direction).
5. → "Other colours, and back out": the atom shrinks back to a point and the nebula returns (reverse zoom).
Titles: `blur_in`, `words_in`, `slot`, `accent_word` ("red"), `letters_in`; never the same twice in a row.

**BANNED.**
- a title card; a faded chapter number; a Recap bullet slide; a still end card
- a heading on every scene; three cards in a row; icons in circles
- glow or particles for decoration (the photons and stars mean something; nothing else sparkles)
- calling the shader a photograph, or showing a colour as "what the eye sees" when the source says it is Hubble's image colours
- any number not in FACTS.md (no density, no atom count)
- the Bohr orbits drawn without saying they are a picture (one line: "a simplified picture")
- narration reading the on-screen text word for word
