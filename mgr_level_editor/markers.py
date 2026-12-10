"""Shared visual style for imported phase markers.

The colors are applied to the material's viewport display color, the object
color and the node tree so a marker keeps the same identity color no matter
which viewport shading mode is active (Solid/Object, Solid/Material, Material
Preview or Rendered).
"""

MARKER_STYLES = {
    "enemy": {
        "color": (1.0, 0.08, 0.08, 1.0),
        "size": 0.9,
        "emission": 0.35,
    },
    "enemy_wave": {
        "color": (1.0, 0.85, 0.05, 1.0),
        "size": 0.9,
        "emission": 0.35,
    },
    "spawn": {
        "color": (0.05, 1.0, 0.12, 1.0),
        "size": 1.2,
        "emission": 0.35,
    },
    "trigger": {
        "color": (0.05, 0.35, 1.0, 1.0),
        "size": 0.7,
        "emission": 0.35,
    },
}
