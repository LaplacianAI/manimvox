"""Episode: title card, chapters, narration in step with the picture, recap; subtitles and layout snapshots."""
from __future__ import annotations

import json
import os
from contextlib import contextmanager
from pathlib import Path

import numpy as np
from manim import (
    BOLD,
    DEGREES,
    DOWN,
    LEFT,
    NORMAL,
    ORIGIN,
    RIGHT,
    UL,
    UP,
    Circle,
    Create,
    Dot,
    FadeIn,
    FadeOut,
    Group,
    GrowFromCenter,
    GrowFromEdge,
    Indicate,
    LaggedStart,
    Line,
    ManimColor,
    MarkupText,
    Paragraph,
    ReplacementTransform,
    Scene,
    SVGMobject,
    Text,
    ThreeDScene,
    Transform,
    VGroup,
    config,
    interpolate_color,
    smooth,
)

from ..voice import VoiceError, spoken_form, synth_cached
from ..voice.loudness import DEFAULT_LOUDNESS
from ._context import NOTTS, PROJECT, STEM, THEME, VOICE
from .colours import ACCENT, BG, INK, LINE, MUTED, PANEL, TEAL
from .components import box, bullets, heading
from .ground import ground_mobject
from .motion import COVER, words_in
from .motion import dip as _dip
from .shading import LitCamera
from .text import STAGE_BOTTOM, STAGE_CENTER, STAGE_TOP, P, T

# With GPU layers Manim renders clear, and the compositor reads its frames as premultiplied: a clear pixel must be
# (0, 0, 0, 0). Cairo leaves the background colour in pixels it never draws (at alpha 0), so it is black then; the
# compositor paints the theme's background and ground itself.
# rendered clear, for the compositor to draw the ground, GPU layers and shots under: with GPU layers or shots
CLEAR = os.environ.get("MANIMVOX_GPU") == "1" or os.environ.get("MANIMVOX_SHOTS") == "1"
config.background_color = "#000000" if CLEAR else BG
WORDS_PER_SECOND = 2.6
PAD = 0.7  # silence after every line: the viewer looks at what just changed before the next sentence
SEAM_PAD = 0.25  # after a line spoken over a chapter seam: the new scene is what the viewer looks at next
LOOK = 0.8  # steps() finishes this long (at most a quarter of the line) before the line ends
STAGE = [-6.6, STAGE_BOTTOM, 6.6, STAGE_TOP]


def _step_slot(dur, n, lead=0.0):
    """Seconds per animation when steps() spreads n of them over a line of `dur` seconds,
    leaving the last picture on screen for a moment before the line ends."""
    look = min(LOOK, 0.25 * dur)
    return max(0.3, (dur - lead - look) / max(1, n))


def _require_words(spoken):
    if not spoken.strip():
        raise VoiceError("empty narration line: every say/steps/narrate needs words to speak")


