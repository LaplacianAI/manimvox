# Realistic 3D shots (experimental)

A realistic 3D shot is a lit, textured, film-quality picture of a model: a scanned heart, a machine, a room. [Blender](https://www.blender.org/) renders it, and manimvox lays it under Manim's picture, so labels, arrows and equations stay crisp on top, timed to the narration. Manim's own 3D ([3D models and data](3d.md)) is for diagrams and cut-aways; a shot is for when the thing should look real.

![Four frames: a torch whose body has gone see-through, showing two cells and a bulb; a candle burning; a ball hitting a stack of crates, and the crates falling](assets/shots-examples.jpg)

These are drafts of the three examples in the [directing guide](https://github.com/LaplacianAI/manimvox/blob/main/skills/manimvox-animation/references/shots.md), which holds their whole files: the models, the shots and the narration.

Shots are experimental: they are off unless you turn them on, and they may change. A project that does not use them is not affected. Planned work is in the [roadmap](roadmap.md).

## Turn them on

```bash
manimvox experimental on shots       # in the project folder: adds "shots" to series.json's "experimental"
manimvox shots status                # which render engines work here
manimvox doctor                      # also lists Blender
```

You need [Blender](https://www.blender.org/download/) 4.2 or later. manimvox finds it from `MANIMVOX_BLENDER`, then `PATH`, then its usual install place. It runs Blender as a separate program and never installs it. An agent never turns the feature on by itself: its tools only list experimental features. See [Experimental features](experimental.md).

## A shot

A shot is `shots/NAME.json` in the project:

```json
{"assets": {"heart": {"file": "research/assets/heart.glb"}},
 "world": {"hdri": "studio"},
 "camera": {"lens": 50, "moves": [{"from": "open", "to": "close", "move": "orbit", "amount": 90}]},
 "marks": ["open", "close"]}
```

- **Models:** `.glb` or `.gltf` files in the project. A `.gltf`'s `.bin` and textures must be in the project too. A shot reads no file outside the project.
- **Light:** `world.hdri` is one of Blender's CC0 studio HDRIs (`studio`, `city`, `courtyard`, `forest`, `interior`, `night`, `sunrise`, `sunset`) or a `.exr` or `.hdr` file in the project.
- **Camera:** `lens`, `elevation`, and `dof` (depth of field) on one asset. Its moves go between two named marks: `orbit`, `push_in`, `pull_out` and `crane`, each with an `amount`.
- **Marks:** named moments. `start` and `end` are marks every shot has.
- **Place:** per asset, `"gear": {"file": "...", "at": [1.5, 0, 0], "turn": 30, "size": 0.4}`. `at` stands the model with the middle of its underside at `[right, up, toward the camera]` in metres, `turn` faces it (degrees about the vertical) and `size` scales it so its longest side is that many metres. Places are relative to one another: the camera frames the models together and the lowest stands on the ground. Each is optional: without `at` the model stays where its file places it (a `turn` or `size` keeps the middle of its underside there), so parts exported from one scene still line up. Give models made apart an `at` each, and a `size` when their files' units differ, so they stand side by side instead of one inside another; `shots check` warns when two models without a `size` differ about 100 times or more in size in their files.

A key the shot does not know is an error, and every fault is listed at once. The camera frames every model together, wherever they stand.

## Look, fix, preview

```bash
manimvox shots check heart                    # faults, and models with no licence on record
manimvox shots preview heart --at close       # one frame, 960x540, EEVEE, a few seconds
manimvox shots render heart                   # every frame as a draft
manimvox shots render heart --quality final   # 1920x1080, 30 fps, Cycles
```

Preview a frame, look at it, fix the shot, preview again. An unchanged frame comes from the cache. A draft is 854x480 at 10 fps in EEVEE. A final uses Cycles with motion blur and depth of field and takes about half a minute a frame on a laptop, so render one only when you want it. Frames are cached by everything the picture depends on (the shot, its timing, the model and HDRI bytes, Blender's version), and an interrupted render goes on from the frames already there.

On its own, a shot's marks are 2 seconds apart unless `--time MARK=SECONDS` or `--length SECONDS` says otherwise. In an episode, the narration places them.

`manimvox shots status` lists the render engines: `blender`, [`bloodshot`](#a-second-engine-bloodshot), and `fake`, flat colours for tests. The agent tools `shots_status`, `check_shot`, `preview_shot`, `render_shot` and `list_presets` do the same without a shell.

## Presets

Presets name a look so you do not tune numbers. They are optional. `manimvox shots presets` lists them.

- **Material**, per asset: `"heart": {"file": "...", "material": "muscle", "color": "#a52a2a"}`. One of `skin`, `bone`, `muscle`, `blood`, `metal`, `glass`, `plastic`, `xray`; `color` tints it. Without one, the model keeps the materials in its file.
- **Light:** `"world": {"light": "clinical"}`. One of `studio`, `clinical`, `dramatic`, `sunset`, `night`: each picks an HDRI, a background and lamps around the subject.
- **Camera moves** besides the four above: `dolly` (slide sideways), `handheld` (a real camera's shake, below) and `rack_focus` (moves the focus to another asset; needs `camera.dof`, and shows in a final only).
- **Handheld:** `{"from": "open", "to": "close", "move": "handheld", "shake": "walk", "amount": 1}` plays a recording of how a real camera moved. `shake` is one of `faint`, `wedding`, `closeup` (the default), `spaceship`, `car`, `walk`, `run`, `investigation` and `bike`, gentlest first. `amount` is 0 for still, 1 (the default) as recorded, up to 2. It adds to the other moves, so a `push_in` can be handheld too. The strongest ones can shake most of the subject out of the picture for a moment. A shake grows from nothing and settles again at the two marks it runs between, so a preview there never shows it: preview times in between (`--at 1.5`) or look through a draft, and lower `amount` if it is too much. A long lens magnifies every shake, as on a real camera: at 200 mm even `walk` cuts the subject off, so lower `amount` there too. The recordings are [Camera Shakify](https://github.com/EatTheFuture/camera_shakify)'s, by Ian Hubert and Nathan Vegdahl (CC0).
- **Your own:** `shots/presets.json` adds materials and lights, each starting from a built-in with `like` and changing a few values.

```json
{"materials": {"enamel": {"like": "bone", "color": "#f4f1e8", "roughness": 0.15, "coat": 0.5}},
 "lights": {"lab": {"like": "clinical", "background": "#ffffff",
                    "lamps": [{"kind": "area", "azimuth": -40, "elevation": 45, "power": 800, "kelvin": 6500}]}}}
```

## Motion

A shot's `motion` list moves any model between two marks. It is generic: a gear turning, a heart beating, a valve opening, a part sliding out of a machine, a figure walking, a crate falling.

```json
"motion": [{"asset": "pump", "play": "Spin", "from": "start", "to": "end", "loop": true},
           {"asset": "lid", "move": [0, 0.6, 0], "turn": 30, "from": "open", "to": "close"},
           {"asset": "walker", "bvh": "research/assets/walk.bvh", "from": "open", "to": "end"}]
```

- **`play`** runs one of the model's own glTF animations, by name, by `#N` (from 0) for an unnamed one, or `true` when it has only one. `speed` (1) plays it faster or slower. `loop` (false) starts it over until `to`; otherwise it plays once and holds its last pose. `shots check` names the animations a model has when you name one it lacks. A model with animations that no `play` runs stands still in its first animation's first pose. Playing a model's own animations needs Blender 4.4 or later. A model whose animations differ only by a number (`Walk`, `Walk.001`) cannot play them, as Blender numbers names so; morph (shape-key) animation is not played.
- **`bvh`** puts a BVH motion capture on the model's skeleton. Its joints pair with the model's bones by name, ignoring case, `_` and a prefix such as `mixamorig:`; when the names differ, pair them in `"bones": {"Hips": "torso_joint_1"}`. `shots check` warns about joints left without a bone; those stay still. `face` (degrees) turns the figure about the vertical when it faces another way than the model. Record a `.bvh` like any asset: `manimvox assets add FILE --licence ... --credit ...`.
- **`turn`** (degrees about the vertical), **`move`** (`[right, up, toward the camera]`, in subject radii) and **`scale`** (a factor) move the whole model, eased between the two marks. They work on any model, animated or not, and several may overlap. To play a clip and move the model too, give each its own item.
- **`physics`** lets a model `fall`: from the first mark it drops, tumbles, slides and hits the ground and the other models, and at the second mark it stops where it is (`end`, usually).

  ```json
  "motion": [{"asset": "crate", "physics": "fall", "push": [3, 0, 0], "bounce": 0.3, "from": "drop", "to": "end"},
             {"asset": "wall", "physics": "fall", "parts": ["brick1", "brick2"], "from": "hit", "to": "end"}]
  ```

  `push` (`[right, up, toward the camera]`, in metres a second) shoves it as it is let go. A model that is moving by then keeps its speed, so let it go part way through a `move`, not at the end of one, where it has come to rest. `bounce` (0 to 1, 0.2 by default) is the share of its speed it bounces back with. `parts` names nodes of the model that each fall by themselves, while the rest stays or goes on moving. From its mark on, only the fall moves a model: its other motion must start before, and a clip stops there, so a figure falls as stiff as a statue. What a clip moves on a falling part stops there too.
  - **What it hits:** models that do not fall stop it in their real shape, so a bowl catches a ball; they may move, so a hammer knocks a tower over. A model that falls hits things as its outer shell, as if wrapped tight, so a falling bowl catches nothing, and pushes out what is in it as it is let go. Until its own mark it is in the way in its real shape. Models that overlap as they are let go push each other apart, so start them apart or just touching.
  - **Real size:** things fall by their size in metres, from the asset's `size` or else the model file's own units. Give a falling model a `size`; `shots check` warns when its file makes it tiny or huge, where the file says (not for one of several parts, or with scaled nodes). When the falling model has an `at`, the ground is at height 0 (or lower, under a model that reaches below it), so `"at": [0, 2, 0]` falls 2 metres. Without one the ground is under the lowest model as the shot opens, so a model alone already lies on it: give it an `at`, or a `move` up first. The ground stays there, so a model that moves below it goes into it, and it stops what falls even when `"ground": false` hides it.
  - **Worked out once**, on this machine, usually in seconds, and kept in `build/shots/NAME/physics-<key>/`; every preview, draft, final and farm render reads it, and the same shot falls the same way each time. (An episode's marks can fall a frame apart in a draft and a final; when the way things fall depends on what moves, the final may then differ a little from the draft, so preview it.) The camera frames wherever things go: a model that is thrown far makes everything smaller, so stop it sooner or push it less.

The camera, the lamps and the ground cover every place the models go during the shot, so nothing walks, moves or grows out of the picture; a model that travels far is framed smaller all through the shot. To follow it close instead, move the camera with it (`dolly`, `pull_out`). Preview a few marks to check.

## Effects

`effects` act on any asset between two marks. `xray` and `cut` show its inside (a body under its skin, the gears inside a gearbox); `emit` gives off particles (sparks from a grinder, bubbles, snow), smoke or fire.

```json
"effects": [{"asset": "body", "parts": ["skin"], "cut": "front", "amount": 0.6, "from": "open", "to": "close"},
            {"asset": "body", "parts": ["ribs"], "xray": 1, "color": "#66ccff", "from": "close", "to": "end"}]
```

- **`xray`** fades the asset to a see-through glow, bright at its edges: 0 is solid, 1 is all glow. `color` (#rrggbb) tints the glow.
- **`cut`** cuts away `amount` of the asset (0 to 1) from one side: `front` (the side facing the camera as the shot starts), `back`, `left`, `right`, `top` or `bottom`. The cut moves with the asset when it turns or moves. It is open, so what is inside shows, and it works on any model, a scan or a walking figure too. With `"fill": true` it closes the cut face instead, a solid section like an engineering drawing's; that needs a closed (watertight) mesh.
- **`emit`** gives off particles from the asset between the two marks: `sparks` (hot streaks that fall and go dark), `dust` (fine drifting motes), `bubbles` (rising) or `snow` (falling all around the asset). `amount` is how many, 1 (the default) as usual, up to 4; `color` (#rrggbb) tints them; `parts` gives them off from those parts only, such as the wheel of a grinder. They come from where the surface is at that moment, so a moving model leaves them behind, and they live on for a few seconds after the second mark. None come off what a `cut` on the asset has taken away by then. From `start`, they are already in the air as the shot opens. Several `emit` items may run at once. One gives off at most 20,000 in all and is sparser past that: sparks and snow reach it after about a minute, or a quarter of that at `amount` 4. Split a longer one at a mark. Sparks and snow come to rest on the ground, but fall through the models. Sparks show best on a dark `light`, such as `night` or `dramatic`.
- **`emit` of `smoke` or `fire`** gives off the real thing, simulated by Blender's fluid solver: `{"asset": "engine", "parts": ["exhaust"], "emit": "smoke", "from": "open", "to": "close"}`. `amount`, `color` and `parts` mean what they do for particles. It rises and curls from the surface as that moves, thins out for a few seconds after the second mark, and from `start` it is already there as the shot opens. The simulation runs **once, on this machine**, before the first preview or render that needs it: 30 steps for each second, so a few minutes for a 10-second shot on a laptop. Its files (about 0.1 to 0.3 MB a step) are kept in `build/shots/NAME/fluid-<key>/`, and every preview, draft, final and farm render reads them. Changing the camera, the lights, the colour or the quality simulates nothing again; changing, adding, placing or resizing any model does, and so does the motion of the one that gives it off, a mark, the `ground`, the `parts` or the `amount`. (An episode's marks can fall a frame apart in a draft and a final, so its final may simulate once more.) So get the motion and the marks right first, then add the smoke. A final frame with smoke or fire takes up to about four times as long. Limits: it passes through the models instead of flowing round them, it also comes off what a `cut` has taken away, and only a final shows fire lighting what is near it.
- **`parts`** (optional) names nodes of the model's glTF, each with what is under it: cut the skin to show the organs, or X-ray the ribs to show the heart. `shots check` lists the parts a model has when you name another. A skinned mesh (one a skeleton moves, as a figure's clothes) is named itself, not a node above it, since Blender moves it under its skeleton. Without `parts` the effect is on the whole asset.
- Each `xray` or `cut` takes its effect from where the last one of its kind left it to its own value, eased between its marks, so `xray` 1 and then `xray` 0 fades it out and back. Two `xray` or `cut` items on the same parts may follow each other but not overlap; cuts on the same parts come from one side, filled or not alike.

## Direct it

The keys above say what a shot can do. These habits make one work; the [directing guide](https://github.com/LaplacianAI/manimvox/blob/main/skills/manimvox-animation/references/shots.md) your agent reads has the rest, with three complete examples to copy.

- **Use a shot for what must be seen to be believed:** an inside, heat, weight, a collapse. A relation or a number is clearer, and drawn in seconds, as a diagram.
- **Plan the footage in seconds, then hours.** Hours are seconds of footage x 30 x seconds a frame / 3600. The examples took about 30 seconds a frame on an Apple M1, and 40 with a little smoke or fire, so 17 seconds of footage is 4 to 6 hours. Smoke that fills the picture takes longer still: the lift-off in [Why rockets drop their stages](gallery/rocket-stages.md) took about six times as long a frame at its end as at its start. `manimvox shots render NAME --quality final --length 0.1` measures yours. For a long render on a laptop, plug it in and keep the lid open.
- **Name the model's parts.** X-rays, cuts, smoke and falls act on named nodes; one welded mesh cannot be opened.
- **Stills before footage.** Preview the framing and light first, then each mark, then a moment between marks for anything quick. Add falls and smoke last.
- **Leave room.** The camera frames the models, not their smoke, and it frames everywhere a thrown piece goes.
- **Give smoke and fire a small source,** such as a wick, a spout or a vent. A wide surface gives off a thick column.
- **Label with Manim, when the camera has stopped.** Labels do not follow the model.
- **Say what is simplified.** People believe a realistic picture. A fall or a flame here is simulated for its look and is not a measurement.

## Models and credits

Every model and HDRI needs a licence and a credit. `manimvox assets add` fetches one and records it; see [Licences](3d.md#licences) for the sources it takes: Poly Haven (CC0), Smithsonian 3D, BodyParts3D (anatomy), a file on your machine such as a Fab or Megascans download, and a model made in Blender (below). `shots check` warns about a model with no record. Show the credit on screen.

## Models made in Blender

A model that no file has can be made in Blender from a recipe, `research/models/NAME.json`; `manimvox assets add make:NAME` runs Blender once, saves `research/assets/NAME.glb` and records its licence and credit. Running it again rebuilds it only when the recipe or a file it reads changed; a file changed by hand is never built over. The recipe names its `maker`:

```json
{"maker": "script", "file": "research/models/gears.py", "addons": ["add_mesh_extra_objects"],
 "reads": ["research/models/steel.png"], "licence": "CC0-1.0", "credit": "Gear train made for this video"}
{"maker": "blend", "file": "research/models/robot.blend", "collection": "Robot", "licence": "CC0-1.0", "credit": "..."}
{"maker": "mpfb", "body": {"sex": "female", "age": 34, "height": 0.55, "african": 1},
 "hair": "ponytail01", "clothes": ["female_casualsuit01", "shoes02"]}
```

- **`script`** builds anything Blender can: a Blender Python script of the project, run in an empty scene with the add-ons in `addons` enabled (an extension is `bl_ext.blender_org.NAME`). Keyframed animations it makes are saved with the model, so a shot can `play` them. `reads` lists the other project files it reads (textures, data), so a change to one rebuilds it; the project modules it imports are found and count too, but a file it opens and `reads` does not list does not. It runs as the project's own code.
- **`blend`** saves one `collection` of a `.blend` made in Blender.
- **`mpfb`** makes a realistic human from settings: `body` (`sex`, `age` in years, and `height`, `weight`, `muscle`, `proportions`, `african`, `asian`, `caucasian` from 0 to 1), `skin` (by default one for its age, sex and race), `hair`, `eyebrows`, `eyelashes`, `clothes` (names from MakeHuman's system assets; a wrong name lists the ones there are) and `rig` (`cmu_mb` by default, whose bones are named as CMU motion capture's joints, so a CMU `.bvh` pairs by name; `mixamo` for Mixamo's). It needs MPFB installed in Blender (`blender --online-mode --command extension install -s -e mpfb`) and MakeHuman's CC0 system assets; ask the user before installing either. The model is CC0 and credited to MakeHuman; an asset that is not CC0 is refused.

A `script` or `blend` model states its `licence` and `credit` in the recipe (or `--licence` and `--credit`, which win). A model is built again when its recipe or its files change; after a new Blender, MPFB or asset pack, delete the `.glb` to build it again. Models made apart usually stand on one spot, one inside another: place them side by side with `at` (and `size`).

## In an episode

```python
heart = self.shot("heart", shown=False)                 # the whole frame, under Manim's picture
self.say("This is the heart, from the front.", heart.show())
self.say("Each beat starts here.", heart.mark("beat"))  # the shot's mark "beat" is now
self.say("Now look inside.", heart.mark("close"), FadeIn(label))
self.play(heart.hide())
```

- A shot's own clock starts when it first comes on screen. `mark(NAME)` places one of its marks at the moment the play holding it begins, so the camera's moves follow the voice. A mark the episode does not place comes 2 seconds after the one before. Place each mark once, in the order the shot lists them.
- `place="framed", box=MOBJECT` shows the shot inside that mobject's bounds, rendered at the box's own shape, so nothing is cropped. The default is the whole frame.
- `manimvox draft` renders each shot as a draft; `manimvox render` renders them as finals. Both reuse a shot's frames while the shot, its files and its marks are unchanged, and lay them over the ground, with GPU layers and Manim on top.

## Where it renders

A final in Cycles takes about half a minute a frame, so it can render elsewhere. Previews and drafts render on this machine unless `--where` says otherwise. `series.json` `"shots": {"where": ...}`, or `--where` on `manimvox shots render` and `manimvox render`, chooses where finals go: `local`, `flamenco` or `modal`. `--where local` renders here whatever `series.json` says.

### On a Flamenco farm

```json
"shots": {"where": "flamenco", "flamenco": {"manager": "http://farm.local:8080"}}
```

[Flamenco](https://flamenco.blender.org/) is Blender Studio's open render manager, and you run the farm. manimvox copies the shot's job, the Blender bridge and the project files it reads to the farm's shared storage (which must be mounted on this machine), submits the job and copies each frame back as it lands. Once, copy the job type `manimvox_shot.js` (`manimvox shots status` prints its path) into the `scripts` folder next to `flamenco-manager`. It needs Flamenco 3.5 or later and Blender 4.2 or later on every worker. A job that is still running when manimvox stops is waited for on the next run, not submitted twice.

### On Modal's cloud GPUs

```json
"shots": {"where": "modal", "modal": {"gpu": "L40S", "gpus": 10}}
```

[Modal](https://modal.com/) rents GPUs billed by the second to your Modal account. Install `manimvox[modal]` and log in with `modal token new`. Each render builds an image with Blender's Linux build, uses a Volume that lasts only for that render, renders a few frames a call on up to `gpus` GPUs at once, and brings the frames back as they finish. A rerun renders only the frames still missing.

When it ends, it says what it used:

```text
shots: modal: 8 frames in 2 min 10 s, 3 min 40 s of GPU time billed (about $0.12, CPU and memory not included), of which 1 min 50 s start-up; the image came from the cache
```

GPU time is every call's time on its GPU, added up, so with several GPUs it is longer than the wait. Start-up is the part before drawing: starting each container and loading the scene. On a small render it can cost more than the frames. The figures are measured in the calls and priced at Modal's GPU rate; Modal bills CPU and memory on top, and its [usage page](https://modal.com/settings/usage) has the real bill. A render that fails or is stopped says what it had used too.

**Nothing stays running.** The app and its temporary Volume end with the render, whether it succeeds, fails or is stopped with Ctrl-C. Only the image stays, in Modal's cache.

**Limiting the cost.** `shots.modal.timeout` (60 minutes) stops one call that hangs; it does not limit the whole render. For a hard limit, set a [workspace budget](https://modal.com/docs/guide/budgets) on Modal's usage page. It is monthly and covers everything in the workspace.

RunPod and Vast.ai are not supported yet: they are open issues, [#99](https://github.com/LaplacianAI/manimvox/issues/99) and [#100](https://github.com/LaplacianAI/manimvox/issues/100), and help is welcome.

### It asks first

A farm or a cloud GPU receives the shot's scene and the project files it reads, and Modal costs money. So the render stops with a question first: what is sent, where, how many frames and about how long, estimated from the project's earlier renders. Modal's question also says the GPU's hourly price. Agree with `--yes` or `MANIMVOX_ALLOW_UPLOAD=1`. `MANIMVOX_ASSUME_YES=1` is not that agreement, and with no terminal and no flag the answer is no. An episode asks once, and only for a shot with frames to render, so a cached final needs no farm.

## When something goes wrong

| What you see | What to do |
|---|---|
| `Realistic 3D shots are experimental and off` | `manimvox experimental on shots`, or set `MANIMVOX_EXPERIMENTAL=shots` |
| Blender is not found | install Blender 4.2 or later, or set `MANIMVOX_BLENDER` to its path; `manimvox doctor` lists what it found |
| a model is flagged with no licence | `manimvox assets add` it, or record its source and credit |
| a model that travels looks small | the camera frames its whole path: move the camera with it (`dolly`, `pull_out`) or shrink the motion |
| a hard line across the background | that is the far edge of the ground: raise `elevation` to 18 or more, or use a longer `lens` |
| smoke or fire leaves the picture | the camera frames only the models: `pull_out` while it rises |
| smoke is lopsided, or already tall, in the first frame | from `start` it has been burning since before the shot: begin it at a mark about 0.2 seconds in |
| a falling model looks slow, or drops in an instant | its size in metres is off: give it a `size` |
| pieces fly apart as they are let go | they overlap: start them apart or just touching |
| `playing a model's own animations needs Blender 4.4` | install Blender 4.4 or later |
| `the bloodshot engine cannot draw shot ...` | the shot needs what only Blender does: draw it with `--engine blender` |
| `is not the source of Bloodshot 0.1.1` | unpack that release's source; a newer Bloodshot does not work yet |
| a render on a farm or Modal stops with a question | agree with `--yes` or `MANIMVOX_ALLOW_UPLOAD=1`, after checking the estimate |

## A second engine: Bloodshot

[Bloodshot](https://github.com/anomalyco/bloodshot) is a young film studio written as code, with a path tracer for Apple silicon. It draws the same `shots/NAME.json` as Blender, framed and lit alike and close in colour, and it is quicker on solid objects: a full-HD final of a painted metal rocket took 13.7 s a frame on an M1, where Cycles took 21.5 s for the same quality. Glass is the other way round: it took Cycles about a quarter of the time. Blender stays the default.

**Set it up once**, on a Mac with Apple silicon and Xcode's command line tools:

1. Download and unpack `bloodshot-source-0.1.1.tar.gz` from its [0.1.1 release](https://github.com/anomalyco/bloodshot/releases/tag/v0.1.1), where it can stay.
2. In that folder, run `./scripts/bloodshot setup`. It downloads the Blood compiler (124 MB) and its packages into the folder.
3. Set `MANIMVOX_BLOODSHOT` to the folder. `manimvox shots status` then lists it as `ok`.

```bash
manimvox shots preview heart --engine bloodshot
manimvox shots render heart --quality final --engine bloodshot
```

`series.json` `"shots": {"engine": "bloodshot"}` makes it the project's engine. The first render builds manimvox's program in that folder, about 2 minutes, and every shot uses it from then on. Keep Blender installed: the studio skies and the denoiser come from it.

**It draws solid models that stand still.** The camera may do anything it does in Blender: every move, handheld shakes, motion blur and depth of field. A shot with one of these is refused, with the reason, and Blender draws it:

- `motion` or `effects`, and the `xray` material;
- a model that is a `.gltf`, or has see-through (alpha) materials, a skeleton, shape keys that are on, animations, lamps of its own, no normals or parts scaled to nothing;
- glass that is coloured, frosted, or double-sided with a thickness, whether the model's or a material's: clear glass is fine;
- a model with vertex colours and a material preset over them, a second UV map in use, textures drawn as hard-edged pixels (Closest in Blender), a moved or repeated texture (`KHR_texture_transform`), textures of a coat, a sheen or how rough glass is, a specular level over 0.5, an IOR over 3, or another glTF extension Bloodshot does not read, such as compression;
- a model whose data or pictures are outside the `.glb`, or whose pictures are not PNG or JPEG.

It also differs a little in its look: lamps light the models but are not seen as shapes in glass and mirrors, and a coated material, such as lacquer, comes out deeper in colour. Where a texture is fully transparent it draws black, though the material is opaque: save such textures without transparency. A grey or palette PNG texture that carries a gamma of its own can come out too light: save it as RGB. Do not change engines in the middle of a video.

Bloodshot is at its beginning and promises no compatibility before 1.0, so manimvox works with version 0.1.1 only and checks that it has it. Shots drawn with it render on this machine only, not on a farm or Modal.

## Licence

The bridge that runs inside Blender, `src/manimvox/shots/blender/`, is GPL-3.0-or-later, as Blender requires of code that uses its Python API. The rest of manimvox stays MIT: it only starts Blender as a separate program and hands it a JSON file. Bloodshot is MIT, and so is the program manimvox draws with in it. Videos you make are yours.
