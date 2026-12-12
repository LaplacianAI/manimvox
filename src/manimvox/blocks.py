"""The block registry: reusable scene components that `manimvox add` copies into a project's blocks/ folder.

Contributors: `python -m manimvox.blocks preview --write NAME` renders a block's demo and writes its
preview.png; `--check` compares instead (see skills/manimvox-blocks/references/writing-a-block.md).
`python -m manimvox.blocks docs` writes the documentation site's block gallery."""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import sys
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from . import __version__

NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
KINDS = ("manim", "gpu")
PREVIEW_SIZE = (854, 480)
PREVIEW_TOLERANCE = 0.08  # mean difference of 64×36 grey thumbnails, 0–1: fonts differ a little between systems
INIT = '"""Blocks copied in by `manimvox add`. They belong to this project now: edit them freely."""\n'


@dataclass(frozen=True)
class Block:
    name: str
    function: str
    description: str
    tags: tuple[str, ...]
    parameters: tuple[dict, ...]
    helpers: tuple[str, ...]
    returns: str
    path: Path
    kind: str = "manim"  # "manim" (a drawing, the default) or "gpu" (a WGSL layer, experimental; issue #77)

    @property
    def module(self) -> str:
        return self.name.replace("-", "_")

    @property
    def source(self) -> Path:
        """The registry folder this block was read from."""
        return self.path.parent

    @property
    def import_line(self) -> str:
        """How an episode reaches the block: an import, or for a GPU block (used by name) the call itself."""
        if self.kind == "gpu":
            return f'self.gpu("{self.name}")'
        return f"from blocks.{self.module} import {', '.join((self.function, *self.helpers))}"

    def installed(self, project_root: Path) -> Path:
        """Where `add` puts this block in a project: blocks/<module>.py, or for a GPU block its folder."""
        d = Path(project_root) / "blocks"
        return d / self.name if self.kind == "gpu" else d / f"{self.module}.py"


def blocks_path() -> Path:
    """The registry: bundled in the wheel as manimvox/_blocks, or the repo's blocks/ in a dev install."""
    here = Path(__file__).resolve().parent
    for p in (here / "_blocks", here.parents[1] / "blocks"):
        if p.is_dir():
            return p
    raise FileNotFoundError("manimvox's blocks are missing from this install; reinstall manimvox")


ENV_ROOTS = "MANIMVOX_BLOCKS"  # read by the manimvox command only, never by the agent tools


def registry_roots(explicit: Iterable[str | Path] | None = None) -> list[Path]:
    """The registry folders to read, first one winning: `explicit` (the command's --root flags), else the
    MANIMVOX_BLOCKS environment variable split on os.pathsep, else the bundled registry.
    Raises ValueError naming any folder that does not exist or is not a folder."""
    paths = [str(p) for p in explicit or () if str(p)]
    if not paths:
        paths = [p for p in os.environ.get(ENV_ROOTS, "").split(os.pathsep) if p]
    if not paths:
        return [blocks_path()]
    roots = []
    for p in paths:
        d = Path(p).expanduser()
        if not d.exists():
            raise ValueError(f"registry folder {p} does not exist")
        if not d.is_dir():
            raise ValueError(f"registry folder {p} is not a folder")
        roots.append(d.resolve())
    return roots


def is_bundled(root: Path) -> bool:
    try:
        return Path(root).resolve() == blocks_path().resolve()
    except FileNotFoundError:
        return False


def read_block(d: Path) -> Block:
    """The block in folder `d`, checked against the block.json contract (raises ValueError)."""
    f = Path(d) / "block.json"
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ValueError(f"{f}: {e}") from e
    if not isinstance(data, dict):
        raise ValueError(f"{f}: must be a JSON object")  # noqa: TRY004 - one error type for the CLI

    def need(key, kind):
        v = data.get(key)
        if not isinstance(v, kind):
            raise ValueError(f"{f}: '{key}' must be a {kind.__name__}")  # noqa: TRY004
        return v

    name = need("name", str)
    if name != f.parent.name or not NAME.fullmatch(name):
        raise ValueError(f"{f}: name {name!r} must equal the folder name and use a-z, 0-9 and single hyphens")
    params = need("parameters", list)
    if not all(isinstance(p, dict) and isinstance(p.get("name"), str) and isinstance(p.get("description"), str)
               for p in params):
        raise ValueError(f"{f}: every parameter needs a name and a description")
    tags = need("tags", list)
    helpers = data.get("helpers", [])
    if not all(isinstance(t, str) for t in tags) or not (isinstance(helpers, list)
                                                         and all(isinstance(h, str) for h in helpers)):
        raise ValueError(f"{f}: tags and helpers must be lists of strings")
    kind = data.get("kind", "manim")
    if kind not in KINDS:
        raise ValueError(f"{f}: 'kind' must be one of {', '.join(KINDS)}, got {kind!r}")
    return Block(name, need("function", str), need("description", str), tuple(tags), tuple(params),
                 tuple(helpers), need("returns", str), f.parent, kind)


