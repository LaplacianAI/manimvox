# Directing a realistic shot

How to decide on a realistic 3D shot, plan it, look at it and put it under the narration. The keys of `shots/NAME.json`, the presets and the commands are in [shots](../../manimvox-cli/references/shots.md); keep that open beside this. Shots are the experimental feature `shots` and need Blender: ask the user before turning it on or installing anything.

## Contents

1. When a shot earns its time
2. Budget the footage first
3. The model
4. The loop: stills before footage
5. Frame and light
6. Labels
7. Effects that mean something
8. Say what it is
9. Pattern: look inside
10. Pattern: something is given off
11. Pattern: something falls
12. When it looks wrong

## 1. When a shot earns its time

Use one when the viewer must believe a real thing, or see something happen to it that a diagram only claims: the inside of an object, heat, smoke, weight, a collapse. A diagram is better for a relation, a number, a sequence or anything abstract, and it draws in seconds.

Test each shot with one question: what does the viewer know after it that the diagram beside it would not have shown? With no answer, draw the diagram. Two or three shots in a video, each at a turn of the story, read as a choice. The opening and the ending are the best places: the same object, seen first as anyone sees it and last with what the video taught.

## 2. Budget the footage first

A final frame takes about half a minute on a laptop, and there are 30 in each second. Work out the hours before the script is fixed:

    hours = seconds of footage x 30 x seconds a frame / 3600

The examples below took about 30 seconds a frame on an Apple M1, and 40 with a little smoke or fire: 4 and 6 hours for 17 seconds of footage. Smoke that fills the picture can take up to four times as long as none. So:

- Tell the user the footage and the hours with the outline, and let them choose: less footage, a night, or a farm or cloud GPUs (each asks first).
- Cut to the shot late and leave early. A shot lasts from its first `show()` to the end of its last `hide()`, and every frame of that is rendered, a held one too.
- Say the slow lines over Manim and the short ones over the shot. A line of twelve words takes about 4 seconds.
- Measure rather than guess: `manimvox shots render NAME --quality final --length 0.1` draws three frames and says how long they took. Use the shot's heaviest moment: a lift-off whose smoke grew to fill the picture took six times as long a frame at its end as at its start.
- For a render that runs overnight on a laptop, ask the user to plug it in and leave the lid open: a closed lid puts it to sleep, even under `caffeinate`.

## 3. The model

- **Name the parts.** `xray`, `cut`, `emit` and `physics` act on nodes of the glTF, so a model whose tube, cells and bulb are separate named nodes can be opened, and one welded mesh cannot. `shots check` lists a model's parts when a shot names a wrong one.
- **Find or make.** `manimvox assets add` fetches a real one with its licence recorded. For a simple machine, a script maker (`make:NAME`) often serves the explanation better than a detailed download: you choose the parts, and nothing distracts.
- **Real metres.** Build it at its real size, or give the asset a `size`. Falls depend on it.
- **Round the edges.** A bevel of a few tenths of a millimetre on a hand-sized object catches the light; a perfectly sharp edge is what makes a model look like a model.
- **Correct before pretty.** The proportions and the order of the parts are claims. Take them from a source and put them in `FACTS.md`, as you would a number.

## 4. The loop: stills before footage

1. Write the shot with no effects. `manimvox shots check NAME`, then `manimvox shots preview NAME --at start`. Fix the framing and the light on this one still.
2. Preview every mark, and a moment **between** marks for anything that moves: a shake, a fall or a flash is over by the next mark. On its own a shot spreads its marks over `--length`; use `--time MARK=SECONDS` to put one where the narration will.
3. Add `physics`, then `smoke` or `fire`, last: each is worked out again when a model or a mark moves, and changing the camera or the light afterwards costs nothing.
4. Put it in the episode, `manimvox draft epNN`, and read the contact sheets. For something quick, sheets of one frame every 2 seconds miss it: preview the shot at that moment, or use `--every 0.5`.
5. Only then the final, when the user agrees to the hours. It keeps every finished frame, so it may be stopped and started.

If you cannot view images, keep to one asset, a preset light and one slow move, check with `shots check` and `check layout`, and tell the user that no one has looked at the shot.

