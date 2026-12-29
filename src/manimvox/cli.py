"""The `manimvox` command line."""

from __future__ import annotations

import argparse
import shlex
import sys
from pathlib import Path

from . import __version__


def _cmd_new(args) -> int:
    from .tools import new_project

    r = new_project(args.dir, args.series, args.tagline, args.voice)
    print(f"project ready: {r.project}")
    print(f"next: {r.next}")
    return 0


def _confirm(args):
    import os

    from .confirm import make_confirm

    return make_confirm(args.yes, os.environ, sys.stdin)


def _cmd_draft(args) -> int:
    from .tools import draft

    if not args.every > 0:
        print("manimvox: --every must be greater than 0", file=sys.stderr)
        return 2
    r = draft(str(Path.cwd()), args.episode, args.every)
    for line in r.notes:
        print(line, file=sys.stderr)
    print(f"draft: {r.video}")
    print(f"sheets: {', '.join(r.sheets)}")
    for f in r.findings:
        print(f)
    print(r.summary)
    return 0 if r.ok else 1


def _cmd_sheets(args) -> int:
    from .tools import contact_sheet

    if not args.every > 0:
        print("manimvox: --every must be greater than 0", file=sys.stderr)
        return 2
    r = contact_sheet(str(Path.cwd()), args.episode, args.every)
    print(f"video: {r.video}")
    print(f"sheets: {', '.join(r.sheets)}")
    return 0


def _cmd_edit(args) -> int:
    from .tools import new_edit, probe_media

    if args.action == "render":
        from .tools import _render_edit

        r = _render_edit(str(Path.cwd()), args.name, args.voice, _confirm(args), args.draft, args.start, args.end,
                         print, args.copy)
        for line in r.notes:
            print(line)
        print(f"video: {r.video}  ({r.seconds:g} s, {r.size[0]}x{r.size[1]})")
        if r.srt:
            print(f"captions: {r.srt}")
        if r.sheets:
            print(f"sheets: {', '.join(r.sheets)}")
        return 0
    if args.action == "export":
        from .tools import _export_edit

        r = _export_edit(str(Path.cwd()), args.name, args.voice, _confirm(args), print)
        for line in r.notes:
            print(line)
        print(f"timeline: {r.path}")
        return 0
    if args.action == "sync":
        from .tools import sync_media

        r = sync_media(str(Path.cwd()), [str(Path(f).resolve()) for f in args.files])
        for k, (f, o, c) in enumerate(zip(r.files, r.offsets, r.confidence, strict=True)):
            name = Path(f).name
            if k == 0:
                print(f"camera 0: {name}, the clock")
            elif o is not None:
                print(f"camera {k}: {name} starts at {o:+.3f} s (confidence {c:g})")
            else:
                print(f"camera {k}: {name} not lined up")
        for line in r.problems:
            print(f"manimvox: {line}", file=sys.stderr)
        if r.ok:
            print(f'offsets: {r.offsets}  (for "offsets" in a multicam segment)')
        return 0 if r.ok else 1
    if args.action == "new":
        r = new_edit(str(Path.cwd()), args.name, [str(Path(f).resolve()) for f in args.files])
        print(f"edit: {r.path}")
        print(f"next: look at each file (manimvox edit probe FILE), set start and end, then "
              f"manimvox check edit {Path(r.path).stem}")
        return 0
    if args.every is not None and not args.every > 0:
        print("manimvox: --every must be greater than 0", file=sys.stderr)
        return 2
    r = probe_media(str(Path.cwd()), str(Path(args.file).resolve()), args.every, sheets=not args.no_sheets)
    print(f"{r.path}: {r.description}")
    if r.sheets:
        print(f"sheets: {', '.join(r.sheets)}")
    if args.transcribe:
        from .tools import _transcribe_media

        t = _transcribe_media(str(Path.cwd()), r.path, args.model, args.language, _confirm(args))
        print(f"transcript: {t.words} words, {t.language}, faster-whisper {t.model}"
              + (" (cached)" if t.cached else ""))
        print(f"phrases: {t.text}")
        print(f"words: {t.words_json}")
    return 0


def _cmd_render(args) -> int:
    from .tools import _render

    r = _render(str(Path.cwd()), args.episode, args.voice, _confirm(args), print, args.gpu_fallback, args.where)
    print(f"final: {r.video}  (voice {r.voice})")
    print(r.audio)
    return 0 if r.ok else 1


def _cmd_brief(args) -> int:
    import json

    from .brief import load_answers, schema
    from .tools import write_brief

    if args.schema:
        print(json.dumps(schema(), indent=2, ensure_ascii=False))
        return 0
    answers = load_answers(Path(args.answers)) if args.answers else {}
    r = write_brief(str(Path.cwd()), **answers, force=args.force)
    print(f"brief: {r.path}")
    if r.open:
        print(f"open, for the agent to decide and mark (chosen by the agent): {', '.join(r.open)}")
    return 0