def all_blocks(root: Path | None = None) -> list[Block]:
    root = Path(root) if root else blocks_path()
    return [read_block(d) for d in sorted(root.iterdir()) if (d / "block.json").is_file()]


def gpu_shader_file(folder: Path, data: dict) -> Path:
    """The shader a GPU block's block.json names: one file in the block folder, never a path out of it."""
    name = data.get("shader", "block.wgsl")
    if not isinstance(name, str) or Path(name).name != name or not (Path(folder) / name).is_file():
        raise ValueError(f"block.json: shader {name!r} is not a file in the block folder")
    return Path(folder) / name


def get_block(name: str, root: Path | None = None) -> Block:
    for b in all_blocks(root):
        if b.name == name:
            return b
    raise ValueError(f"no block named {name!r}; `manimvox add --list` shows them")


def all_blocks_multi(roots: Iterable[Path]) -> list[Block]:
    """The blocks of every root, in root order. A name already found in an earlier root shadows the later ones,
    and a shadowed block.json is not read, so only a block that is listed has to be valid (raises ValueError)."""
    found: dict[str, Block] = {}
    for root in roots:
        for d in sorted(Path(root).iterdir()):
            if (d / "block.json").is_file() and d.name not in found:
                b = read_block(d)
                found[b.name] = b
    return list(found.values())


def get_block_multi(name: str, roots: Iterable[Path]) -> Block:
    """Block `name` from the first root that has it. The name is checked against the name rule before any path
    is built, so `..` or a slash cannot reach outside a registry."""
    if isinstance(name, str) and NAME.fullmatch(name):
        for root in roots:
            d = Path(root) / name
            if (d / "block.json").is_file():
                return read_block(d)
    raise ValueError(f"no block named {name!r}; `manimvox add --list` shows them")


def add_block(project_root: Path, name: str, force: bool = False, root: Path | None = None) -> Path:
    """Copy block `name` to <project>/blocks/<module>.py. Refuses to replace an existing copy unless `force`."""
    return install_block(project_root, get_block(name, root), force)


def _where(project_root: Path, source: Path) -> str:
    """How a copied block's header names its registry folder: the path from the project when the folder lies
    inside it, else just the folder's name, so no absolute local path lands in a file that may be committed."""
    src, proj = Path(source).resolve(), Path(project_root).resolve()
    if src != proj and src.is_relative_to(proj):
        return src.relative_to(proj).as_posix()
    return src.name or "a custom registry"


def install_block(project_root: Path, b: Block, force: bool = False) -> Path:
    """Copy the block `b` to <project>/blocks/<module>.py, its first line saying where it came from. A GPU block is
    copied as its folder, blocks/<name>/ (every file but its demo, preview and caches; block.py gets the same first
    line), where `self.gpu(name)` finds it before the bundled one, so the copy is the one to edit."""
    d = Path(project_root) / "blocks"
    dest = b.installed(project_root)
    if dest.exists() and not force:
        raise ValueError(f"{dest} exists and may hold your edits; pass --force to replace it")
    d.mkdir(exist_ok=True)
    if b.kind == "gpu":
        import shutil

        data = json.loads((b.path / "block.json").read_text(encoding="utf-8"))
        shader = gpu_shader_file(b.path, data)
        if dest.resolve() == b.path.resolve():  # the copy is already where it would go: replacing it would wipe it
            return dest
        if not shader.is_file():
            raise ValueError(f"{b.name}: its shader {shader.name} is missing")
        tmp = d / f".{b.name}.adding"
        shutil.rmtree(tmp, ignore_errors=True)
        try:
            # the whole folder, so a helper block.py imports comes too; not the demo, the preview or caches
            shutil.copytree(b.path, tmp, symlinks=False,
                            ignore=shutil.ignore_patterns("demo.py", "preview.png", "__pycache__", ".*"))
            py = tmp / "block.py"
            if py.is_file():
                py.write_text(_header(project_root, b) + py.read_text(encoding="utf-8"), encoding="utf-8")
            if dest.is_dir() and not dest.is_symlink():
                shutil.rmtree(dest)
            elif dest.exists() or dest.is_symlink():
                dest.unlink()
            tmp.rename(dest)
        except OSError as e:
            raise ValueError(f"could not copy {b.name} to {dest}: {e}") from e
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        return dest
    if not (d / "__init__.py").exists():
        (d / "__init__.py").write_text(INIT, encoding="utf-8")
    src = (b.path / "block.py").read_text(encoding="utf-8")
    dest.write_text(_header(project_root, b) + src, encoding="utf-8")
    return dest


