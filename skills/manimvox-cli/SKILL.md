---
name: manimvox-cli
description: "The manimvox command line and how to read its output: doctor, new, brief, draft, render, check brief|theme|layout|audio|edit, voices, add, blocks check, assets, edit, experimental, gpu status, join, index, package and skills. Use when running any manimvox command, choosing flags, or working out why a command or check failed."
license: MIT
---

# manimvox command line

Every command prints plain lines and exits `0` on success, `1` on a failed check or error, `2` on a bad argument. Nothing prompts unless a person is at a terminal. Run commands from inside the project folder (or any folder below it): manimvox finds `series.json` by walking up.

## Setup

Run `manimvox doctor` first. Each line starts with one of three marks:

| Mark | Meaning | What to do |
|---|---|---|
| `ok` | present | nothing |
| `FAIL` | a required part is missing; the line ends with `→` and the fix | apply that fix, run `manimvox doctor` again |
| `--` | a voice engine that is not ready (not an error) | ignore unless you need that voice; see [manimvox-voice](../manimvox-voice/SKILL.md) |

`doctor` exits `1` if any line is `FAIL`. It checks Python 3.11+, `cairo`, `manimpango`, `av`, `manim`, the fonts Pango can see, and each voice engine.

The usual fix is a system package for Manim's text rendering:

| OS | Command |
|---|---|
| macOS | `brew install cairo pkg-config` |
| Debian / Ubuntu | `sudo apt install libcairo2-dev libpango1.0-dev pkg-config python3-dev` |
| Windows | nothing; reinstall manimvox if `cairo` is missing |

After a system package is installed, reinstall manimvox so it rebuilds against it.

Ask the user before installing anything: a system package, manimvox itself, or a voice extra. If you cannot ask, the answer is no: stop and report the exact command that is needed.

## The commands

`EP` is `ep01`, `1`, or the episode's file stem; it must be listed in `series.json`.

