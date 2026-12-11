"""GPU phase 3c: a final GPU render that is stopped while compositing goes on from where it stopped (issue #77)."""
import errno

import av
import numpy as np
import pytest

from manimvox import runner
from manimvox.blocks import blocks_path
from manimvox.gpu import compose as comp
from manimvox.gpu import timeline as tl
from manimvox.gpu.backend import BackendUnavailable
from manimvox.post.encode import ChunkWriter, Writer, join_chunks
from manimvox.post.options import PostError
from tests.test_gpu_episode import THEME, _clear_clip, _Flat, _frames, _layer, _project


def _frame(n, size=(64, 36)):
    x = np.zeros((size[1], size[0], 3), np.uint8)
    x[:, (n * 3) % size[0]] = 255
    x[..., 1] = (n * 5) % 256
    return x


def _chunks(tmp_path, counts, size=(64, 36)):
    paths, n = [], 0
    for i, k in enumerate(counts):
        w = ChunkWriter(tmp_path / f"{i}.mp4", size, 30)
        for _ in range(k):
            w.add(_frame(n, size))
            n += 1
        w.close()
        paths.append(tmp_path / f"{i}.mp4")
    return paths


def test_joined_chunks_match_one_file_written_whole(tmp_path):
    sound = np.random.default_rng(0).standard_normal((2, 48000 * 3)).astype(np.float32) * 0.1
    assert join_chunks(_chunks(tmp_path, [20, 20, 7]), sound, tmp_path / "joined.mp4", 30) == 47
    w = Writer(tmp_path / "whole.mp4", (64, 36), 30)
    w.audio(sound)
    for n in range(47):
        w.add(_frame(n))
    w.close()
    joined, whole = _frames(tmp_path / "joined.mp4"), _frames(tmp_path / "whole.mp4")
    assert len(joined) == len(whole) == 47
    # the same encoder and settings; each chunk starts on its own keyframe, so the lossy pixels differ a little
    assert max(np.abs(a.astype(int) - b).mean() for a, b in zip(joined, whole, strict=True)) < 2
    with av.open(str(tmp_path / "joined.mp4")) as c:
        heard = sum(f.samples for f in c.decode(audio=0))
    # the sound cut to the video; decoders differ on whether they drop AAC's priming, at most one frame of 1024
    assert abs(heard - round(47 * 48000 / 30)) <= 1024
    with av.open(str(tmp_path / "joined.mp4")) as c:  # sound and picture interleaved, not one after the other
        kinds = [p.stream.type for p in c.demux() if p.size]
    first_audio, last_video = kinds.index("audio"), len(kinds) - 1 - kinds[::-1].index("video")
    assert first_audio < len(kinds) // 4 and last_video > 3 * len(kinds) // 4


def test_chunks_encoded_differently_are_not_joined(tmp_path):
    (a,) = _chunks(tmp_path / "", [5])
    (tmp_path / "b").mkdir()
    (b,) = _chunks(tmp_path / "b", [5], size=(32, 18))
    with pytest.raises(PostError, match="encoded differently"):
        join_chunks([a, b], np.zeros((2, 0), np.float32), tmp_path / "out.mp4", 30)
    assert not (tmp_path / "out.mp4").exists()


# ------------------------------------------------------------------ the compositor


class _Count(_Flat):
    def __init__(self, fail_at=None):
        super().__init__()
        self.fail_at = fail_at

    def render(self, layers, theme, size, time=0.0, dt=1 / 30, manim=None):
        if self.fail_at is not None and len(self.calls) == self.fail_at:
            raise BackendUnavailable("device lost")
        return super().render(layers, theme, size, time, dt, manim)