def _cmd_check(args) -> int:
    from .tools import check

    if args.what not in ("theme", "brief") and not args.episode:
        need = "the edit's name" if args.what == "edit" else "an episode"
        print(f"manimvox: check {args.what} needs {need}", file=sys.stderr)
        return 2
    r = check(str(Path.cwd()), args.what, args.episode)
    if r.check == "audio":
        lines = [*r.notes, r.summary, *(f"    {f}" for f in r.findings)]
    else:
        lines = [*r.findings, *r.notes, r.summary]
    for line in lines:
        print(line)
    return 0 if r.ok else 1


def _cmd_join(args) -> int:
    from .tools import join

    out = str(Path(args.output).resolve()) if args.output else None  # -o is relative to where the command runs
    r = join(str(Path.cwd()), args.episodes or None, out, cards=not args.no_cards)
    secs = round(r.seconds)
    n = len(r.episodes)
    print(f"joined {n} episode{'s' if n != 1 else ''}: {r.video} ({secs // 60}:{secs % 60:02d})")
    return 0


def _cmd_add(args) -> int:
    from .blocks import all_blocks_multi, registry_roots
    from .experimental import enabled, here
    from .tools import _add_blocks

    roots = registry_roots(args.root)  # --root, else MANIMVOX_BLOCKS, else the bundled registry (the tools skip the variable)
    if args.list or not args.names:
        gpu_on = enabled("gpu", here())  # GPU blocks are listed only while the experimental feature is on
        for b in all_blocks_multi(roots):
            if b.kind == "gpu" and not gpu_on:
                continue
            gpu = f"  GPU block, experimental: use it as {b.import_line}" if b.kind == "gpu" else ""
            print(f"{b.name:<18} {b.description}  [{', '.join(b.tags)}]  (from {b.source}){gpu}")
        if not args.list:
            print("add one: manimvox add <block>")
        return 0
    for b in _add_blocks(str(Path.cwd()), args.names, args.force, "pass --force to replace them", roots).added:
        print(f"added {b.name}: {b.path} (from {b.source})")
        print(f"  in an episode: {b.import_line}")
    return 0


def _cmd_experimental(args) -> int:
    from .experimental import here, set_feature
    from .tools import experimental

    if args.action in ("on", "off"):  # only here: the agent tool lists, it never changes the gate
        if not args.name:
            print(f"error: manimvox experimental {args.action} needs a feature name", file=sys.stderr)
            return 2
        root = here()
        if root is None:
            print(f"error: manimvox experimental {args.action} changes a project's series.json; run it inside a "
                  "project, or set MANIMVOX_EXPERIMENTAL instead", file=sys.stderr)
            return 1
        try:
            set_feature(root, args.name, args.action == "on")
        except ValueError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
    r = experimental(str(Path.cwd()))  # outside a project it lists what MANIMVOX_EXPERIMENTAL turns on
    for f in r.features:
        state = f"on ({f.where})" if f.on else "off"
        print(f"{f.name:<8} {state:<36} {f.description}")
    for n in r.unknown:
        print(f"{n:<8} {'unknown, ignored':<36} not an experimental feature (any more); remove it from series.json")
    return 0


def _cmd_gpu(args) -> int:
    import json
    from dataclasses import asdict

    from .tools import ToolError, gpu_status

    try:
        r = gpu_status(str(Path.cwd()), all_renderers=args.all)
    except ToolError as e:  # the "gpu" feature is off: the message says how to turn it on
        if args.json:  # the report's own shape, and nothing else, so `2>&1 | jq` still parses
            from .tools import GpuStatusResult

            print(json.dumps(asdict(GpuStatusResult(False, [], "", "", error=str(e))), indent=2))
        else:
            print(f"error: {e}", file=sys.stderr)
        return 1
    if args.json:  # the full report, and the same exit code as the text (as blocks check --json does)
        print(json.dumps(asdict(r), indent=2))
        return 0 if r.ok else 1
    width = max((len(x.id) for x in r.renderers), default=0) + 1
    for x in r.renderers:
        state = (f"ok, test frame {x.test_ms:.0f} ms" if x.usable
                 else x.reason if not x.tried else f"unusable: {x.reason}")
        kind = "GPU" if x.hardware else {"cpu": "CPU", "virtual": "virtual GPU"}.get(x.device, x.device)
        name = f"{x.adapter} [{kind}]" if x.adapter else ""
        print(f"{x.id:<{width}} {name:<36} {state}")
    print(f"auto picks: {r.auto}" if r.ok else "auto picks: none (no renderer works here)")
    if not r.ok:
        print(f"error: {r.hint}", file=sys.stderr)
    return 0 if r.ok else 1


