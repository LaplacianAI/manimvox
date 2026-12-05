"""Open a media file someone handed manimvox (footage, music, a downloaded asset, a voice sample) as data only.

A file that is really a playlist or a stream description (HLS .m3u8, an ffconcat list, a DASH manifest, an SDP
session) makes FFmpeg open the files or addresses written inside it, which can be anywhere on disk or the network.
Those are refused before FFmpeg sees them, and the container may open nothing but local files. Every read of an
input file goes through open_media; only writers, and a re-read of the file just written, call av.open directly.
"""
from __future__ import annotations

from pathlib import Path

# how each text format that points at other files or addresses begins (after leading space or a byte-order mark)
POINTERS = (b"#EXTM3U", b"ffconcat", b"<?xml", b"<MPD", b"v=0")
# nested opens (segments, external tracks) may use the local file protocol only: no network, no pipes, no subfile
FILE_ONLY = {"protocol_whitelist": "file"}


class NotMedia(OSError):
    """The file is a list of other files or addresses, not media. An OSError, like a file that cannot be opened,
    so every caller that turns a read failure into its own error (PostError, VoiceError, MediaError) handles it."""


def check_media(path: str | Path) -> None:
    """Raise NotMedia when the file starts like a playlist or stream description."""
    with open(path, "rb") as f:
        head = f.read(64).lstrip(b"\xef\xbb\xbf \t\r\n")
    if head.startswith(POINTERS):
        raise NotMedia(f"{Path(path).name} is a playlist or stream description, not a media file: manimvox opens "
                       "only media files, never the files or addresses such a list points at")


def open_media(path: str | Path, **kwargs):
    """av.open for reading a file someone supplied: refuses playlists, and opens nothing but local files."""
    import av

    check_media(path)
    return av.open(str(path), options=dict(FILE_ONLY, **kwargs.pop("options", {})), **kwargs)
