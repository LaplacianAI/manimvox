# Changelog

All notable changes to manimvox are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/); before 1.0, a minor version may break the API.

## [Unreleased]

### Added

- **Preview a GPU block, and GPU guidance in every skill (experimental, `gpu` feature).** `manimvox gpu preview BLOCK` (the agent tool `preview_gpu_block`) draws one frame of a GPU block as an episode in this project shows it, in a second or two and without Manim: the project's theme and ground, the block at full opacity with the values given by `--set NAME=VALUE` (a number or a theme role, checked as `self.gpu` checks them), then `post.gpu`'s effects, on `post.gpu`'s renderer. The project's `blocks/<name>/` copy wins over the bundled block. It writes `build/gpu_preview/<block>@<time>s.png`, with a short hash of the values and seed when any is set so each set keeps its own file (`--out` for the command, checked before any renderer opens; the tool always writes there); the effects are drawn only while `post.gpu` is on, as in a render, and the preview notes when it is off, and a shader that does not compile is one error naming its WGSL line. `--time` and `--seed` set what the shader sees. `list_blocks` takes `kind` (`"manim"` or `"gpu"`; `"gpu"` with the feature off is an error saying how to turn it on) and gives each GPU block its `layer`, `uniforms` and `events`, or an `error` when its `block.json` cannot be read. Vector uniforms take numbers separated by commas (`center=0.5,0.5`). The animation skill says when a GPU layer fits and how to time it, the creative skill's theming reference which effects suit which subject and how strong, the core and index skills where GPU layers are, and the GPU block guide uses the preview. New docs page "GPU layers (experimental)". Part of [#77](https://github.com/LaplacianAI/manimvox/issues/77).

## [0.11.0] - 2026-12-12

### Added