## 5. Frame and light

- The camera frames the **models**, wherever they go in the whole shot. It does not count smoke, fire or particles: leave them room with a `pull_out`, or a higher `elevation`. A piece thrown far makes everything small from the first frame: push it less, or stop its fall at a mark.
- `elevation` 18 (the default) to 25 looks down enough for the ground to fill the frame. Lower than that, the far edge of the ground can show as a hard line near the top; a longer `lens` hides it.
- One light preset for the whole video. `dramatic` and `night` suit a dark theme and make fire, sparks and an X-ray glow; `clinical` and `studio` suit a light one. Match the theme's background, or the cut between Manim and the shot flashes.
- One slow camera move a shot: `orbit` 10 to 20, `push_in` 0.1 to 0.2. The move ends at the mark where a label arrives.

## 6. Labels

- Labels, lines and numbers are Manim's, drawn over the shot, so they stay sharp and in the theme.
- They do not follow the model. Bring a label in at the mark where the camera and the model have stopped, and take it out before either moves.
- Aim them from a preview of that mark. The frame is 14.2 units wide and 8 high with 0 in the middle, so the pixel (x, y) of a 960x540 preview is at `[(x - 480) / 67.5, (270 - y) / 67.5, 0]`.
- Put the word beside the object and run a thin line to the part. Two or three labels at a time.

## 7. Effects that mean something

An effect is a claim: smoke says something is burning, sparks say metal is being ground or a circuit is failing. Use the one that is happening.

| The line says | Use |
|---|---|
| what is inside it | `xray` on the shell's `parts` to keep its outline, or `cut` to remove it |
| it is hot, it burns, it vents | `emit` `fire` or `smoke` from the part that does (steam is white `smoke`) |
| it wears, grinds, shorts, bubbles | `emit` `sparks`, `dust` or `bubbles` from that part, `amount` 1 or less |
| it is heavy, it breaks, it lets go | `physics` `fall`, with `parts` for the pieces |

Dust specks on a clean, bright set look like dirt on the lens. One effect at a time, begun on the word that names it.

## 8. Say what it is

A realistic picture is believed, so label what it is not. If the model is simplified, its size is not to scale or its speed is changed, say so on screen in a small muted line (`T("Simplified model, not to scale", 16, MUTED)`) while it is shown. Show each model's credit line. The falls and the smoke are simulated for the look and are not measurements: never read a number off one. The numbers come from `FACTS.md`.

## 9. Pattern: look inside

The outside first, then the shell goes see-through on the word, then the labels once the camera is still. The recipe builds a torch 18 cm long with its parts named.

`research/models/torch.json`:

```json
{"maker": "script", "file": "research/models/torch.py", "licence": "CC0-1.0", "credit": "Torch made for this video"}
```

`research/models/torch.py`:

```python
import math

import bpy


def mat(name, colour, metallic=0.0, rough=0.5, glow=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"].inputs
    b["Base Color"].default_value = b["Emission Color"].default_value = (*colour, 1)
    b["Metallic"].default_value, b["Roughness"].default_value = metallic, rough
    b["Emission Strength"].default_value = glow
    return m


def tube(name, x, length, radius, m, inner=0.0):
    """A cylinder along x that starts at x; hollow when it has an `inner` radius."""
    bpy.ops.mesh.primitive_cylinder_add(vertices=96, radius=radius, depth=length, location=(x + length / 2, 0, 0.022),
                                        rotation=(0, math.pi / 2, 0), end_fill_type="NOTHING" if inner else "NGON")
    o = bpy.context.object
    o.name = name
    o.data.materials.append(m)
    if inner:
        o.modifiers.new("wall", "SOLIDIFY").thickness = radius - inner
    o.modifiers.new("edge", "BEVEL").width = 0.0006
    bpy.ops.object.shade_smooth_by_angle(angle=0.6)


steel = mat("steel", (0.55, 0.56, 0.58), 1.0, 0.3)
tube("body", 0, 0.15, 0.021, mat("paint", (0.02, 0.05, 0.12), 0.6, 0.35), inner=0.019)
tube("cap", -0.008, 0.008, 0.022, steel)
tube("head", 0.15, 0.03, 0.028, steel, inner=0.025)
for k, x in enumerate((0.012, 0.075), start=1):
    tube(f"cell{k}", x, 0.055, 0.0165, mat(f"cell{k}", (0.8, 0.35, 0.02), 0.3, 0.4))
    tube(f"pole{k}", x + 0.055, 0.004, 0.005, steel)
tube("bulb", 0.142, 0.012, 0.005, mat("bulb", (1.0, 0.8, 0.45), glow=12))
```