def test_a_stopped_compose_goes_on_from_its_last_whole_chunk(tmp_path, monkeypatch):
    monkeypatch.setattr(comp, "CHUNK", 2)
    src = _clear_clip(tmp_path / "clear.mov", n=7)
    chunks = tmp_path / "chunks"
    with pytest.raises(BackendUnavailable):
        comp.compose(src, [_layer(t0=0.0)], THEME, tmp_path / "out.mp4", _Count(fail_at=5), [blocks_path()],
                     chunks=chunks, key="k")
    assert sorted(p.name for p in chunks.glob("*.mp4")) == ["00000.mp4", "00001.mp4"]  # frames 0-3; 4 was cut short
    assert not (tmp_path / "out.mp4").exists()
    be = _Count()
    assert comp.compose(src, [_layer(t0=0.0)], THEME, tmp_path / "out.mp4", be, [blocks_path()], chunks=chunks,
                        key="k") == 7
    assert [t for _v, t in be.calls] == [0.4, 0.5, 0.6]  # only the frames not kept
    f = _frames(tmp_path / "out.mp4")
    assert len(f) == 7 and f[0][2, 2, 2] > 200 and f[6][2, 2, 2] > 200


@pytest.mark.parametrize("change", ["key", "layer", "effects"])
def test_kept_chunks_of_another_picture_are_drawn_again(tmp_path, monkeypatch, change):
    monkeypatch.setattr(comp, "CHUNK", 2)
    src = _clear_clip(tmp_path / "clear.mov", n=4)
    chunks = tmp_path / "chunks"
    comp.compose(src, [_layer(t0=0.0)], THEME, tmp_path / "a.mp4", _Count(), [blocks_path()], chunks=chunks, key="k")
    be = _Count()
    layer = _layer(t0=0.0, values={"intensity": 0.2, "hue": "violet"}) if change == "layer" else _layer(t0=0.0)
    comp.compose(src, [layer], THEME, tmp_path / "b.mp4", be, [blocks_path()], chunks=chunks,
                 key="other" if change == "key" else "k", effects={"grain": 0.5} if change == "effects" else None)
    assert len({t for _v, t in be.calls}) == 4  # every frame drawn again


# ------------------------------------------------------------------ the runner


def _ep(tmp_path):
    ep = type("Ep", (), {"stem": "ep01_x", "path": tmp_path / "ep01_x.py", "cls": "Ep01"})()
    ep.path.write_text("class Ep01(Episode):\n    def build(self):\n        self.gpu('nebula-bg')\n")
    return ep


def test_the_stamp_follows_the_inputs_but_not_what_the_render_writes(tmp_path):
    pr, ep = _project(tmp_path), _ep(tmp_path)
    first = runner._input_stamp(pr, ep, "final", None)
    for d in ("build", "out", "sheets", ".manimvox/tts", "media", "__pycache__"):
        (tmp_path / d).mkdir(parents=True, exist_ok=True)
        (tmp_path / d / "x.bin").write_bytes(b"made by a render")
    assert runner._input_stamp(pr, ep, "final", None) == first
    assert runner._input_stamp(pr, ep, "draft", None) != first
    ep.path.write_text(ep.path.read_text() + "# edited\n")
    assert runner._input_stamp(pr, ep, "final", None) != first


def _manim_writes(tmp_path, monkeypatch, pr, ep, built):
    """runner's Manim stand-in: a clear clip, the GPU timeline and the subtitles, counted."""
    runs = []

    def run(cmd, **kw):
        runs.append(cmd)
        built.parent.mkdir(parents=True, exist_ok=True)
        _clear_clip(built.with_suffix(".mov"), n=5)
        (pr.build_dir / ep.stem).mkdir(parents=True, exist_ok=True)
        (pr.build_dir / ep.stem / "gpu.json").write_text(tl.dump([_layer(t0=0.0)]), encoding="utf-8")
        pr.out_dir.mkdir(parents=True, exist_ok=True)
        (pr.out_dir / f"{ep.stem}.srt").write_text("1\n00:00:00,000 --> 00:00:00,400\nHi.\n", encoding="utf-8")
        return runner.subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(runner.subprocess, "run", run)
    return runs