- **GPU layers in episodes (experimental, `gpu` feature).** With `"post": {"gpu": {"enabled": true}}` in `series.json`, an episode puts a GPU block under its picture: `sky = self.gpu("nebula-bg", hue="accent")`. The handle's `show()`, `hide()`, `pulse()` and `set(**values)` are animations, so they go into `say`, `steps` or `play` and happen on the narration clock. A later event takes over from wherever the last one on the same thing had got to. Manim then renders with a clear background (for an episode with layers, or when post.gpu has effects). `draft` and `render` draw each layer at every frame's own time on the renderer `post.gpu.renderer` names (`auto` by default, as `manimvox gpu status` reports), paint the theme's ground under it, and keep Manim's picture and narration on top, unchanged. With no working renderer, `render` stops before Manim, unless `--gpu-fallback` (the `render` tool's `gpu_fallback`) asks for a video without the layers; a draft leaves them out with a warning. Values are checked when the episode runs: an unknown uniform, a number out of range, a colour that is not a theme role, or a verb the block does not offer. The timeline is written to `build/<stem>/gpu.json`. Without a `post.gpu` key nothing changes. Part of [#77](https://github.com/LaplacianAI/manimvox/issues/77).
- **Over and post GPU layers, crisp text and built-in effects (experimental, `gpu` feature).** A GPU block's `layer` now counts: `under` draws below Manim's picture, `over` above it, and `post` reads the frame and changes it (each at its opacity; a block with any other `layer` is refused). `post.gpu` takes `bloom`, `grain` and `vignette`, from 0 (off, the default) to 1, which run on the GPU after the layers; a calm theme's grain stands still. `post.gpu.text` is `"crisp"` (default: Manim's picture goes on top last, untouched by any layer or effect) or `"soft"` (over and post layers and the effects reach it too). With effects on, every episode goes through the compositor, even one without layers. The `draft` tool returns the render's notes, such as layers left out. Part of [#77](https://github.com/LaplacianAI/manimvox/issues/77).
- **Resumable GPU renders (experimental, `gpu` feature).** A final render with GPU layers or effects composites in chunks of 300 frames (10 s at 30 fps) and joins them at the end without encoding them again. If it fails or is stopped while compositing, it keeps Manim's clear render, the whole chunks and what the Manim run wrote; the next final render with the same inputs (every project file's size and time of change, the voice, the versions) says `gpu: resuming`, skips Manim and draws only the rest. A change to the drawing (layers, theme, effects, renderer) draws the chunks again; any edit to the project renders from the start. A draft always starts fresh. Part of [#77](https://github.com/LaplacianAI/manimvox/issues/77).
- **Your own GPU blocks (experimental, `gpu` feature).** `manimvox add nebula-bg` (and the `add_block` tool) now copies a GPU block into the project as its folder, `blocks/<name>/` with `block.json`, `block.py` and the shader, where `self.gpu(name)` finds it before the bundled one; the feature must be on. This replaces 0.10.0's refusal: while the feature is off, `add` still refuses a GPU block and copies nothing. The copy is every file in the block's folder but its demo, preview and caches, so a helper module comes too, and `block.py` starts with a line naming where it came from; `--force` builds the new folder before it replaces the old one, so a block added onto itself keeps its edits. A new reference in the blocks skill, "Writing a GPU block", gives agents the whole contract: the folder, `block.json` (`layer`, `uniforms`, `events`), the shader's `fn shade(uv)` and what it can read (`frame`, `theme`, `params`, `manim_tex` for post layers), and the rules (colours only from the theme, time only from `frame.time`, randomness only from `frame.seed`, calm and light themes). A GPU block's import line is now how an episode uses it, `self.gpu("name")`. Part of [#77](https://github.com/LaplacianAI/manimvox/issues/77).

## [0.10.0] - 2026-12-10

### Security

These close the leads of a source-only security audit of the repository.

- **Pinned agent tools no longer open media files outside the project.** `bound()` (what `json_tools(project)` and every framework adapter use) now confines the `path` and `files` arguments of `probe_media`, `transcribe_media`, `sync_media` and `new_edit`, as it already confined `output` and voice files. A file outside the project is refused with a message saying to copy it in first. Calling the plain functions in `manimvox.tools`, as the CLI does, is unchanged.
- **Assets come only from public https hosts.** `manimvox assets add` and `fetch_asset` refuse loopback, link-local and private addresses, and now check every redirect too: a redirect to plain http or to an internal host is refused instead of followed and saved. The API requests and the file link (Zenodo, Wikimedia Commons) go through the same checks. A host name that does not resolve is refused, IPv6 forms that carry an IPv4 address (mapped, NAT64, 6to4) are judged by that address, and the address actually connected to is checked again, so a name that resolves to a public address first and a private one at connect time is refused. Through a proxy set in `HTTPS_PROXY` the proxy makes the connection and is trusted.
- **An online voice asks before the narration leaves the machine.** `render`, `edit render` and `edit export` with an online engine (openai, elevenlabs, sarvam, gnani, edge) ask first at a terminal; with no terminal they stop unless `--yes` or the new `MANIMVOX_ALLOW_ONLINE=1` is given. `MANIMVOX_ASSUME_YES=1` still answers download prompts but never agrees to an online voice, so setting it for model downloads sends no narration anywhere. The tools `render`, `render_edit` and `export_edit` take a new `allow_online` argument, separate from `allow_download`; a voice in `series.json` is checked the same way. Renders with online voices in scripts or CI now need `--yes`.
- **Remote metadata and agent text cannot add lines to FACTS.md.** Zenodo creator names and DOIs, and a stated credit or URL, are collapsed to one line before they are written, and an asset's file name may not hold control characters. Before, a line break could add a forged entry such as `- [SOURCE] ...` to the file agents treat as their only source of claims.
- **Media files cannot point manimvox at other files.** Footage, music, voice samples and downloaded media are opened through one helper that refuses playlists and stream descriptions (HLS `.m3u8`, ffconcat, DASH, SDP) and lets FFmpeg open local files only. Every reader of an input file uses it, the post, check and playlist readers included; a refused file is reported as that command's usual read error. A downloaded `.m3u8` could otherwise make FFmpeg decode a file anywhere on disk into a render. `load_mesh` reads only the formats it documents (`.glb`, `.gltf`, `.obj`, `.stl`, `.ply`), and the files a `.gltf`, `.glb` or `.obj` names (buffers, textures, `.mtl`) only from the model's own folder (the `trimesh` extra now needs `trimesh>=5.0`). `Cutaway` reads only meshes VTK reads as one file. The pinned agent tools follow symbolic links before checking, so a link to footage outside the project is refused too.
- **`manimvox skills install` pins the npm registry.** `npx` runs with `--registry=https://registry.npmjs.org/`, so a cloned repository's `.npmrc` cannot change where `skills@1.7.2` is fetched from. Set `MANIMVOX_NPM_REGISTRY` to use your own mirror instead.
- **Releases publish only tags on `main`.** `release.yml` fails when the tagged commit is not reachable from `main`.

### Added

- **GPU renderers are probed, and chosen from what works (experimental, `gpu` feature).** `manimvox gpu status` (`--json` for the report as data; the agent tool `gpu_status`) tries every renderer with a small test frame and lists each with its id, adapter, whether it is a GPU or a CPU driver, and why it cannot run: wgpu on each adapter it finds, through Vulkan, Metal, D3D12 or OpenGL (`wgpu:vulkan`, `wgpu:metal`, `wgpu:d3d12`, `wgpu:gl`; OpenGL is wgpu's GL backend), and headless Chromium (`chromium`, WebGPU on SwiftShader). `auto` picks wgpu on a GPU (discrete, then integrated, then virtual), then wgpu on a CPU driver such as llvmpipe, then Chromium, which starts only when no wgpu adapter works; `gpu status` lists Chromium as not tried while a wgpu renderer works (auto reaches it only if every wgpu renderer fails, and `tried` is false in the report), unless `--all`. A renderer that fails in any way, even to be built or closed, is listed with its reason, never raised. Each wgpu adapter's id names its device (`wgpu:metal#apple-m1`), and `wgpu:<api>` is a shortcut for the best adapter of that API; a virtual GPU is not counted as hardware. `python -m manimvox.gpu.spike --block` takes `--renderer auto|wgpu|wgpu:<api>|chromium` (a single `--backend` still works there and means the same), and block previews use `auto`; when a renderer passes the test frame but rejects the block's shader, the next one draws it, and the result says which renderer failed and why; `blocks preview --write` then refuses to write the preview, so a fallback never becomes the baseline, and `--check` fails with `FELL BACK`. A block that fails on every renderer that reached it is an error in `blocks preview`, never a skip, and only a shader refusal (not a limit or a crashed renderer) is reported as a likely shader fault. With `--block`, repeated `--backend` flags are tried in order. `gpu status` exits 1 when no renderer works, with or without `--json`, and `--json` prints the full report either way. A Chromium that playwright has not downloaded says to run `playwright install chromium`. A device id, or the `wgpu:<api>` shortcut, never runs on another adapter; `wgpu` and `auto` fall back. Part of [#77](https://github.com/LaplacianAI/manimvox/issues/77).
- **Experimental features are off unless you turn them on.** A feature is on when a project's `series.json` lists it under `"experimental"` (for example `["gpu"]`) or the `MANIMVOX_EXPERIMENTAL` environment variable names it (separated by commas). `manimvox experimental` lists the features and where each is on; `manimvox experimental on|off NAME` changes the project's list, keeping every other key. The agent tool `experimental` only lists, so no model can turn a feature on by itself, and `list_blocks` takes `project`. Every command and tool finds the project the same way (the folder or a parent holding `series.json`); a pinned agent tool whose folder holds no `series.json` sees no project, never a parent's. Names ignore case; a list that is not all names turns nothing on. `on`/`off` write through a link to a shared `series.json`, replace the file in one step and wait for one another. Listing works outside a project, where only `MANIMVOX_EXPERIMENTAL` counts. An unknown name is ignored, so a config keeps working after its feature graduates. The first feature is `gpu`: while it is off, `manimvox add --list` and `list_blocks` leave GPU blocks out, and `python -m manimvox.gpu.spike` and the previews of GPU blocks stop with a line saying how to turn it on; while it is on, they say once that it is experimental. The skills tell agents to ask the user before turning a feature on or off.
- **GPU layers, phase 1 spike (experimental).** New `manimvox.gpu` package with the theme-to-uniform packing (every kit theme role as linear colour, calm, stroke, ground, background luminance and the safe stage), the fixed WGSL header a GPU shader gets, a native `wgpu` backend, a headless Chromium (WebGPU) backend, and the spike CLI `python -m manimvox.gpu.spike`, which renders a frame on each backend that works and reports timing and determinism. Optional extra `manimvox[gpu]` (`wgpu`, `playwright`); the base install never imports either. Chromium runs with its renderer sandbox on, except as root or with `MANIMVOX_CHROMIUM_NO_SANDBOX=1`, and the page can reach no URL but its own. No episode render uses a GPU layer yet and nothing is a public API. Part of [#77](https://github.com/LaplacianAI/manimvox/issues/77).
- **`nebula-bg`, the first GPU block (experimental).** A registry block with `"kind": "gpu"` (layer `under`, `block.wgsl` defining `shade(uv)`, uniforms `intensity`, `hue` and `drift`) draws slow nebula clouds in the theme's colours. Registry blocks default to `"kind": "manim"`; `blocks check`, `manimvox add --list`, `python -m manimvox.blocks preview|docs` and the docs gallery accept a GPU block (`add --list` and the gallery say that `add` does not copy it yet, the gallery shows no import line for it, the agent tool `list_blocks` gives each block a `kind`, and `add` refuses it with a clear message, before it copies any other block named in the same command). A `kind` other than `manim` or `gpu` is refused, so a registry that uses another value no longer lists. `python -m manimvox.gpu.spike --block NAME --out FILE` draws one frame of a GPU block (854x480, or `--size WxH`) on the renderer `--renderer` names (`auto` by default; see `manimvox gpu status`), and names why each failed when none does. `python -m manimvox.blocks preview --write|--check` draws a GPU block's preview on the same backends; with none, `--write` fails and `--check` says it skipped. `nebula-bg` ships its `preview.png`. A block's `shader` must be one file in its folder, for the spike as for `blocks check`. Part of [#77](https://github.com/LaplacianAI/manimvox/issues/77).
- **GPU uniforms are checked harder (experimental).** `pack_params` turns every `struct.error` and `OverflowError` into a `ValueError` that names the uniform, and refuses nan, inf, numeric strings such as `"0.5"`, and values too large for a 32-bit float or integer, including a huge `min` or `max`. `min` and `max` in a block's `uniforms` are enforced: a value (or default) outside them raises `ValueError` and is never clamped. `blocks check` now errors when a `role` or `color` uniform's default is not one of the theme roles, when `min`/`max` is not a finite number or is on a type that has no range, and when a GPU block's function does not return a dict. Part of [#77](https://github.com/LaplacianAI/manimvox/issues/77).

### Fixed

- **`manimvox experimental on|off` waits for a lock Windows is still deleting.** Windows refuses, with a permission error, to create a file that something (the last change, an antivirus, an indexer) is still deleting. The `series.json` lock now waits for it as for a held lock while the folder takes other files. A lock left behind by a crash, a folder that refuses files, or a permission error on any other system is reported at once, with the system's reason. The lock still waits at most 10 seconds.

## [0.9.0] - 2026-11-28

### Added

- **`manimvox blocks check PATH`** checks one block folder or a registry folder of blocks: the `block.json` shape and name, docstrings, imports, hex colours, the function and its parameters, and for a registry the file set, demo source and preview size. Errors exit 1 and warnings exit 0; `--render` (off by default) also renders each demo, and `--json` prints the report as JSON. Block code runs only after its static checks pass and is not sandboxed, so check only folders you trust. `tests/test_blocks.py` now runs the same checks on the bundled blocks. The blocks skill and its writing guide describe it. Part of [#72](https://github.com/LaplacianAI/manimvox/issues/72).
- **Custom blocks are documented.** `skills/manimvox-blocks/references/writing-a-block.md` now has three parts: a block in a project (supported today), a block in a shared registry folder (readable with `python -m manimvox.blocks preview|docs --root FOLDER`), and contributing to the bundled registry, with a note that blocks are plain Python run at render time. The `manimvox-blocks` skill has a "Make a new block" recipe for agents. Part of [#72](https://github.com/LaplacianAI/manimvox/issues/72); `manimvox blocks check` checks a block.
- **`manimvox add --root`:** `manimvox add NAME... --root FOLDER` and `manimvox add --list --root FOLDER` read blocks from your own registry folder (the same layout as the bundled one) instead of the bundled registry; repeat `--root` to search several folders in order. The `MANIMVOX_BLOCKS` environment variable (folders separated like `PATH`) does the same when no `--root` is given, and is read by the `manimvox` command only. A block in an earlier folder shadows a later or bundled block of the same name, so `--list` and `add` now print the folder each block comes from, and a copy from a custom folder starts with a header comment naming the folder (its path from the project when it lies inside it, else just its name, never the full local path). A `block.json` that is broken makes the command fail with a message naming the file, but one that a block of an earlier folder shadows is not read. A missing folder is an error that names it, and block names are checked before any path is built. The agent tools `list_blocks` and `add_block` take an optional `root` argument (one folder, or several joined by the path separator) and do not read the environment variable; their results gain a `source` field. With no option and no variable nothing changes. Part of [#72](https://github.com/LaplacianAI/manimvox/issues/72); `manimvox blocks check` checks a block.
- **A `donut` block:** a donut chart of up to six slices, biggest first from 12 o'clock clockwise in the theme's colours, each with a leader line, name and percentage outside the ring (placed by the kit's `leaders`, so no labels overlap and no lines cross; a slice under 0.5% reads `<1%`), the total and an optional `total_label` in the hole, and `grow(chart)` to fade it in. `manimvox add donut`.
- **A weekly CI run against the newest dependencies** (`.github/workflows/latest-deps.yml`). Every Monday the tests and render tests run with the newest version of each dependency that `pyproject.toml` allows, which is what `pip install manimvox` gets, on Linux, macOS and Windows, besides the locked versions every push already uses. The run's summary lists each package newer than `uv.lock`. A failure opens an issue, or comments on the open one, so a breaking release upstream (as Pillow 13 was) is caught before users meet it.
- **`manimvox check audio` reports the narration's pace.** It prints `pace: N words a minute` (the words in the `.srt` divided by the sum of its cue durations), and above 175 adds a warning with a lower `speed` to set in `series.json`, aiming for about 165. The suggestion stays inside the speeds the voice accepts (Gnani, ElevenLabs and Sarvam refuse some), and says so when even the slowest is not enough; each engine now reports its range through `VoiceEngine.speed_range()`. The warning does not fail the check.

## [0.8.5] - 2026-11-13

### Added

- **Colour grading in an edit.** `grade` on a clip, image or frames segment (`Grade` in Python): `exposure`, `temperature`, `tint`, `lift`, `gamma`, `gain`, `contrast`, `saturation`, and a 3D `.cube` LUT applied last. The grade is built once into a lookup table, so each frame is graded in one pass; letterbox bars keep the theme's background. `manimvox check edit` reports a missing or malformed LUT.
- **Green screen in an edit.** `key` on a `clip` overlay (`Key` in Python) makes a green or blue screen transparent, so the main track shows behind the subject: `"auto"` samples the backing from the frame's border, with `similarity`, `softness` (a soft edge) and `spill` (the screen's colour cast taken out of the subject). A `clip` overlay without a `box` is fitted to the whole frame.
- **Speed ramps in an edit.** A clip's `speed` may be keyframes, `[[seconds of the file, speed], ...]`, eased from one to the next: the picture follows the ramp frame by frame, the sound keeps its pitch (stretched in quarter-second blocks, each at its own speed, crossfaded), and captions, the clip's length and `check edit` follow it too. A clip at one speed renders as before.
- **Stabilisation in an edit.** `stabilize` on a clip (`Stabilize` in Python) holds shaky footage steady. Each frame's shift and turn against the one before is measured by phase correlation over a grid of patches, ignoring patches that disagree; the camera's path is smoothed over `smooth` seconds, so slow moves such as a pan stay, and each frame is moved by the difference. The picture is zoomed just enough to hide the moved edges (at most 1.5x, or a set `zoom`). The measurement is cached in `build/edit/stab/`, and the render's notes say how much was corrected.
- **Multi-camera sync.** `manimvox edit sync FILE FILE...` (tool: `sync_media`) lines up recordings of one moment by their sound: each file's loudness every 10 ms, high-passed, cross-correlated with the first's, to within 10 ms, with a confidence; a match that is not clear is refused rather than guessed. A `multicam` segment (`Multicam` in Python) cuts between cameras at the times given, on the first camera's clock, with one camera's sound throughout; its offsets are found by `check edit` when not given. Results are cached in `build/edit/sync/`.
- **`manimvox edit export NAME`** (tool: `export_edit`) writes an edit as an OpenTimelineIO timeline, `out/NAME.otio`, for Kdenlive, DaVinci Resolve and other editors. Footage, episodes and plain stills are clips of their own files, trimmed, with a steady speed as a LinearTimeWarp and fades and dips as dissolves; multicam shots are clips of each camera. Title cards, frames made by code and any changed piece are drawn into files first, and every overlay as ProRes 4444 with its transparency, on tracks of their own. Sound goes on audio tracks: footage, picture-in-picture, narration, music and sound files. Levels and ducking are not carried over (OTIO has no standard for them). The JSON is written directly; `opentimelineio` is only a dev dependency, to read the export back in tests.
- **`manimvox edit render NAME --copy`** (tool: `render_edit(copy=True)`) copies an untouched clip's picture instead of re-encoding it, so a film that only changes the sound keeps the camera's quality and renders in seconds. Only when the whole film is one clip at one speed with nothing changing its picture, at the file's size and frame rate, from keyframe to keyframe (or the file's end); copied and re-encoded H.264 cannot share a file without decoding wrongly, so any other edit is encoded and the notes say why. The copy is decoded and its frames counted before it is kept.
- **Gallery: *Your footage, edited*, manimvox explaining itself.** A 20-minute tutorial on every editing tool in 0.8.0 and 0.8.5, made end to end by an AI agent with manimvox (`examples/gallery/editing-tour`): fourteen narrated explainers, one per chapter, each showing the tool, its line in the edit file, the result on openly licensed footage, a before and after and the common mistake, with every terminal line and error captured from real runs. The gallery page has a chapter list that seeks the video and follows it, chapter markers and subtitles.

### Fixed

- **Ramp keyframes outside the clip are a `check edit` finding.** Keyframes given in the film's seconds instead of the file's missed a clip that starts later in its file, so the speed never changed, silently. `check edit` now says when every keyframe lies outside the clip, and that keyframes are seconds of the file.
- **MP4s start playing before they finish downloading.** Every MP4 manimvox writes (episodes, edits, copies, playlist copies) now has its index before the media (`movflags=+faststart`), so a browser plays a long film at once and can seek before the download ends.
- **Footage with damaged packets is read past them.** A decoder error on one packet stopped the whole read (contact sheets, the edit renderer, stabilisation, `from_video`); frames now come from the next good packet, as FFmpeg's own player does. Found on a Theora film with 96 damaged packets.
- **`key: "auto"` finds the screen on a low-angle shot.** It took the backing's colour from the whole border, which on a shot with the ground along it was the ground, and keyed that out instead of the screen. It now takes the clearly green or blue pixels round the border, and falls back to the whole border only when there are too few.
- **A Wikimedia Commons credit no longer ends in "( leave a reply )"**: the talk-page link of the uploader's signature is dropped.

## [0.8.0] - 2026-11-12

### Added

- **The edit timeline** (`manimvox.edit`), the first part of editing your own footage. An edit is `edits/<name>.json`, or `edits/<name>.py` that sets `timeline`, and both are checked the same way.
  - On the main track: clips of footage (trimmed, cropped, at a steady speed), rendered episodes, stills and title cards, joined by a cut, a fade or a dip.
  - Over the picture: images, text, picture-in-picture, graphics drawn by code (`Draw`) and Manim scenes (`Scene`).
  - Sound: narration lines, a music bed and sound files.
  - Any segment can be made by code (`Frames`, with `frames(fn, seconds)` or `from_moviepy(clip)`) and changed frame by frame (`effects`). A hook is `"path.py:name"` in JSON, or the function itself in Python.
- **`manimvox edit new NAME FILE...`** starts an edit from videos and images; **`manimvox edit probe FILE`** says what a file holds and writes contact sheets of a video; **`manimvox check edit NAME`** checks an edit against its files (times past a file's end, crops and boxes outside the picture, hooks that do not import) and shows where each piece lands. Tools: `new_edit`, `probe_media`, and `check` with `what="edit"`.
- **`manimvox edit render NAME`** renders an edit to `out/NAME.mp4` and `.srt` (tool: `render_edit`).
  - **Picture:** frames stream through FFmpeg's scaler; fades and dips; images, text, picture-in-picture, drawn layers and transparent Manim scenes on top; captions drawn last.
  - **Sound:** each clip levelled to the project's loudness (raised at most 12 dB, so room tone never roars); speed changes keep the pitch; 30 ms fades at every cut; footage and music dip under narration; true peaks kept under -1 dB.
  - **Memory:** sound is mixed 30 seconds at a time as the frames go out, so memory does not grow with the film.
  - **Fast checks:** `--draft` renders at 480p with a fast encoder; `--from`/`--to` renders one window of the film, matching the full render.
  - **Refusals:** it refuses an edit with `check edit` findings, and narration lines that overlap or run past the end, saying where to move them.
- **Cutting by what is said**, with the `transcribe` extra (faster-whisper, on this computer; the model is downloaded once, after asking: `small` is 486 MB, `base` 148 MB).
  - `manimvox edit probe FILE --transcribe` (tool: `transcribe_media`) writes the transcript as phrases with their times, `[002.52-005.36] the words`, and as every word with its time. Transcripts are cached by the file's checksum, so the same footage is never transcribed twice.
  - A clip can start and end at words (`from_words`, `to_words`), drop pauses longer than a limit (`cut_silences`) and drop "um", "uh" and the like (`cut_fillers`). Cuts fall only between words. Word times from speech-to-text drift (the base model put words up to 0.45 s early), so each cut edge is then moved to 0.15 s outside the speech measured in the sound itself; no word is clipped. A phrase said more than once is refused, with each time it is said.
  - `captions: true` captions what the speaker says, at its place on the film; music dips under the speaker as it does under narration, and the speaker's own sound does not.
  - `check edit` lists the pieces each clip keeps.
  - The sound is decoded by manimvox and handed to faster-whisper as samples: faster-whisper 1.2's own decoder passes PyAV an argument PyAV 19 removed.
  - `spellings` in an edit, `{"heard": "written"}`, fixes misheard names and terms in the speaker's captions.
  - A cut that would remove less than 0.3 s is not made: it saves no time and makes the picture jump.
  - A word is captioned by its last 0.15 s: speech-to-text folds the pause before a word into its time, so a word just after a cut was captioned though its sound was cut.
  - A rendered episode used as a segment goes in at its own level: its narration is levelled when it renders, and was being raised a second time.
- **Gallery: *An interview, edited*.** A real 2013 interview (UNESCO-IHE Archive, CC BY 3.0) cut by its own words into an 85-second film with captions, a lower third, question cards, a narrated diagram and a music bed, from one edit file. Made by Claude Code; making it found the four problems fixed above.
- **The `manimvox-edit` skill**, the twelfth: it takes an agent from your footage to a finished film (probe and read the transcript, ask what the film is for, write the edit, check it, review a draft, render, report with credits). The `manimvox` skill sends requests to edit recordings to it.
- **Docs:** *Editing your own footage*, the edit file reference (every field), and `manimvox.edit` in the Python API.
- **Gallery and benchmark: *How does two metres of DNA pack into a chromosome?*** One prompt given to Claude Code twice, once with Opus 5.5 and once with Fable 5.2, each making a one-minute 3D explainer alone. Both videos, the two projects, and a report comparing time, tokens, renders, checks, sources and the videos themselves.
- **The benchmark leaderboard takes a reviewer's order of agent runs** (`review`, `review_rank` in `run.json`), ranked before cost and time, as a listener's order already is for voices; a run without a recorded cost or turn count shows "not recorded".
- **Footage inside explainers.** `from_video` reads a recording of any length from the file as it plays, instead of holding up to 3600 frames in memory. `from_video(..., sound=True, volume=)` keeps the recording's sound: it is heard when the clip plays in the episode, levelled to the narration's loudness and at the clip's playing speed, also on a re-render that Manim serves from its cache.

### Fixed

- **In a 3D episode, the theme's ground texture no longer covers the solids.** The 3D camera drew everything without a depth after the solids, the ground included; a mobject with a negative z-index is now drawn behind them.

## [0.7.0] - 2026-11-10

### Added

- **`manimvox assets`** fetches a model, scan, dataset or image into `research/assets/` after asking, and records its source, licence and credit line in `research/assets.json` and `FACTS.md` (`manimvox assets add URL`, `manimvox assets list`; tools `fetch_asset` and `list_assets`). A Zenodo record or file and a Wikimedia Commons file page have their licence, authors, title and checksum read from the source, and the checksum is verified after download; other URLs take `--licence`. Public domain, CC0, CC BY, CC BY-SA and open software or data licences are accepted; no-derivatives, unknown and all-rights-reserved licences are refused, and non-commercial ones need `--non-commercial`, which `FACTS.md` records.
- **`Cutaway`** in `manimvox.scenes` cuts any volume or surface mesh (a CT scan, a CAD part, a simulation) along a plane, or removes a 90° wedge with `axis=` for a round part: coloured regions, the cut face, the removed part as glass, `turning`, `sweep` and `opened` clips, and `at`, `labelled` and `region_centre` to label the parts with `leaders`. A volume can instead be coloured by a continuous field (`field=`, `cmap=`, `clim=`, such as stress or temperature), with `extreme()` to find its peak on the cut. The heart explainer is rebuilt on it, with the same picture.

### Changed

- **`mesh-model` lights its faces itself:** each face keeps its own colour, darkened by its angle to a light fixed to the camera, and is never washed towards white. `shading="lit"` (the default) or `"manim"`, with `light=` and `ambient=`. Models draw much faster: about 15 to 20 times for 5000 faces, since `Episode3D` now uses a `LitCamera` that sorts and draws lit faces in bulk. Projects keep their copy of the block until `manimvox add mesh-model --force`.

### Fixed

- A `stream` faded out with its group (as at the end of a video) kept its dots at full brightness: the fade's own copies of the stream ran its updater and reset them every frame. Only the stream itself moves now, so it fades with everything else.
- `outro([], narration)` with no answer, end card or next title cleared the screen and spoke the closing line over a blank frame. The last picture now stays on screen while it is spoken.

## [0.6.0] - 2026-11-10

### Added

- **Diagrams that explain.** Three moves any explanation needs are now kit functions that work for any subject: `leaders` and `leader` (a dot on the part, a thin line out to the side and the name beside it, with labels spread so they never overlap or leave the stage and lines that never cross; for a screenshot or recording pass `clip.at(x, y)`; `weight=BOLD` for bold names; a label column that would sit over the picture is refused with the fix), `stream` (dots travelling along a path, fading in and out at its ends, with `.fade_to(level)`, `.brighten()` and `.stop()`), and `enters` and `leaves` (dashed arrows for what comes in and what leaves). The skills now prefer pointing labels over boxed callouts. New blocks `labelled-diagram` and `flow-stream`.
- An opt-in calm style: `"style": "calm"` in the series.json theme draws the kit's components with thinner strokes, lighter box outlines and more padding. The default is `"standard"`, so existing episodes render the same.

## [0.5.0] - 2026-11-09

### Added

- **The direction.** After the brief, the agent writes three storylines (a device, a form, the first 2 seconds and the last shot), recommends one, and saves it to `DIRECTION.md` with the look from one medium, motion by role, a transition for each chapter seam, varied title entrances, and a list of banned tells, so videos stop sharing one title card, faded chapter numbers, a recap of bullets and a still end card. The skills no longer force one opening, one ending or a dark ground, and each brief answer for how a video opens and ends maps to a kit call. Arrives with the kit options below.
- Kit options for a directed video: `intro(card=False, leave=)` and `CHROME = ()` for an opening with no card and a clean frame; `chapter(transition=, keep=, number=, card=, entrance=)` and `clear(how=, keep=)`, so a chapter can skip its card (its narration then plays over the seam, and kept mobjects ride above a flood or iris) or vary how its title arrives; `outro(end=, keep=)` for a built end card and an answer over the opening's picture; `code(...).row(k)`, a highlight exactly behind one line of code, and `code(dots=False)`; transition and title-entrance helpers in `manimvox.kit`; light backgrounds and a theme `ground`; animated post title and end cards; the blocks `kinetic-title`, `end-card` and `transitions-demo`; and a `manimvox check layout` warning when every chapter seam uses the same transition. Defaults are unchanged, so existing episodes render the same.
- **The brief.** Before any outline, the agent asks the person what they want from the video: who it is for, what they take away, how it should feel, their own angle, how it opens and ends, then the tone, look, length and voice. The answers go in a new `BRIEF.md` in every project, and the theme, script, opening and ending follow from it. An open question is decided by the agent and marked *(chosen by the agent)*, so videos stop falling back to the same opening and ending. `manimvox brief` writes it (from an app's answers in JSON; `--schema` prints the questions), `manimvox check brief` lists what is still open, and the tools `brief_questions` and `write_brief` let an app on an agent framework ask in its own UI.

## [0.4.1] - 2026-10-24

### Added

- `clip.play(start=, end=)` plays part of a recording, at real speed by default: one part per narrated line.
- Gallery: *Install manimvox and make a video*, a beginner's walkthrough made by Claude Code from one prompt with real terminal recordings, zooms and callouts; also on the docs' install and agent pages. Its project is in `examples/gallery/install-tutorial`.

### Fixed

- A zoom to a region at the picture's edge could leave the view a hair outside it (an offset of -1e-13), and a zoom out ended a hair short of the whole picture. Zooms now stay inside the picture and land exactly on their target.

## [0.4.0] - 2026-10-23

### Added

- Screenshots and screen recordings for demo videos: `screenshot(path)` and `from_video(path)` in `manimvox.scenes`, `clip.zoom(x, y, w, h)` and `clip.zoom_out()` inside the clip's own frame, and overlays placed by pixel: `spotlight`, `callout`, `cursor` with `point` and `click`, and `window` chrome. Capture stays with the agent's own tools (a browser tool, computer use); the animation skill says how to capture, save and cite them.

### Fixed

- A `pron` pattern written `"\bword\b"` in `series.json` is refused with a hint: JSON reads `\b` as a backspace, so the rule silently never matched (write `"\\bword\\b"`). A pattern that is not a valid regex is refused too.
- A fresh install drew no images: Pillow 13, released after 0.3.0, refuses the blank canvas Manim 0.22 asks for, so every clip, chart, 3D model render and screenshot failed with `ValueError: Invalid mode for data type`. Pillow is capped below 13 until Manim fixes it. Found by an agent installing manimvox in a fresh environment.

## [0.3.0] - 2026-10-23

### Added

- Even loudness across voices: every narration line is levelled to `loudness` in `series.json` (−16 LUFS by default, ITU-R BS.1770), with true peaks kept under −1.5 dBTP. The UPI benchmark episode, rendered with Sarvam, Gnani, ElevenLabs and Kokoro, went from a 7.9 LU spread to 0.1. The line as the voice returned it stays cached, so changing the target never pays for synthesis again. `null` keeps each voice's own level.

### Changed

- Benchmarks: every cost is in US dollars. Rupee costs are converted at the mid-market rate on the day of the run, and ElevenLabs' credits at its cheapest commercial plan's rate.
- README: the status line is gone. The alpha status is still in the PyPI classifiers and the roadmap.
- Install with pip or uv: the README, docs and skills give both commands, and a missing extra's error names the installer manimvox came from (`uv tool install --force` in a uv tool environment, `pip install` otherwise).

## [0.2.0] - 2026-10-23

### Added

- Documentation site at [laplacianai.github.io/manimvox](https://laplacianai.github.io/manimvox/), with a gallery of finished videos and a gallery of every block (`python -m manimvox.blocks docs`).
- Gallery: *Made by your agent*, an introduction to manimvox, and *Inside the heart*, from a CT-derived heart; both made by Claude Code with manimvox, with their source projects in `examples/gallery/`.
- `ROADMAP.md`, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md`, `SUPPORT.md`, and issue and pull request templates.
- A `docs` extra for building the documentation site.
- `scripts/release.py`: sets a new version in the package, every plugin manifest and the skills manifest, and dates the changelog.
- [Benchmarks](https://laplacianai.github.io/manimvox/benchmarks/) of agent harnesses, models and voices, with the method, and the records and scripts in `benchmarks/`. The first run compares Sarvam AI, Gnani.ai and ElevenLabs on an episode made by Claude Code with Sonnet 5.5.
- A leaderboard on each gallery example that has benchmark runs (Voice, Harness and Model tables), generated by `benchmarks/leaderboard.py`. Gallery: *How UPI payments work*, made by Claude Code with Sonnet 5.5 from one prompt.
- Voices for Indian languages: Sarvam AI (`sarvam:shubh`, `SARVAM_API_KEY`) and Gnani.ai (`gnani:Kaveri`, `GNANI_API_KEY`), in the `cloud` extra. A voice can name its language, as in `sarvam:anushka@hi-IN`.
- A manimvox logo (`docs/assets/logo.svg`), used by the README and as the docs site's logo and favicon. The README GIF is now the logo drawing itself, then four block demos, and a social preview card goes with it; `scripts/brand/build.py` rebuilds both.

### Fixed

- `manimvox doctor`: the Kokoro status line ended mid-sentence; it now names the command that downloads the models.
- `manimvox skills install`: on Node.js older than 22.20, which the pinned `skills` CLI needs, it uses the built-in installer instead of letting npx crash.
- Online voices send a `manimvox/<version>` User-Agent. Gnani.ai's firewall refused Python's default one.
- ElevenLabs: a key restricted to speech (without `voices_read`) can render; the voice check is skipped, and a missing permission is named instead of being reported as a rejected key.

## [0.1.0] - 2026-10-23

The first release.

### Added

- **Videos:** one episode file in, a finished MP4 with subtitles out. `manimvox new`, `draft`, `render`, `join`, `index` and `package`. A theme per video from `series.json`, a music bed ducked under the narration, caption plates and cards.
- **Voices:** eight engines behind one interface. Kokoro is the default, offline and keyless; Piper, macOS `say`, edge-tts, OpenAI, ElevenLabs, XTTS-v2 and F5-TTS are also supported.
- **Checks:** text contrast, text off the stage or overlapping, silent narration lines, and contact sheets; every failed check exits non-zero.
- **Blocks:** eleven ready-made scene components via `manimvox add`.
- **Clips** from Pillow, Cairo, Matplotlib and Plotly.
- **3D:** `Episode3D`, the `mesh-model` block for glTF, OBJ and STL models, and `from_model` and `from_pyvista` for models, scans and simulations rendered with lighting.
- **For agents:** eleven agent skills, the CLI as typed tools, adapters for eight Python agent frameworks, and plugin manifests for Claude Code, Codex, Cursor and Gemini CLI.
- CI on Linux, macOS and Windows; releases published to PyPI with trusted publishing.

[Unreleased]: https://github.com/LaplacianAI/manimvox/compare/v0.11.0...HEAD
[0.11.0]: https://github.com/LaplacianAI/manimvox/compare/v0.10.0...v0.11.0
[0.10.0]: https://github.com/LaplacianAI/manimvox/compare/v0.9.0...v0.10.0
[0.9.0]: https://github.com/LaplacianAI/manimvox/compare/v0.8.5...v0.9.0
[0.8.5]: https://github.com/LaplacianAI/manimvox/compare/v0.8.0...v0.8.5
[0.8.0]: https://github.com/LaplacianAI/manimvox/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/LaplacianAI/manimvox/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/LaplacianAI/manimvox/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/LaplacianAI/manimvox/compare/v0.4.1...v0.5.0
[0.4.1]: https://github.com/LaplacianAI/manimvox/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/LaplacianAI/manimvox/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/LaplacianAI/manimvox/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/LaplacianAI/manimvox/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/LaplacianAI/manimvox/releases/tag/v0.1.0
