# Roadmap

manimvox lets an AI agent make high-quality educational videos at low cost, with a person directing. Each release below moves one step closer to that goal. Items are planned, not promised; order and scope may change. Discuss any of them in [GitHub issues](https://github.com/LaplacianAI/manimvox/issues).

**Released:** 0.15.0 (alpha), on [PyPI](https://pypi.org/project/manimvox/), tested on Linux, macOS and Windows. Every change is in the [changelog](https://github.com/LaplacianAI/manimvox/blob/main/CHANGELOG.md).

## Released

### 0.2: docs, gallery, benchmarks and Indian voices

People should see what manimvox makes before they install it, and be able to compare the choices it offers.

- [x] **Documentation site**, published from this repository with GitHub Pages: install, quickstart, authoring, voices, blocks, 3D, agent skills, and the Python API from docstrings.
- [x] **Gallery** of finished videos, each with its source project and the command that made it, opening with the heart explainer (a CT heart cut open, blood flow).
- [x] **Block gallery**, generated from each block's preview and demo.
- [x] **A short demo** (GIF or video) at the top of the README.
- [x] **Benchmarks** of harnesses, models and voices, with the method and every record published: first, Sarvam AI, Gnani.ai and ElevenLabs on an episode made by Claude Code with Sonnet 5.5.
- [x] **A leaderboard on each gallery example** with benchmark runs: Voice, Harness and Model tables generated from the runs' records, so a new run updates every page it belongs to.
- [x] **Voices for Indian languages:** Sarvam AI and Gnani.ai.
- [x] **Fixes from the 0.1.0 showcase:** the Kokoro status line ends its sentence; `skills install` falls back to the built-in installer on Node older than 22.20; `scripts/release.py` sets the version everywhere at once.

### 0.3: even loudness

- [x] **Even loudness across voices.** Every narration line is levelled to one loudness (−16 LUFS by default), so changing the voice doesn't change the volume. The voice benchmark's 7.9 LU spread is now 0.1.
- [x] **Install with pip or uv,** in the docs, the skills, and the error that names a missing extra.

### 0.4: screenshots and screen recordings

Demo videos, app tours and PR walkthroughs whose change shows in the UI. The agent captures the screen with its own tools (a browser tool, computer use); manimvox presents what it captures.

- [x] **Screenshots and recordings as clips:** `screenshot()` and `from_video()`, with `clip.play(start=, end=)` to play a recording one part per narrated line (0.4.1).
- [x] **Zoom inside the clip's frame,** so a zoom never covers the header, and overlays placed by pixel: spotlight, callout, a cursor that points and clicks, and window chrome.
- [x] **Skill guidance** for capturing, saving and citing screens, and for zooming to the words that matter.
- [x] **Gallery:** *Install manimvox and make a video*, made by Claude Code from one prompt with real terminal recordings (0.4.1).
- [x] **Fixes found by agents making videos:** Pillow 13 broke every image on a fresh install (capped below 13); a `pron` pattern written `"\bword\b"` in JSON silently never matched (now refused with the fix); a zoom to the picture's edge could fail (0.4.1).

### 0.5: directed videos

Videos made with the same kit all began with one title card, faded chapter numbers and a still end card. Each video now starts from what the person wants and a direction of its own.

- [x] **The brief.** Before any outline, the agent asks who the video is for, what they take away, how it should feel, and how it opens and ends; the answers go in `BRIEF.md`.
- [x] **A direction step and `DIRECTION.md`.** After the brief, the agent writes three storylines (a device, a form, the first 2 seconds and the last shot), recommends one, and records the look from one medium, motion by role, a transition per chapter seam, and a list of banned tells.
- [x] **Openings without a title card, and a clean frame.** `intro(card=False)` keeps the cold open on screen and brings the title in as type; `CHROME = ()` drops the header label and progress bar.
- [x] **Chapters without cards.** `chapter(card=False)` speaks its line over the seam and goes straight into the next picture; `entrance=` varies a card's title when one is kept.
- [x] **Transitions and title entrances in the kit.** Zoom through, flood, iris, whip, morph, blur, dip and carry across chapter seams; words, letters, blur, slot and accent-word title entrances.
- [x] **Endings that answer the opening.** `outro(keep=[...])` gives the answer over the opening's picture; `outro(end=...)` builds a challenge, cliffhanger or call-to-action card.
- [x] **Light grounds and textures.** Light backgrounds, and a theme `ground` of solid, grain, grid or paper.
- [x] **Post cards that animate.** Title and end cards type in and wipe their rules instead of holding a still.
- [x] **Exact code highlights.** `code(...).row(k)` puts a bar behind one line.
- [x] **Opening, ending and transition blocks:** `kinetic-title`, `end-card` and `transitions-demo`.
- [x] **A variety check and a review of tells.** `manimvox check layout` warns when every chapter seam uses the same transition; the skills have the agent check its contact sheet against the BANNED list in `DIRECTION.md` before a final render.
- [x] **Gallery:** *How a hash map finds a key*, a concept video, and *Directed videos, not templates*, a PR walkthrough, both made by Claude Code with the direction step and narrated by Sarvam AI.

### 0.6: diagrams that explain

Three moves almost every explanation needs, whatever the subject: pointing at a part and naming it, showing something move through a system, and showing what comes in and what leaves. Agents now fake them with boxes and still arrows. The heart explainer drew them inside its own episode; they become part of the kit, built once for any subject.

- [x] **Labels that point.** A dot on the part, a thin line out to the side, and the name beside it, laid out so labels never collide and lines never cross. For the parts of an architecture diagram, the buttons on a screenshot, or the parts of a cell.
- [x] **Flows.** Dots travelling along a path to show what moves and which way, fading in where they enter and out where they leave, dimmed or brightened as the narration moves between flows. For requests through services, money through a payment, data through a pipeline, or blood through a heart.
- [x] **Entry and exit markers.** Dashed arrows for "comes in here" and "leaves the picture here": a request arriving, a response leaving, air in and out.
- [x] **A calm style.** Fewer boxes, thinner lines, more space, so a video looks like a lecturer at a board rather than slides. An option the skills point to; the defaults stay as they are, so existing episodes render the same.
- [x] **Proved on three different subjects:** the heart explainer rebuilt with the kit (173 lines to 135, the same picture), a web request through its services in the calm style, and a labelled screenshot. Both were later rebuilt as the gallery videos *Why is the same page faster the second time?* and *Which site am I on?* (0.7). None needed a special case.

### 0.7: 3D and real data

Real objects and real data, used with their licences respected.

- [x] **`manimvox assets`.** Fetch a model, scan, dataset or image into `research/assets/` after asking, and record its source, licence, checksum and credit line in `research/assets.json` and `FACTS.md`. Zenodo and Wikimedia Commons licences are read from the source; open licences are accepted, non-commercial ones only with `--non-commercial`, and no-derivatives or unknown ones refused.
- [x] **Cut it open: `Cutaway`.** Any scan, CAD part or simulation cut along a plane, or a quarter cut away for a round part, with coloured regions or a continuous field, the cut faces capped, the removed part as glass, and one steady camera from the turn through the cut to the opened view. Its parts feed straight into `leaders`. The heart explainer is rebuilt on it, with the same picture.
- [x] **Better `mesh-model` shading.** manimvox's own lighting instead of Manim's wash towards white, and large models drawn 15 to 20 times faster.
- [x] **Fixes found making the videos:** an ending with nothing new to show spoke over a blank frame; a running stream did not fade out with the picture; labels can now sit in a row above or below a wide subject.
- [x] **Gallery:** *What lets a loaded wheel turn so freely?* (a real bearing, cut open), *Why is the same page faster the second time?* and *Which site am I on?* (a real screenshot), made by Claude Code and rebuilt after review.

### 0.8: your own footage

Bring your own recordings, edit them into a finished video, and mix them with explainer scenes. Everything runs on your machine.

- [x] **An edit timeline.** Describe a video in `edits/<name>.json` or in Python, with both checked the same way. On the main track: pieces of your footage (trimmed, cropped, at a steady speed with the pitch kept), rendered episodes, stills and title cards, joined by a cut, a crossfade or a dip. Over them: images, picture-in-picture and lower-third text in the theme.
- [x] **Open to code at every level.** Any layer can be your own Python: a function that draws each frame, pixel by pixel or with Cairo; a Manim scene laid over the footage with a transparent background; an effect applied to every frame of a piece, such as a colour grade. A MoviePy clip or effect chain (MoviePy installed beside manimvox) can be used as a piece or a layer.
- [x] **Sound.** The footage's own sound, narration lines in the project voice at set times, music that dips under speech, extra sound files, and one loudness level for the whole video. Captions as an `.srt` file or burned in.
- [x] **Fast, flat-memory rendering.** Frames stream through, so an hour of 4K fits. A 480p draft, and a render of just one window (`--from`, `--to`) to check a fix in seconds. Contact sheets to review the result.
- [x] **See before you cut: `manimvox edit probe`.** Length, size, sound and contact sheets of any file. With the opt-in `transcribe` extra (faster-whisper, local, asks before downloading the model): the words with their times, cuts by words, pauses and "um"s removed, and captions of the speaker.
- [x] **Footage inside explainers.** `from_video` with no 2-minute limit, and `sound=True` to keep a clip's sound in the episode.
- [x] **A `manimvox-edit` skill, a docs page and a gallery video.** The skill takes an agent from probing the footage to the final render; [Editing your own footage](https://laplacianai.github.io/manimvox/editing/) and the edit file reference document it; *An interview, edited* shows it.
- [x] **Fixes found making the videos:** in a 3D episode, the theme's ground no longer covers the solids.
- [x] **Gallery and benchmark:** *How does two metres of DNA pack into a chromosome?*, in 3D, made from one prompt by Claude Opus 5.5 and Claude Fable 5.2, with the leaderboard ranking by a reviewer's order of the videos.

### 0.8.5: editing, further

- [x] **A visual timeline** to see and adjust an edit, starting with an OpenTimelineIO export that opens in Kdenlive or Resolve. A view inside manimvox, and changes coming back from the editor, are for later.
- [x] **Colour grading.** Exposure, white balance, lift, gamma and gain, contrast and saturation per segment, and `.cube` LUTs.
- [x] **Stabilisation** of shaky footage, measured once and cached, with pans kept and the zoom just enough to hide the edges.
- [x] **Green screen.** A keyed overlay over the main track, with a soft edge and spill removed.
- [x] **Speed ramps:** the speed changing within one piece, eased between keyframes, with the pitch kept.
- [x] **Multi-camera sync:** several recordings of one moment lined up by their sound, and a multicam segment that cuts between them with one sound throughout.
- [x] **Uncut pieces copied without re-encoding,** for faster renders and no loss of quality: for an edit that is one untouched clip. Copied and re-encoded H.264 decode wrongly in one file, so mixing them waits for re-encoding just the frames around each cut with the camera's own settings.
- [x] **The `manimvox-edit` skill, the docs and a gallery video** cover every tool. *Your footage, edited* is manimvox explaining itself: a 20-minute tutorial on every editing tool in 0.8.0 and 0.8.5, made end to end by an AI agent with manimvox. Each tool is explained, shown in the edit file and on real footage, before and after, with its common mistake. The page has chapters that seek the video.
- [x] **Fixes found making it:**
  - `check edit` reports speed keyframes that all lie outside the clip.
  - MP4s are written with their index first, so long films play and seek before the download ends.
  - Frames are read past damaged packets.
  - `key: "auto"` finds the screen on a low-angle shot.
  - Commons credits drop the uploader's talk link.

### 0.9 to 0.11: blocks, security, GPU layers

- [x] **Blocks you can check and extend** (0.9): `manimvox blocks check`, your own block registry (`--root`, `MANIMVOX_BLOCKS`), a `donut` block, and a pace check on the narration.
- [x] **Security fixes from an audit** (0.10): assets only from public https hosts, consent before narration leaves the machine, media files that cannot point at other files.
- [x] **Experimental features gate** (0.10): `manimvox experimental`; nothing experimental runs until a person turns it on.
- [x] **GPU layers, experimental** (0.10 and 0.11, [#77](https://github.com/LaplacianAI/manimvox/issues/77)): a renderer probe, GPU blocks, layers in episodes, effects, resumable renders and `gpu preview`. See [GPU layers](gpu.md).

## In progress: realistic 3D shots

Experimental, off by default ([#91](https://github.com/LaplacianAI/manimvox/issues/91); see [Realistic 3D shots](shots.md)). Blender first, with engines and render targets that can be added. The phases ticked below came out in 0.12.0, from 6b on in 0.13.0, and from the second engine on in 0.14.0; the [changelog](https://github.com/LaplacianAI/manimvox/blob/main/CHANGELOG.md) describes them.

- [x] **Phases 0 to 4b, merged:** the spike and the Blender bridge; the shot format, previews, drafts, finals and the cache; shots in episodes on the narration clock; assets (Poly Haven, Smithsonian 3D, BodyParts3D, your own files) and material, light and camera presets; render targets with upload consent and cost estimates: a Flamenco farm (4a) and Modal's cloud GPUs (4b).
- [ ] **4c, more cloud targets, help wanted:** RunPod ([#99](https://github.com/LaplacianAI/manimvox/issues/99)) and Vast.ai ([#100](https://github.com/LaplacianAI/manimvox/issues/100)). Neither is built yet.
- [x] **5a, motion:** a shot's `motion` plays a model's own animation, puts a BVH motion capture on its skeleton, or turns, moves and scales any model.
- [x] **5b, models made in Blender:** `assets add make:NAME` builds a model from a recipe: a Blender script, a `.blend` collection, or a human made with MPFB.
- [x] **Placing assets:** each asset says where it stands, which way it faces and how big it is, so models made apart stand side by side.
- [x] **6a, X-ray and cutaway:** see inside any asset, or the parts of it named, between two marks.
- [x] **Recorded camera shakes:** the `handheld` move plays how a real camera moved, from a careful hand to a run ([#107](https://github.com/LaplacianAI/manimvox/issues/107)).
- [x] **6b, particles:** any asset gives off sparks, dust, bubbles or snow between two marks.
- [x] **6b, smoke and fire:** simulated once by Blender's fluid solver, then read by every preview, render and farm.
- [x] **6c, rigid-body physics:** models, or parts of one, fall, bounce and knock each other over, worked out once by Blender's rigid-body solver.
- [x] **A second engine:** [Bloodshot](https://github.com/anomalyco/bloodshot) draws shots of solid models that stand still, about one and a half times as fast as Cycles on an M1, which proves the plug point.
- [x] **Skills and docs:** a guide to directing a realistic shot, with three complete examples.
- [x] **A gallery video with realistic shots:** *Why rockets drop their stages*, with a lift-off, a look inside and a falling stage, made by Claude Code.

## Next

- [x] **A paper video in the gallery:** *The floor that never repeats*, on *An aperiodic monotile* (2024), made by Claude Code. Each of the four workflows now has an example ([#25](https://github.com/LaplacianAI/manimvox/issues/25)).
- [ ] **More benchmark runs:** other harnesses (Codex, Cursor, Gemini CLI) and models on the same prompts, and more voices, including Hindi narration. Runs are made by hand for now: each costs model and voice API fees.
- [x] **CI against the newest dependencies,** weekly, besides the locked ones, so a dependency release that breaks manimvox (as Pillow 13 did) is caught before users meet it. A failure opens an issue listing what changed since `uv.lock`.

## Later

- Faster renders: scenes in parallel, smarter caching.
- Narration and subtitles in more languages.
- Automated evals: every gallery submission rendered and scored by the benchmark, with its leaderboard published alongside. Until then, runs are made by hand, because each run costs model and voice API fees.
- Sound effects on visible actions, and music cut to the beat.