def test_a_final_render_stopped_while_compositing_goes_on_without_manim(tmp_path, monkeypatch):
    monkeypatch.setattr(comp, "CHUNK", 2)
    pr, ep = _project(tmp_path), _ep(tmp_path)
    built = runner.built_path(pr, ep, "final")
    runs = _manim_writes(tmp_path, monkeypatch, pr, ep, built)
    with pytest.raises(runner.RenderError, match="run the same render again to go on"):
        runner._render(pr, ep, "final", None, built, True, _Count(fail_at=3), lambda s: None)
    resume = pr.build_dir / ep.stem / "gpu_resume"
    assert built.with_suffix(".mov").exists() and (resume / "chunks" / "00000.mp4").exists()
    (pr.out_dir / f"{ep.stem}.srt").unlink()  # `render` removes it before it starts
    notes, be = [], _Count()
    assert runner._render(pr, ep, "final", None, built, True, be, notes.append) == built
    assert len(runs) == 1  # Manim ran once
    assert any("resuming" in n for n in notes) and "gpu: 2 frames already composited are kept" in notes
    assert [t for _v, t in be.calls] == [0.2, 0.3, 0.4]
    assert (pr.out_dir / f"{ep.stem}.srt").exists()  # the subtitles the first run wrote are back
    assert len(_frames(built)) == 5
    assert not built.with_suffix(".mov").exists() and not resume.exists()  # done: nothing left behind


def test_an_edit_after_a_stop_renders_again_from_the_start(tmp_path, monkeypatch):
    monkeypatch.setattr(comp, "CHUNK", 2)
    pr, ep = _project(tmp_path), _ep(tmp_path)
    built = runner.built_path(pr, ep, "final")
    runs = _manim_writes(tmp_path, monkeypatch, pr, ep, built)
    with pytest.raises(runner.RenderError):
        runner._render(pr, ep, "final", None, built, True, _Count(fail_at=3), lambda s: None)
    ep.path.write_text(ep.path.read_text() + "# a new line of narration\n")
    runner._render(pr, ep, "final", None, built, True, _Count(), lambda s: None)
    assert len(runs) == 2


def test_a_draft_keeps_nothing(tmp_path, monkeypatch):
    pr, ep = _project(tmp_path), _ep(tmp_path)
    built = runner.built_path(pr, ep, "draft")
    _manim_writes(tmp_path, monkeypatch, pr, ep, built)
    with pytest.raises(runner.RenderError):
        runner._render(pr, ep, "draft", None, built, True, _Count(fail_at=1), lambda s: None)
    assert not built.with_suffix(".mov").exists() and not (pr.build_dir / ep.stem / "gpu_resume").exists()


def test_a_failed_manim_run_keeps_nothing(tmp_path, monkeypatch):
    pr, ep = _project(tmp_path), _ep(tmp_path)
    built = runner.built_path(pr, ep, "final")

    def fail(cmd, **kw):
        built.parent.mkdir(parents=True, exist_ok=True)
        _clear_clip(built.with_suffix(".mov"))
        return runner.subprocess.CompletedProcess(cmd, 1, "", "scene raised")

    monkeypatch.setattr(runner.subprocess, "run", fail)
    with pytest.raises(runner.RenderError, match="manim failed"):
        runner._render(pr, ep, "final", None, built, True, _Count(), lambda s: None)
    assert not built.with_suffix(".mov").exists() and not (pr.build_dir / ep.stem / "gpu_resume").exists()


def test_the_stamp_follows_the_kit_and_the_settings_too(tmp_path, monkeypatch):
    pr, ep = _project(tmp_path / "p"), None
    (tmp_path / "p").mkdir()
    ep = _ep(tmp_path / "p")
    kit = tmp_path / "kit"
    kit.mkdir()
    (kit / "episode.py").write_text("A = 1\n")
    monkeypatch.setattr(runner, "__file__", str(kit / "runner.py"))
    monkeypatch.delenv("MANIMVOX_CACHE", raising=False)
    first = runner._input_stamp(pr, ep, "final", None)
    (kit / "episode.py").write_text("A = 22\n")  # a checkout of the kit, edited
    second = runner._input_stamp(pr, ep, "final", None)
    monkeypatch.setenv("MANIMVOX_CACHE", str(tmp_path / "elsewhere"))
    assert len({first, second, runner._input_stamp(pr, ep, "final", None)}) == 3


