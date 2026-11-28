"""EXPERIMENTAL (phase 1 spike of issue #77): GPU layers for manimvox.

Nothing here is a public API yet and it may change or disappear without notice. The package is optional:
`pip install "manimvox[gpu]"` adds `wgpu` (native backend) and `playwright` (headless Chromium fallback). Importing
`manimvox.gpu` and its modules never imports either of them; they are imported only when a backend is asked to render
or to report whether it is usable.
"""
from __future__ import annotations

EXPERIMENTAL = True
