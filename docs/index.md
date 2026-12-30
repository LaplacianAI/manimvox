---
social_title: "manimvox: explainer videos made by your AI agent"
---

# manimvox

**Explainer videos made by your AI agent.**

Ask Claude Code, Codex, Cursor or Gemini CLI for "an explainer video of" a paper, a codebase, an idea or a pull request. manimvox gives the agent what it needs to research the topic, write a cited script, animate it with [Manim](https://www.manim.community/), narrate it with a text-to-speech voice, and check the result before it ships. You direct; the agent does the work.

![The manimvox logo, then four things manimvox animates: a ball rolling down a 3D loss surface, a request flow, a bar ranking and a code diff](assets/demo.gif)

*Made with manimvox: four of its [blocks](blocks.md). Finished videos made by AI agents are in the [gallery](gallery/index.md).*

## Get started

```bash
uv tool install "manimvox[kokoro]"   # 1. install, with the offline voice
                                     #    (or: pip install "manimvox[kokoro]")
manimvox skills install              # 2. give your agent the skills
```

Then ask your agent: *"make an explainer video of &lt;paper / repo / idea / PR&gt;"*.

<div class="grid cards" markdown>

- **[How it works](how-it-works.md)**: what the agent does, the checks it must pass, and why manimvox is built this way.
- **[Install](install.md)**: requirements for Linux, macOS and Windows, and the optional extras.
- **[Make a video with an agent](agents.md)**: the skills, the workflows, and the tools for Python agent frameworks.
- **[Write an episode by hand](quickstart.md)**: the same library, without an agent.
- **[Gallery](gallery/index.md)**: finished videos, with the prompts and projects that made them. Start with [Made by your agent](gallery/made-by-your-agent.md), a short introduction to manimvox made with manimvox.
- **[Realistic 3D shots](shots.md)** and **[GPU layers](gpu.md)**: experimental, off by default; [how to turn them on](experimental.md).
- **[Python API](api.md)**: every component, clip adapter and tool.

</div>

## Features

- **Made for AI agents.** Twelve agent skills cover four workflows (a document, a concept, a codebase playlist, a pull request), and every command is also a typed tool for Python agent frameworks. It never prompts without a terminal, its errors are one line, and downloads need `--yes`.
- **One episode file in, one finished MP4 out.** It comes with subtitles (`.srt`), and narration and picture stay in step.
- **Ten voice engines behind one interface.** Kokoro is the default, and it runs offline with no key. Piper, macOS `say`, edge-tts, OpenAI, ElevenLabs, Sarvam AI and Gnani.ai (for Indian languages), and the XTTS-v2 and F5-TTS voice cloners are also supported.
- **Checks that gate a render:**
    - text contrast against the background (WCAG 2.1);
    - text off the safe stage or overlapping;
    - silent narration lines;
    - contact sheets for a quick look.

    Every failed check exits non-zero.

- **3D when depth is the idea:** `Episode3D` adds Manim's tilting, orbiting camera to an episode, with the header and progress bar kept flat on screen.
- **Screenshots and screen recordings:** for product demos and UI changes. The agent captures with its own browser or computer-use tools; manimvox zooms into a region, spotlights it, adds callouts and an animated cursor, all timed to the narration.
- **3D models from files:** a glTF (Blender's export), OBJ or STL model drawn by Manim so its camera orbits it and parts can be picked out (the `mesh-model` block), or rendered with real lighting and animations as a clip (`from_model`).
- **GPU layers (experimental):** shaders drawn under, over or after Manim's picture (light, glow, clouds, bloom, grain), on a GPU or a CPU driver, with Manim's text still crisp on top. Off unless you turn it on. [Guide](https://laplacianai.github.io/manimvox/gpu/).
- **Realistic 3D shots (experimental):** a lit, textured model rendered by Blender (a scanned heart, a machine) under Manim's picture, its camera and motion timed to the narration. See inside it with an X-ray or a cut, set it on fire, or let it fall and knock things over. Models from Poly Haven, Smithsonian 3D, BodyParts3D or your own files; finals render locally, on a Flamenco farm or on Modal, after asking. Off unless you turn it on. [Guide](https://laplacianai.github.io/manimvox/shots/).
- **A theme per video:** colours and fonts come from the project's `series.json`, never from a fixed preset.
- **Cross-platform:** macOS, Linux and Windows, with no system ffmpeg (audio and video are decoded with PyAV).