`shots/inside.json`, after `manimvox assets add make:torch`:

```json
{"assets": {"torch": {"file": "research/assets/torch.glb"}},
 "world": {"light": "dramatic"},
 "camera": {"lens": 70, "elevation": 14, "moves": [{"from": "start", "to": "seen", "move": "orbit", "amount": 12}]},
 "effects": [{"asset": "torch", "parts": ["body"], "xray": 1, "color": "#66ccff", "from": "open", "to": "seen"}],
 "marks": ["open", "seen"]}
```

In the episode, `point` is a method you add beside `build()`. A video that opens on a shot makes it with `self.shot(NAME)`, already on screen: with `shown=False` the first frame, the video's thumbnail, is empty.

```python
def point(self, text, at, to):
    """A name beside the thing and a line to it, both Manim's."""
    t = T(text, 26, INK, BOLD).move_to(at)
    side = LEFT if to[0] < at[0] else RIGHT
    return VGroup(t, Line(t.get_edge_center(side) + side * 0.12, to, stroke_width=2.5, color=ACCENT))
```

```python
torch = self.shot("inside")
self.say("From the outside, a torch is a painted tube.")
self.say("Make the tube see-through, and there is almost nothing in it.", torch.mark("open"))
names = VGroup(self.point("two cells", [-4.6, 2.2, 0], [-1.6, 0.5, 0]),
               self.point("bulb", [4.4, 2.2, 0], [2.0, 0.1, 0]))
self.steps("Two cells, and one small bulb.", [AnimationGroup(torch.mark("seen"), FadeIn(names[0])), FadeIn(names[1])])
self.play(torch.hide(run_time=0.5), FadeOut(names, run_time=0.4))
```

## 10. Pattern: something is given off

Fire while the first line is spoken, then thin smoke on the word that puts it out. Both come from one small part: smoke is as wide as what gives it off, so a wide surface makes a thick mushroom, and smoke passes through the models, so from inside a vessel it leaks through the wall. Nothing in the shot pushes it either: to throw it sideways, as a rocket's exhaust leaves a launch pad, give it off from small parts that move that way.

`research/models/candle.json`:

```json
{"maker": "script", "file": "research/models/candle.py", "licence": "CC0-1.0", "credit": "Candle made for this video"}
```

`research/models/candle.py`:

```python
import bpy


def rod(name, radius, height, z, colour, rough, soft=0.0):
    """A standing cylinder whose foot is at height z."""
    bpy.ops.mesh.primitive_cylinder_add(vertices=96, radius=radius, depth=height, location=(0, 0, z + height / 2))
    o = bpy.context.object
    o.name = name
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"].inputs
    b["Base Color"].default_value, b["Roughness"].default_value = (*colour, 1), rough
    o.data.materials.append(m)
    o.modifiers.new("edge", "BEVEL").width = min(radius, height) * 0.12
    bpy.ops.object.shade_smooth_by_angle(angle=0.6)


rod("dish", 0.05, 0.008, 0, (0.35, 0.22, 0.08), 0.35)
rod("wax", 0.022, 0.1, 0.008, (0.85, 0.78, 0.62), 0.45)
rod("wick", 0.0022, 0.014, 0.106, (0.03, 0.025, 0.02), 0.9)
```

`shots/candle.json`, after `manimvox assets add make:candle`:

```json
{"assets": {"candle": {"file": "research/assets/candle.glb"}},
 "world": {"light": "dramatic"},
 "camera": {"lens": 60, "elevation": 18, "moves": [{"from": "start", "to": "end", "move": "pull_out", "amount": 0.3}]},
 "effects": [{"asset": "candle", "parts": ["wick"], "emit": "fire", "from": "start", "to": "out"},
             {"asset": "candle", "parts": ["wick"], "emit": "smoke", "color": "#d8dce0", "from": "out", "to": "end"}],
 "marks": ["out"]}
```

