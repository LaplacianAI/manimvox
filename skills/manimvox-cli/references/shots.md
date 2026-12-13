# Realistic 3D shots

With `shots` on, a shot is `shots/NAME.json` in the project: the models (`.glb` or `.gltf` files in the project), the light (`world.hdri`: one of Blender's `studio`, `city`, `courtyard`, `forest`, `interior`, `night`, `sunrise`, `sunset`, or a `.exr`/`.hdr` file in the project), the camera (`lens`, `elevation`, `dof` on one asset), its moves between marks (`orbit`, `push_in`, `pull_out`, `crane`, each with an `amount`), and the marks in order. `start` and `end` are marks every shot has. Nothing else is part of a shot yet; a key it does not know is an error.

```json
{"assets": {"heart": {"file": "research/assets/heart.glb"}},
 "world": {"hdri": "studio"},
 "camera": {"lens": 50, "moves": [{"from": "open", "to": "close", "move": "orbit", "amount": 90}]},
 "marks": ["open", "close"]}
```

- `manimvox shots status` lists the render engines (`blender`; `fake`, flat colours for tests) and whether each works here. `series.json` `"shots": {"engine": "blender"}` picks one; `blender` is the default.
- `manimvox shots check NAME` checks the shot and warns about a model or HDRI with no source or licence in `research/assets.json`: record it before the video is shared.
- `manimvox shots preview NAME --at MARK` renders one frame (960x540, EEVEE, a few seconds) into `build/shots/NAME/`. Look at it, fix the shot, preview again; an unchanged frame comes from the cache. `--at` also takes seconds.
- `manimvox shots render NAME` renders every frame as a draft (854x480, 10 fps, EEVEE); `--quality final` is 1920x1080, 30 fps, Cycles with motion blur and depth of field, and takes about a minute a frame on a laptop GPU, so render a final only when the user wants one. Frames go in `build/shots/NAME/<quality>-<key>/`, are cached, and an interrupted render goes on from the frames already there.
- As in any video, the last frame is one frame before `end`, so a move that ends at `end` is a frame short of its amount there; `preview --at end` shows where it arrives. A `.gltf` model's `.bin` and texture files must be in the project too. Each model stands where its own file places it: parts exported from one scene line up, models made apart overlap, so put one model in a shot unless its parts were exported together.
- Episodes cannot place a shot yet, so marks are 2 s apart unless `--time MARK=SECONDS` (repeatable) or `--length SECONDS` says otherwise.