| Command | Flags | Writes | Exit | Tool |
|---|---|---|---|---|
| `manimvox doctor` | none | nothing | 1 if any `FAIL` | `doctor` |
| `manimvox new DIR` | `--series NAME` (required), `--tagline T`, `--voice E:V` | `DIR/` with `series.json`, `BRIEF.md`, `FACTS.md`, `SERIES.md`, `.gitignore`, `episodes/`, `out/`, `research/` | 1 if `DIR` already holds a project | `new_project` |
| `manimvox brief [ANSWERS.json]` | `--schema`, `--force` | `BRIEF.md` from the answers (by question id), the rest left open; `--schema` prints the questions as JSON instead | 1 if `BRIEF.md` already holds answers without `--force` | `write_brief`; the questions are `brief_questions` |
| `manimvox draft EP` | `--every SECONDS` (default 5, above 0) | `sheets/<stem>/s_NN.png`, `build/<stem>/layout.json` | 1 on layout findings or a Manim error, 2 on a bad `--every` | `draft` |
| `manimvox sheets EP` | `--every SECONDS` (default 5, above 0) | `sheets/<stem>/s_NN.png` from `out/<stem>.mp4`, else the last draft | 1 if there is no video yet, 2 on a bad `--every` | `contact_sheet` |
| `manimvox render EP` | `--voice E:V`, `-y` / `--yes`, `--gpu-fallback` | `out/<stem>.mp4`, `out/<stem>.srt` | 1 on a Manim error, a voice problem, `audio check: FAILED`, or (with `post.gpu` on) no working GPU renderer without `--gpu-fallback` | `render` (`gpu_fallback`) |
| `manimvox check brief` | none | nothing | 1 if a question in `BRIEF.md` is still open | `check` |
| `manimvox check theme` | none | nothing | 1 on any failure | `check` |
| `manimvox check layout EP` | none | nothing | 1 on findings | `check` |
| `manimvox check audio EP` | none | nothing | 1 if a line is silent | `check` |
| `manimvox check edit NAME` | none | nothing; prints where each piece of `edits/NAME` lands | 1 on findings (a time past a file's end, a crop or box outside the picture, a hook that does not import) | `check` with `what="edit"` |
| `manimvox voices [ENGINE]` | `--prepare ENGINE[:VOICE]`, `-y` | model files in the cache | 1 on a voice error | `voices`; `--prepare` is `prepare_voice` |
| `manimvox add [BLOCK ...]` | `--list`, `--force`, `--root PATH` (repeatable) | `blocks/<block>.py`, `blocks/__init__.py`; a GPU block is a folder, `blocks/<name>/` | 1 on an unknown block, one already in the project without `--force`, or a GPU block while the `gpu` feature is off (then nothing is copied) | `add_block`; `--list` is `list_blocks`; `--root` is their `root` argument; the command also reads `MANIMVOX_BLOCKS`, the tools do not |
| `manimvox experimental [on\|off NAME]` | none | with `on`/`off`, the `experimental` list in `series.json` | 1 when `on`/`off` runs outside a project, or on an unknown feature | `experimental` (lists only) |
| `manimvox gpu status` | `--json`, `--all` | nothing; tries each GPU renderer with a test frame | 1 when the `gpu` feature is off or no renderer works (`--json` too; the report is printed either way) | `gpu_status` |
| `manimvox gpu preview BLOCK` | `--time SECONDS` (default 4), `--set NAME=VALUE` (repeatable; a number, `0.5,0.5` for a vector, or a theme role), `--seed N`, `--out FILE` | `build/gpu_preview/<block>@<time>s.png`, with `-<hash>` of the values and seed when any is set (or `--out`, an image type such as `.png`): one frame of the block in this project's theme, effects (while `post.gpu` is on) and renderer; the command prints the path | 1 when the `gpu` feature is off, the block or a value is refused, no renderer works, or the shader does not compile | `preview_gpu_block` (no `out`; it always writes under `build/`) |
| `manimvox shots status` | | nothing; lists the render engines and where shots render, and whether each works | 1 when the `shots` feature is off, or the project's engine cannot render where its finals go | `shots_status` |
| `manimvox shots presets` | | nothing; lists the materials, lights, camera moves, handheld shakes, particles, smoke and fire a shot can name, the project's own included | 1 when the feature is off or `shots/presets.json` is not valid | `list_presets` |
| `manimvox shots check NAME` | | nothing; checks `shots/NAME.json` and warns about files with no licence on record | 1 when the shot is not valid | `check_shot` |
| `manimvox shots preview NAME` | `--at MARK\|SECONDS`, `--time MARK=SECONDS` (repeatable), `--length S`, `--engine`, `--out FILE` | `build/shots/NAME/preview-<key>.png`: one 960x540 frame | 1 when the feature is off, the shot is not valid or the engine fails | `preview_shot` (no `out`) |
| `manimvox shots render NAME` | `--quality draft\|final`, `--where local\|flamenco\|modal`, `-y`, `--time`, `--length`, `--engine`, `--verbose` | `build/shots/NAME/<quality>-<engine>-<key>/00001.png` on, cached and resumable | as preview, and when a farm render is not agreed to | `render_shot` (`where`, `allow_upload`) |
| `manimvox blocks check PATH` | `--render` (also render each registry block's `demo.py`; slow, off by default), `--json` | nothing; prints a report (JSON with `--json`) | 1 on any error, 0 on warnings only | no tool; runs a block's code after its static checks pass, so use only folders you trust |
| `manimvox assets add URL` | `--licence ID`, `--credit TEXT`, `--name FILE`, `--resolution SIZE`, `--non-commercial`, `-y` / `--yes` | `research/assets/<file>`, `research/assets.json`, an entry under `## Assets` in `FACTS.md` | 1 on a refused licence, a checksum mismatch, a file already there that differs, or no `--yes` with no terminal | `fetch_asset` (downloads only with `yes=true`; without it the result holds what to ask the user) |
| `manimvox assets list` | none | nothing | 1 outside a project | `list_assets` |
| `manimvox edit new NAME FILE...` | none | `edits/NAME.json`: the videos and images in order, joined by cuts | 1 if the edit exists or a file is neither a video nor an image | `new_edit` |
| `manimvox edit render NAME` | `--draft`, `--from SECONDS`, `--to SECONDS`, `--copy`, `--voice E:V`, `-y` / `--yes` | `out/NAME.mp4` and `.srt`; a draft or a window goes to `build/edit/NAME/`; contact sheets in `sheets/edit/NAME/` | 1 if `check edit` has findings, narration lines overlap or run past the end, an effect returns another size, or a scene fails to render | `render_edit` |
| `manimvox edit probe FILE` | `--every SECONDS`, `--no-sheets`, `--transcribe`, `--model M`, `--language L`, `-y` / `--yes` | `sheets/probe/<file>/s_NN.png` for a video; with `--transcribe`, `build/edit/transcripts/<file>.txt` (one line per phrase, `[start-end] words`) and `.json` (every word's time), cached in `.manimvox/transcripts/` | 1 if the file is missing or unreadable, the `transcribe` extra is missing, or the model is not downloaded and there is no `--yes` | `probe_media`; `--transcribe` is `transcribe_media` |
| `manimvox edit export NAME` | `--voice E:V`, `-y` / `--yes` | `out/NAME.otio` (OpenTimelineIO); pieces only manimvox can draw, and every overlay (ProRes 4444 with alpha), in `build/edit/NAME/otio/` | 1 if the edit has findings or the voice is not ready | `export_edit` |
| `manimvox edit sync FILE FILE...` | none | prints where each file starts on the first file's clock, with a confidence, and the `offsets` list for a multicam segment; cached in `build/edit/sync/` | 1 if a file's sound does not line up clearly (it says to give the offset by hand) | `sync_media` |
| `manimvox join [EP ...]` | `-o OUT.mp4`, `--no-cards` | `out/<Series>.mp4` and `.srt` (title card, then the episodes in order, each with its own end card) | 1 if an episode is not rendered or the frame rates differ | `join` |
| `manimvox index` | none | `out/index.html` | 1 on error | `index` |
| `manimvox package` | none | `share/<Name>/`, `share/<Name>-720p/` and a zip of each | 1 on error | `package` |
| `manimvox skills install\|check\|update\|remove` | see [Skills in your agents](#skills-in-your-agents) | the skill folders of your coding agents | 1 on a problem, 2 with no terminal and no flag | none: a shell-only command |

`manimvox assets add` fetches a real file (a 3D model, a scan, a dataset, an image) instead of `curl`, and it asks first: ask the user, then pass `--yes`; with no way to ask, the answer is no. A Zenodo record or file URL and a Wikimedia Commons file page have their licence, author, title and checksum read from the source (the checksum is verified), and so do 3D sources: a Poly Haven page (`https://polyhaven.com/a/<id>`, CC0: an HDRI as one `.hdr`, a model as a `.gltf` with its `.bin` and textures in `research/assets/<id>/`; `--resolution 1k|2k|4k|8k`) and a BodyParts3D part (`bodyparts3d:heart` or an FMA id: anatomy, CC BY 4.0, its meshes joined into one `.glb`, which needs `manimvox[trimesh]`). A Smithsonian 3D `.glb` link, any other URL, and a file on this machine (a model, an HDRI or an image, such as a Fab or Megascans download; a `.gltf` brings the files it reads) need `--licence`, recorded as stated by you, and `--credit` when you know the proper line. A `--licence` that contradicts the source's is refused. Accepted: public domain, CC0, CC BY, CC BY-SA and open-source or open-data licences (MIT, BSD, Apache-2.0, ISC, ODC-By, ODbL, PDDL, OGL). Refused: any no-derivatives licence (cutting, simplifying or recolouring a model is a derivative), an unknown or all-rights-reserved licence, and a non-commercial one unless the user agrees the video is never used commercially and you pass `--non-commercial`. An archive (`.zip`, `.tar.gz`) is saved as downloaded; extract it yourself. Credit the file on screen from the recorded credit line.

Notes:
- `-y` / `--yes` answers yes to download prompts, to sending narration to an online voice, and to sending a 3D shot to a render farm; `MANIMVOX_ASSUME_YES=1` covers downloads only, `MANIMVOX_ALLOW_ONLINE=1` online voices only, `MANIMVOX_ALLOW_UPLOAD=1` render farms only. Use any of them only with the user's go-ahead.
- `draft` renders 480p at 10 fps with no voice. `render` renders 1080p at 30 fps with the voice and ends with the audio check.
- `check layout` reads the report of the last `draft`; run `draft` first or it says so.
- `index` and `package` use only episodes that have a finished `out/<stem>.mp4`. Render first.
- `render` prints a `post:` line for each step of `series.json` `post` (music bed, burned captions, end card), or `post: skipped until the audio check passes`. See [manimvox-voice](../manimvox-voice/SKILL.md).
- When `post.music` is set, `check audio` checks the narration-only render in `build/` and says so.
- Blocks are in [manimvox-blocks](../manimvox-blocks/SKILL.md).
- Voice choice, engines and pronunciation are in [manimvox-voice](../manimvox-voice/SKILL.md). Ask the user before using an online voice: the narration text leaves the machine.

## Experimental features

Experimental features are off by default and may change or go away. Today there are two. `gpu`: GPU shader blocks (`nebula-bg`), their previews, GPU layers in episodes (`post.gpu`) and `python -m manimvox.gpu.spike`. `shots`: realistic 3D shots rendered by Blender (see below), which needs Blender 4.2 or later installed (ask the user before installing it). While `gpu` is off, `add --list` and `list_blocks` leave GPU blocks out, and the GPU commands stop with a line saying how to turn it on.

- `manimvox experimental` lists each feature, `on` or `off`, and where it is turned on. A name in `series.json` that is no longer a feature is shown as `unknown, ignored`.
- `manimvox experimental on gpu` and `manimvox experimental off gpu` change the project's `series.json` (`"experimental": ["gpu"]`). `MANIMVOX_EXPERIMENTAL=gpu` (names separated by commas) turns it on for a whole shell or machine instead; the command does not change that variable.
- **Ask the user before turning a feature on or off**, and say that it is experimental. Turn it off again when the user asks. With no way to ask, leave it as it is and report that the feature is off.
- The `experimental` tool only lists the features; no tool can turn one on or off. After the user agrees, run `manimvox experimental on|off NAME` in the project folder; without a shell, give the user that command to run. `list_blocks` takes `project` (the project folder or any folder inside it), so that project's `series.json` can show its GPU blocks. Feature names ignore case.

### Choosing a GPU renderer

With `gpu` on, run `manimvox gpu status` (`--json` for the report as data; the `gpu_status` tool without a shell) before rendering a GPU block. It tries every renderer with a small test frame and lists each with its id, adapter and whether it is a GPU or a CPU driver, usable ones first:

- `wgpu:<api>`: wgpu on one adapter through `vulkan`, `metal`, `d3d12` or `gl` (OpenGL is wgpu's GL backend, not a renderer of its own). A GPU is fast; a CPU driver such as Mesa llvmpipe works but is slow.
- `chromium`: headless Chromium's WebGPU on the CPU (SwiftShader); the slowest, and needs `playwright install chromium`.

Chromium is started only when no wgpu renderer works, since `auto` reaches it only if every wgpu renderer fails (on the test frame or on the block); `--all` (`all_renderers=true` for the tool) tries it anyway. `auto`, the default, takes a GPU first, then a CPU driver, then Chromium, and is the right choice unless the user asks for one or a renderer misbehaves. Each wgpu adapter's id names its device (`wgpu:metal#apple-m1`, `wgpu:vulkan#llvmpipe`) and never runs on another. `wgpu:<api>` is a shortcut for the best adapter of that API right now, with no fall-back; to pin one, use the device id. `wgpu` and `auto` fall back to the next. A virtual GPU is listed as `virtual GPU`, not as a GPU. Block previews and renders always use `auto`; only the spike's `--block` takes an id. To draw a block on one renderer exactly, pass its id as `--renderer` (`python -m manimvox.gpu.spike --block nebula-bg --out f.png --renderer wgpu:vulkan`; also `wgpu` for the best wgpu adapter). When none works, the line under each renderer says what it lacks: the `gpu` extra, a driver, or the Chromium download. Installing any of them needs the user's go-ahead.

### GPU layers in an episode

With `gpu` on and `"post": {"gpu": {"enabled": true}}` in `series.json`, an episode can put a GPU block under, over or after its picture (the block's `layer`): `sky = self.gpu("nebula-bg", hue="accent")` (see the [author guide](../manimvox-core/references/author-guide.md)). `post.gpu` can also turn on the effects `bloom`, `grain` and `vignette` (0 to 1) for every episode, and `text` (`"crisp"`, the default, keeps Manim's picture on top and untouched; `"soft"` lets layers and effects reach it). Manim then renders with a clear background and `draft` and `render` draw the layers and effects around it on the renderer `post.gpu.renderer` names (`auto` by default), printing `gpu: renderer <id>`. With no working renderer (or the `gpu` feature off), `render` stops before Manim and says so; pass `--gpu-fallback` (`gpu_fallback=true` for the tool) only when the user accepts a video without the layers and effects. A `draft` leaves them out on its own, with a `warning:` line, so drafts never need a GPU. If a final GPU render fails or is stopped while compositing (`gpu compose failed ... the frames drawn so far are kept`), fix the cause and run the same `render` again: with no project file changed it prints `gpu: resuming`, reuses Manim's render and goes on from the last whole 10 seconds; any edit starts it again from the start.

To see a GPU block before drafting, `manimvox gpu preview BLOCK --set NAME=VALUE` draws one frame of it as this project would (the project's `blocks/BLOCK/` copy first, then the bundled one) and names the WGSL line of a shader that does not compile. Read the PNG it writes. `list_blocks` with `kind="gpu"` gives each GPU block's `layer`, `uniforms` (name, type, default, range) and `events`: the values and verbs `self.gpu(...)` takes.

### Realistic 3D shots

With `shots` on, `manimvox shots status|check|preview|render` writes, checks and renders a shot, `shots/NAME.json`: see [shots](references/shots.md).

## Reading the output

**Brief check.** `manimvox check brief` prints one line per open question, such as `BRIEF.md: 'How it opens' is still open; ask, or decide it and mark it (chosen by the agent)`, and ends `brief check: ok` or `brief check: N question(s) open`. Ask the person, or decide and write the answer followed by `(chosen by the agent)`. See [brief](../manimvox-creative/references/brief.md).

**Theme check.** `manimvox check theme` prints one line per failure and ends `theme check: ok` or `theme check: N failure(s)`. A line such as `theme: accent: contrast 3.10 on bg, 3.40 on panel; text needs 4.5` means that colour is too dim for text. Lighten it in `series.json` under `theme` (text roles need 4.5:1, hues and named colours 3:1) and say in the theme's `source` that it was lightened for the video and from what. Other lines name a font Pango cannot load, a value that is not a `#RRGGBB` hex, or an empty `source`. A `note: roles from the kit's neutral default` line is not a failure: those roles were left out of the theme.

**Layout findings.** `draft` prints one line per problem, then `layout check: ok` or `layout check: N finding(s)`. Two kinds, each with the time in the draft:
- `layout: <text>: leaves the stage (left, bottom) at 0:42`: the text crosses the safe stage. Shrink it, shorten it or move it in.
- `layout: <text>: overlaps '<other>' at 1:05`: two texts collide. Space them or split the scene.

Fix every finding, then draft again. A draft that exits `0` only proves the code runs and nothing overlaps; look at the picture too.

**Contact sheets.** `draft` writes `sheets/<stem>/s_01.png`, `s_02.png`, and so on. Each is a 3 by 3 grid of frames taken every `--every` seconds, left to right, top to bottom, so sheet 1 holds the first 9 samples. Use `--every 5` to survey and `--every 1` to look closely at a busy scene. Old sheets for the episode are replaced on each draft.

**Audio check.** After `render`, `audio check: ok  (N lines, all audible)` is the finish line. `audio check: FAILED  K of N lines are silent` lists each silent line with its time and text. Run `manimvox check audio EP` to re-check, then render again; if the same line stays silent, reword it. Other failures say a file is missing or has no audio track: render again. `check audio` also prints `pace: N words a minute`, the words in the `.srt` divided by the sum of its cue durations; above 175 it adds a warning with a lower `speed` to set in `series.json`, never slower than the voice accepts (when even that is not enough, it says so). The warning does not fail the check.

**Render errors.** When Manim fails, manimvox prints `manim failed for <stem>:` and the last 25 lines of Manim's output. The real error is usually the last line (a `NameError`, `TypeError`, or a kit message). Fix the episode file and run the command again. Voice errors are one line; see [manimvox-voice](../manimvox-voice/SKILL.md).

## When you have no terminal or cannot view images

- **No terminal prompt:** never block waiting for an answer. manimvox itself never prompts without a terminal; it declines downloads instead. Pass `--yes` only when the user has said yes to that download.
- **Cannot view images:** do not skip the visual check. Run `manimvox check layout EP` after a draft and treat its findings as the sheet review. Say in your report that you could not look at the sheets.

## Without a shell

An agent built on a Python framework calls the same commands as tools. The Tool column above names the tool for each command.

- The tools work on one project folder, where the command uses the current folder. A framework adapter pins them to the folder it was built for, so they take no folder argument and reach nothing outside it. Called as plain functions, each tool that works on a project takes `project` (and `new_project` takes `directory`) instead.
- A relative `output` for `join` is read against the project folder.
- Each manimvox tool returns JSON with `ok`, the paths it wrote, and its findings or report. The file tools and `read_skill` return plain text instead, and `error: ...` when they fail.
- `ok: false` with `error` means the tool could not run. Do what the error says, then call it again.
- `ok: false` without `error` is a failed check, as when the command exits `1`. Fix the findings and run the step again.
- `render` and `prepare_voice` take `allow_download`. Pass `true` only after the user has agreed to that download. Without it, a missing model is refused and never fetched. The tools never wait for an answer.
- `render`, `render_edit` and `export_edit` take `allow_online`. An online voice (openai, elevenlabs, sarvam, gnani, edge) is refused until you pass `true`, which you do only after the user has agreed that the narration text is sent to that service. On the command line, `--yes` (or `MANIMVOX_ALLOW_ONLINE=1`) is that agreement; `MANIMVOX_ASSUME_YES=1` is not. `render` and `render_shot` also take `where` and `allow_upload` (experimental 3D shots): a render farm is refused until you pass `allow_upload=true`, which you do only after the user has agreed that the shot's scene and files are sent there.
- The media tools (`probe_media`, `transcribe_media`, `sync_media`, `new_edit`) open only files inside the project, and a symbolic link counts as where it points. Copy a file in first (`write_project_file` cannot copy media; ask the user to put it there).
- `contact_sheet` writes the sheets of the finished video, or of the last draft, so you can look at the picture again without drafting.
- When the framework has no file tools of its own, use `read_project_file`, `write_project_file` and `list_project_files`. They only reach files inside the project.
- When the framework has no skills loader, call `read_skill` with a skill's name (and a file it links to) to read it.

## Skills in your agents

These skills reach a coding agent through `manimvox skills`. Run it only with the user's go-ahead; it writes into each agent's skills folder.

| Command | What it does |
|---|---|
| `manimvox skills install` | puts the eleven skills in each agent's skills folder. With `npx` present it hands off to `npx skills`; `--native` forces manimvox's own installer |
| `manimvox skills check` | prints `<folder>: ok`, or which skills are `outdated`, `missing` or `broken`; exits `1` on any of those |
| `manimvox skills update` | installs again, in the mode (link or copy) each folder already uses |
| `manimvox skills remove` | deletes only the manimvox skills, never another entry |

Flags by subcommand: `install` takes `--agent ID` (repeatable), `--global` or `--project`, `--copy`, `--native`, `-y` / `--yes`; `check` takes `--global` or `--project`; `update` takes `--global` or `--project` and `-y` / `--yes` (nothing to ask, so it changes nothing); `remove` takes `--global` or `--project` and `-y` / `--yes`. `--global` works on every project, `--project` (the default) on this one.

- `install`, `update` and `remove` touch only the eleven manimvox skills. Anything else at one of those names is left untouched with a message ("exists and is not a manimvox skill; left untouched") and the command exits `1`, on the `npx` path too: it checks before handing off and does not run `npx` if anything would be overwritten.
- `check`, `update` and `remove` look in every known agent folder for the scope, not only the detected agents. `check` and `update` exit `1` and say so when nothing is installed.
- With no terminal, `install` needs `--yes` on every path, native included (add `--agent ID` to choose agents; without it every detected agent gets the skills, or the shared `.agents/skills` folder when none is detected) and `remove` needs `--yes`; otherwise they exit `2`. An `npx` found in the current folder is ignored; the built-in installer runs instead. On a terminal, `--yes` skips the questions.
- After upgrading manimvox, run `manimvox skills update`.

## Speed

- Render at most two finals at once; more is slower overall.
- A draft takes about 30 seconds.
- The very first run builds a font cache and can take several minutes. Do not interrupt it.
- Cached narration is keyed by the spoken text, so only changed lines are re-synthesised on a re-render.

## Files a project holds

| Path | What it is |
|---|---|
| `series.json` | `manimvox` (the version that wrote it, set by `manimvox new`), `series`, `tagline`, `voice`, `speed`, `pron`, `theme`, `episodes` (each with `n`, `stem`, `cls`, `title`; optional `level`, `blurb`) |
| `FACTS.md` | every claim the video makes, with its source and a label |
| `SERIES.md` | the outline each episode is written against |
| `episodes/` | one `epNN_name.py` per episode |
| `research/` | source material |
| `out/` | finished `.mp4` and `.srt`, and `index.html` |
| `blocks/` | blocks copied by `manimvox add`, owned by the project |
| `sheets/` | contact sheets from drafts |
| `build/` | Manim's working files and the layout report (safe to delete; `check audio` needs it when `post.music` is set) |
| `.manimvox/tts` | cached narration audio |
| `share/` | packages from `manimvox package` |

`build/`, `.manimvox/`, `sheets/`, `media/` and `share/` are listed in the project's `.gitignore`. To write episodes, see [manimvox-core](../manimvox-core/SKILL.md).
