# Realistic 3D shots

This is the reference: every key, preset and command. When to use a shot, how to plan and label it, and complete examples to copy are in [directing a realistic shot](../../manimvox-animation/references/shots.md).

With `shots` on, a shot is `shots/NAME.json` in the project: the models (`.glb` or `.gltf` files in the project), the light (`world.hdri`: one of Blender's `studio`, `city`, `courtyard`, `forest`, `interior`, `night`, `sunrise`, `sunset`, or a `.exr`/`.hdr` file in the project), the camera (`lens`, `elevation`, `dof` on one asset), its moves between marks (`orbit`, `push_in`, `pull_out`, `crane`, each with an `amount`), what moves the models (`motion`, below), and the marks in order. `start` and `end` are marks every shot has. Nothing else is part of a shot yet; a key it does not know is an error.

```json
{"assets": {"heart": {"file": "research/assets/heart.glb"}},
 "world": {"hdri": "studio"},
 "camera": {"lens": 50, "moves": [{"from": "open", "to": "close", "move": "orbit", "amount": 90}]},
 "marks": ["open", "close"]}
```

- `manimvox shots status` lists the render engines (`blender`; `bloodshot`; `fake`, flat colours for tests) and whether each works here. `series.json` `"shots": {"engine": "blender"}` picks one; `blender` is the default.
- **`bloodshot`** (Apple silicon only, early) draws solid models that stand still about one and a half times as fast as Cycles, and glass more slowly. It takes every camera move, place, material and light preset, and refuses `motion`, `effects`, X-ray, `.gltf` files, coloured or frosted glass, and see-through, rigged, animated or compressed models with the reason: draw those with `--engine blender`. Use one engine through a video, as their looks differ slightly. It needs Bloodshot 0.1.1's source, set up by the user, in `MANIMVOX_BLOODSHOT`: never download or set it up without asking. Its first render builds a program for about 2 minutes.
- `manimvox shots check NAME` checks the shot and warns about a model or HDRI with no source or licence in `research/assets.json`: record it before the video is shared.
- `manimvox shots preview NAME --at MARK` renders one frame (960x540, EEVEE, a few seconds) into `build/shots/NAME/`. Look at it, fix the shot, preview again; an unchanged frame comes from the cache. `--at` also takes seconds.
- `manimvox shots render NAME` renders every frame as a draft (854x480, 10 fps, EEVEE); `--quality final` is 1920x1080, 30 fps, Cycles with motion blur and depth of field, and takes about half a minute a frame on a laptop GPU, so render a final only when the user wants one. Frames go in `build/shots/NAME/<quality>-<engine>-<key>/`, are cached, and an interrupted render goes on from the frames already there.
- As in any video, the last frame is one frame before `end`, so a move that ends at `end` is a frame short of its amount there; `preview --at end` shows where it arrives. A `.gltf` model's `.bin` and texture files must be in the project too.
- **Place:** per asset, `"gear": {"file": "...", "at": [1.5, 0, 0], "turn": 30, "size": 0.4}`. `at` stands the model with the middle of its underside at `[right, up, toward the camera]` in metres, `turn` faces it (degrees about the vertical) and `size` scales it so its longest side is that many metres. Places are relative to one another: the camera frames the models together and the lowest stands on the ground. Each is optional: without `at` the model stays where its file places it (a `turn` or `size` keeps the middle of its underside there), so parts exported from one scene still line up. Give models made apart an `at` each, and a `size` when their files' units differ, so they stand side by side instead of one inside another; `shots check` warns when two models without a `size` differ about 100 times or more in size in their files. `shots check` lists where each placed asset stands.
- On its own (`shots preview`, `shots render`) a shot's marks are 2 s apart unless `--time MARK=SECONDS` (repeatable) or `--length SECONDS` says otherwise; in an episode the narration places them.

## Motion

`motion` moves any asset between two marks: a model's own animations, a motion capture on its skeleton, or the whole model. It is generic: a gear turning, a heart beating, a valve opening, a part sliding out of a machine, a figure walking.

```json
"motion": [{"asset": "pump", "play": "Spin", "from": "start", "to": "end", "loop": true},
           {"asset": "lid", "move": [0, 0.6, 0], "turn": 30, "from": "open", "to": "close"},
           {"asset": "walker", "bvh": "research/assets/walk.bvh", "from": "open", "to": "end"}]
```

- **`play`** runs one of the model's own glTF animations: its name, `#N` for an unnamed one (from 0), or `true` when it has only one. `shots check` names the ones it has when you name another. Playing them needs Blender 4.4 or later. `speed` (1) plays it faster or slower; `loop` (false) starts it over until `to`, else it plays once and holds its last pose. Before its first clip a model stands in that clip's first pose, and between clips it holds the pose the last one ended in. A model with animations that no `play` runs stands still in its first animation's first pose. Two clips on one asset may follow each other but not overlap; parts one clip leaves alone keep the pose the last clip left them in. A loop that ends on a whole loop holds its last pose. A model with two animations of one name cannot play either: rename one in the model. Morph (shape-key) animation is not played: a model that morphs stands in its first shape.
- **`bvh`** puts a BVH motion capture on the model's skeleton (a glTF skin). Its joints pair with the model's bones by name, ignoring case, `_` and a prefix such as `mixamorig:`; when the names differ, pair them in `"bones": {"Hips": "torso_joint_1", "LeftUpLeg": "leg_L_1"}`. `shots check` warns about joints that paired by name with no bone, or that share a bone or a loose name with another (`Spine_1`, `Spine1`), since they stay still. A bone Blender renames (two bones of one name, or a name over 63 bytes) cannot be paired: rename it in the model. Each bone first turns to match how its joint stands at rest (a T-pose against legs apart, say), and the root moves as the figure does, scaled to the model's height. `face` (degrees) turns the BVH figure about the vertical when it faces another way than the model. Record a `.bvh` like any asset (`manimvox assets add FILE --licence ... --credit ...`).
- **`turn`** (degrees about the vertical, through the model's middle), **`move`** (`[right, up, toward the camera]` as the camera starts, in subject radii) and **`scale`** (a factor) move the whole model, eased between the two marks (a scale grows at an even rate); several may overlap, and they add up (scales multiply). They work on any model, animated or not.
- **`physics`** (`"fall"`) lets a model fall: from the first mark it drops, tumbles, slides and hits the ground and the other models, and at the second mark it stops where it is (`end`, usually).

  ```json
  "motion": [{"asset": "crate", "physics": "fall", "push": [3, 0, 0], "bounce": 0.3, "from": "drop", "to": "end"},
             {"asset": "wall", "physics": "fall", "parts": ["brick1", "brick2"], "from": "hit", "to": "end"}]
  ```

  `push` (`[right, up, toward the camera]`, in metres a second) shoves it as it is let go. A model that is moving by then keeps its speed, so let it go part way through a `move`, not at the end of one, where it has come to rest. `bounce` (0 to 1, 0.2 by default) is the share of its speed it bounces back with. `parts` names nodes of the model that each fall by themselves, while the rest stays or goes on moving. From its mark on, only the fall moves a model: its other motion must start before, and a clip stops there, so a figure falls as stiff as a statue. What a clip moves on a falling part stops there too.
  - **What it hits:** models that do not fall stop it in their real shape, so a bowl catches a ball; they may move, so a hammer knocks a tower over. A model that falls hits things as its outer shell, as if wrapped tight, so a falling bowl catches nothing, and pushes out what is in it as it is let go. Until its own mark it is in the way in its real shape. Models that overlap as they are let go push each other apart, so start them apart or just touching.
  - **Real size:** things fall by their size in metres, from the asset's `size` or else the model file's own units. Give a falling model a `size`; `shots check` warns when its file makes it tiny or huge, where the file says (not for one of several parts, or with scaled nodes). When the falling model has an `at`, the ground is at height 0 (or lower, under a model that reaches below it), so `"at": [0, 2, 0]` falls 2 metres. Without one the ground is under the lowest model as the shot opens, so a model alone already lies on it: give it an `at`, or a `move` up first. The ground stays there, so a model that moves below it goes into it, and it stops what falls even when `"ground": false` hides it.
  - **Worked out once**, on this machine, usually in seconds, and kept in `build/shots/NAME/physics-<key>/`; every preview, draft, final and farm render reads it, and the same shot falls the same way each time. (An episode's marks can fall a frame apart in a draft and a final; when the way things fall depends on what moves, the final may then differ a little from the draft, so preview it.) The camera frames wherever things go: a model that is thrown far makes everything smaller, so stop it sooner or push it less.
- The camera frames every place the models go during the shot, whether a clip walks them there or `turn`, `move` and `scale` take them, so nothing leaves the picture, and the ground and lamps cover all of it; a model that travels far is framed smaller all through the shot. To follow it close instead, move the camera with it (`dolly`, `pull_out`). Preview a few marks to check.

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

## Models made in Blender

A model that no file has can be made in Blender from a recipe, `research/models/NAME.json`; `manimvox assets add make:NAME` (tool `fetch_asset`, url `make:NAME`) runs Blender once, saves `research/assets/NAME.glb` and records its licence and credit. Running it again rebuilds it only when the recipe or a file it reads changed; a file changed by hand is never built over. The recipe names its `maker`:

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

## Presets

Presets are optional: they name a look so you do not tune numbers. `manimvox shots presets` (`list_presets`) lists them.

- **Material**, per asset: `"assets": {"heart": {"file": "...", "material": "muscle", "color": "#a52a2a"}}`. `skin`, `bone`, `muscle`, `blood`, `metal`, `glass`, `plastic`, `xray`; `color` tints it. Without one, the model keeps the materials in its file.
- **Light**: `"world": {"light": "clinical"}`. `studio`, `clinical`, `dramatic`, `sunset`, `night`: each picks an HDRI, its strength, the background the camera sees and lamps around the subject. `hdri` and `strength` given beside it win. Without one, the HDRI alone lights the shot.
- **Camera moves** (in `camera.moves`, between two marks): `orbit`, `push_in`, `pull_out`, `crane`, `dolly` (slide sideways, `amount` in subject radii), `handheld` (a recorded shake of a real camera), and `rack_focus`, which moves the depth of field's focus to another asset (`"focus": "valve"`; needs `camera.dof`, and shows in a final only).
- **Handheld** plays the recording `shake` names, gentlest first: `faint`, `wedding`, `closeup` (the default), `spaceship`, `car`, `walk`, `run`, `investigation`, `bike`. `amount` 1 (the default) is as recorded, 0 still, 2 the most. It adds to other moves, so a `push_in` can be handheld. For an explainer keep to the first three; the strong ones can shake most of the subject out of the picture for a moment. A shake is nothing at the two marks it runs between, so do not judge it by a preview there: preview times in between (`--at 1.5`), or look through a draft. A long `lens` magnifies every shake: at 200 mm even `walk` cuts the subject off, so lower `amount`.
- **The project's own**: `shots/presets.json` adds materials and lights, each starting from a built-in with `like` and changing a few values. A name may not be a built-in's.

```json
{"materials": {"enamel": {"like": "bone", "color": "#f4f1e8", "roughness": 0.15, "coat": 0.5}},
 "lights": {"lab": {"like": "clinical", "background": "#ffffff",
                    "lamps": [{"kind": "area", "azimuth": -40, "elevation": 45, "power": 800, "kelvin": 6500}]}}}
```

A material takes `like`, `color`, `emission` (#rrggbb), and `roughness`, `metallic`, `transmission`, `subsurface`, `coat`, `sheen` (0 to 1), `ior`, `emission_strength`. A light takes `like`, `hdri`, `strength`, `background` (#rrggbb, or null for the HDRI) and `lamps`, which replace the built-in's: each `kind` (`area` or `sun`), `azimuth` (0 is where the camera starts, positive to its right), `elevation`, `distance` (subject radii), `power` (watts; a sun's strength), `kelvin`, `size` (subject radii; a sun's angle in degrees). Your own models are any glTF in the project, made however you like. To fetch one: `manimvox assets add https://polyhaven.com/a/<id>` (CC0 models and HDRIs), `bodyparts3d:<organ>` (anatomy), a Smithsonian 3D `.glb` link with `--licence`, or a file you downloaded with `--licence` and `--credit`; each is recorded for its credit line and `shots check` stops warning about it.

## In an episode

```python
heart = self.shot("heart", shown=False)                 # the whole frame, under Manim's picture
self.say("This is the heart, from the front.", heart.show())
self.say("Each beat starts here.", heart.mark("beat"))  # the shot's mark "beat" is now
self.say("Now look inside.", heart.mark("close"), FadeIn(label))
self.play(heart.hide())
```

- A shot's own clock starts when it first comes on screen: its `start` mark is the moment of `self.shot(NAME)`, or with `shown=False` the moment its first `show()` begins, so its camera moves are seen from the start. Its `end` is when its last `hide()` has finished (or the episode ends). `mark(NAME)` places one of its marks at the moment the play holding it begins; a mark the episode does not place comes 2 s after the one before it. Place each mark once, in the order the shot lists them.
- `place="framed", box=MOBJECT` shows the shot inside that mobject's bounds as they are when the shot is made, rendered at the box's own shape, so nothing is cropped; draw the box's border with Manim if you want one. The default is the whole frame.
- The shot is drawn under Manim's picture, so labels, arrows and equations stay on top and crisp. `show()` and `hide()` fade it like any animation.
- `manimvox draft` renders the shots as drafts (EEVEE, at the draft's size and 10 fps; a draft without Blender draws them with the fake engine and says so); `manimvox render` renders them as finals (Cycles, 1080p30, about half a minute a frame on a laptop GPU: ask the user before a long final). Both reuse a shot's frames while the shot, its files and its marks are unchanged.
- Before rendering an episode, `shots preview NAME --at MARK` is the quick way to fix how a shot looks.

## Where it renders

A final in Cycles takes about half a minute a frame on a laptop, so it can render elsewhere: on a Flamenco render farm the user runs (Blender Studio's open render manager), or on cloud GPUs rented from Modal. Previews and drafts render on this machine unless `--where` says otherwise; `series.json` `"shots": {"where": "flamenco"}` (or `"modal"`) sends finals there.

### On Modal's cloud GPUs

```json
"shots": {"where": "modal", "modal": {"gpu": "L40S", "gpus": 10}}
```

- Needs `manimvox[modal]` (Modal's Python SDK; ask the user before installing it) and the user's Modal account with a payment method: `modal token new` logs in, or `MODAL_TOKEN_ID` and `MODAL_TOKEN_SECRET`. `manimvox shots status` says whether both are there.
- A render builds one image with Blender's Linux build (`"blender"`, 5.3.1; Modal caches it after its first build, which takes a few minutes), puts the bridge, the job and the project files it reads on a Volume that lasts only for the render, and renders `"chunk"` frames a call (4) on up to `"gpus"` GPUs at once (10, the limit of Modal's Starter plan). A call still running after `"timeout"` minutes (60) is stopped, so a GPU whose Blender hangs is paid for that long at most; it caps each call, not the whole render. A project file that is outside the project, or links outside it, is refused before anything is sent. `"gpu"` is one of Modal's types: `T4`, `L4`, `A10`, `L40S` (the default), `A100-40GB`, `A100-80GB`, `RTX-PRO-6000`, `H100`, `H200`, `B200`.
- **It costs money.** GPUs are billed by the second; the question before a render says the GPU's hourly price and, from this project's earlier renders, about what the frames cost (with no earlier render, it says the total is not known). Ask the user, and pass `--yes` (tools: `allow_upload=true`) only with their go-ahead, as for a farm.
- Frames are written into the shot's cache as each call returns, and nothing is left running: the app and its Volume end with the render, also when it fails or is stopped, and only Modal's cached image stays. When one call fails the frames from the others are still kept. The same render run again renders only the frames still missing.
- It ends with what it used, such as `shots: modal: 8 frames in 2 min 10 s, 3 min 40 s of GPU time billed (about $0.12, CPU and memory not included), of which 1 min 50 s start-up; the image came from the cache`; a failed render has the same figures in its error, and the `render_shot` tool returns them as `usage`. Tell the user the cost. They are measured, not Modal's bill, which adds CPU and memory. Much start-up against drawing: fewer GPUs, or more frames a call (`"chunk"`).
- For a hard limit on spending, the user sets a workspace budget on Modal's Usage & Billing page (monthly, for the whole workspace).

### On a Flamenco farm

```json
"shots": {"where": "flamenco", "flamenco": {"manager": "http://farm.local:8080"}}
```

- The farm's shared storage must be mounted on this machine: manimvox copies the bridge, the shot's job and the project files it reads there, and copies each frame back as it lands. The Manager says where its storage is; when this machine sees it at another path, set `"storage"`. Paths go to the farm as this machine sees them, as Flamenco's own Blender add-on sends them, and the Manager's two-way variables give each worker its own; set `"worker_storage"` only to name the workers' path yourself. When this machine reaches the web through a proxy (`HTTPS_PROXY`), add the Manager's host to `no_proxy` so its requests go to it directly. `"chunk"` is the frames each task renders (10); `"wait"` is the minutes a job may wait for a worker (queued or paused) before the render stops (30; 0 for no limit).
- Once, the user copies the job type (`manimvox/shots/blender/manimvox_shot.js` in the installed package; `shots status` prints its path) into the folder named `scripts` next to `flamenco-manager`. It needs Flamenco 3.5 or later, and every worker needs Blender 4.2 or later.
- `manimvox shots status` (tool `shots_status`) says whether the farm is reachable, has the job type and its storage is mounted, and which target a final uses.
- **Ask the user first.** A farm receives the shot's scene and the project files it reads, so a render there stops with the question (what is sent, where, how many frames and about how long, from this project's earlier renders) until the user agrees: `--yes`, or `MANIMVOX_ALLOW_UPLOAD=1`, or the tools' `allow_upload=true`. `MANIMVOX_ASSUME_YES=1` is not that agreement. An episode's `manimvox render` asks once, for its first shot with frames to render; a shot whose frames are all cached sends nothing, asks nothing and needs no farm.
- `manimvox shots render NAME --quality final --where flamenco` renders one shot there; `manimvox render EPISODE --where flamenco` renders an episode's shots there. `--where local` renders here whatever `series.json` says.
- A farm job keeps running if manimvox is stopped, or when it waited past `"wait"`; the same render run again waits for it rather than submitting it twice, and renders only the frames still missing. Stop a job in the Manager's web page.
