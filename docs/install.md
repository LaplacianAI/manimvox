# Install

<video controls preload="metadata" width="100%" poster="../assets/install-tutorial-poster.jpg">
  <source src="https://github.com/LaplacianAI/manimvox/releases/download/gallery/install-tutorial.mp4" type="video/mp4">
  <a href="https://github.com/LaplacianAI/manimvox/releases/download/gallery/install-tutorial.mp4">Download the video</a>.
</video>

*Watch the whole install, from an empty folder to asking Claude Code for a video, in about two minutes. [More about this video](gallery/install-tutorial.md).*

## Requirements

- Python 3.11 or newer, and [uv](https://docs.astral.sh/uv/) or pip
- System libraries for Manim's text rendering:

| OS | Command |
|---|---|
| macOS | `brew install cairo pkg-config` |
| Debian / Ubuntu | `sudo apt install libcairo2-dev libpango1.0-dev pkg-config python3-dev` |
| Windows | nothing extra (wheels are provided) |

## Installation

Install it from PyPI, with the default Kokoro voice, using either uv or pip:

```bash
uv tool install "manimvox[kokoro]"     # with uv: its own environment, on your PATH
pip install "manimvox[kokoro]"         # with pip: best inside a virtual environment
manimvox doctor
```

`manimvox doctor` checks the system libraries, fonts and voice engines, and names the command that fixes anything missing. The first run can take a few minutes while Pango builds its font cache.

Add more voices by installing again with the extras you want, keeping `kokoro`:

```bash
uv tool install --force "manimvox[kokoro,piper]"     # with uv
pip install "manimvox[kokoro,piper]"                 # with pip
```

The development version installs from GitHub: `uv tool install "manimvox[kokoro] @ git+https://github.com/LaplacianAI/manimvox"`, or the same with `pip install`.

| Extra | Adds |
|---|---|
| `kokoro` | Kokoro (default voice) |
| `piper` | Piper |
| `edge` | edge-tts |
| `cloud` | OpenAI, ElevenLabs, Sarvam AI and Gnani.ai (standard library; needs an API key) |
| `xtts` | XTTS-v2 voice cloning (installs PyTorch) |
| `f5` | F5-TTS voice cloning (installs PyTorch) |
| `matplotlib` | Matplotlib charts as scenes (`manimvox.scenes`) |
| `plotly` | Plotly charts as scenes (Kaleido needs Chrome on the machine) |
| `trimesh` | 3D model files for the `mesh-model` block |
| `pyvista` | 3D models and scans rendered with lighting as clips (`from_model`, `from_pyvista`; needs OpenGL 3.2: a graphics driver, or on a Linux server `sudo apt install libegl1 libosmesa6`, or on a Windows server Mesa's `opengl32.dll`) |
| `gpu` | GPU layers (experimental): `wgpu`, and `playwright` for the Chromium fallback |
| `modal` | Render 3D shots on Modal's cloud GPUs (experimental; costs money) |
| `agno`, `langchain`, `pydantic-ai`, `openai-agents`, `crewai`, `llamaindex`, `haystack`, `google-adk` | Tools for that agent framework (see [Use it from a Python agent framework](https://laplacianai.github.io/manimvox/agents/#use-it-from-a-python-agent-framework)) |
