"""Read video frames, and write an H.264/AAC MP4 frame by frame with its audio kept in step."""
from __future__ import annotations

import contextlib
from collections.abc import Iterator
from fractions import Fraction
from pathlib import Path

import av
import numpy as np

from .._media import open_media
from .audio import RATE
from .options import PostError

AAC_FRAME = 1024


# The index (moov) before the media, so a browser starts playing before it has the whole file
FASTSTART = {"movflags": "+faststart"}


def decode_video(c, stream) -> Iterator[av.VideoFrame]:
    """The frames of `stream`, in order, past any packet the decoder rejects: footage with a few damaged packets
    (common in long Ogg/Theora and phone files) plays on from the next good one, as FFmpeg's own player does,
    instead of stopping the whole read."""
    for packet in c.demux(stream):
        try:
            yield from stream.decode(packet)
        except (av.error.InvalidDataError, av.error.ArgumentError):
            continue


def video_info(path: Path) -> tuple[int, int, Fraction]:
    """Width, height and frame rate of the first video stream."""
    try:
        with open_media(path) as c:
            if not c.streams.video:
                raise PostError(f"{Path(path).name} has no video")
            s = c.streams.video[0]
            return s.codec_context.width, s.codec_context.height, Fraction(s.average_rate or 30)
    except (av.error.FFmpegError, OSError) as e:
        raise PostError(f"cannot read {Path(path).name}: {e}") from e


def frame_count(path: Path) -> int:
    """How many frames the first video stream holds, counted from its packets (one frame each), not estimated
    from the container's duration."""
    try:
        with open_media(path) as c:
            if not c.streams.video:
                raise PostError(f"{Path(path).name} has no video")
            return sum(1 for p in c.demux(c.streams.video[0]) if p.size)
    except (av.error.FFmpegError, OSError) as e:
        raise PostError(f"cannot read {Path(path).name}: {e}") from e


def frames(path: Path, size: tuple[int, int] | None = None, fmt: str = "rgb24") -> Iterator[tuple[float, np.ndarray]]:
    """(time in seconds, frame) for every frame of `path`, scaled to `size` if it differs: RGB, or RGBA with
    `fmt="rgba"` (a transparent render keeps its alpha)."""
    try:
        with open_media(path) as c:
            s = c.streams.video[0]
            for f in decode_video(c, s):
                t = float(f.pts * s.time_base) if f.pts is not None else 0.0
                if size and (f.width, f.height) != size:
                    f = f.reformat(width=size[0], height=size[1])
                yield t, f.to_ndarray(format=fmt)
    except (av.error.FFmpegError, OSError) as e:
        raise PostError(f"cannot read {Path(path).name}: {e}") from e


class Writer:
    """RGB frames in through `add`, float stereo audio in through `audio`. After each frame, queued audio is
    encoded up to the video's time; `sync` pads or cuts the queue so the audio ends where the video does."""

    def __init__(self, dst: Path, size: tuple[int, int], fps, crf: int = 18, preset: str = "medium"):
        self.fps = Fraction(fps).limit_denominator(1001)
        self.c = av.open(str(dst), "w", options=FASTSTART)
        self.v = self.c.add_stream("libx264", rate=self.fps)
        self.v.width, self.v.height = size
        self.v.pix_fmt = "yuv420p"
        self.v.options = {"crf": str(crf), "preset": preset}
        self.a = self.c.add_stream("aac", rate=RATE, layout="stereo")
        self.a.bit_rate = 192_000
        self.frames = 0
        self.written = 0  # audio samples encoded
        self._queue = np.zeros((2, 0), np.float32)

    @property
    def queued_until(self) -> float:
        """Seconds of sound handed in so far (encoded or waiting)."""
        return (self.written + self._queue.shape[1]) / RATE

    def _video_samples(self) -> int:
        return round(self.frames * RATE / self.fps)

    def add(self, rgb: np.ndarray) -> None:
        f = av.VideoFrame.from_ndarray(np.ascontiguousarray(rgb), format="rgb24")
        f.pts = self.frames  # count frames: the source's time base and pts gaps never reach the encoder
        f.time_base = 1 / self.fps  # one tick a frame; PyAV 18 has no codec time base before the first encode
        self.frames += 1
        for p in self.v.encode(f):
            self.c.mux(p)
        self._drain(self._video_samples())

    def audio(self, samples: np.ndarray) -> None:
        self._queue = np.concatenate([self._queue, np.asarray(samples, np.float32)], axis=1)

    def sync(self) -> None:
        want = self._video_samples() - self.written
        have = self._queue.shape[1]
        if have < want:
            self._queue = np.concatenate([self._queue, np.zeros((2, want - have), np.float32)], axis=1)
        else:
            self._queue = self._queue[:, :max(0, want)]

    def _encode(self, chunk: np.ndarray) -> None:
        fr = av.AudioFrame.from_ndarray(np.ascontiguousarray(chunk), format="fltp", layout="stereo")
        fr.sample_rate = RATE
        fr.pts = self.written
        fr.time_base = Fraction(1, RATE)
        self.written += chunk.shape[1]
        for p in self.a.encode(fr):
            self.c.mux(p)

    def _drain(self, upto: int) -> None:
        while self._queue.shape[1] >= AAC_FRAME and self.written + AAC_FRAME <= upto:
            self._encode(self._queue[:, :AAC_FRAME])
            self._queue = self._queue[:, AAC_FRAME:]

    def close(self) -> None:
        self.sync()
        while self._queue.shape[1]:
            n = min(AAC_FRAME, self._queue.shape[1])
            self._encode(self._queue[:, :n])
            self._queue = self._queue[:, n:]
        for p in self.v.encode():
            self.c.mux(p)
        for p in self.a.encode():
            self.c.mux(p)
        self.c.close()

    def abort(self) -> None:
        with contextlib.suppress(Exception):  # the file is deleted next; a failed close changes nothing
            self.c.close()