```python
candle = self.shot("candle", shown=False)
self.say("A candle burns the vapour of its wax, not its wick.", candle.show())
self.say("Blow it out, and that vapour drifts away as smoke.", candle.mark("out"))
self.play(candle.hide(run_time=0.5))
```

## 11. Pattern: something falls

What stands and what hits it are let go at the same mark, so the stack stands by itself until it is hit. Aim at the middle or the top of a stack: a hit on the bottom row barely moves it. Leave a second or two of picture after the hit, with nothing said.

`research/models/crates.json`:

```json
{"maker": "script", "file": "research/models/crates.py", "licence": "CC0-1.0", "credit": "Crates made for this video"}
```

`research/models/crates.py`:

```python
import random

import bpy

random.seed(3)  # the same crates each time it is built
for row in range(5):
    for col in range(2):
        shade = random.uniform(0.8, 1.2)
        bpy.ops.mesh.primitive_cube_add(size=0.3, location=((col - 0.5) * 0.302, 0, 0.15 + row * 0.3))
        o = bpy.context.object
        o.name = f"box{row}{col}"
        m = bpy.data.materials.new(o.name)
        m.use_nodes = True
        b = m.node_tree.nodes["Principled BSDF"].inputs
        b["Base Color"].default_value, b["Roughness"].default_value = (0.42 * shade, 0.24 * shade, 0.11 * shade, 1), 0.7
        o.data.materials.append(m)
bpy.ops.mesh.primitive_uv_sphere_add(segments=64, ring_count=32, radius=0.2, location=(-1.6, 0, 1.15))
bpy.context.object.name = "ball"
bpy.ops.object.shade_smooth()
```

`shots/fall.json`, after `manimvox assets add make:crates`:

```json
{"assets": {"crates": {"file": "research/assets/crates.glb"}},
 "world": {"light": "dramatic"},
 "camera": {"lens": 50, "elevation": 20, "moves": [{"from": "start", "to": "throw", "move": "push_in", "amount": 0.1}]},
 "motion": [{"asset": "crates", "physics": "fall", "parts": ["ball"], "push": [9, 1, 0], "from": "throw", "to": "end"},
            {"asset": "crates", "physics": "fall", "from": "throw", "to": "end",
             "parts": ["box00", "box01", "box10", "box11", "box20", "box21", "box30", "box31", "box40", "box41"]}],
 "marks": ["throw"]}
```

```python
crates = self.shot("fall", shown=False)
self.say("Ten crates stand still because nothing pushes them.", crates.show())
self.say("One ball changes that.", crates.mark("throw"))
self.beat(1.5)
self.play(crates.hide(run_time=0.5))
```

The ball hangs in the air until its mark, as anything waiting to fall does: say the line that explains it, start it out of the picture, or move it in first.

## 12. When it looks wrong

| What you see | Do |
|---|---|
| a small subject in a large empty frame | something travels far, or falls far: `push` it less, stop it at a mark, or cut the shot before it goes |
| a hard line across the background | the ground's far edge: raise `elevation` to 18 or more, or use a longer `lens` |
| smoke or fire leaves the top of the frame | the camera frames only models: `pull_out` while it rises, or raise `elevation` |
| the smoke is one thick column | what gives it off is too wide: name a smaller part, such as a wick, a spout or a vent |
| the smoke is lopsided or already tall in the first frame | from `start` it has been burning since before the shot: begin it at a mark about 0.2 seconds in |
| metal looks black | it mirrors a dark room: use `studio`, or raise the material's roughness |
| the X-ray shows an empty shell | the inside is not modelled, or it is one mesh with the outside: name the parts |
| nothing moves in the preview | you previewed a mark: preview between marks |
| a label points past its part | the camera was still moving: bring it in at the mark where the move ends |
| the hit is missing from the contact sheet | it fell between two frames: `--every 0.5`, or preview that moment |
| the last crate has not landed when the shot ends | leave a longer silence, or a later `hide()` |