def test_a_render_that_changes_project_files_keeps_no_resume_point(tmp_path, monkeypatch):
    monkeypatch.setattr(comp, "CHUNK", 2)
    pr, ep = _project(tmp_path), _ep(tmp_path)
    built = runner.built_path(pr, ep, "final")
    runs = _manim_writes(tmp_path, monkeypatch, pr, ep, built)
    real = runner.subprocess.run

    def run_and_write(cmd, **kw):
        (tmp_path / "assets").mkdir(exist_ok=True)
        (tmp_path / "assets" / f"made{len(runs)}.txt").write_text("written by the scene")
        return real(cmd, **kw)

    monkeypatch.setattr(runner.subprocess, "run", run_and_write)
    notes = []
    with pytest.raises(runner.RenderError) as err:
        runner._render(pr, ep, "final", None, built, True, _Count(fail_at=3), notes.append)
    assert "kept" not in str(err.value) and any("could not resume safely" in n for n in notes)
    assert not built.with_suffix(".mov").exists() and not (pr.build_dir / ep.stem / "gpu_resume").exists()


def test_a_failure_that_would_come_again_keeps_nothing(tmp_path, monkeypatch):
    from manimvox.gpu.backend import FrameRejected

    pr, ep = _project(tmp_path), _ep(tmp_path)
    built = runner.built_path(pr, ep, "final")
    _manim_writes(tmp_path, monkeypatch, pr, ep, built)

    class Rejects(_Count):
        def render(self, *a, **k):
            raise FrameRejected("shader does not compile")

    with pytest.raises(runner.RenderError) as err:
        runner._render(pr, ep, "final", None, built, True, Rejects(), lambda s: None)
    assert "kept" not in str(err.value)
    assert not built.with_suffix(".mov").exists() and not (pr.build_dir / ep.stem / "gpu_resume").exists()


def test_a_kept_render_says_where_and_how_big(tmp_path, monkeypatch):
    monkeypatch.setattr(comp, "CHUNK", 2)
    pr, ep = _project(tmp_path), _ep(tmp_path)
    built = runner.built_path(pr, ep, "final")
    _manim_writes(tmp_path, monkeypatch, pr, ep, built)
    with pytest.raises(runner.RenderError, match=r"kept \(\d+\.\d GB in .*gpu_resume\)"):
        runner._render(pr, ep, "final", None, built, True, _Count(fail_at=3), lambda s: None)


def test_the_resume_note_never_counts_past_the_episode(tmp_path, monkeypatch):
    monkeypatch.setattr(comp, "CHUNK", 4)
    pr, ep = _project(tmp_path), _ep(tmp_path)
    built = runner.built_path(pr, ep, "final")
    _manim_writes(tmp_path, monkeypatch, pr, ep, built)  # 5 frames: a chunk of 4, then one of 1
    import manimvox.post.encode as enc

    real_join = enc.join_chunks
    monkeypatch.setattr(enc, "join_chunks", lambda *a, **k: (_ for _ in ()).throw(OSError(errno.ENOSPC, "disk full")))
    with pytest.raises(runner.RenderError):  # every frame drawn, then the join fails
        runner._render(pr, ep, "final", None, built, True, _Count(), lambda s: None)
    monkeypatch.setattr(enc, "join_chunks", real_join)
    notes = []
    runner._render(pr, ep, "final", None, built, True, _Count(), notes.append)
    assert "gpu: 5 frames already composited are kept" in notes  # both chunks whole; not 8