def _srt_time(t):
    ms = round(t * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


# ------------------------------------------------------------------ episode
class Episode(Scene):
    EP = 0
    TITLE = ""
    TAGLINE = ""
    NCHAP = 1
    SERIES = PROJECT.series if PROJECT else "Explained"  # as written: a brand may forbid capitals
    question = None  # set by intro(question=...), answered on screen by outro(answer=...)
    CHROME = ("label", "bar")  # what stays on every frame after intro(): "label" (episode and chapter), "bar" (progress)

    def construct(self):
        self._subs = []
        self._chap_i = 0
        self._chrome = []
        self._seams = []  # the transition of each chapter, for the layout snapshot
        self._intro_card = None
        self._gpu_layers = []
        # With GPU layers the compositor draws the ground under them, and Manim renders with a clear background
        self._shots = []
        self._ground = None if CLEAR else ground_mobject()
        if self._ground is not None:
            self.add(self._ground)
            self._pin(self._ground)
        self._chap_label = None
        self._bar = None
        self._frames = []
        self.build()
        self._write_srt()
        self._write_layout()
        self._write_gpu()
        self._write_shots()

    def build(self):
        raise NotImplementedError

    def gpu(self, block, shown=True, seed=1, **values):
        """A GPU layer under the picture (experimental, feature "gpu"): the GPU block `block` with its uniforms set
        by `values` (a number, or a theme role name such as "accent"). It is on screen from now when `shown`, else
        it waits for show(). Returns a handle whose show(), hide(), pulse() and set(**values) are animations:
        `self.say("...", sky.show())`. Needs series.json "post": {"gpu": {"enabled": true}}."""
        from .gpu import new_layer

        h = new_layer(self, block, shown=shown, seed=seed, **values)
        self._gpu_layers.append(h.layer)
        return h

    def shot(self, name, place="full", box=None, shown=True):
        """A realistic 3D shot under the picture (experimental, feature "shots"): shots/<name>.json, rendered by a
        3D engine for as long as it is on screen. It is on screen from now when `shown`, else it waits for show().
        `place="framed"` with `box=` a mobject draws it inside that mobject's bounds instead of the whole frame.
        Returns a handle whose show(), hide() and mark(NAME) are animations: `self.say("...", heart.mark("beat"))`
        places the shot's mark "beat" on that line."""
        from .shots import new_shot

        h = new_shot(self, name, place=place, box=box, shown=shown)
        self._shots.append(h.layer)
        return h

    def begin_animations(self):
        # A GPU verb's event is recorded here, once play() has applied its run_time and rate_func, so it gets the
        # time it really plays for, and its own start inside a LaggedStart or Succession
        self._gpu_plays = getattr(self, "_gpu_plays", 0) + 1  # this play's own number, for any renderer
        if self._gpu_layers or self._shots:
            from .gpu import stamp

            for anim in self.animations:
                stamp(anim, self.time, play=self._gpu_plays)
        super().begin_animations()

    # -- narration ---------------------------------------------------------
    @contextmanager
    def narrate(self, text, tts=None, pad=PAD):
        """Play the voice line; animations inside the block run over it.
        On exit, waits until the line (plus `pad`) has finished."""
        spoken = spoken_form(tts or text, PROJECT.pron if PROJECT else [])
        _require_words(spoken)
        if NOTTS:
            path, dur = None, max(1.4, len(spoken.split()) / WORDS_PER_SECOND)
        else:
            speed = PROJECT.speed if PROJECT else 1.0
            cache = PROJECT.cache_dir if PROJECT else Path(".manimvox/tts")
            loudness = PROJECT.loudness if PROJECT else DEFAULT_LOUDNESS
            path, dur = synth_cached(VOICE, spoken, speed, cache, loudness)
        t0 = self.time
        if path is not None:
            # Not self.add_sound(): Manim silently drops a sound added right after an animation it
            # served from its cache (skip_animations stays set until the next play), which loses
            # whole narration lines on any re-render. The file writer has no such check.
            mgr = self._get_manager()
            mgr.file_writer.add_sound(str(path), mgr.time)
        yield dur
        self._subs.append((t0, t0 + dur, text))
        rest = dur + pad - (self.time - t0)
        if rest > 2 / config.frame_rate:
            self.wait(rest)
        self._snapshot()

    def say(self, text, *anims, run_time=1.0, tts=None, pad=PAD, lag_ratio=0.0):
        """Voice line + animations played together at its start."""
        with self.narrate(text, tts=tts, pad=pad) as dur:
            if anims:
                rt = min(run_time, max(0.4, dur))
                if lag_ratio:
                    self.play(LaggedStart(*anims, lag_ratio=lag_ratio), run_time=rt)
                else:
                    self.play(*anims, run_time=rt)

    def steps(self, text, anims, run_time=0.7, tts=None, pad=PAD, lead=0.0):
        """Voice line with `anims` spread evenly across it, the last one finishing a moment
        before the line ends. Each item is an Animation or a list of Animations played together."""
        with self.narrate(text, tts=tts, pad=pad) as dur:
            if lead:
                self.wait(lead)
            slot = _step_slot(dur, len(anims), lead)
            for a in anims:
                group = a if isinstance(a, (list, tuple)) else [a]
                rt = min(run_time, slot)
                self.play(*group, run_time=rt)
                if slot - rt > 2 / config.frame_rate:
                    self.wait(slot - rt)

    def beat(self, seconds=1.0):
        """A silent hold after a key reveal, so the picture lands before the next line."""
        self.wait(seconds)

    # -- structure ---------------------------------------------------------
    def stage(self):
        """Everything on screen except the header and progress bar."""
        chrome = set(map(id, self._chrome))
        if self._ground is not None:
            chrome.add(id(self._ground))
        return [m for m in self.mobjects if id(m) not in chrome]

    def clear(self, shift=LEFT * 0.7, run_time=0.55, how=None, keep=()):
        """Transition: sweep the stage away, except the mobjects in `keep`. `how` is "left" (slide out to
        `shift`, the default), "blur" (fade with a slight shrink), "down" (sink away) or "dip" (dim to black briefly)."""
        mobs = [m for m in self.stage() if not any(m is k for k in keep)]
        if how not in (None, "left", "blur", "down", "dip"):
            raise ValueError(f"clear: how must be left, blur, down or dip, got {how!r}")
        if not mobs:
            return
        if how == "blur":
            outs = [FadeOut(m, scale=0.96) for m in mobs]
        elif how == "down":
            outs = [FadeOut(m, shift=DOWN * 0.7) for m in mobs]
        elif how == "dip":
            outs = [FadeOut(m) for m in mobs] + [_dip(run_time)]
        else:
            outs = [FadeOut(m, shift=shift) for m in mobs]
        self.play(*outs, run_time=run_time)

    def _single_video(self):
        """True when the project lists exactly one episode: no episode numbers, no repeated series name."""
        return PROJECT is not None and len(PROJECT.episodes) == 1

    def intro(self, narration, tts=None, question=None, card=True, leave=()):
        """Title card, then it settles into the persistent header. Anything drawn before intro()
        (a cold open) is swept away first. `question` replaces the tagline on the card and is
        what outro(answer=...) answers.
        With `card=False` there is no card and no motif, and the cold open stays on screen: the title
        arrives as kinetic type over it (word by word), holds through the narration, then fades.
        The header and progress bar are still added, as far as CHROME allows. `leave` is the cold open's
        mobjects that go with the title, so the next scene does not need a clear of its own."""
        self._intro_card = card
        if not card:
            return self._intro_over_picture(narration, tts, question, leave)
        self.clear()
        self._flat()
        self.question = question
        single = self._single_video()
        series = T(self.SERIES, 20, ACCENT, BOLD)
        epno = T(f"EPISODE {self.EP:02d}", 20, MUTED, BOLD)
        if not single:
            top = VGroup(series, Dot(radius=0.04, color=MUTED), epno).arrange(RIGHT, buff=0.22)
        elif self.SERIES.strip() != self.TITLE.strip():
            top = VGroup(series)
        else:
            top = None
        # With a mark on the right (left edge x≈2.8), the text block must stop short of it.
        wide = 8.4 if THEME.mark_svg else 11.5
        title = P(self.TITLE, 62, INK, max_w=wide, weight=BOLD)
        rule = Line(LEFT * 1.2, RIGHT * 1.2).set_stroke(ACCENT, 6)
        tag = P(question or self.TAGLINE, 26, MUTED, max_w=min(wide, 10.5))
        g = VGroup(*([top] if top is not None else []), title, rule, tag).arrange(DOWN, aligned_edge=LEFT, buff=0.38)
        g.move_to(ORIGIN).set_x(-6.0 + g.width / 2)
        motif = self.motif()
        with self.narrate(narration, tts=tts):
            self.play(Create(motif), *([FadeIn(top, shift=RIGHT * 0.4)] if top is not None else []), run_time=0.8)
            self.play(FadeIn(title, shift=UP * 0.3), GrowFromEdge(rule, LEFT), run_time=0.9)
            self.play(FadeIn(tag, shift=UP * 0.2), run_time=0.6)
        outs = [FadeOut(VGroup(title, rule, tag, motif), shift=LEFT * 0.6)]
        self._dock_chrome(outs, top)

    def _dock_chrome(self, outs, top=None):
        """Add the persistent header and progress bar that CHROME asks for, playing `outs` with them.
        `top` is the card's series line, which becomes the header (or fades if there is no header)."""
        chrome = []
        if "label" in self.CHROME:
            single = self._single_video()
            label = T(self.TITLE if single else f"EP {self.EP:02d}  ·  {self.TITLE}", 15, MUTED, BOLD, max_w=7.5)
            label.move_to([-6.75 + label.width / 2, 3.72, 0])
            outs.append(ReplacementTransform(top, label) if top is not None else FadeIn(label))
            chrome.append(label)
        elif top is not None:
            outs.append(FadeOut(top))
        if "bar" in self.CHROME:
            track = Line([-7.2, -3.93, 0], [7.2, -3.93, 0]).set_stroke(LINE, 5)
            bar = Line([-7.2, -3.93, 0], [-7.15, -3.93, 0]).set_stroke(ACCENT, 5)
            outs += [FadeIn(track), FadeIn(bar)]
            chrome += [track, bar]
            self._bar = bar
        self.play(*outs, run_time=0.8 if chrome else 0.45)
        self._chrome = chrome
        if chrome:
            self._pin(*chrome)

    def _intro_over_picture(self, narration, tts, question, leave=()):
        """intro(card=False): the title as kinetic type over whatever is already on stage."""
        self._flat()
        self.question = question
        title = P(self.TITLE, 56, INK, max_w=11.5, weight=BOLD, align="center").move_to([0, 2.0, 0])
        with self.narrate(narration, tts=tts):
            self.play(words_in(title))
        self._dock_chrome([FadeOut(title), *[FadeOut(m) for m in leave]])

    def motif(self):
        """The title card's decoration, bottom right. The project's own mark when
        series.json gives one (theme.mark_svg, drawn in the accent), else two rings."""
        svg = THEME.mark_svg
        if svg:
            m = SVGMobject(str(PROJECT.root / svg))
            # A solid tint, not a translucent accent: edges must not show through a node.
            tint = interpolate_color(ManimColor(BG), ManimColor(ACCENT), 0.42)
            for part in m.family_members_with_points():
                filled = part.get_fill_opacity() > 0  # read before recolouring: an outline stays an outline
                part.set_fill(tint, 1 if filled else 0).set_stroke(tint, 0 if filled else 3)
            return m.scale_to_fit_height(4.2).move_to([4.9, -1.4, 0])
        ring1 = Circle(radius=3.4).set_stroke(ACCENT, 2, 0.14).move_to([5.6, -2.2, 0])
        ring2 = Circle(radius=2.2).set_stroke(TEAL, 2, 0.12).move_to([5.6, -2.2, 0])
        return VGroup(ring1, ring2)

    def chapter(self, title, narration=None, tts=None, bridge=None, bridge_tts=None, transition=None, keep=(),
                number=True, card=True, entrance=None):
        """Transition into a new chapter: big title, then it docks top-right. `bridge` is a
        "So... / But..." line spoken over the finished picture before it is cleared.
        `number=False` drops the faded chapter numeral. `keep` is the mobjects carried across the seam:
        everything else on the stage is cleared. `transition` replaces the plain clear:
        a string ("blur", "down" or "dip", as in clear(how=...)), or what a motion helper returns:
        zoom_through(mob), flood(mob, colour), iris(point), dip(), or whip(direction), which waits for the
        stage. chapter() plays its animations, then removes the old stage (except `keep`).
        `entrance` is how the card's title arrives: a title helper such as words_in, letters_in or blur_in
        (the default fades it up). `card=False` draws no card at all: `narration` is spoken while the seam plays,
        so the transition is never silent, and the title only becomes the docked label when CHROME has one."""
        if bridge:
            with self.narrate(bridge, tts=bridge_tts):
                pass
        if not card:
            if narration:
                # The seam stretches to fill its line (up to 2 s) and the line keeps only a short pause,
                # so the new scene starts as the voice finishes instead of after an empty frame.
                with self.narrate(narration, tts=tts, pad=SEAM_PAD) as dur:
                    self._leave(transition, keep, fill=min(dur, 2.0))
            else:
                self._leave(transition, keep)
            self._flat()
            self._chap_i += 1
            return self._dock_chapter(title, [], None)
        self._leave(transition, keep)
        self._flat()
        self._chap_i += 1
        num = T(f"{self._chap_i:02d}", 150, ACCENT, BOLD).set_opacity(0.16) if number else None
        ttl = P(title, 52, INK, max_w=10.5, weight=BOLD, align="center")
        rule = Line(LEFT * 0.9, RIGHT * 0.9).set_stroke(ACCENT, 6).next_to(ttl, DOWN, buff=0.35)
        if num is not None:
            num.next_to(ttl, UP, buff=0.1)
        VGroup(*([num] if num is not None else []), ttl, rule).move_to(ORIGIN)
        anims = ([FadeIn(num, scale=1.3)] if num is not None else []) + [entrance(ttl) if entrance else FadeIn(ttl, shift=UP * 0.35), GrowFromCenter(rule)]
        if narration:
            self.say(narration, *anims, run_time=0.8, tts=tts)
        else:
            self.play(*anims, run_time=0.8)
            self.wait(1.0)
        outs = ([FadeOut(num)] if num is not None else []) + [FadeOut(rule)]
        self._dock_chapter(title, outs, ttl)

    def _dock_chapter(self, title, outs, ttl):
        """Dock the chapter's title top-right (as far as CHROME allows) and move the progress bar on."""
        dock = None
        if "label" in self.CHROME:
            dock = T(f"{self._chap_i:02d}  {title}", 15, ACCENT, BOLD, max_w=5.5)
            dock.move_to([6.75 - dock.width / 2, 3.72, 0])
            outs.append(ReplacementTransform(ttl, dock) if ttl is not None else FadeIn(dock))
        elif ttl is not None:
            outs.append(FadeOut(ttl))
        if self._chap_label is not None:
            outs.append(FadeOut(self._chap_label))
            self._chrome.remove(self._chap_label)
            self._chap_label = None
        if self._bar is not None:
            frac = min(1.0, self._chap_i / max(1, self.NCHAP))
            new_bar = Line([-7.2, -3.93, 0], [-7.2 + 14.4 * frac, -3.93, 0]).set_stroke(ACCENT, 5)
            outs.append(Transform(self._bar, new_bar))
        if outs:
            self.play(*outs, run_time=0.7)
        if dock is not None:
            self._chap_label = dock
            self._chrome.append(dock)
            self._pin(dock)

    def _leave(self, transition, keep, fill=0.0):
        """Take the old stage off screen for chapter(): a plain clear, a named one, or a motion helper's animation."""
        if transition is None or isinstance(transition, str):
            self._seams.append(transition or "clear")
            return self.clear(how=transition, keep=keep, run_time=max(0.55, fill))
        self._seams.append(getattr(transition, "mv_kind", type(transition).__name__))
        old = [m for m in self.stage() if not any(m is k for k in keep)]
        anims = transition(old) if callable(transition) else transition
        # A kept mobject rides above the flood or iris that covers the old stage, then goes back to its own depth.
        depths = [(m, m.z_index) for m in keep]
        for m, z in depths:
            m.set_z_index(max(z, COVER + 1))
        anims = list(anims) if isinstance(anims, (list, tuple)) else [anims]
        longest = max((a.run_time for a in anims), default=0.0)
        self.play(*anims, **({"run_time": fill} if fill > longest else {}))
        self.remove(*[m for m in self.stage() if not any(m is k for k in keep)])
        for m, z in depths:
            m.set_z_index(z)

    def outro(self, recap, narration, next_title=None, tts=None, next_label="NEXT", answer=None, answer_tts=None,
              end=None, keep=()):
        """Recap bullets and a pointer to the next episode. The last episode can
        point elsewhere instead: next_label="READ", next_title="docs/design.md".
        `answer` is spoken first, on screen under the question given to intro().
        An empty `recap` skips the Recap heading and bullets, keeps the answer on screen,
        and `narration` is still spoken over it.
        `end` (a line, or a list of up to 3) is a built end card: its lines are carried in word by word
        and a rule is wiped in under them.
        `keep` is the mobjects that stay on screen for the answer, such as the opening's picture brought back:
        the answer goes in the larger free band above or below them. The recap and end card clear them.
        With nothing new to show (no recap, answer, end card or next title), the last picture stays on screen
        while `narration` is spoken over it, instead of a blank frame."""
        if recap or answer or end or next_title:
            self.clear(keep=keep)
        self._flat()
        if answer:
            parts = []
            if self.question:
                parts.append(P(self.question, 30, MUTED, max_w=11.5, align="center"))
            parts.append(P(answer, 40, INK, max_w=11.5, weight=BOLD, align="center"))
            block = VGroup(*parts).arrange(DOWN, buff=0.45).move_to(STAGE_CENTER)
            if keep:
                kept = Group(*keep)
                above, below = STAGE_TOP - kept.get_top()[1], kept.get_bottom()[1] - STAGE_BOTTOM
                if above >= below:
                    block.move_to([0, (STAGE_TOP + kept.get_top()[1]) / 2, 0])
                else:
                    block.move_to([0, (STAGE_BOTTOM + kept.get_bottom()[1]) / 2, 0])
                room = max(above, below) - 0.3
                if block.height > room > 0:
                    block.scale(room / block.height)
            if len(parts) == 2:
                self.play(FadeIn(parts[0]), run_time=0.6)
            self.say(answer, FadeIn(parts[-1], shift=UP * 0.2), tts=answer_tts)
            self.beat()
            if recap or end:
                self.clear()
        h = heading("Recap") if recap else None
        rows = bullets(recap, size=25, max_w=11.5) if recap else None
        group = []
        if rows is not None:
            rows.next_to(h, DOWN, aligned_edge=LEFT, buff=0.5)
            group = [FadeIn(h, shift=DOWN * 0.2)] + [FadeIn(r, shift=RIGHT * 0.3) for r in rows]
        extra = None
        if next_title:
            extra = VGroup(T(next_label, 16, ACCENT, BOLD), T(next_title, 26, INK, BOLD, max_w=11)).arrange(RIGHT, buff=0.3)
            plate = box(extra.width + 0.7, extra.height + 0.5, fill=PANEL, stroke=ACCENT)
            extra = VGroup(plate, extra.move_to(plate)).move_to([0, STAGE_BOTTOM + 0.55, 0])
            group.append(FadeIn(extra, shift=UP * 0.3))
        if end:
            if group:  # the recap and the pointer make way for the card
                group.append([FadeOut(m) for m in (h, rows, extra) if m is not None])
            group += self._end_card(end)
        # Wrapped bullets can run into the plate: shrink them into the space above it.
        if rows is not None:
            floor = (extra.get_top()[1] if extra is not None else STAGE_BOTTOM) + 0.3
            room = rows.get_top()[1] - floor
            if rows.height > room:
                top_left = rows.get_corner(UL)
                rows.scale(room / rows.height, about_point=top_left)
        self.steps(narration, group, tts=tts)
        self.wait(1.5)
        self.play(*[FadeOut(m) for m in self.mobjects if m is not self._ground], run_time=0.8)

    def _end_card(self, end):
        """The steps that build the end card from `end`: its lines carried in word by word, then the rule wiped in."""
        lines = [end] if isinstance(end, str) else list(end)
        if not 1 <= len(lines) <= 3:
            raise ValueError(f"outro: end takes a line or up to 3 lines, got {len(lines)}")
        texts = VGroup(*[P(s, 40 if i == 0 else 28, INK if i == 0 else MUTED, max_w=11.5,
                           weight=BOLD if i == 0 else NORMAL, align="center") for i, s in enumerate(lines)])
        rule = Line(LEFT * 1.2, RIGHT * 1.2).set_stroke(ACCENT, 6)
        VGroup(texts.arrange(DOWN, buff=0.35), rule).arrange(DOWN, buff=0.45).move_to(STAGE_CENTER)
        return [[words_in(t) for t in texts], GrowFromCenter(rule)]

    # -- small helpers -----------------------------------------------------
    def swap(self, old, new, run_time=0.7):
        """Cross-fade one mobject into another at the same place."""
        self.play(FadeOut(old, shift=UP * 0.2), FadeIn(new, shift=UP * 0.2), run_time=run_time)

    def dim(self, *mobs, opacity=0.25, run_time=0.4):
        self.play(*[m.animate.set_opacity(opacity) for m in mobs], run_time=run_time)

    def pulse(self, path_mobs, color=ACCENT, run_time=1.6):
        """Send a glowing dot along a chain of mobjects (centre to centre)."""
        pts = [m.get_center() for m in path_mobs]
        dot = Dot(radius=0.11, color=color).move_to(pts[0])
        halo = Circle(radius=0.2).set_stroke(color, 3, 0.5).move_to(dot)
        halo.add_updater(lambda m: m.move_to(dot))
        self.add(halo, dot)
        seg = run_time / max(1, len(pts) - 1)
        for p, m in zip(pts[1:], path_mobs[1:]):
            self.play(dot.animate.move_to(p), run_time=seg * 0.7, rate_func=smooth)
            self.play(Indicate(m, color=color, scale_factor=1.06), run_time=seg * 0.3)
        halo.clear_updaters()
        self.play(FadeOut(dot), FadeOut(halo), run_time=0.25)

    # -- hooks Episode3D fills in: a flat camera needs none of them --------
    def _flat(self):
        """Return the camera to the flat view before a title, chapter or recap card."""

    def _pin(self, *mobs):
        """Keep the header, chapter label and progress bar where they are on screen."""

    def _screen_box(self, m):
        """Where `m` shows on screen: (left, bottom, right, top) in scene units."""
        return (m.get_left()[0], m.get_bottom()[1], m.get_right()[0], m.get_top()[1])

    def _stem(self) -> str:
        return STEM or f"ep{self.EP:02d}"

    def _write_srt(self):
        if NOTTS or PROJECT is None:
            return
        PROJECT.out_dir.mkdir(parents=True, exist_ok=True)
        lines = [f"{i}\n{_srt_time(a)} --> {_srt_time(b)}\n{text}\n" for i, (a, b, text) in enumerate(self._subs, 1)]
        (PROJECT.out_dir / f"{self._stem()}.srt").write_text("\n".join(lines), encoding="utf-8")

    def _snapshot(self):
        """Record every visible text box on the stage (header and progress bar excluded) for check_layout."""
        texts = []
        for top in self.stage():
            family = top.get_family()
            in_par = {id(c) for m in family if isinstance(m, Paragraph) for c in m.get_family() if c is not m}
            for m in family:
                if not isinstance(m, (Text, MarkupText, Paragraph)) or id(m) in in_par:
                    continue
                if m.get_fill_opacity() <= 0.05 or not m.family_members_with_points():  # glyph points live in submobjects
                    continue
                if isinstance(m, Paragraph):
                    if hasattr(m, "lines_text"):
                        raw = getattr(m.lines_text, "original_text", None) or m.lines_text.text
                    else:
                        raw = "paragraph"
                else:
                    raw = getattr(m, "original_text", None) or m.text
                label = " ".join(raw.split())
                box = self._screen_box(m)
                texts.append({"text": label, "box": [round(float(v), 3) for v in box]})
        self._frames.append({"t": round(self.time, 2), "texts": texts})

    def _write_gpu(self):
        if PROJECT is None or os.environ.get("MANIMVOX_GPU") != "1":
            return
        from ..gpu.timeline import dump

        d = PROJECT.build_dir / self._stem()
        d.mkdir(parents=True, exist_ok=True)
        (d / "gpu.json").write_text(dump(self._gpu_layers), encoding="utf-8")

    def _write_shots(self):
        if PROJECT is None or os.environ.get("MANIMVOX_SHOTS") != "1":
            return
        from ..shots.timeline import dump

        d = PROJECT.build_dir / self._stem()
        d.mkdir(parents=True, exist_ok=True)
        (d / "shots.json").write_text(dump(self._shots), encoding="utf-8")

    def _write_layout(self):
        if PROJECT is None:
            return
        d = PROJECT.build_dir / self._stem()
        d.mkdir(parents=True, exist_ok=True)
        (d / "layout.json").write_text(json.dumps({"stage": STAGE, "frames": self._frames,
                                                      "intro_card": self._intro_card,
                                                      "chapters": [{"transition": k} for k in self._seams]}), encoding="utf-8")


class Episode3D(Episode, ThreeDScene):
    """An Episode with Manim's 3D camera: tilt and turn it with move_camera(), set_camera_orientation()
    and begin_ambient_camera_rotation(). The header, chapter label and progress bar stay put on screen.
    intro(), chapter() and outro() clear the stage, then put the camera back to the flat view, so their
    cards are never tilted. Text placed in the 3D scene turns with it; pin() a label to keep it flat.
    Its camera is a LitCamera, which also lights and draws model faces (see kit/shading.py)."""

    def __init__(self, camera_class=LitCamera, **kwargs):
        super().__init__(camera_class=camera_class, **kwargs)

    def pin(self, *mobs):
        """Keep `mobs` where they are on screen while the camera moves. Call it before revealing them."""
        self.renderer.camera.add_fixed_in_frame_mobjects(*mobs)

    def camera_home(self, run_time=1.0):
        """Turn the camera back to the flat view, as an animation (to end a 3D scene on a flat picture)."""
        self._stop_orbit()
        self.move_camera(phi=0, theta=-90 * DEGREES, gamma=0, zoom=1, frame_center=ORIGIN, run_time=run_time)

    def stage(self):
        trackers = set(map(id, self.renderer.camera.get_value_trackers()))  # an orbit adds one to the scene
        return [m for m in super().stage() if id(m) not in trackers]

    def _stop_orbit(self):
        for about in ("theta", "phi", "gamma"):
            self.stop_ambient_camera_rotation(about)

    def _flat(self):
        self._stop_orbit()
        self.set_camera_orientation(phi=0, theta=-90 * DEGREES, gamma=0, zoom=1, frame_center=ORIGIN)

    def _pin(self, *mobs):
        self.pin(*mobs)

    def _screen_box(self, m):
        cam = self.renderer.camera
        if m in cam.fixed_in_frame_mobjects:
            return super()._screen_box(m)
        cam.reset_rotation_matrix()
        pts = cam.project_points(np.concatenate([part.points for part in m.family_members_with_points()]))
        return (pts[:, 0].min(), pts[:, 1].min(), pts[:, 0].max(), pts[:, 1].max())