class ChunkWriter:
    """RGB frames in, a video-only H.264 MP4 out, with `Writer`'s codec, pixel format and quality settings, so
    `join_chunks` can copy several of them into one file without decoding them again. Each chunk starts on a
    keyframe of its own."""

    def __init__(self, dst: Path, size: tuple[int, int], fps, crf: int = 18, preset: str = "medium"):
        self.fps = Fraction(fps).limit_denominator(1001)
        self.c = av.open(str(dst), "w")
        self.v = self.c.add_stream("libx264", rate=self.fps)
        self.v.width, self.v.height = size
        self.v.pix_fmt = "yuv420p"
        self.v.options = {"crf": str(crf), "preset": preset}
        self.frames = 0

    def add(self, rgb: np.ndarray) -> None:
        f = av.VideoFrame.from_ndarray(np.ascontiguousarray(rgb), format="rgb24")
        f.pts = self.frames
        f.time_base = 1 / self.fps
        self.frames += 1
        for p in self.v.encode(f):
            self.c.mux(p)

    def close(self) -> None:
        for p in self.v.encode():
            self.c.mux(p)
        self.c.close()

    def abort(self) -> None:
        with contextlib.suppress(Exception):
            self.c.close()


def join_chunks(chunks: list[Path], audio: np.ndarray, dst: Path, fps) -> int:
    """Copy the H.264 of `chunks` (from `ChunkWriter`, in order) into one MP4 with `audio` (stereo float at RATE), cut
    or padded to the video's length, as `Writer` does. Nothing is decoded or encoded again but the sound. Returns the
    number of frames. Raises PostError when the chunks were not encoded alike (they cannot be joined by copying)."""
    fps = Fraction(fps).limit_denominator(1001)
    if not chunks:
        raise PostError("no chunks to join")
    total = sum(frame_count(c) for c in chunks)
    want = round(total * RATE / fps)  # the sound cut or padded to the video, as Writer.sync does
    sound = np.asarray(audio, np.float32)[:, :want]
    if sound.shape[1] < want:
        sound = np.concatenate([sound, np.zeros((2, want - sound.shape[1]), np.float32)], axis=1)
    out = av.open(str(dst), "w", options=FASTSTART)
    try:
        frames, v, a, extradata, first, done = 0, None, None, None, None, 0

        def sound_until(upto: int) -> int:
            """Encode the sound up to sample `upto`, so it is interleaved with the video as Writer writes it."""
            i = done
            while i < min(upto, want):
                n = min(AAC_FRAME, want - i)
                fr = av.AudioFrame.from_ndarray(np.ascontiguousarray(sound[:, i:i + n]), format="fltp",
                                                layout="stereo")
                fr.sample_rate, fr.pts, fr.time_base = RATE, i, Fraction(1, RATE)
                for p in a.encode(fr):
                    out.mux(p)
                i += n
            return i

        for path in chunks:
            with av.open(str(path)) as inp:
                s = inp.streams.video[0]
                shape = (s.codec_context.width, s.codec_context.height)  # the rate is `fps`; an estimate may vary
                if v is None:
                    v, first = out.add_stream_from_template(s), shape
                    extradata = bytes(s.codec_context.extradata or b"")
                    a = out.add_stream("aac", rate=RATE, layout="stereo")
                    a.bit_rate = 192_000
                elif bytes(s.codec_context.extradata or b"") != extradata or shape != first:
                    raise PostError(f"{path.name} was encoded differently from the chunks before it")
                shift = None
                count = 0
                for pkt in inp.demux(s):
                    if pkt.dts is None or not pkt.size:  # the demuxer's empty last packet; as frame_count counts
                        continue
                    if shift is None:
                        shift = round(frames / fps / pkt.time_base)  # this chunk starts where the last one ended
                    pkt.pts += shift
                    pkt.dts += shift
                    at = round(float(pkt.dts * pkt.time_base) * RATE)  # before muxing, which may rescale it
                    pkt.stream = v
                    out.mux(pkt)
                    count += 1
                    done = sound_until(at)
                frames += count
        if frames != total:
            raise PostError(f"the chunks hold {frames} frames, but {total} were counted")
        done = sound_until(want)
        for p in a.encode():
            out.mux(p)
        out.close()
    except BaseException:
        with contextlib.suppress(Exception):
            out.close()
        Path(dst).unlink(missing_ok=True)
        raise
    return frames