def _header(project_root: Path, b: Block) -> str:
    """The first line of a copied block.py: which block it is and where it was copied from."""
    if is_bundled(b.source):
        return f"# manimvox block {b.name!r}, copied from manimvox {__version__}.\n"
    return f"# manimvox block {b.name!r}, copied from {_where(project_root, b.source)} (manimvox {__version__}).\n"


def render_demo(b: Block, work: Path):
    """Render the block's demo at draft quality in a scratch project, imported the way an author would.
    Returns the MP4 and the layout check's findings."""
    from .checks.layout import check_layout, load_layout
    from .project import load_project
    from .runner import render_episode
    from .scaffold import new_project

    root = new_project(Path(work) / b.module, series="Blocks", voice="fake:tone")
    add_block(root, b.name, root=b.path.parent)
    (root / "episodes" / "ep01_demo.py").write_text((b.path / "demo.py").read_text(encoding="utf-8"),
                                                    encoding="utf-8")
    conf = json.loads((root / "series.json").read_text(encoding="utf-8"))
    conf["episodes"] = [{"n": 1, "stem": "ep01_demo", "cls": "Demo", "title": b.name}]
    (root / "series.json").write_text(json.dumps(conf, indent=2), encoding="utf-8")
    pr = load_project(root)
    ep = pr.episode("ep01_demo")
    mp4 = render_episode(pr, ep, "draft", None)
    return mp4, check_layout(load_layout(pr.build_dir / ep.stem / "layout.json"))


def last_frame(mp4: Path):
    from ._media import open_media

    with open_media(mp4) as c:
        last = None
        for f in c.decode(video=0):
            last = f
    if last is None:
        raise ValueError(f"no video frames in {mp4}")
    return last.to_image().resize(PREVIEW_SIZE)


def difference(a, b) -> float:
    """Mean difference of two images as small grey thumbnails, from 0 (same) to 1."""
    import numpy as np

    def thumb(im):
        return np.asarray(im.convert("L").resize((64, 36)), np.float32) / 255.0

    return float(np.abs(thumb(a) - thumb(b)).mean())


def gallery_markdown(blocks: list[Block], images: str) -> str:
    """The block gallery as Markdown: each block's preview, what it draws, how to add it, and its parameters.
    `images` is the folder of the copied previews, relative to the page that includes this."""
    out = []
    for b in blocks:
        rows = "\n".join(f"| `{p['name']}` | {p['description']} |" for p in b.parameters)
        gpu = b.kind == "gpu"
        image = f"![{b.name}]({images}/{b.name}.png)\n\n" if (b.path / "preview.png").is_file() or not gpu else ""
        how = (f"GPU block (experimental): a WGSL shader layer, used by name with `{b.import_line}`. `manimvox add "
               f"{b.name}` copies it into the project to change it." if gpu
               else f"```bash\nmanimvox add {b.name}\n```\n\n```python\n{b.import_line}\n```")
        out.append(f"### `{b.name}`\n\n{image}{b.description}\n\n{how}\n\n"
                   f"| Parameter | What it is |\n|---|---|\n{rows}\n\n**Returns:** {b.returns}\n")
    return "\n".join(out)


def write_docs(docs: Path, root: Path | None = None) -> list[Block]:
    """Copy every block's preview into docs/assets/blocks and write docs/blocks-gallery.md."""
    import shutil

    blocks = all_blocks(root)
    img = Path(docs) / "assets" / "blocks"
    img.mkdir(parents=True, exist_ok=True)
    for b in blocks:
        if (b.path / "preview.png").is_file() or b.kind != "gpu":  # a GPU block may have no preview yet
            shutil.copyfile(b.path / "preview.png", img / f"{b.name}.png")
    (Path(docs) / "blocks-gallery.md").write_text(gallery_markdown(blocks, "assets/blocks"), encoding="utf-8")
    return blocks


