---
description: "Why nebulae glow: nothing in the Orion Nebula is burning, so why does it glow? One hydrogen atom's round trip, with a nebula raymarched on the GPU."
image: assets/why-nebulae-glow-poster.jpg
---

# Why nebulae glow

<video controls preload="metadata" width="100%" poster="../../assets/why-nebulae-glow-poster.jpg">
  <source src="https://github.com/LaplacianAI/manimvox/releases/download/gallery/why-nebulae-glow.mp4" type="video/mp4">
  <track kind="subtitles" srclang="en" label="English" src="../../assets/why-nebulae-glow.vtt">
  <a href="https://github.com/LaplacianAI/manimvox/releases/download/gallery/why-nebulae-glow.mp4">Download the video</a>.
</video>

A five-minute explainer for curious adults with no physics background. Nothing in the Orion Nebula is burning, so why does it glow? The video follows one hydrogen atom through a single trip and comes back out to the same nebula it opened on.

!!! info "Made by Claude Code with manimvox 0.10.0"
    This video was made by [Claude Code](https://claude.com/claude-code) (Opus 5.5) with manimvox, following the concept workflow: a brief from the person's answers, three storylines, facts from three sources, the script, the code, drafts and the render.

    The nebula is rendered on the GPU. A WGSL shader raymarches a volume of 3D noise: the Trapezium's ultraviolet carves a hollow and makes hydrogen glow red, and dust lanes absorb the light behind them and scatter blue at their edges. Stars with diffraction spikes dim behind the dust. The push into the Trapezium is rendered, not scaled, so it stays sharp. The frames go through manimvox's experimental GPU runtime on the renderer that `manimvox gpu status` picks (`wgpu:metal#apple-m1` on the M1 it was made on). The episode then plays them, because a GPU layer cannot go into an episode render directly yet. On screen, the nebula is labelled a simulation, not a photograph. Chapter 5 shows Hubble's real image of the Orion Nebula, with its credit.

## What it shows

1. **The light from the stars.** The four young stars of the Trapezium pour out ultraviolet, which carves a hollow in the gas and heats it to about 10,000 K. The gas is mostly hydrogen.
2. **One atom.** A proton and an electron, which can only sit on certain levels. An ultraviolet photon tears the electron away. Near a hot star, most atoms are like this at any moment.
3. **The fall.** A bare proton catches a free electron, which falls down the levels and gives out one photon at each step, in about a hundred-millionth of a second each. Invisible light goes in and visible light comes out: fluorescence.
4. **Why red.** The step from level 3 to level 2 gives red light at 656 nm, hydrogen-alpha, the strongest visible light hydrogen makes. That is why glowing hydrogen looks red.
5. **Other colours, and back out.** In Hubble's image of Orion, green marks oxygen. Blue at a cloud's edge is dust scattering starlight, which is a reflection nebula. Around stars hotter than about 25,000 K, the glowing gas outshines the dust.

## The prompt

*"Create a gallery video showcasing this [0.10.0]."* The person then chose a new topic made with 0.10.0, picked "Why nebulae glow" from three topics Claude proposed, and answered the brief: curious adults, awed, opening on the sky and going down to one atom, about five minutes, the Kokoro voice. They chose storyline A, "one atom's round trip", and approved the outline and the script before any code was written.

## Sources

- OpenStax, *Astronomy 2e*: [5.5 Formation of Spectral Lines](https://openstax.org/books/astronomy-2e/pages/5-5-formation-of-spectral-lines), [20.2 Interstellar Gas](https://openstax.org/books/astronomy-2e/pages/20-2-interstellar-gas) and [20.3 Cosmic Dust](https://openstax.org/books/astronomy-2e/pages/20-3-cosmic-dust) (CC BY-NC-SA 4.0).
- NASA Science, [Messier 42 (The Orion Nebula)](https://science.nasa.gov/mission/hubble/science/explore-the-night-sky/hubble-messier-catalog/messier-42/).
- Image in chapter 5: [Hubble's sharpest view of the Orion Nebula](https://esahubble.org/images/heic0601a/) (heic0601a). Credit: NASA, ESA, M. Robberto (Space Telescope Science Institute/ESA) and the Hubble Space Telescope Orion Treasury Project Team. [CC BY 4.0](https://esahubble.org/copyright/), cropped.

## Source project

The brief, the direction, the facts, the script, the episode and the frame script are in [`examples/gallery/why-nebulae-glow`](https://github.com/LaplacianAI/manimvox/tree/main/examples/gallery/why-nebulae-glow).

**Credits:** made by Claude Code with manimvox. Voice: Kokoro (`af_heart`). Hubble image: NASA, ESA, M. Robberto (Space Telescope Science Institute/ESA) and the Hubble Space Telescope Orion Treasury Project Team, CC BY 4.0.