def test_a_missing_file_or_a_cut_short_render_is_not_resumed(tmp_path, monkeypatch):
    monkeypatch.setattr(comp, "CHUNK", 2)
    pr, ep = _project(tmp_path), _ep(tmp_path)
    built = runner.built_path(pr, ep, "final")
    runs = _manim_writes(tmp_path, monkeypatch, pr, ep, built)
    e = runner.RenderError("gpu compose failed")
    e.__cause__ = FileNotFoundError(errno.ENOENT, "no such texture")
    assert not runner._worth_retrying(e)
    e.__cause__ = OSError(errno.ENOSPC, "disk full")
    assert runner._worth_retrying(e)
    with pytest.raises(runner.RenderError, match="kept"):
        runner._render(pr, ep, "final", None, built, True, _Count(fail_at=3), lambda s: None)
    with built.with_suffix(".mov").open("ab") as f:
        f.write(b"\0")  # the clear render is not the one the stamp was written for
    runner._render(pr, ep, "final", None, built, True, _Count(), lambda s: None)
    assert len(runs) == 2  # so Manim ran again


def test_a_stop_before_the_composite_keeps_an_earlier_resume_point(tmp_path, monkeypatch):
    monkeypatch.setattr(comp, "CHUNK", 2)
    pr, ep = _project(tmp_path), _ep(tmp_path)
    built = runner.built_path(pr, ep, "final")
    _manim_writes(tmp_path, monkeypatch, pr, ep, built)
    with pytest.raises(runner.RenderError, match="kept"):
        runner._render(pr, ep, "final", None, built, True, _Count(fail_at=3), lambda s: None)
    monkeypatch.setattr(runner, "_restore", lambda *a: (_ for _ in ()).throw(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        runner._render(pr, ep, "final", None, built, True, _Count(), lambda s: None)
    assert built.with_suffix(".mov").exists() and (pr.build_dir / ep.stem / "gpu_resume" / "stamp").exists()


def test_a_failure_after_manim_but_before_the_composite_leaves_no_clear_render(tmp_path, monkeypatch):
    pr, ep = _project(tmp_path), _ep(tmp_path)
    built = runner.built_path(pr, ep, "final")
    _manim_writes(tmp_path, monkeypatch, pr, ep, built)
    monkeypatch.setattr(runner, "_save", lambda *a: (_ for _ in ()).throw(OSError(errno.ENOSPC, "disk full")))
    with pytest.raises(OSError):
        runner._render(pr, ep, "final", None, built, True, _Count(), lambda s: None)
    assert not built.with_suffix(".mov").exists() and not (pr.build_dir / ep.stem / "gpu_resume").exists()


def test_a_changed_drawing_says_every_frame_is_drawn_again(tmp_path, monkeypatch):
    monkeypatch.setattr(comp, "CHUNK", 2)
    src = _clear_clip(tmp_path / "clear.mov", n=4)
    chunks, notes = tmp_path / "chunks", []
    comp.compose(src, [_layer(t0=0.0)], THEME, tmp_path / "a.mp4", _Count(), [blocks_path()], chunks=chunks, key="k")
    comp.compose(src, [_layer(t0=0.0)], THEME, tmp_path / "b.mp4", _Count(), [blocks_path()], chunks=chunks, key="k",
                 effects={"grain": 0.5}, note=notes.append)
    assert notes == ["gpu: the layers, theme, effects or renderer changed, so every frame is drawn again"]


def test_a_stop_says_where_the_work_is_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(comp, "CHUNK", 2)
    pr, ep = _project(tmp_path), _ep(tmp_path)
    built = runner.built_path(pr, ep, "final")
    _manim_writes(tmp_path, monkeypatch, pr, ep, built)

    class Stopped(_Count):
        def render(self, *a, **k):
            if len(self.calls) == 3:
                raise KeyboardInterrupt
            return super().render(*a, **k)

    notes = []
    with pytest.raises(KeyboardInterrupt):
        runner._render(pr, ep, "final", None, built, True, Stopped(), notes.append)
    assert any(n.startswith("the frames drawn so far are kept") for n in notes)
    assert built.with_suffix(".mov").exists()


def test_a_stop_just_after_the_resume_point_is_saved_keeps_it(tmp_path, monkeypatch):
    pr, ep = _project(tmp_path), _ep(tmp_path)
    built = runner.built_path(pr, ep, "final")
    _manim_writes(tmp_path, monkeypatch, pr, ep, built)
    monkeypatch.setattr(runner, "_compose", lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        runner._render(pr, ep, "final", None, built, True, _Count(), lambda s: None)
    assert built.with_suffix(".mov").exists() and (pr.build_dir / ep.stem / "gpu_resume" / "stamp").exists()



def test_a_full_disk_wrapped_in_our_errors_is_still_worth_keeping():
    from manimvox.post.options import PostError

    try:
        try:
            try:
                raise OSError(errno.ENOSPC, "No space left on device")
            except OSError as e:
                raise PostError("cannot write 00003.mp4") from e
        except PostError as e:
            raise runner.RenderError("gpu compose failed for ep01_x") from e
    except runner.RenderError as e:
        assert runner._worth_retrying(e)


def test_an_edit_that_keeps_the_time_and_size_still_changes_the_stamp(tmp_path):
    import os

    pr, ep = _project(tmp_path), _ep(tmp_path)
    st = ep.path.stat()
    first = runner._input_stamp(pr, ep, "final", None)
    ep.path.write_text(ep.path.read_text().replace("nebula-bg", "nebula-xy"))  # same size
    os.utime(ep.path, ns=(st.st_atime_ns, st.st_mtime_ns))  # and the same time, as a restore might leave it
    assert runner._input_stamp(pr, ep, "final", None) != first


def test_a_draft_leaves_a_finals_resume_point_alone(tmp_path, monkeypatch):
    monkeypatch.setattr(comp, "CHUNK", 2)
    pr, ep = _project(tmp_path), _ep(tmp_path)
    final = runner.built_path(pr, ep, "final")
    _manim_writes(tmp_path, monkeypatch, pr, ep, final)
    with pytest.raises(runner.RenderError, match="kept"):
        runner._render(pr, ep, "final", None, final, True, _Count(fail_at=3), lambda s: None)
    draft = runner.built_path(pr, ep, "draft")
    _manim_writes(tmp_path, monkeypatch, pr, ep, draft)
    runner._render(pr, ep, "draft", None, draft, True, _Count(), lambda s: None)
    assert (pr.build_dir / ep.stem / "gpu_resume" / "stamp").exists() and final.with_suffix(".mov").exists()


def test_a_one_frame_last_chunk_joins(tmp_path):
    paths = _chunks(tmp_path, [30, 30, 1])
    assert join_chunks(paths, np.zeros((2, 0), np.float32), tmp_path / "out.mp4", 30000 / 1001) == 61


def test_a_cut_short_chunk_is_drawn_again(tmp_path, monkeypatch):
    monkeypatch.setattr(comp, "CHUNK", 2)
    src = _clear_clip(tmp_path / "clear.mov", n=6)
    chunks = tmp_path / "chunks"
    with pytest.raises(BackendUnavailable):
        comp.compose(src, [_layer(t0=0.0)], THEME, tmp_path / "out.mp4", _Count(fail_at=5), [blocks_path()],
                     chunks=chunks, key="k")
    w = ChunkWriter(chunks / "00001.mp4", (64, 36), 10)  # chunk 1 loses a frame: one, not two
    w.add(_frame(0))
    w.close()
    be = _Count()
    assert comp.compose(src, [_layer(t0=0.0)], THEME, tmp_path / "out.mp4", be, [blocks_path()], chunks=chunks,
                        key="k") == 6
    assert [t for _v, t in be.calls] == [0.2, 0.3, 0.4, 0.5]  # chunk 0 kept; 1 drawn again, then the rest
