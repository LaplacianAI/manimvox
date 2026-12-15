# Experimental features

An experimental feature is off unless you turn it on, and it may change or go away. Two exist today:

| Feature | What it is | Guide |
|---|---|---|
| `gpu` | GPU layers: shaders drawn under, over or after Manim's picture | [GPU layers](gpu.md) |
| `shots` | Realistic 3D shots rendered by Blender | [Realistic 3D shots](shots.md) |

## Turn one on

A feature is on when the project's `series.json` lists it, or the environment names it:

```bash
manimvox experimental                 # lists the features, and where each is on
manimvox experimental on shots        # adds "shots" to series.json's "experimental"
manimvox experimental off shots       # takes it out, keeping every other key
MANIMVOX_EXPERIMENTAL=gpu,shots       # for a whole shell or machine, separated by commas
```

```json
{"experimental": ["gpu", "shots"]}
```

Names ignore case. A name that is no longer a feature is ignored, so a project keeps working when a feature graduates. A command that needs a feature that is off stops with a one-line message saying how to turn it on.

Only a person turns a feature on. The agent tool `experimental` only lists, so no model can turn one on by itself, and the skills tell an agent to ask you first.
