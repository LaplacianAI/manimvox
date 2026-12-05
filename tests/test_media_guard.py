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


def test_load_mesh_reads_only_the_documented_formats(tmp_path):
    from manimvox.kit.mesh import load_mesh

    f = tmp_path / "scene.dae"
    f.write_text("<COLLADA/>")
    with pytest.raises(ValueError, match="not a model format"):
        load_mesh(f)
