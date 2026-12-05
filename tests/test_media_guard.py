"""Files someone hands manimvox are opened as data: a playlist that points at other files is refused."""
import av
import numpy as np
import pytest

from manimvox._media import NotMedia, check_media, open_media


@pytest.fixture
def outside_segment(tmp_path):
    """An MPEG-TS clip outside the project, and the project folder next to it."""
    (tmp_path / "proj").mkdir()
    (tmp_path / "outside").mkdir()
    seg = tmp_path / "outside" / "secret.ts"
    with av.open(str(seg), "w", format="mpegts") as out:
        s = out.add_stream("mpeg2video", rate=10)
        s.width, s.height, s.pix_fmt = 64, 64, "yuv420p"
        for _ in range(5):
            for p in s.encode(av.VideoFrame.from_ndarray(np.zeros((64, 64, 3), np.uint8), format="rgb24")):
                out.mux(p)
        for p in s.encode():
            out.mux(p)
    return tmp_path / "proj", seg


def test_plain_av_open_would_follow_a_playlist_out_of_the_project(outside_segment):
    proj, seg = outside_segment  # the reason open_media exists: FFmpeg itself reads the outside file
    pl = proj / "clip.m3u8"
    pl.write_text(f"#EXTM3U\n#EXT-X-TARGETDURATION:2\n#EXTINF:1.0,\n{seg}\n#EXT-X-ENDLIST\n")
    with av.open(str(pl)) as c:
        assert sum(1 for _ in c.decode(video=0)) > 0


@pytest.mark.parametrize("name,text", [
    ("clip.m3u8", "#EXTM3U\n#EXTINF:1.0,\n../outside/secret.ts\n"),
    ("clip.mp4", "﻿  #EXTM3U\n../outside/secret.ts\n"),
    ("list.txt", "ffconcat version 1.0\nfile ../outside/secret.ts\n"),
    ("dash.mpd", "<?xml version='1.0'?><MPD></MPD>"),
    ("sess.sdp", "v=0\no=- 0 0 IN IP4 127.0.0.1\n"),
])
def test_open_media_refuses_playlists_and_stream_descriptions(outside_segment, name, text):
    proj, _ = outside_segment
    p = proj / name
    p.write_text(text, encoding="utf-8")
    with pytest.raises(NotMedia, match="not a media file"):
        open_media(p)


def test_open_media_opens_real_media(outside_segment):
    _, seg = outside_segment
    check_media(seg)
    with open_media(seg) as c:
        assert c.streams.video


def test_probe_refuses_a_playlist(outside_segment):
    from manimvox.edit.probe import probe

    proj, seg = outside_segment
    pl = proj / "clip.m3u8"
    pl.write_text(f"#EXTM3U\n#EXTINF:1.0,\n{seg}\n")
    with pytest.raises(ValueError, match="not a media file"):
        probe(pl)


def _playlist(outside_segment, name="music.mp3"):
    proj, seg = outside_segment
    pl = proj / name
    pl.write_text(f"#EXTM3U\n#EXTINF:1.0,\n{seg}\n")
    return pl


def test_each_reader_turns_a_refused_playlist_into_its_own_error(outside_segment):
    from manimvox.edit.probe import MediaError, probe
    from manimvox.post.audio import read_audio
    from manimvox.post.encode import frame_count, video_info
    from manimvox.post.options import PostError
    from manimvox.voice.base import VoiceError
    from manimvox.voice.convert import to_wav

    pl = _playlist(outside_segment)
    with pytest.raises(PostError, match="not a media file"):
        read_audio(pl)
    with pytest.raises(VoiceError, match="not a media file"):
        to_wav(pl, pl.with_suffix(".wav"))
    with pytest.raises(MediaError, match="not a media file"):
        probe(pl)
    for read in (video_info, frame_count):
        with pytest.raises(PostError, match="not a media file"):
            read(_playlist(outside_segment, "part.mp4"))


def test_load_mesh_reads_only_the_documented_formats(tmp_path):
    from manimvox.kit.mesh import load_mesh

    f = tmp_path / "scene.dae"
    f.write_text("<COLLADA/>")
    with pytest.raises(ValueError, match="not a model format"):
        load_mesh(f)


def _gltf(folder, uri):
    """A one-triangle glTF whose vertex buffer lives in another file, named by `uri`."""
    import json
    import struct

    data = struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0)
    f = folder / "tri.gltf"
    f.write_text(json.dumps({
        "asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
        "buffers": [{"uri": uri, "byteLength": len(data)}],
        "bufferViews": [{"buffer": 0, "byteLength": len(data)}],
        "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3",
                       "min": [0, 0, 0], "max": [1, 1, 0]}],
    }))
    return f, data


def test_a_gltf_reads_its_buffers_only_from_its_own_folder(tmp_path):
    pytest.importorskip("trimesh")
    from manimvox.kit.mesh import load_mesh

    (tmp_path / "model").mkdir()
    f, data = _gltf(tmp_path / "model", "tri.bin")
    (tmp_path / "model" / "tri.bin").write_bytes(data)
    assert load_mesh(f) is not None  # beside the model: read

    f, data = _gltf(tmp_path / "model", "../outside.bin")
    (tmp_path / "outside.bin").write_bytes(data)
    with pytest.raises(ValueError, match="cannot read"):
        load_mesh(f)
