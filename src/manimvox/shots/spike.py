"""Realistic 3D shots, phase 0 spike (issue #91; experimental, feature "shots"): render a glTF model lit by an HDRI,
with the camera orbiting it, on Blender's EEVEE and Cycles, and report how long each frame takes.

    python -m manimvox.shots.spike --out build/shots_spike
    python -m manimvox.shots.spike --model research/assets/heart.glb --hdri courtyard --engine cycles --frames 1

With no --model it writes a small test model (gold metal, red plastic, white ceramic). Nothing here is a public API.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ..experimental import ExperimentalOff, here, require
from .engine import BlenderError, hdri, require_blender, run_job

ENGINES = ("eevee", "cycles")
DEFAULT_SAMPLES = {"eevee": 64, "cycles": 128}
EPISODE_SECONDS = 60  # what the estimate is for: a minute of shots at 30 fps


def test_model(path: Path) -> Path:
    """A glTF of three PBR objects on a common floor height: metal, plastic and ceramic, so a frame shows
    reflections, roughness and soft shadows."""
    import numpy as np
    import trimesh
    from trimesh.visual.material import PBRMaterial
    from trimesh.visual.texture import TextureVisuals

    def pbr(mesh, rgb, metal, rough):
        mesh.visual = TextureVisuals(material=PBRMaterial(baseColorFactor=[*rgb, 1.0], metallicFactor=metal,
                                                          roughnessFactor=rough))
        return mesh

    sphere = pbr(trimesh.creation.icosphere(subdivisions=5, radius=0.6), (1.0, 0.77, 0.34), 1.0, 0.18)
    sphere.apply_translation((0, 0, 0.6))
    box = pbr(trimesh.creation.box(extents=(0.8, 0.8, 0.8)), (0.75, 0.08, 0.06), 0.0, 0.45)
    box.apply_transform(trimesh.transformations.rotation_matrix(np.radians(30), (0, 0, 1)))
    box.apply_translation((1.35, 0.3, 0.4))
    vase = pbr(trimesh.creation.cylinder(radius=0.35, height=1.3, sections=96), (0.92, 0.92, 0.9), 0.0, 0.08)
    vase.apply_translation((-1.25, 0.2, 0.65))
    box.unmerge_vertices()  # a face's own normal at every corner: crisp edges, while the sphere stays smooth
    vase.unmerge_vertices()
    scene = trimesh.Scene([sphere, box, vase])
    # glTF is Y-up; the meshes above are Z-up, as Blender is
    scene.apply_transform(trimesh.transformations.rotation_matrix(np.radians(-90), (1, 0, 0)))
    path.parent.mkdir(parents=True, exist_ok=True)
    scene.export(path, include_normals=True)  # smooth shading, not facets
    return path


def _size(text: str) -> tuple[int, int]:
    try:
        w, h = (int(v) for v in text.lower().split("x"))
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected WIDTHxHEIGHT such as 1920x1080, not {text!r}") from None
    if w < 16 or h < 16:
        raise argparse.ArgumentTypeError(f"width and height must be at least 16, not {text!r}")
    return w, h


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m manimvox.shots.spike", description=__doc__.splitlines()[0])
    ap.add_argument("--model", help="a .glb or .gltf file (default: a generated test model)")
    ap.add_argument("--hdri", default="studio", help="a Blender studio HDRI name (studio, city, courtyard, forest, "
                                                    "interior, night, sunrise, sunset) or an .exr/.hdr path")
    ap.add_argument("--engine", choices=[*ENGINES, "both"], default="both")
    ap.add_argument("--size", type=_size, default=(1920, 1080), help="WIDTHxHEIGHT (default 1920x1080)")
    ap.add_argument("--frames", type=int, default=3, help="frames to render across the orbit (default 3)")
    ap.add_argument("--samples", type=int, help="samples per pixel (default: eevee 64, cycles 128)")
    ap.add_argument("--orbit", type=float, default=90, help="degrees the camera turns over the shot (default 90)")
    ap.add_argument("--timeout", type=float, default=7200,
                    help="seconds one engine may take before Blender is stopped (default 7200)")
    ap.add_argument("--out", default="build/shots_spike", help="folder for the frames (default build/shots_spike)")
    args = ap.parse_args(argv)
    if args.frames < 1:
        ap.error("--frames must be at least 1")
    if args.samples is not None and args.samples < 1:
        ap.error("--samples must be at least 1")
    if not args.timeout > 0:
        ap.error("--timeout must be above 0")
    if args.model and (Path(args.model).suffix.lower() not in (".glb", ".gltf") or not Path(args.model).is_file()):
        ap.error(f"--model must be a .glb or .gltf file that exists, not {args.model!r}")
    try:
        require("shots", here())
        blender, version = require_blender()
        light = hdri(args.hdri)
    except (ExperimentalOff, BlenderError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    out = Path(args.out).resolve()
    try:
        model = Path(args.model).resolve() if args.model else test_model(out / "test_model.glb")
    except ImportError:
        print("error: the test model needs trimesh: pip install \"manimvox[trimesh]\", or give --model FILE.glb",
              file=sys.stderr)
        return 1
    length = 90  # a 3 s shot at 30 fps; the frames rendered are spread across it
    frames = sorted({round(1 + i * (length - 1) / max(1, args.frames - 1)) for i in range(args.frames)})
    print(f"Blender {'.'.join(map(str, version))} at {blender}")
    print(f"model {model.name}, HDRI {Path(light).name}, {args.size[0]}x{args.size[1]}, frames {frames} of {length}")
    failed = False
    for engine in ENGINES if args.engine == "both" else (args.engine,):
        samples = args.samples if args.samples is not None else DEFAULT_SAMPLES[engine]
        job = {"model": str(model), "hdri": light, "engine": engine, "size": list(args.size),
               "samples": samples, "frames": frames, "length": length, "orbit": args.orbit, "fps": 30,
               "out": str(out / engine), "seed": 0}
        try:
            events = run_job(job, out / engine, blender, timeout=args.timeout)
        except BlenderError as e:
            print(f"{engine}: error: {e}", file=sys.stderr)
            failed = True
            continue
        ready = next(e for e in events if e["event"] == "ready")
        device = next((e["device"] for e in events if e["event"] == "device"), ready["device"])
        times = [e["ms"] / 1000 for e in events if e["event"] == "frame"]
        mean = sum(times) / len(times)
        print(f"{engine}: {device}, {samples} samples; setup {ready['ms'] / 1000:.1f} s, "
              f"first frame {times[0]:.1f} s (it also builds shaders and the scene)", end="")
        if len(times) < 2:  # a first frame alone overstates the cost of every frame after it
            print(f"; render 2 or more frames for a per-frame estimate; frames in {out / engine}")
            continue
        steady = sum(times[1:]) / len(times[1:])
        print(f", then {steady:.1f} s a frame (mean {mean:.1f} s)")
        print(f"  a {EPISODE_SECONDS} s shot at 30 fps: about {steady * EPISODE_SECONDS * 30 / 60:.0f} min; "
              f"frames in {out / engine}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
