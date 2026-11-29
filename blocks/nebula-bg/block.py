"""A slow nebula behind the scene. Phase 1 stub: the shader is block.wgsl; this only checks the input."""
from manimvox.kit import *


def nebula_bg(intensity=0.6, hue="violet", drift=0.2):
    """Describe the nebula layer: `intensity` 0 to 1, `hue` a theme role name, `drift` 0 to 2.
    Returns a dict of the layer and its values. It draws nothing yet: the GPU runtime reads block.wgsl."""
    if not isinstance(hue, str) or not hue:
        raise ValueError("hue must be a theme role name such as 'violet' or 'accent'")
    for name, v, hi in (("intensity", intensity, 1.0), ("drift", drift, 2.0)):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= hi:
            raise ValueError(f"{name} must be a number from 0 to {hi:g}, got {v!r}")
    return {"block": "nebula-bg", "layer": "under", "intensity": float(intensity), "hue": hue, "drift": float(drift)}