def _gpu_preview(b: Block, write: bool, tmp: Path) -> int:
    """Write or compare a GPU block's preview, drawn on the renderer `auto` picks (`manimvox.gpu.probe`: a GPU, then a
    CPU driver, then Chromium); returns 1 on a problem. The adapter may differ between the machine that wrote the
    preview and the one checking it; that stays well inside PREVIEW_TOLERANCE (wgpu on llvmpipe and Chromium on
    SwiftShader differ by at most 1/255 a channel, and Metal matched a committed preview exactly), and the report
    names the renderer used. A preview drawn only after a renderer rejected the shader is not written (--write fails,
    naming why), and --check prints each rejection on its own line and fails (FELL BACK); a missing preview.png is
    named as missing. With no renderer, or the experimental feature "gpu" off, --write fails and --check says it
    skipped, never that the preview matches."""
    import shutil

    from PIL import Image

    from .experimental import ExperimentalOff, here, require
    from .gpu.backend import BackendUnavailable
    from .gpu.spike import BlockFailed, render_block

    png = b.path / "preview.png"
    out = tmp / f"{b.name}.png"  # drawn aside first: a preview drawn after a fallback is never written
    try:
        require("gpu", here())
        drawn = render_block(b.name, out, size=PREVIEW_SIZE, root=b.path.parent)
    except BlockFailed as e:  # a renderer reached the block and none drew it: a failure, never a skip
        print(f"{b.name}: error (GPU block, {e})")
        return 1
    except (BackendUnavailable, ExperimentalOff) as e:
        print(f"{b.name}: {'cannot write' if write else 'skipped'} (GPU block, {e})")
        return int(write)
    except ValueError as e:  # the block itself (a uniform, its shader file): report it and go on to the next block
        print(f"{b.name}: error (GPU block, {e})")
        return 1
    adapter = f"{drawn.adapter} via {drawn.renderer}"
    for f in drawn.fallbacks:  # each on its own line: a renderer failed on this block (its reason says how)
        print(f"{b.name}: warning: {f}")
    if write:
        if drawn.fallbacks:
            print(f"{b.name}: not written: a renderer failed on this block (above); fix what its reason names (the "
                  "shader, or this machine), or write the preview where the first renderer draws it")
            return 1
        part = png.with_name(png.name + ".part")  # copied beside it, then swapped in: never half a baseline
        try:
            shutil.copyfile(out, part)
            os.replace(part, png)
        except OSError as e:  # a read-only block folder, a full disk: this block fails, the others go on
            print(f"{b.name}: error (cannot write {png}: {e.strerror or e})")
            return 1
        finally:
            with contextlib.suppress(OSError):  # cleanup must not turn this block's error into a stopped run
                part.unlink(missing_ok=True)
        print(f"{b.name}: wrote {png} (adapter {adapter})")
        return 0
    if drawn.fallbacks:  # whatever it looks like, only a renderer after one that rejected the shader drew it
        print(f"{b.name}: FELL BACK (adapter {adapter}): a renderer failed on this block (above)")
        return 1
    if not png.is_file():
        print(f"{b.name}: no preview.png to compare with; write one with --write (adapter {adapter})")
        return 1
    try:
        with Image.open(png) as want, Image.open(out) as got:
            d = difference(got, want)
    except (OSError, ValueError) as e:  # a truncated or broken preview.png: this block fails, the others go on
        print(f"{b.name}: error (cannot read {png}: {e})")
        return 1
    ok = d <= PREVIEW_TOLERANCE
    print(f"{b.name}: {'ok' if ok else 'DIFFERS'} (difference {d:.3f}, adapter {adapter})")
    return int(not ok)


def _main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="python -m manimvox.blocks")
    sub = ap.add_subparsers(dest="cmd", required=True)
    pv = sub.add_parser("preview", help="render each block's demo and write or compare its preview.png")
    g = pv.add_mutually_exclusive_group(required=True)
    g.add_argument("--write", action="store_true")
    g.add_argument("--check", action="store_true")
    pv.add_argument("names", nargs="*")
    pv.add_argument("--root", type=Path, default=None, help="the registry folder (default: the bundled one)")
    dv = sub.add_parser("docs", help="write the documentation site's block gallery into docs/")
    dv.add_argument("--out", type=Path, default=Path("docs"), help="the docs folder (default: docs)")
    dv.add_argument("--root", type=Path, default=None, help="the registry folder (default: the bundled one)")
    a = ap.parse_args(argv)
    if a.cmd == "docs":
        n = len(write_docs(a.out, a.root))
        print(f"wrote {a.out / 'blocks-gallery.md'} ({n} blocks)")
        return 0
    from PIL import Image  # only previews need it: `docs` runs on bare Python in the docs workflow
    blocks = [get_block(n, a.root) for n in a.names] if a.names else all_blocks(a.root)
    bad = 0
    with tempfile.TemporaryDirectory() as tmp:
        for b in blocks:
            if b.kind == "gpu":
                bad += _gpu_preview(b, a.write, Path(tmp))
                continue
            mp4, findings = render_demo(b, Path(tmp))
            for x in findings:
                print(f"{b.name}: {x}")
            img = last_frame(mp4)
            png = b.path / "preview.png"
            if a.write:
                img.save(png)
                print(f"{b.name}: wrote {png}")
                bad += bool(findings)
            else:
                d = 1.0
                if png.is_file():
                    with Image.open(png) as want:
                        d = difference(img, want)
                ok = d <= PREVIEW_TOLERANCE and not findings
                print(f"{b.name}: {'ok' if ok else 'DIFFERS'} (difference {d:.3f})")
                bad += not ok
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