def _cmd_gpu_preview(args) -> int:
    from .experimental import ExperimentalOff
    from .gpu.backend import BackendUnavailable
    from .gpu.preview import parse_values, preview_block
    from .project import ProjectError, find_project

    try:
        r = preview_block(find_project(Path.cwd()), args.block, time=args.time, values=parse_values(args.set),
                          seed=args.seed,
                          out=Path(args.out) if args.out else None)
    except (ExperimentalOff, ProjectError, ValueError, BackendUnavailable, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"wrote {r.path} ({r.layer} layer from {r.source}, drawn on {r.renderer}: {r.adapter})")
    if r.note:
        print(f"note: {r.note}")
    return 0


def _cmd_shots(args) -> int:
    from .experimental import ExperimentalOff, require
    from .project import ProjectError, find_project
    from .shots.blender_app import BlenderError
    from .shots.engines import QUALITIES, engine_names, get_engine
    from .shots.render import (
        ShotsError,
        check_shot,
        engine_name,
        parse_times,
        preview_shot,
        render_shot,
        target_name,
    )
    from .shots.shot import ShotError

    try:
        root = find_project(Path.cwd())
        require("shots", root)
        if args.shots_command == "status":
            chosen, ready = engine_name(root), False
            for name in engine_names():
                eng = get_engine(name)
                st = eng.status()
                ready = ready or (name == chosen and st.ready)
                mark = "*" if name == chosen else " "
                print(f"{mark} {name:<8} {'ok' if st.ready else '--':<3} {st.detail}")
                print(f"  {'':<8}     {eng.description}; licence {eng.licence}")
            print("* is the engine this project uses (series.json shots.engine, default blender)")
            from .shots.targets import get_target, target_names

            try:
                where = target_name(root, "final")
            except ShotsError as e:  # still list the targets
                where, ready = "", False
                print(f"error: {e}", file=sys.stderr)
            print("where shots render:")
            for name in target_names():
                t = get_target(name)
                st = t.status(root, get_engine(chosen))
                if name == where:  # a farm's finals need no Blender here; its own status says if it can render
                    ready = st.ready if t.remote else ready and st.ready
                mark = "*" if name == where else " "
                print(f"{mark} {name:<8} {'ok' if st.ready else '--':<3} {st.detail}")
                print(f"  {'':<8}     {t.description}" + ("; sends the scene and files there, after asking"
                                                         if t.remote else ""))
            print("* is where a final renders (series.json shots.where, default local); previews and drafts render "
                  "here")
            return 0 if ready else 1
        if args.shots_command == "presets":
            from .tools import list_presets

            r = list_presets(str(root))
            for title, items in (("materials", r.materials), ("lights", r.lights), ("camera moves", r.moves),
                                 ("handheld shakes", r.shakes), ("particles, smoke and fire", r.particles)):
                print(f"{title}:")
                for item in items:
                    print(f"  {item.name:<13} {item.description}" + ("  (this project's own)" if item.own else ""))
            for f in r.faults:
                print(f"warning: {f} (left out until it is fixed)", file=sys.stderr)
            return 0
        if args.shots_command == "check":
            shot, warnings = check_shot(root, args.name)
            moves = ", ".join(m.text() for m in shot.moves) or "none"
            motion = ", ".join(m.text() for m in shot.motion) or "none"
            places = ", ".join(p.text(aid) for aid, p in sorted(shot.places.items())) or "as their files place them"
            print(f"ok: shot {shot.name}: {len(shot.assets)} assets, marks {', '.join(shot.marks) or 'none'}, "
                  f"camera moves {moves}, motion {motion}, placed {places}, "
                  f"effects {', '.join(e.text() for e in shot.effects) or 'none'}")
            for w in warnings:
                print(f"warning: {w}")
            return 0
        times = parse_times(args.time)
        if args.shots_command == "preview":
            r = preview_shot(root, args.name, args.at, engine=args.engine, times=times, length=args.length,
                             out=Path(args.out) if args.out else None,
                             note=lambda m: m.startswith("shots:") and print(m, flush=True))
            t = r.timing.at(args.at)
            how = f"drawn in {r.seconds:.1f} s on {r.device or r.engine}" if r.drawn else "unchanged, from the cache"
            print(f"wrote {r.path} ({args.name} at {t:g} s of {r.timing.length:g} s, {how})")
            return 0
        r = render_shot(root, args.name, args.quality, engine=args.engine, where=args.where, confirm=_confirm(args),
                        times=times, length=args.length,
                        note=lambda m: (args.verbose or m.startswith("shots:")) and print(m, flush=True))
        q = QUALITIES[args.quality]
        rate = "" if r.device.startswith("Flamenco") else f" ({r.seconds / r.drawn:.1f} s a frame)" if r.drawn else ""
        how = (f"{r.drawn} drawn in {r.seconds:.1f} s{rate} on {r.device or r.engine}" if r.drawn
               else "all unchanged, from the cache")
        print(f"{r.frames} frames ({r.timing.length:g} s at {q.fps} fps, {q.size[0]}x{q.size[1]}) in {r.path}: {how}")
        return 0
    except (ExperimentalOff, ProjectError, ShotError, ShotsError, BlenderError, ValueError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


def _cmd_assets(args) -> int:
    from . import assets
    from .project import find_project

    root = find_project(Path.cwd())
    if args.action == "list":
        items = assets.load(root)
        for a in items:
            nc = "  NON-COMMERCIAL" if a.get("non_commercial") else ""
            print(f"{a['file']}  {a['licence']} ({a['licence_basis']}){nc}")
            print(f"  source: {a['url']}")
            print(f"  credit: {a['credit']}")
        if not items:
            print("no assets yet: manimvox assets add <url> [--licence ID]")
        return 0
    p = assets.plan(root, args.url, args.licence, args.credit, args.name, args.non_commercial, args.resolution)
    f = assets.fetch(root, p, _confirm(args))
    print(f"{'already here' if p.present else 'saved'}: {f.path}  ({f.bytes} bytes, sha256 {f.sha256[:12]})"
          + (f", with the {len(p.parts)} files it reads beside it" if p.parts else ""))
    print(f"licence: {p.licence} ({p.licence_basis})" + ("; non-commercial use only" if p.non_commercial else ""))
    print(f"credit: {p.credit}")
    if f.archive:
        print("an archive, saved as downloaded; extract it if you need the files inside")
    print("recorded in research/assets.json and FACTS.md; credit it on screen")
    return 0


def _cmd_voices(args) -> int:
    from .tools import _prepare_voice, voices

    if args.prepare:
        r = _prepare_voice(args.prepare, None, _confirm(args))
        print(f"ready: {r.voice}")
        if not args.engine:
            return 0
    if args.engine:
        r = voices(args.engine)
        for n in r.notes:
            print(n)
        for v in r.voices:
            print(f"{v.voice:<36} {v.description}".rstrip())
        return 0
    for e in voices().engines:
        print(f"{e.name:<11}{'ready' if e.ready else 'not ready':<10} {e.detail}")
        print(f"{'':<11}licence: {e.licence}")
        if e.online:
            print(f"{'':<11}online: narration text is sent to {e.online}")
        if e.noncommercial:
            print(f"{'':<11}non-commercial use only")
    print("voices of one engine: manimvox voices <engine>")
    return 0


def _cmd_blocks(args) -> int:
    import json

    from .blockcheck import check_path

    report = check_path(args.path, render=args.render)  # a ValueError for a bad PATH is one line, exit 1
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        for line in report.lines():
            print(line)
    return 0 if report.ok else 1


def _cmd_doctor(args) -> int:
    from .tools import doctor

    r = doctor()
    for row in r.rows:
        print(f"{row.mark:<4} {row.what}{'  → ' + row.hint if row.mark == 'FAIL' else ''}")
    return 0 if r.ok else 1


def _cmd_index(args) -> int:
    from .tools import index

    r = index(str(Path.cwd()))
    for stem in r.skipped:
        print(f"skipped {stem} (not rendered)")
    print(f"wrote {r.page}: {r.episodes} episode{'s' if r.episodes != 1 else ''}, about {r.minutes} min")
    return 0


def _cmd_package(args) -> int:
    from .tools import package

    r = package(str(Path.cwd()))
    for stem in r.skipped:
        print(f"skipped {stem} (not rendered)")
    for z in r.zips:
        print(f"{Path(z.path).name}: {z.megabytes:.1f} MB")
        if z.note:
            print(z.note)
    return 0


def _skills_scope(args) -> str:
    return "global" if getattr(args, "global_", False) else "project"


def _ask(prompt: str) -> str | None:
    try:
        return input(prompt).strip().lower()
    except EOFError:
        return None  # no answer is a no


def _pick_agents(args, found):
    """The agents to install for, or None after saying why not (the caller's exit code is in `_NO_AGENTS`)."""
    from . import skills_admin as sa

    if args.agent:
        return [sa.BY_ID[a] for a in args.agent]
    if args.yes:
        return list(found)
    if sa.is_tty():
        for i, a in enumerate(found, 1):
            print(f"  {i}. {a.id}")
        reply = _ask("Install for which agents? (e.g. 1,3 or all) ")
        if reply is None:
            return []
        if reply in ("", "all"):
            return list(found)
        try:
            return [found[int(n) - 1] for n in reply.replace(" ", "").split(",") if n]
        except (ValueError, IndexError):
            raise ValueError(f"not a list of numbers from 1 to {len(found)}: {reply}") from None
    print(
        "manimvox: no terminal to ask which agents: pass --agent ID (repeatable) or --yes for every detected agent",
        file=sys.stderr,
    )
    return None


def _skills_npx(args, sa, npx, ids, scope_global, home, src) -> int:
    """Hand the install to `npx skills`, after checking that it cannot clobber anything that is not ours."""
    scope = "global" if scope_global else "project"
    root = Path.cwd()
    agents = [sa.BY_ID[i] for i in ids] if ids else list(sa.AGENTS)
    dirs = sa.targets(agents + [sa.BY_ID["universal"]], scope, root, home)
    for d in dirs:
        sa._guard(d, src)
    refused = False
    for d in dirs:
        for name in sa.SKILL_NAMES:
            e = d / name
            if (e.exists() or sa._is_link(e)) and not sa._is_ours(e):
                print(f"{e} exists and is not a manimvox skill; left untouched")
                refused = True
    if refused:
        return 1
    cmd = sa.npx_command(ids, scope_global, args.copy, args.yes, src, npx)
    print("manimvox: running " + shlex.join(cmd))
    code = sa.run_npx(cmd)
    if code:
        print("manimvox: npx failed; `manimvox skills install --native` installs without it", file=sys.stderr)
    return code


def _skills_install(args, home) -> int:
    from . import skills_admin as sa
    from .skills import skills_path

    unknown = [a for a in args.agent or [] if a not in sa.BY_ID]
    if unknown:
        print(f"manimvox: unknown agent {unknown[0]}; known: {', '.join(sa.BY_ID)}", file=sys.stderr)
        return 2
    if not args.yes and not sa.is_tty():
        print("manimvox: no terminal to ask: pass --yes (with --agent ID to choose agents)", file=sys.stderr)
        return 2
    found = sa.detect_agents(home)
    scope_global = getattr(args, "global_", False)
    npx, ignored = (None, False) if args.native else sa.find_npx()
    if ignored and not npx:
        print("manimvox: ignored npx in the current folder; using the built-in installer", file=sys.stderr)
    old = sa.node_too_old(npx) if npx else None
    if old:
        print(f"manimvox: {old}; using the built-in installer", file=sys.stderr)
        npx = None
    if npx:
        real = [a.id for a in found if a.id != "universal"]  # npx maps "universal" to another folder
        ids = list(args.agent) if args.agent else (real if args.yes else None)
        if args.yes and not ids:
            # no -a would make npx install into every agent it knows (about 80): use the shared folder instead
            print("manimvox: no agent detected; installed into the shared .agents/skills folder")
        else:
            return _skills_npx(args, sa, npx, ids, scope_global, home, skills_path())
    agents = _pick_agents(args, found)
    if agents is None:
        return 2
    if not agents:
        print("manimvox: no agents chosen", file=sys.stderr)
        return 1
    if args.project:
        scope = "project"
    elif scope_global:
        scope = "global"
    elif args.yes or not sa.is_tty():
        scope = "project"
    else:
        scope = "global" if (_ask("Install for this project or globally? [P/g] ") or "").startswith("g") else "project"
    msgs, skipped = sa.install_checked(sa.targets(agents, scope, Path.cwd(), home), "copy" if args.copy else "link")
    for line in msgs:
        print(line)
    return 1 if skipped else 0


def _cmd_skills(args) -> int:
    from . import skills_admin as sa

    home = Path.home()
    if args.action == "install":
        return _skills_install(args, home)
    scope = _skills_scope(args)
    dirs = [t for t in sa.known_targets(scope, Path.cwd(), home) if sa.holds_ours(t)]
    if args.action == "check":
        if not dirs:
            print(f"no manimvox skills installed in {scope} agent folders; run manimvox skills install")
            return 1
        bad = False
        for t in dirs:
            st = sa.status(t)
            if set(st.values()) == {"ok"}:
                print(f"{t}: ok")
            else:
                bad = True
                print(f"{t}: " + ", ".join(f"{n} {v}" for n, v in st.items() if v != "ok"))
        return 1 if bad else 0
    if args.action == "update":
        if not dirs:
            print(f"no manimvox skills installed in {scope} agent folders; run manimvox skills install")
            return 1
        skipped = False
        for t in dirs:
            linked = any(sa._is_link(t / n) and sa._is_ours(t / n) for n in sa.SKILL_NAMES)
            msgs, sk = sa.install_checked([t], "link" if linked else "copy")
            skipped = skipped or sk
            for line in msgs:
                print(line)
        return 1 if skipped else 0
    if not dirs:
        print("no manimvox skills found")
        return 0
    if not args.yes:
        if not sa.is_tty():
            print("manimvox: no terminal to ask: pass --yes to remove the skills", file=sys.stderr)
            return 2
        reply = _ask(f"Remove the manimvox skills from {', '.join(str(t) for t in dirs)}? [y/N] ")
        if not (reply or "").startswith("y"):
            return 1
    for gone in sa.remove(dirs):
        print(f"removed {gone}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="manimvox", description="Narrated, animated explainer videos with Manim.")
    p.add_argument("--version", action="version", version=f"manimvox {__version__}")
    p.add_argument("-y", "--yes", action="store_true",
                   help="answer yes to every confirmation: model downloads, sending narration to an online voice, "
                        "and sending a 3D shot's scene and files to a render farm")
    p._sub = p.add_subparsers(dest="cmd", metavar="<command>")
    s = p._sub.add_parser("new", help="create a project folder")
    s.add_argument("dir")
    s.add_argument("--series", required=True, help='name on every title card, e.g. "Runtime, Explained"')
    s.add_argument("--tagline", default="")
    s.add_argument("--voice", default="kokoro:af_heart", help="engine:voice")
    s.set_defaults(func=_cmd_new)
    s = p._sub.add_parser("brief", help="the creative brief: write BRIEF.md, or print its questions (--schema)")
    s.add_argument("answers", nargs="?", help="a JSON file of answers by question id (from an app's form)")
    s.add_argument("--schema", action="store_true", help="print the questions as JSON, for an app to show as a form")
    s.add_argument("--force", action="store_true", help="replace a BRIEF.md that already holds answers")
    s.set_defaults(func=_cmd_brief)
    s = p._sub.add_parser("draft", help="fast 480p render, no voice, contact sheets and layout check")
    s.add_argument("episode")
    s.add_argument("--every", type=float, default=5.0, help="seconds between sampled frames")
    s.set_defaults(func=_cmd_draft)

    s = p._sub.add_parser("render", help="1080p render with voice, then the audio check")
    s.add_argument("episode")
    s.add_argument("--voice", default=None, help="engine:voice (overrides series.json)")
    s.add_argument("-y", "--yes", action="store_true", default=argparse.SUPPRESS,
                   help="answer yes to every confirmation: downloads, an online voice, a render farm")
    s.add_argument("--gpu-fallback", action="store_true",
                   help="with post.gpu on (experimental), leave the GPU layers and effects out when no GPU renderer "
                        "works here or the gpu feature is off; it changes nothing for an episode without them")
    s.add_argument("--where", help="where its 3D shots render (experimental): local, flamenco or modal (default "
                                   "series.json shots.where, else local); a farm is used only after asking")
    s.set_defaults(func=_cmd_render)

    s = p._sub.add_parser("sheets", help="contact sheets of the finished video (else the last draft)")
    s.add_argument("episode")
    s.add_argument("--every", type=float, default=5.0, help="seconds between sampled frames")
    s.set_defaults(func=_cmd_sheets)

    s = p._sub.add_parser("check", help="run one check")
    s.add_argument("what", choices=["brief", "theme", "layout", "audio", "edit"])
    s.add_argument("episode", nargs="?", help="the episode (layout, audio) or the edit's name (edit)")
    s.set_defaults(func=_cmd_check)

    s = p._sub.add_parser("index", help="playlist page out/index.html from the rendered episodes")
    s.set_defaults(func=_cmd_index)

    s = p._sub.add_parser("package", help="share/<Name> and share/<Name>-720p folders and zips")
    s.set_defaults(func=_cmd_package)

    s = p._sub.add_parser("join", help="join rendered episodes into one video behind a title card")
    s.add_argument("episodes", nargs="*", help="episodes in order (default: every rendered episode)")
    s.add_argument("-o", "--output", help="the joined MP4 (default: out/<series>.mp4)")
    s.add_argument("--no-cards", action="store_true", help="no title card (each episode keeps its own end card)")
    s.set_defaults(func=_cmd_join)

    s = p._sub.add_parser("add", help="copy blocks (reusable scene components) into this project's blocks/")
    s.add_argument("names", nargs="*", metavar="block")
    s.add_argument("--list", action="store_true", help="list the blocks")
    s.add_argument("--force", action="store_true", help="replace a block already in the project")
    s.add_argument("--root", action="append", metavar="PATH",
                   help="a registry folder to read instead of the bundled one; repeat it to search several in order "
                        "(default: MANIMVOX_BLOCKS, else the bundled one). A name in an earlier folder shadows a later one")
    s.set_defaults(func=_cmd_add)

    s = p._sub.add_parser("voices", help="voice engines: ready or not, licence, voices")
    s.add_argument("engine", nargs="?", help="list this engine's voices")
    s.add_argument(
        "--prepare", metavar="ENGINE[:VOICE]", help="get ENGINE (or one of its voices) ready: downloads ask first"
    )
    s.add_argument("-y", "--yes", action="store_true", default=argparse.SUPPRESS, help="answer yes to confirmations")
    s.set_defaults(func=_cmd_voices)

    yes = {"action": "store_true", "default": argparse.SUPPRESS, "help": "answer yes to confirmations"}
    s = p._sub.add_parser("experimental", help="list experimental features, or turn one on or off for this project")
    s.add_argument("action", nargs="?", choices=["on", "off"], help="on or off (leave out to list)")
    s.add_argument("name", nargs="?", help="the feature, such as gpu")
    s.set_defaults(func=_cmd_experimental)

    s = p._sub.add_parser("gpu", help="experimental GPU layers: which renderers work here (needs the gpu feature)")
    g = s.add_subparsers(dest="gpu_command", required=True)
    st = g.add_parser("status", help="try every GPU renderer with a test frame and say which one auto picks")
    st.add_argument("--json", action="store_true",
                    help="print the report as JSON (exit 1, as without it, when no renderer works or the gpu "
                         "feature is off)")
    st.add_argument("--all", action="store_true", help="also start Chromium when a wgpu renderer already works")
    st.set_defaults(func=_cmd_gpu)
    pv = g.add_parser("preview", help="draw one frame of a GPU block in this project's theme, effects and renderer")
    pv.add_argument("block", help="the GPU block: the project's blocks/<name>/ copy first, then the bundled one")
    pv.add_argument("--time", type=float, default=4.0, help="the time in seconds the shader sees (default 4)")
    pv.add_argument("--set", action="append", metavar="NAME=VALUE",
                    help="a uniform value: a number, numbers separated by commas for a vec2 or vec3 (0.5,0.5), "
                         "or a theme role such as accent (repeatable)")
    pv.add_argument("--seed", type=int, default=1, help="the seed the shader sees (default 1)")
    pv.add_argument("--out", help="the PNG (default build/gpu_preview/<block>@<time>s.png)")
    pv.set_defaults(func=_cmd_gpu_preview)

    s = p._sub.add_parser("shots", help="experimental realistic 3D shots: status, check, preview, render (needs the "
                                       "shots feature)")
    g = s.add_subparsers(dest="shots_command", required=True)
    st = g.add_parser("status", help="the render engines, whether each works here, and which this project uses")
    st.set_defaults(func=_cmd_shots)
    pr = g.add_parser("presets", help="the materials, lights, camera moves, shakes, particles, smoke and fire a shot "
                                     "can name, the project's own (shots/presets.json) included")
    pr.set_defaults(func=_cmd_shots)
    ck = g.add_parser("check", help="check shots/NAME.json: the schema, its files and their licence records")
    ck.add_argument("name", help="the shot: shots/<name>.json")
    ck.set_defaults(func=_cmd_shots)
    for cmd, text in (("preview", "render one frame of a shot at a mark or a time, to look at"),
                      ("render", "render every frame of a shot as a draft or a final, cached and resumable")):
        c = g.add_parser(cmd, help=text)
        c.add_argument("name", help="the shot: shots/<name>.json")
        if cmd == "preview":
            c.add_argument("--at", default="start", help="a mark, or a time in seconds (default start)")
            c.add_argument("--out", help="also copy the PNG here (it is kept in build/shots/<name>/)")
        else:
            c.add_argument("--quality", choices=["draft", "final"], default="draft",
                           help="draft: quick, 854x480 at 10 fps; final: 1920x1080 at 30 fps (default draft)")
            c.add_argument("--verbose", action="store_true", help="a line for every frame")
            c.add_argument("--where", help="where it renders: local, flamenco or modal (default series.json "
                                           "shots.where for a final, else local); a farm is used only after asking")
            c.add_argument("-y", "--yes", action="store_true", default=argparse.SUPPRESS,
                           help="answer yes, sending the shot to a farm included")
        c.add_argument("--time", action="append", metavar="MARK=SECONDS",
                       help="when a mark happens (repeatable); a mark not given comes 2 s after the one before")
        c.add_argument("--length", type=float, help="the shot's length in seconds (default 2 s after its last mark)")
        c.add_argument("--engine", help="the render engine (default series.json shots.engine, else blender)")
        c.set_defaults(func=_cmd_shots)

    s = p._sub.add_parser("assets", help="fetch a model, scan, dataset or image into research/, with its licence")
    sub = s.add_subparsers(dest="action", metavar="<action>", required=True)
    a = sub.add_parser("add", help="download a file after asking, and record its source, licence and credit")
    a.add_argument("url", help="a URL (Zenodo, Wikimedia Commons, Poly Haven https://polyhaven.com/a/<id>, "
                   "Smithsonian 3D, or any https file), bodyparts3d:<part> such as bodyparts3d:heart, make:<name> for "
                   "a model made in Blender from research/models/<name>.json, or a file on this machine (a Fab or "
                   "Megascans download)")
    a.add_argument("--licence", default="", metavar="ID", help="the licence the source states (needed unless "
                   "Zenodo, Wikimedia Commons, Poly Haven or BodyParts3D publish it), e.g. CC-BY-4.0")
    a.add_argument("--resolution", default="", help="a Poly Haven size: 1k, 2k, 4k, 8k (default 2k for an HDRI, "
                   "1k for a model)")
    a.add_argument("--credit", default="", help="the credit line (default: built from the source)")
    a.add_argument("--name", default="", help="file name to save as (default: from the URL)")
    a.add_argument("--non-commercial", action="store_true", help="accept a non-commercial licence: the video "
                   "must then never be used commercially")
    a.add_argument("-y", "--yes", **yes)
    sub.add_parser("list", help="list the assets fetched into this project")
    s.set_defaults(func=_cmd_assets)

    s = p._sub.add_parser("edit", help="edit your own footage: start an edit, or look at a file before cutting it")
    sub = s.add_subparsers(dest="action", metavar="<action>", required=True)
    a = sub.add_parser("new", help="start edits/NAME.json from videos and images, joined by cuts")
    a.add_argument("name")
    a.add_argument("files", nargs="+", metavar="file")
    a = sub.add_parser("probe", help="what a video, sound or image holds, with contact sheets of a video")
    a.add_argument("file")
    a.add_argument("--every", type=float, default=None, help="seconds between sampled frames (default: about 18 "
                   "frames over the whole video)")
    a.add_argument("--no-sheets", action="store_true", help="no contact sheets")
    a.add_argument("--transcribe", action="store_true", help="also transcribe what is said, with each word's time "
                   "(the transcribe extra; runs on this computer)")
    a.add_argument("--model", default="small", help="tiny, base, small (default), medium or large-v3")
    a.add_argument("--language", default=None, help="the spoken language, such as en (default: detected)")
    a.add_argument("-y", "--yes", **yes)
    a = sub.add_parser("export", help="write edits/NAME as an OpenTimelineIO timeline, out/NAME.otio, for "
                       "Kdenlive, DaVinci Resolve and other editors")
    a.add_argument("name")
    a.add_argument("--voice", help="engine:voice for the narration, instead of the project's")
    a.add_argument("-y", "--yes", **yes)
    a = sub.add_parser("sync", help="line up recordings of one moment by their sound: where each starts on the "
                       "first file's clock")
    a.add_argument("files", nargs="+", metavar="file")
    a = sub.add_parser("render", help="render edits/NAME to out/NAME.mp4 (or a draft, or one window of it)")
    a.add_argument("name")
    a.add_argument("--draft", action="store_true", help="480p and a fast encoder, into build/edit/NAME/")
    a.add_argument("--from", dest="start", type=float, default=None, metavar="SECONDS",
                   help="render only from this second of the film")
    a.add_argument("--to", dest="end", type=float, default=None, metavar="SECONDS",
                   help="render only up to this second of the film")
    a.add_argument("--copy", action="store_true", help="when the edit is one untouched clip, copy its picture "
                   "instead of re-encoding it; otherwise encode, and say why")
    a.add_argument("--voice", help="engine:voice for the narration, instead of the project's")
    a.add_argument("-y", "--yes", **yes)
    s.set_defaults(func=_cmd_edit)

    s = p._sub.add_parser("skills", help="install, check, update or remove the agent skills")
    sub = s.add_subparsers(dest="action", metavar="<action>", required=True)
    a = sub.add_parser("install", help="put the skills where your coding agents look")
    a.add_argument("--agent", action="append", metavar="ID", help="an agent id (repeatable)")
    g = a.add_mutually_exclusive_group()
    g.add_argument("--global", dest="global_", action="store_true", help="install for every project")
    g.add_argument("--project", action="store_true", help="install in this project (default)")
    a.add_argument("--copy", action="store_true", help="copy the skills instead of linking them")
    a.add_argument("--native", action="store_true", help="do not use npx even if it is present")
    a.add_argument("-y", "--yes", **yes)
    for verb, text, ask in (
        ("check", "say whether installed skills match this version", False),
        ("update", "reinstall the skills where they already are", True),
        ("remove", "delete the manimvox skills, and only those", True),
    ):
        a = sub.add_parser(verb, help=text)
        g = a.add_mutually_exclusive_group()
        g.add_argument("--global", dest="global_", action="store_true", help="the global agent folders")
        g.add_argument("--project", action="store_true", help="this project's agent folders (default)")
        if ask:
            a.add_argument("-y", "--yes", **yes)
    s.set_defaults(func=_cmd_skills)

    s = p._sub.add_parser("blocks", help="check a block folder or a registry folder of blocks")
    sub = s.add_subparsers(dest="action", metavar="<action>", required=True)
    a = sub.add_parser("check", help="check one block folder, or every block in a registry folder; runs block code "
                       "only after its static checks pass, so check only folders you trust")
    a.add_argument("path", metavar="PATH", help="a block folder (block.py and block.json) or a folder of them")
    a.add_argument("--render", action="store_true", help="also render each block's demo.py (registry folders; slow)")
    a.add_argument("--json", action="store_true", help="print the report as JSON")
    s.set_defaults(func=_cmd_blocks)

    s = p._sub.add_parser("doctor", help="check system libraries, fonts and voice engines")
    s.set_defaults(func=_cmd_doctor)
    return p


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:  # a piped Windows console is cp1252: print what it cannot encode as escapes, never crash
            stream.reconfigure(errors="backslashreplace")
        except (AttributeError, ValueError):
            pass
    p = build_parser()
    args = p.parse_args(argv)
    func = getattr(args, "func", None)
    if func is None:
        p.print_help()
        return 2
    from .post.options import PostError
    from .project import ProjectError
    from .runner import RenderError
    from .tools import ToolError
    from .voice import VoiceError

    try:
        return func(args)
    except (ToolError, ProjectError, VoiceError, RenderError, PostError, ValueError, OSError) as e:
        print(f"manimvox: {e}", file=sys.stderr)
        return 1
