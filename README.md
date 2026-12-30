<img src="https://raw.githubusercontent.com/LaplacianAI/manimvox/main/docs/assets/logo.svg" alt="" width="72">

# manimvox

**Explainer videos made by your AI agent.**

Ask Claude Code, Codex, Cursor or Gemini CLI for a video about a paper, a codebase, an idea or a pull request. manimvox helps it research the topic, write the script, animate it with [Manim](https://www.manim.community/), add a voice, and check the result. You direct; the agent does the work.

[![PyPI](https://img.shields.io/pypi/v/manimvox.svg)](https://pypi.org/project/manimvox/)
[![Docs](https://img.shields.io/badge/docs-laplacianai.github.io%2Fmanimvox-3DD6C6.svg)](https://laplacianai.github.io/manimvox/)
[![CI](https://github.com/LaplacianAI/manimvox/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/LaplacianAI/manimvox/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/LaplacianAI/manimvox/blob/main/LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://github.com/LaplacianAI/manimvox/blob/main/pyproject.toml)
![Platforms](https://img.shields.io/badge/platform-macOS%20%7C%20Linux%20%7C%20Windows-lightgrey.svg)

![The manimvox logo, then four things manimvox animates: a ball rolling down a 3D loss surface, a request flow, a bar ranking and a code diff](https://raw.githubusercontent.com/LaplacianAI/manimvox/main/docs/assets/demo.gif)

[See finished videos](https://laplacianai.github.io/manimvox/gallery/) · [Read the docs](https://laplacianai.github.io/manimvox/)

## Get started

You need Python 3.11 or newer. On macOS, first run `brew install cairo pkg-config`; on Linux, see [Install](https://laplacianai.github.io/manimvox/install/).

```bash
uv tool install "manimvox[kokoro]"   # or: pip install "manimvox[kokoro]"
manimvox doctor                      # checks your setup and says how to fix it
manimvox skills install              # teaches your coding agent to use it
```

Then ask your agent:

> Make an explainer video of this paper: https://arxiv.org/abs/1706.03762

It asks what you want, then gives you a finished MP4 with subtitles. The voice runs offline, and the agent asks before it downloads anything or uses an online service.

## What you can make

- **A paper or article**, explained in 5 to 8 minutes, with a source for every claim
- **An idea**, in the style of 3Blue1Brown
- **A codebase**, as a series from beginner to advanced
- **A pull request**, as a 1 to 3 minute walkthrough
- **Your own footage**, cut, captioned and narrated

## What's inside

- **Ten voice engines**, offline and online, including Indian languages
- **Ready-made blocks** for charts, diagrams, code and 3D
- **Checks** for hard-to-read text, overlaps and silent lines, before a video is finished
- **Realistic 3D shots** with Blender (experimental)
- **Tools for Python agents**: LangChain, Pydantic AI, CrewAI, OpenAI Agents and more

It runs on macOS, Linux and Windows.

## Prefer to write it yourself?

A video is a Python class:

```python
from manimvox.kit import *

class Ep01(Episode):
    EP = 1
    TITLE = "What is a vector?"

    def build(self):
        self.intro("A vector is an arrow with a length and a direction.")
        v = arrow(ORIGIN, RIGHT * 3 + UP * 2, color=ACCENT, label="v")
        self.say("This arrow goes three right and two up.", Create(v))
```

[Write an episode by hand](https://laplacianai.github.io/manimvox/quickstart/) takes it from here.

## Learn more

- [How it works](https://laplacianai.github.io/manimvox/how-it-works/)
- [Make a video with an agent](https://laplacianai.github.io/manimvox/agents/)
- [Voices](https://laplacianai.github.io/manimvox/voices/) and their licences
- [Commands and writing episodes](https://laplacianai.github.io/manimvox/usage/)
- [Configuration and themes](https://laplacianai.github.io/manimvox/configuration/)
- [Roadmap](https://github.com/LaplacianAI/manimvox/blob/main/ROADMAP.md) and [changelog](https://github.com/LaplacianAI/manimvox/blob/main/CHANGELOG.md)

## Contributing

Contributions are welcome. Start with [CONTRIBUTING.md](https://github.com/LaplacianAI/manimvox/blob/main/CONTRIBUTING.md), or [AGENTS.md](https://github.com/LaplacianAI/manimvox/blob/main/AGENTS.md) if an agent does the work. For help, see [SUPPORT.md](https://github.com/LaplacianAI/manimvox/blob/main/SUPPORT.md); to report a vulnerability, see [SECURITY.md](https://github.com/LaplacianAI/manimvox/blob/main/SECURITY.md).

## License

[MIT](https://github.com/LaplacianAI/manimvox/blob/main/LICENSE), except the small [Blender bridge](https://github.com/LaplacianAI/manimvox/blob/main/src/manimvox/shots/blender/LICENSE), which is GPL-3.0-or-later. Videos you make are yours. Voices have [their own licences](https://laplacianai.github.io/manimvox/voices/).
