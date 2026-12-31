"""Material Maker node catalog parser and locator (stdlib-only, Class 0, offline)."""

from __future__ import annotations

import difflib
import json
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MAX_GENERIC_SIZE = 64


def validate_generic_size(value: Any) -> int:
    """Bound variadic expansion before allocating any ports or parameters."""
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MAX_GENERIC_SIZE:
        raise ValueError(f"generic_size must be an integer in 1..{MAX_GENERIC_SIZE}")
    return value


# Engine-builtin node types that do not have a standalone .mmg file under nodes/.
BUILTIN_TYPES = frozenset(
    {
        "buffer",
        "comment",
        "comment_line",
        "custom",
        "debug",
        "gen_inputs",
        "gen_outputs",
        "gen_parameters",
        "graph",
        "image",
        "ios",
        "iterate_buffer",
        "meshmap",
        "portal",
        "remote",
        "reroute",
        "sdf",
        "shader",
        "switch",
        "text",
    }
)

# Engine builtins whose filename parameters let a .ptex write images outside the export directory.
FORBIDDEN_NODE_TYPES = frozenset({"export", "autoexport"})

MATERIAL_OUTPUT_TYPES = frozenset(
    {
        "material",
        "material_dynamic",
        "material_unlit",
        "material_3d",
        "material_tesselated",
        "material_raymarching",
        "material_dynamic_sky",
    }
)

DEFAULT_EXPORT_TARGETS = (
    "Blender",
    "GLTF/Plane",
    "Godot/Godot 3 Spatial",
    "Godot/Godot 4 ORM",
    "Godot/Godot 4 Standard",
    "Unity/3D",
    "Unity/HDRP",
    "Unity/URP",
    "Unreal/Unreal Engine 4",
    "Unreal/Unreal Engine 5",
)

# Engine builtins with a fixed interface, from gen_buffer.gd and gen_iterate_buffer.gd in Material Maker 1.8.
BUILTIN_NODE_SCHEMAS: dict[str, dict[str, Any]] = {
    "buffer": {
        "kind": "builtin",
        "shortdesc": "Buffer",
        "longdesc": "Samples its input into a texture of a given resolution. "
        "filter, mipmap and f32 only apply to nodes saved with version 2, lod only to nodes without a version.",
        "category": "Miscellaneous",
        "inputs": [{"name": "in", "type": "rgba"}],
        "outputs": [{"type": "rgba"}],
        "parameters": [
            {"name": "size", "type": "size", "default": 9},
            {"name": "filter", "type": "boolean", "default": True},
            {"name": "mipmap", "type": "boolean", "default": True},
            {"name": "f32", "type": "boolean", "default": False},
            {"name": "lod", "type": "float", "min": 0, "max": 10, "step": 0.01},
        ],
    },
    "iterate_buffer": {
        "kind": "builtin",
        "shortdesc": "Iterate Buffer",
        "longdesc": "Samples its input into a texture and applies a loop subgraph repeatedly. "
        "Wire output 1 through the loop back into input 1 and read the result from output 0.",
        "category": "Miscellaneous",
        "inputs": [{"name": "in", "type": "rgba"}, {"name": "loop_in", "type": "rgba"}],
        "outputs": [{"type": "rgba", "shortdesc": "Result"}, {"type": "rgba", "shortdesc": "Loop"}],
        "parameters": [
            {"name": "size", "type": "size", "default": 9},
            {"name": "shrink", "type": "boolean", "default": False},
            {"name": "autostop", "type": "boolean", "default": False},
            {"name": "iterations", "type": "float", "default": 5, "min": 1, "max": 50, "step": 1},
            {"name": "filter", "type": "boolean", "default": True},
            {"name": "mipmap", "type": "boolean", "default": True},
            {"name": "f32", "type": "boolean", "default": False},
        ],
    },
}

# Successors that versioned names and library categories do not reveal on their own.
_EXPLICIT_SUCCESSORS = {
    "smooth_curvature": "smooth_curvature2",
}

# Absent from the Material Maker library tree but still current.
_NEVER_LEGACY = MATERIAL_OUTPUT_TYPES | {"blend"}

# Minimal fallback schemas so offline unit tests work even when Material Maker is absent.
FALLBACK_NODE_SCHEMAS: dict[str, dict[str, Any]] = {
    "material": {
        "kind": "material_export",
        "shortdesc": "Static PBR Material",
        "inputs": [
            {"name": "albedo_tex", "type": "rgb"},
            {"name": "metallic_tex", "type": "f"},
            {"name": "roughness_tex", "type": "f"},
            {"name": "emission_tex", "type": "rgb"},
            {"name": "normal_tex", "type": "rgb"},
            {"name": "ao_tex", "type": "f"},
            {"name": "depth_tex", "type": "f"},
            {"name": "opacity_tex", "type": "f"},
            {"name": "sss_tex", "type": "f"},
        ],
        "outputs": [{"type": "rgba"}] * 14,
        "parameters": [
            {"name": "albedo_color", "type": "color", "default": {"r": 1, "g": 1, "b": 1, "a": 1}},
            {"name": "metallic", "type": "float", "default": 1},
            {"name": "roughness", "type": "float", "default": 1},
            {"name": "emission_energy", "type": "float", "default": 1},
            {"name": "normal", "type": "float", "default": 1},
            {"name": "ao", "type": "float", "default": 1},
            {"name": "depth_scale", "type": "float", "default": 0.5},
            {"name": "flags_transparent", "type": "boolean", "default": False},
            {"name": "sss", "type": "float", "default": 0},
            {"name": "size", "type": "size", "default": 11},
        ],
        "exports": list(DEFAULT_EXPORT_TARGETS),
    },
    "pattern": {
        "kind": "shader",
        "shortdesc": "Pattern",
        "category": "Pattern",
        "inputs": [],
        "outputs": [{"type": "f", "shortdesc": "Output"}],
        "parameters": [
            {"name": "mix", "type": "enum", "default": 0, "values": ["Multiply", "Add", "Max", "Min", "Xor", "Pow"]},
            {
                "name": "x_wave", "type": "enum",
                "default": 5, "values": ["Sine", "Triangle", "Square", "Sawtooth", "Constant", "Bounce"],
            },
            {"name": "x_scale", "type": "float", "default": 4, "min": 0, "max": 32, "step": 1},
            {
                "name": "y_wave", "type": "enum",
                "default": 5, "values": ["Sine", "Triangle", "Square", "Sawtooth", "Constant", "Bounce"],
            },
            {"name": "y_scale", "type": "float", "default": 4, "min": 0, "max": 32, "step": 1},
        ],
    },
    "uniform": {
        "kind": "shader",
        "shortdesc": "Uniform",
        "category": "Simple",
        "inputs": [],
        "outputs": [{"type": "rgba", "shortdesc": "Output"}],
        "parameters": [{"name": "color", "type": "color", "default": {"r": 1, "g": 1, "b": 1, "a": 1}}],
    },
    "uniform_greyscale": {
        "kind": "shader",
        "shortdesc": "Uniform Grayscale",
        "category": "Simple/Uniform",
        "inputs": [],
        "outputs": [{"type": "f", "shortdesc": "Output"}],
        "parameters": [{"name": "color", "type": "float", "default": 0.5}],
    },
    "perlin": {
        "kind": "shader",
        "shortdesc": "Perlin noise",
        "category": "Noise",
        "inputs": [],
        "outputs": [{"type": "f", "shortdesc": "Output"}],
        "parameters": [
            {"name": "scale_x", "type": "float", "default": 4},
            {"name": "scale_y", "type": "float", "default": 4},
            {"name": "iterations", "type": "float", "default": 3},
            {"name": "persistence", "type": "float", "default": 0.5},
        ],
    },
    "fbm2": {
        "kind": "shader",
        "shortdesc": "FBM noise",
        "inputs": [{"name": "offset_in", "type": "f"}],
        "outputs": [{"type": "f", "shortdesc": "Output"}],
        "parameters": [
            {"name": "noise", "type": "enum", "default": 2},
            {"name": "scale_x", "type": "float", "default": 4},
            {"name": "scale_y", "type": "float", "default": 4},
            {"name": "folds", "type": "float", "default": 0},
            {"name": "iterations", "type": "float", "default": 3},
            {"name": "persistence", "type": "float", "default": 0.5},
        ],
    },
    "voronoi2": {
        "kind": "shader",
        "shortdesc": "Voronoi Noise",
        "category": "Noise",
        "inputs": [],
        "outputs": [
            {"type": "f", "shortdesc": "Nodes"},
            {"type": "f", "shortdesc": "Borders"},
            {"type": "fill", "shortdesc": "Fill"},
        ],
        "parameters": [
            {"name": "scale_x", "type": "float", "default": 4, "min": 1, "max": 32, "step": 1},
            {"name": "scale_y", "type": "float", "default": 4, "min": 1, "max": 32, "step": 1},
            {"name": "stretch_x", "type": "float", "default": 1, "min": 0.01, "max": 1, "step": 0.01},
            {"name": "stretch_y", "type": "float", "default": 1, "min": 0.01, "max": 1, "step": 0.01},
            {"name": "intensity", "type": "float", "default": 0.75, "min": 0, "max": 1, "step": 0.01},
            {"name": "randomness", "type": "float", "default": 1, "min": 0, "max": 1, "step": 0.01},
        ],
    },
    "scratches2": {
        "kind": "shader",
        "shortdesc": "Scratches",
        "category": "Pattern",
        "inputs": [],
        "outputs": [{"type": "f", "shortdesc": "Output"}],
        "parameters": [
            {"name": "length", "type": "float", "default": 0.25, "min": 0.1, "max": 1, "step": 0.01},
            {"name": "width", "type": "float", "default": 0.5, "min": 0.1, "max": 1, "step": 0.01},
            {"name": "layers", "type": "float", "default": 4, "min": 1, "max": 10, "step": 1},
            {"name": "waviness", "type": "float", "default": 0.5, "min": 0, "max": 1, "step": 0.01},
            {"name": "angle", "type": "float", "default": 0, "min": -180, "max": 180, "step": 1},
            {"name": "randomness", "type": "float", "default": 0.5, "min": 0, "max": 1, "step": 0.01},
        ],
    },
    "fbm4": {
        "kind": "shader",
        "shortdesc": "Fractional Brownian Motion Noise",
        "category": "Noise",
        "inputs": [{"name": "offset_in", "type": "f"}],
        "outputs": [{"type": "f", "shortdesc": "Output"}],
        "parameters": [
            {"name": "noise", "type": "enum", "default": 2, "values": [
                "Value", "Perlin", "Simplex", "Cellular", "Cellular 2", "Cellular 3", "Cellular 4",
                "Cellular 5", "Cellular 6", "Cellular 7", "Cellular 8", "Voronoise", "Gabor"]},
            {"name": "scale_x", "type": "float", "default": 4, "min": 1, "max": 32, "step": 1},
            {"name": "scale_y", "type": "float", "default": 4, "min": 1, "max": 32, "step": 1},
            {"name": "folds", "type": "float", "default": 0, "min": 0, "max": 5, "step": 1},
            {"name": "iterations", "type": "float", "default": 3, "min": 1, "max": 10, "step": 1},
            {"name": "persistence", "type": "float", "default": 0.5, "min": 0, "max": 1, "step": 0.01},
            {"name": "lacunarity", "type": "float", "default": 2, "min": 1, "max": 8, "step": 1},
            {"name": "offset", "type": "float", "default": 0, "min": 0, "max": 1, "step": 0.01},
        ],
    },
    "voronoi": {
        "kind": "shader",
        "shortdesc": "Voronoi noise",
        "inputs": [],
        "outputs": [
            {"type": "f", "shortdesc": "Nodes"},
            {"type": "f", "shortdesc": "Borders"},
            {"type": "rgb", "shortdesc": "Random color"},
            {"type": "rgba", "shortdesc": "Fill"},
        ],
        "parameters": [
            {"name": "scale_x", "type": "float", "default": 4},
            {"name": "scale_y", "type": "float", "default": 4},
            {"name": "stretch_x", "type": "float", "default": 1},
            {"name": "stretch_y", "type": "float", "default": 1},
            {"name": "intensity", "type": "float", "default": 0.75},
            {"name": "randomness", "type": "float", "default": 1},
        ],
    },
    "bricks3": {
        "kind": "shader",
        "shortdesc": "Bricks",
        "category": "Pattern",
        "inputs": [
            {"name": "mortar_map", "type": "f"},
            {"name": "bevel_map", "type": "f"},
            {"name": "round_map", "type": "f"},
        ],
        "outputs": [
            {"type": "f", "shortdesc": "Bricks pattern"},
            {"type": "fill", "shortdesc": "Brick Fill"},
            {"type": "fill", "shortdesc": "Corner Fill"},
        ],
        "parameters": [
            {"name": "pattern", "type": "enum", "default": 2},
            {"name": "repeat", "type": "float", "default": 1},
            {"name": "rows", "type": "float", "default": 6},
            {"name": "columns", "type": "float", "default": 3},
            {"name": "row_offset", "type": "float", "default": 0.5},
            {"name": "mortar", "type": "float", "default": 0.1},
            {"name": "bevel", "type": "float", "default": 0.1},
            {"name": "round", "type": "float", "default": 0},
            {"name": "corner", "type": "float", "default": 0.3},
        ],
    },
    "fill_to_random_grey2": {
        "kind": "shader",
        "shortdesc": "Fill to random gray",
        "category": "Filter/Fill",
        "inputs": [{"name": "in", "type": "fill"}],
        "outputs": [{"type": "f", "shortdesc": "Output"}],
        "parameters": [{"name": "edgecolor", "type": "float", "default": 1}],
    },
    "fill_to_random_color2": {
        "kind": "shader",
        "shortdesc": "Fill to random color",
        "inputs": [{"name": "in", "type": "fill"}],
        "outputs": [{"type": "rgb", "shortdesc": "Output"}],
        "parameters": [{"name": "edgecolor", "type": "color", "default": {"r": 1, "g": 1, "b": 1, "a": 1}}],
    },
    "weave2": {
        "kind": "shader",
        "shortdesc": "Weave",
        "category": "Pattern",
        "inputs": [{"name": "width_map", "type": "f"}],
        "outputs": [
            {"type": "f", "shortdesc": "Output"},
            {"type": "f", "shortdesc": "Horizontal mask"},
            {"type": "f", "shortdesc": "Vertical mask"},
        ],
        "parameters": [
            {"name": "columns", "type": "float", "default": 4},
            {"name": "rows", "type": "float", "default": 4},
            {"name": "width_x", "type": "float", "default": 0.8},
            {"name": "width_y", "type": "float", "default": 0.8},
            {"name": "stitch", "type": "float", "default": 1},
        ],
    },
    "scratches": {
        "kind": "shader",
        "shortdesc": "Scratches",
        "inputs": [],
        "outputs": [{"type": "f", "shortdesc": "Output"}],
        "parameters": [
            {"name": "length", "type": "float", "default": 0.25},
            {"name": "width", "type": "float", "default": 0.5},
            {"name": "layers", "type": "float", "default": 4},
            {"name": "waviness", "type": "float", "default": 0.5},
            {"name": "angle", "type": "float", "default": 0},
            {"name": "randomness", "type": "float", "default": 0.5},
        ],
    },
    "colorize": {
        "kind": "shader",
        "shortdesc": "Colorize",
        "category": "Filter",
        "inputs": [{"name": "input", "type": "f"}],
        "outputs": [{"type": "rgba", "shortdesc": "Output"}],
        "parameters": [{"name": "gradient", "type": "gradient", "default": None}],
    },
    "auto_tones": {
        "kind": "graph",
        "shortdesc": "Auto Tones",
        "category": "Filter/Tones",
        "inputs": [{"name": "in", "type": "f"}],
        "outputs": [{"name": "out", "type": "f", "shortdesc": "Output"}],
        "parameters": [{"name": "size", "type": "size", "default": 11}],
    },
    "bevel": {
        "kind": "graph",
        "shortdesc": "Bevel",
        "category": "Filter",
        "inputs": [{"name": "port0", "type": "f", "shortdesc": "Mask"}],
        "outputs": [{"name": "out", "type": "f", "shortdesc": "Output"}],
        "parameters": [
            {"name": "size", "type": "size", "shortdesc": "Resolution", "default": 10},
            {"name": "distance", "type": "float", "default": 0.1, "min": 0, "max": 1, "step": 0.01},
            {
                "name": "bevel",
                "type": "curve",
                "default": {
                    "points": [
                        {"ls": 0, "rs": 1, "x": 0, "y": 0},
                        {"ls": 1, "rs": 0, "x": 1, "y": 1},
                    ],
                    "type": "Curve",
                },
            },
        ],
    },
    "blend": {
        "kind": "shader",
        "shortdesc": "Blend",
        "inputs": [
            {"name": "s1", "type": "rgba"},
            {"name": "s2", "type": "rgba"},
            {"name": "a", "type": "f"},
        ],
        "outputs": [{"type": "rgba", "shortdesc": "Output"}],
        "parameters": [
            {"name": "blend_type", "type": "enum", "default": 0},
            {"name": "amount", "type": "float", "default": 0.5},
        ],
    },
    "blend2": {
        "kind": "shader",
        "shortdesc": "Blend",
        "category": "Filter",
        "generic_size": 1,
        "inputs": [
            {"name": "b", "type": "rgba"},
            {"name": "l#", "type": "rgba"},
            {"name": "a#", "type": "f"},
        ],
        "outputs": [{"type": "rgba", "shortdesc": "Output"}],
        "parameters": [
            {"name": "blend_type#", "type": "enum", "default": 0},
            {"name": "amount#", "type": "float", "default": 0.5},
        ],
    },
    "normal_map2": {
        "kind": "graph",
        "shortdesc": "Normal Map",
        "category": "Filter",
        "inputs": [{"name": "Bump", "type": "f"}],
        "outputs": [{"name": "Normal", "type": "rgb"}],
        "parameters": [
            {"name": "buffer", "type": "enum", "default": 1},
            {"name": "param2", "type": "enum", "default": 0},
            {"name": "size", "type": "size", "default": 10},
            {"name": "strength", "type": "float", "default": 1},
        ],
    },
    "occlusion2": {
        "kind": "graph",
        "shortdesc": "Ambient Occlusion",
        "category": "Filter",
        "inputs": [{"name": "port0", "type": "f"}],
        "outputs": [{"name": "port0", "type": "f"}],
        "parameters": [
            {"name": "param0", "type": "size", "default": 11},
            {"name": "param1", "type": "float", "default": 20},
            {"name": "param2", "type": "float", "default": 1.5},
            {"name": "param3", "type": "float", "default": 1},
        ],
    },
    "warp": {
        "kind": "shader",
        "shortdesc": "Warp",
        "category": "Transform",
        "generic_size": 1,
        "inputs": [
            {"name": "in#", "type": "rgba"},
            {"name": "d", "type": "f"},
            {"name": "strength_map", "type": "f"},
        ],
        "outputs": [{"type": "rgba", "shortdesc": "Output#"}],
        "parameters": [
            {"name": "mode", "type": "enum", "default": 0},
            {"name": "amount", "type": "float", "default": 0},
            {"name": "eps", "type": "float", "default": 0},
        ],
    },
    "tones_step": {
        "kind": "shader",
        "shortdesc": "Tones Step",
        "category": "Filter/Tones",
        "inputs": [{"name": "in", "type": "rgba"}],
        "outputs": [{"type": "rgba", "shortdesc": "Output"}],
        "parameters": [
            {"name": "value", "type": "float", "default": 0.5},
            {"name": "width", "type": "float", "default": 1},
            {"name": "invert", "type": "boolean", "default": False},
        ],
    },
    "tones_range": {
        "kind": "shader",
        "shortdesc": "Tones Range",
        "category": "Filter/Tones",
        "inputs": [{"name": "in", "type": "rgba"}],
        "outputs": [{"type": "rgba", "shortdesc": "Output"}],
        "parameters": [
            {"name": "value", "type": "float", "default": 0.5},
            {"name": "width", "type": "float", "default": 0.25},
            {"name": "contrast", "type": "float", "default": 1},
            {"name": "invert", "type": "boolean", "default": False},
        ],
    },
    "invert": {
        "kind": "shader",
        "shortdesc": "Invert",
        "category": "Filter",
        "inputs": [{"name": "in", "type": "rgba"}],
        "outputs": [{"type": "rgba", "shortdesc": "Output"}],
        "parameters": [],
    },
    "math": {
        "kind": "shader",
        "shortdesc": "Math",
        "category": "Filter",
        "inputs": [{"name": "in1", "type": "f"}, {"name": "in2", "type": "f"}],
        "outputs": [{"type": "f", "shortdesc": "Output"}],
        "parameters": [
            {"name": "op", "type": "enum", "default": 0},
            {"name": "default_in1", "type": "float", "default": 0},
            {"name": "default_in2", "type": "float", "default": 0},
            {"name": "clamp", "type": "boolean", "default": False},
        ],
    },
    "sdshow": {
        "kind": "shader",
        "shortdesc": "sdShow",
        "category": "Simple/SDF",
        "inputs": [{"name": "in", "type": "sdf2d"}],
        "outputs": [{"type": "f", "shortdesc": "Output"}],
        "parameters": [
            {"name": "bevel", "type": "float", "default": 0},
            {"name": "base", "type": "float", "default": 0},
        ],
    },
    "sdcircle": {
        "kind": "shader",
        "shortdesc": "sdCircle",
        "category": "Simple/SDF/Shapes",
        "inputs": [],
        "outputs": [{"type": "sdf2d", "shortdesc": "Output"}],
        "parameters": [
            {"name": "r", "type": "float", "default": 0.4},
            {"name": "cx", "type": "float", "default": 0},
            {"name": "cy", "type": "float", "default": 0},
        ],
    },
    "adjust_hsv": {
        "kind": "shader",
        "shortdesc": "Adjust HSV",
        "category": "Filter",
        "inputs": [{"name": "in", "type": "rgba"}],
        "outputs": [{"type": "rgba", "shortdesc": "Output"}],
        "parameters": [
            {"name": "hue", "type": "float", "default": 0, "min": -0.5, "max": 0.5, "step": 0},
            {"name": "saturation", "type": "float", "default": 1, "min": 0, "max": 2, "step": 0},
            {"name": "value", "type": "float", "default": 1, "min": 0, "max": 2, "step": 0},
        ],
    },
    "bricks_uneven3_2": {
        "kind": "shader",
        "shortdesc": "Uneven bricks 2",
        "category": "Pattern",
        "inputs": [
            {"name": "mortar_map", "type": "f"},
            {"name": "bevel_map", "type": "f"},
            {"name": "round_map", "type": "f"},
        ],
        "outputs": [
            {"type": "f", "shortdesc": "Bricks pattern"},
            {"type": "fill", "shortdesc": "Brick Fill"},
            {"type": "fill", "shortdesc": "Corner Fill"},
        ],
        "parameters": [
            {"name": "rows", "type": "float", "default": 6, "min": 1, "max": 64, "step": 1},
            {"name": "iterations", "type": "float", "default": 8, "min": 0, "max": 16, "step": 1},
            {"name": "min_size", "type": "float", "default": 0.3, "min": 0, "max": 0.5, "step": 0.01},
            {"name": "mortar", "type": "float", "default": 0.05, "min": 0, "max": 0.5, "step": 0.001},
            {"name": "bevel", "type": "float", "default": 0.05, "min": 0, "max": 0.5, "step": 0.001},
            {"name": "round", "type": "float", "default": 0, "min": 0, "max": 0.5, "step": 0.01},
            {"name": "corner", "type": "float", "default": 0.1, "min": 0, "max": 0.5, "step": 0.01},
        ],
    },
    "brightness_contrast": {
        "kind": "shader",
        "shortdesc": "Brightness/Contrast",
        "category": "Filter",
        "inputs": [{"name": "in", "type": "rgba"}],
        "outputs": [{"type": "rgba", "shortdesc": "Output"}],
        "parameters": [
            {"name": "brightness", "type": "float", "default": 0, "min": -1, "max": 1, "step": 0.01},
            {"name": "contrast", "type": "float", "default": 1, "min": 0, "max": 2, "step": 0.01},
        ],
    },
    "circle_splatter": {
        "kind": "shader",
        "shortdesc": "circle_splatter",
        "category": "Transform",
        "inputs": [{"name": "in", "type": "f"}, {"name": "mask", "type": "f"}],
        "outputs": [
            {"type": "f", "shortdesc": "Output"},
            {"type": "rgb", "shortdesc": "Instance map"},
            {"type": "rgb", "shortdesc": "Instance UV"},
        ],
        "parameters": [
            {"name": "count", "type": "float", "default": 10, "min": 1, "max": 256, "step": 1},
            {"name": "rings", "type": "float", "default": 1, "min": 1, "max": 16, "step": 1},
            {"name": "inputs", "type": "enum", "default": 0, "values": ["1", "4", "16"]},
            {"name": "scale_x", "type": "float", "default": 1, "min": 0, "max": 2, "step": 0.01},
            {"name": "scale_y", "type": "float", "default": 1, "min": 0, "max": 2, "step": 0.01},
            {"name": "radius", "type": "float", "default": 0.25, "min": 0, "max": 0.5, "step": 0.01},
            {"name": "spiral", "type": "float", "default": 0, "min": 0, "max": 1, "step": 0.01},
            {"name": "i_rotate", "type": "float", "default": 0, "min": 0, "max": 1, "step": 0.01},
            {"name": "i_scale", "type": "float", "default": 0, "min": 0, "max": 1, "step": 0.01},
            {"name": "rotate", "type": "float", "default": 0, "min": 0, "max": 180, "step": 0.1},
            {"name": "scale", "type": "float", "default": 0, "min": 0, "max": 1, "step": 0.01},
            {"name": "value", "type": "float", "default": 0.5, "min": 0, "max": 1, "step": 0.01},
            {"name": "variations", "type": "boolean", "default": False},
        ],
    },
    "custom_uv2": {
        "kind": "shader",
        "shortdesc": "Custom UV remapper",
        "category": "Transform",
        "generic_size": 1,
        "inputs": [{"name": "in#", "type": "rgba"}, {"name": "map", "type": "rgb"}],
        "outputs": [{"name": "out0_#", "type": "rgba", "shortdesc": "Output#"}],
        "parameters": [
            {"name": "inputs", "type": "enum", "default": 0, "values": ["1", "4", "16"]},
            {"name": "sx", "type": "float", "default": 1, "min": 0, "max": 5, "step": 0.01},
            {"name": "sy", "type": "float", "default": 1, "min": 0, "max": 5, "step": 0.01},
            {"name": "rotate", "type": "float", "default": 0, "min": 0, "max": 180, "step": 0.1},
            {"name": "scale", "type": "float", "default": 0.5, "min": 0, "max": 1, "step": 0.01},
            {"name": "mode", "type": "enum", "default": 2, "values": ["Clamp", "Repeat", "Extend"]},
            {"name": "variations", "type": "boolean", "default": False},
        ],
    },
    "combine": {
        "kind": "shader",
        "shortdesc": "Combine",
        "category": "Filter",
        "inputs": [{"name": name, "type": "f"} for name in "rgba"],
        "outputs": [{"type": "rgba", "shortdesc": "Output"}],
        "parameters": [],
    },
    "decompose": {
        "kind": "shader",
        "shortdesc": "Decompose",
        "category": "Filter",
        "inputs": [{"name": "i", "type": "rgba"}],
        "outputs": [
            {"type": "f", "shortdesc": "Red"},
            {"type": "f", "shortdesc": "Green"},
            {"type": "f", "shortdesc": "Blue"},
            {"type": "f", "shortdesc": "Alpha"},
        ],
        "parameters": [],
    },
    "dilate": {
        "kind": "graph",
        "shortdesc": "Dilate",
        "category": "Filter",
        "inputs": [{"name": "mask", "type": "f"}, {"name": "source", "type": "rgb"}],
        "outputs": [{"name": "out", "type": "rgb", "shortdesc": "Output"}],
        "parameters": [
            {"name": "param0", "type": "size", "shortdesc": "Size", "default": 10},
            {
                "name": "param1", "type": "float", "shortdesc": "Length",
                "default": 0.27, "min": 0, "max": 1, "step": 0.01,
            },
            {"name": "param2", "type": "float", "shortdesc": "Fill", "default": 0, "min": 0, "max": 1, "step": 0.01},
            {
                "name": "param3", "type": "enum", "shortdesc": "Distance function",
                "default": 0, "values": ["Euclidian", "Manhattan", "Chebyshev"],
            },
            {"name": "param4", "type": "boolean", "default": True},
        ],
    },
    "directional_warp": {
        "kind": "shader",
        "shortdesc": "Directional Warp",
        "category": "Transform",
        "generic_size": 1,
        "inputs": [
            {"name": "in#", "type": "rgba"},
            {"name": "anglemap", "type": "f"},
            {"name": "strengthmap", "type": "f"},
        ],
        "outputs": [{"name": "out0_#", "type": "rgba", "shortdesc": "Output#"}],
        "parameters": [
            {"name": "angle", "type": "float", "default": 0, "min": -180, "max": 180, "step": 1},
            {"name": "strength", "type": "float", "default": 0.1, "min": -1, "max": 1, "step": 0.01},
        ],
    },
    "dirt": {
        "kind": "graph",
        "shortdesc": "Dirt",
        "category": "Noise/Composite",
        "inputs": [],
        "outputs": [{"name": "port0", "type": "f"}],
        "parameters": [
            {
                "name": "param0", "type": "config_control", "shortdesc": "Noise",
                "default": 0, "values": ["Dirt 1", "Dirt 2", "Dirt 3"],
            },
            {
                "name": "d_scale", "type": "named_parameter", "shortdesc": "Scale",
                "default": 1, "min": 1, "max": 8, "step": 1,
            },
            {"name": "param1", "type": "size", "shortdesc": "Resolution", "default": 11},
        ],
    },
    "edge_detect": {
        "kind": "shader",
        "shortdesc": "Edge Detect",
        "category": "Filter",
        "inputs": [{"name": "in", "type": "rgb"}],
        "outputs": [{"type": "f", "shortdesc": "Output"}],
        "parameters": [
            {"name": "size", "type": "size", "default": 9},
            {"name": "width", "type": "float", "default": 1, "min": 1, "max": 5, "step": 1},
            {"name": "threshold", "type": "float", "default": 0.5, "min": 0, "max": 1, "step": 0.01},
        ],
    },
    "fill2": {
        "kind": "graph",
        "shortdesc": "Fill",
        "category": "Filter",
        "inputs": [{"name": "port0", "type": "f"}],
        "outputs": [{"name": "port0", "type": "fill", "shortdesc": "Output"}],
        "parameters": [
            {"name": "size", "type": "size", "shortdesc": "Size", "default": 8},
            {
                "name": "remove_edges", "type": "config_control", "shortdesc": "Remove edge",
                "default": 0, "values": ["False", "True"],
            },
            {
                "name": "adjust", "type": "float", "shortdesc": "Adjust",
                "default": 0, "min": 0, "max": 0.2, "step": 0.01,
            },
        ],
    },
    "fill_to_color2": {
        "kind": "shader",
        "shortdesc": "Fill to color",
        "category": "Filter/Fill",
        "inputs": [{"name": "in", "type": "fill"}, {"name": "map", "type": "rgba"}],
        "outputs": [{"type": "rgba", "shortdesc": "Output"}],
        "parameters": [{"name": "edgecolor", "type": "color", "default": {"a": 1, "b": 1, "g": 1, "r": 1}}],
    },
    "fill_to_gradient2": {
        "kind": "shader",
        "shortdesc": "Fill to Gradient",
        "category": "Filter/Fill",
        "inputs": [{"name": "in", "type": "fill"}],
        "outputs": [{"type": "rgba", "shortdesc": "Output"}],
        "parameters": [
            {
                "name": "grad",
                "type": "gradient",
                "default": {
                    "interpolation": 1,
                    "points": [
                        {"a": 1, "b": 0, "g": 0, "pos": 0, "r": 0},
                        {"a": 1, "b": 1, "g": 1, "pos": 1, "r": 1},
                    ],
                    "type": "Gradient",
                },
            },
            {"name": "mode", "type": "enum", "default": 0, "values": ["Stretch", "Square"]},
            {"name": "layers", "type": "float", "default": 1, "min": 1, "max": 20, "step": 1},
            {"name": "rotate", "type": "float", "default": 0, "min": 0, "max": 360, "step": 0.01},
            {"name": "r_rotate", "type": "float", "default": 0, "min": 0, "max": 180, "step": 0.01},
            {"name": "r_offset", "type": "float", "default": 0, "min": 0, "max": 1, "step": 0.01},
        ],
    },
    "fill_to_position2": {
        "kind": "shader",
        "shortdesc": "Fill to position",
        "category": "Filter/Fill",
        "inputs": [{"name": "in", "type": "fill"}],
        "outputs": [{"type": "f", "shortdesc": "Output"}],
        "parameters": [{"name": "axis", "type": "enum", "default": 2, "values": ["X", "Y", "Radial"]}],
    },
    "fill_to_size2": {
        "kind": "shader",
        "shortdesc": "Fill to size",
        "category": "Filter/Fill",
        "inputs": [{"name": "in", "type": "fill"}],
        "outputs": [{"type": "f", "shortdesc": "Output"}],
        "parameters": [
            {"name": "formula", "type": "enum", "default": 0, "values": ["Area", "Width", "Height", "max(W, H)"]},
        ],
    },
    "fill_to_uv2": {
        "kind": "shader",
        "shortdesc": "Fill to UV",
        "category": "Filter/Fill",
        "inputs": [{"name": "in", "type": "fill"}],
        "outputs": [{"type": "rgb", "shortdesc": "Output"}],
        "parameters": [{"name": "mode", "type": "enum", "default": 0, "values": ["Stretch", "Square"]}],
    },
    "gaussian_blur": {
        "kind": "graph",
        "shortdesc": "Gaussian blur",
        "category": "Filter",
        "inputs": [{"name": "input", "type": "rgba"}, {"name": "amount", "type": "f"}],
        "outputs": [{"name": "port0", "type": "rgba", "shortdesc": "Output"}],
        "parameters": [
            {"name": "param0", "type": "size", "shortdesc": "Size", "default": 11},
            {
                "name": "param1", "type": "float", "shortdesc": "Sigma",
                "default": 4.8, "min": 0, "max": 50, "step": 0.1,
            },
            {
                "name": "param2", "type": "config_control", "shortdesc": "Direction",
                "default": 0, "values": ["Both", "X", "Y"],
            },
            {"name": "param3", "type": "boolean", "default": False},
        ],
    },
    "gradient": {
        "kind": "shader",
        "shortdesc": "gradient",
        "category": "Simple",
        "inputs": [],
        "outputs": [{"type": "rgba", "shortdesc": "Output"}],
        "parameters": [
            {"name": "repeat", "type": "float", "default": 1, "min": 1, "max": 32, "step": 1},
            {"name": "rotate", "type": "float", "default": 0, "min": -180, "max": 180, "step": 0.1},
            {"name": "mirror", "type": "boolean", "default": False},
            {
                "name": "gradient",
                "type": "gradient",
                "default": {
                    "interpolation": 1,
                    "points": [
                        {"a": 1, "b": 0, "g": 0, "pos": 0, "r": 0},
                        {"a": 1, "b": 1, "g": 1, "pos": 1, "r": 1},
                    ],
                    "type": "Gradient",
                },
            },
        ],
    },
    "hbao": {
        "kind": "graph",
        "shortdesc": "Horizon Based Ambient Occulusion",
        "category": "Filter",
        "inputs": [{"name": "input", "type": "f"}],
        "outputs": [{"name": "port0", "type": "f", "shortdesc": "AO"}],
        "parameters": [
            {"name": "param0", "type": "size", "shortdesc": "Size", "default": 10},
            {
                "name": "param1", "type": "float", "shortdesc": "Radius",
                "default": 0.1, "min": 0, "max": 1, "step": 0.01,
            },
            {
                "name": "param2", "type": "float", "shortdesc": "Angle bias",
                "default": 15, "min": 0, "max": 90, "step": 1,
            },
            {
                "name": "param3", "type": "float", "shortdesc": "Depth Scale",
                "default": 0.08, "min": 0, "max": 1, "step": 0.01,
            },
            {"name": "param4", "type": "float", "shortdesc": "Quality", "default": 4, "min": 1, "max": 12, "step": 1},
            {
                "name": "param5", "type": "float", "shortdesc": "Intensity",
                "default": 1, "min": 0, "max": 5, "step": 0.01,
            },
        ],
    },
    "japanese_glyphs2": {
        "kind": "shader",
        "shortdesc": "Japanese Glyphs",
        "category": "Simple",
        "inputs": [{"name": "bevel_map", "type": "f"}],
        "outputs": [{"type": "f", "shortdesc": "Output"}],
        "parameters": [
            {"name": "sys", "type": "enum", "default": 0, "values": ["Hiragana", "Katakana"]},
            {"name": "char", "type": "float", "default": 1, "min": 1, "max": 46, "step": 1},
            {"name": "scale", "type": "float", "default": 1, "min": 0, "max": 1, "step": 0.001},
            {"name": "rad", "type": "float", "default": 0.025, "min": 0, "max": 1, "step": 0.001},
            {"name": "gs", "type": "float", "default": 1, "min": 1, "max": 32, "step": 1},
            {"name": "bevel", "type": "float", "default": 0.01, "min": 0, "max": 1, "step": 0.001},
        ],
    },
    "kaleidoscope2": {
        "kind": "shader",
        "shortdesc": "Kaleidoscope",
        "category": "Transform",
        "inputs": [{"name": "i#", "type": "rgba"}],
        "outputs": [{"name": "out0_#", "type": "rgba", "shortdesc": "Output#"}],
        "parameters": [
            {"name": "count", "type": "float", "default": 5, "min": 2, "max": 10, "step": 1},
            {"name": "offset", "type": "float", "default": 0, "min": -180, "max": 180, "step": 0.1},
            {"name": "variations", "type": "boolean", "default": False},
        ],
    },
    "mirror": {
        "kind": "shader",
        "shortdesc": "Mirror",
        "category": "Transform",
        "inputs": [{"name": "i#", "type": "rgba"}],
        "outputs": [{"name": "out0_#", "type": "rgba", "shortdesc": "Output#"}],
        "parameters": [
            {"name": "direction", "type": "enum", "default": 0, "values": ["Horizontal", "Vertical"]},
            {"name": "offset", "type": "float", "default": 0, "min": 0, "max": 1, "step": 0.005},
            {"name": "flip_sides", "type": "boolean", "default": False},
        ],
    },
    "multi_warp": {
        "kind": "graph",
        "shortdesc": "Multi Warp",
        "inputs": [{"name": "in", "type": "rgba"}, {"name": "heightmap", "type": "f"}],
        "outputs": [{"name": "port0", "type": "rgba", "shortdesc": "Output"}],
        "parameters": [
            {"name": "param0", "type": "size", "shortdesc": "Grid size", "default": 10},
            {
                "name": "param1", "type": "float", "shortdesc": "Intensity",
                "default": 4, "min": 0, "max": 16, "step": 0.001,
            },
            {
                "name": "param2", "type": "float", "shortdesc": "Quality",
                "default": 15, "min": 1, "max": 50, "step": 1,
            },
            {"name": "param3", "type": "enum", "shortdesc": "Mode", "default": 0, "values": ["Min", "Blur", "Max"]},
        ],
    },
    "multi_warp2": {
        "kind": "graph",
        "shortdesc": "Multi Warp",
        "category": "Transform",
        "inputs": [{"name": "in", "type": "rgba"}, {"name": "heightmap", "type": "f"}],
        "outputs": [{"name": "port0", "type": "rgba", "shortdesc": "Output"}],
        "parameters": [
            {"name": "param0", "type": "size", "shortdesc": "Grid size", "default": 10},
            {
                "name": "param1", "type": "float", "shortdesc": "Intensity",
                "default": 4, "min": 0, "max": 16, "step": 0.001,
            },
            {
                "name": "param2", "type": "float", "shortdesc": "Quality",
                "default": 15, "min": 1, "max": 50, "step": 1,
            },
            {"name": "param3", "type": "enum", "shortdesc": "Mode", "default": 0, "values": ["Min", "Blur", "Max"]},
            {"name": "param4", "type": "boolean", "shortdesc": "32 Bits"},
        ],
    },
    "noise_anisotropic": {
        "kind": "shader",
        "shortdesc": "Anisotropic Noise",
        "category": "Noise",
        "inputs": [],
        "outputs": [{"type": "f", "shortdesc": "Output"}],
        "parameters": [
            {"name": "scale_x", "type": "float", "default": 4, "min": 1, "max": 32, "step": 1},
            {"name": "scale_y", "type": "float", "default": 256, "min": 1, "max": 1024, "step": 1},
            {"name": "smoothness", "type": "float", "default": 1, "min": 0, "max": 1, "step": 0.01},
            {"name": "interpolation", "type": "float", "default": 1, "min": 0, "max": 1, "step": 0.01},
        ],
    },
    "pixelize": {
        "kind": "shader",
        "shortdesc": "Pixelize",
        "category": "Filter",
        "inputs": [{"name": "i", "type": "rgb"}],
        "outputs": [{"type": "rgb", "shortdesc": "Output"}],
        "parameters": [
            {"name": "x", "type": "float", "shortdesc": "Columns", "default": 4, "min": 1, "max": 256, "step": 1},
            {"name": "y", "type": "float", "shortdesc": "Rows", "default": 4, "min": 1, "max": 256, "step": 1},
            {"name": "c", "type": "float", "shortdesc": "Levels", "default": 4, "min": 2, "max": 32, "step": 1},
            {"name": "d", "type": "float", "shortdesc": "Dithering", "default": 0.5, "min": 0, "max": 1, "step": 0.01},
            {
                "name": "t", "type": "enum",
                "default": 0, "values": ["Random", "Bayer 2x2", "Bayer 4x4", "Bayer 8x8", "Bayer 16x16"],
            },
        ],
    },
    "randomize": {
        "kind": "shader",
        "shortdesc": "Randomize",
        "category": "Miscellaneous",
        "inputs": [{"name": "in", "type": "rgb"}],
        "outputs": [{"type": "rgb", "shortdesc": "Output"}],
        "parameters": [],
    },
    "sdvesica": {
        "kind": "shader",
        "shortdesc": "sdVesica",
        "category": "Simple/SDF/Shapes",
        "inputs": [],
        "outputs": [{"type": "sdf2d", "shortdesc": "Output"}],
        "parameters": [
            {"name": "r", "type": "float", "default": 0.6, "min": 0, "max": 1, "step": 0.01},
            {"name": "d", "type": "float", "default": 0.4, "min": 0, "max": 1, "step": 0.01},
            {"name": "cx", "type": "float", "default": 0.2, "min": -0.5, "max": 0.5, "step": 0.01},
            {"name": "cy", "type": "float", "default": -0.25, "min": -0.5, "max": 0.5, "step": 0.01},
        ],
    },
    "shape": {
        "kind": "shader",
        "shortdesc": "shape",
        "category": "Simple",
        "inputs": [{"name": "radius_map", "type": "f"}, {"name": "edge_map", "type": "f"}],
        "outputs": [{"type": "f", "shortdesc": "Output"}],
        "parameters": [
            {
                "name": "shape", "type": "enum",
                "default": 0, "values": ["Circle", "Polygon", "Star", "Curved Star", "Rays"],
            },
            {"name": "sides", "type": "float", "default": 3, "min": 2, "max": 32, "step": 1},
            {"name": "radius", "type": "float", "default": 1, "min": 0, "max": 1, "step": 0.01},
            {"name": "edge", "type": "float", "default": 0.2, "min": 0, "max": 1, "step": 0.01},
        ],
    },
    "smooth_curvature2": {
        "kind": "graph",
        "shortdesc": "Smooth Curvature",
        "category": "Filter",
        "inputs": [{"name": "Heightmap", "type": "f"}],
        "outputs": [{"name": "Curvature", "type": "f", "shortdesc": "Output"}],
        "parameters": [
            {"name": "param0", "type": "size", "shortdesc": "Size", "default": 10},
            {"name": "param1", "type": "float", "shortdesc": "Quality", "default": 4, "min": 2, "max": 16, "step": 1},
            {
                "name": "param2", "type": "float", "shortdesc": "Strength",
                "default": 1, "min": 0, "max": 2, "step": 0.01,
            },
            {
                "name": "param3", "type": "float", "shortdesc": "Radius",
                "default": 1, "min": 0, "max": 2, "step": 0.01,
            },
            {
                "name": "param4", "type": "config_control", "shortdesc": "Buffer",
                "default": 1, "values": ["False", "True"],
            },
        ],
    },
    "sphere": {
        "kind": "shader",
        "shortdesc": "Sphere",
        "category": "3D",
        "inputs": [],
        "outputs": [{"type": "f", "shortdesc": "Output"}],
        "parameters": [
            {"name": "cx", "type": "float", "default": 0.5, "min": 0, "max": 1, "step": 0.01},
            {"name": "cy", "type": "float", "default": 0.5, "min": 0, "max": 1, "step": 0.01},
            {"name": "r", "type": "float", "default": 0.5, "min": 0, "max": 1, "step": 0.01},
            {"name": "normalized", "type": "boolean", "default": False},
        ],
    },
    "splatter": {
        "kind": "shader",
        "shortdesc": "splatter",
        "category": "Transform",
        "inputs": [{"name": "in", "type": "f"}, {"name": "mask", "type": "f"}],
        "outputs": [
            {"type": "f", "shortdesc": "Output"},
            {"type": "rgb", "shortdesc": "Instance map"},
            {"type": "rgb", "shortdesc": "Instance UV"},
            {"type": "rgb"},
        ],
        "parameters": [
            {"name": "count", "type": "float", "default": 10, "min": 1, "max": 100, "step": 1},
            {"name": "inputs", "type": "enum", "default": 0, "values": ["1", "4", "16"]},
            {"name": "scale_x", "type": "float", "default": 1, "min": 0, "max": 2, "step": 0.01},
            {"name": "scale_y", "type": "float", "default": 1, "min": 0, "max": 2, "step": 0.01},
            {"name": "rotate", "type": "float", "default": 0, "min": 0, "max": 180, "step": 0.1},
            {"name": "scale", "type": "float", "default": 0, "min": 0, "max": 1, "step": 0.01},
            {"name": "value", "type": "float", "default": 0.5, "min": 0, "max": 1, "step": 0.01},
            {"name": "variations", "type": "boolean", "default": False},
        ],
    },
    "tile2x2": {
        "kind": "shader",
        "shortdesc": "Tile 2x2",
        "category": "Transform",
        "inputs": [
            {"name": "in1", "type": "rgba"},
            {"name": "in2", "type": "rgba"},
            {"name": "in3", "type": "rgba"},
            {"name": "in4", "type": "rgba"},
        ],
        "outputs": [{"type": "rgba", "shortdesc": "Output"}],
        "parameters": [],
    },
    "tiler": {
        "kind": "shader",
        "shortdesc": "Tiler",
        "category": "Transform",
        "inputs": [{"name": "in", "type": "f"}, {"name": "mask", "type": "f"}],
        "outputs": [
            {"type": "f", "shortdesc": "Output"},
            {"type": "rgb", "shortdesc": "Instance map"},
            {"type": "rgb", "shortdesc": "Instance UV"},
            {"type": "rgb", "shortdesc": "Instance center"},
        ],
        "parameters": [
            {"name": "tx", "type": "float", "default": 4, "min": 1, "max": 64, "step": 1},
            {"name": "ty", "type": "float", "default": 4, "min": 1, "max": 64, "step": 1},
            {"name": "overlap", "type": "float", "default": 1, "min": 0, "max": 5, "step": 1},
            {"name": "inputs", "type": "enum", "default": 0, "values": ["1", "4", "16"]},
            {"name": "scale_x", "type": "float", "default": 1, "min": 0, "max": 2, "step": 0.01},
            {"name": "scale_y", "type": "float", "default": 1, "min": 0, "max": 2, "step": 0.01},
            {"name": "fixed_offset", "type": "float", "default": 0.5, "min": 0, "max": 1, "step": 0.01},
            {"name": "offset", "type": "float", "default": 0.5, "min": 0, "max": 1, "step": 0.01},
            {"name": "rotate", "type": "float", "default": 0, "min": 0, "max": 180, "step": 0.1},
            {"name": "scale", "type": "float", "default": 0, "min": 0, "max": 1, "step": 0.01},
            {"name": "value", "type": "float", "default": 0.5, "min": 0, "max": 1, "step": 0.01},
            {"name": "variations", "type": "boolean", "default": False},
        ],
    },
    "tiler_advanced": {
        "kind": "shader",
        "shortdesc": "Tiler",
        "category": "Transform/Tiler",
        "inputs": [
            {"name": "in", "type": "f"},
            {"name": "mask", "type": "f"},
            {"name": "color1", "type": "rgba"},
            {"name": "color2", "type": "rgba"},
            {"name": "tr_x", "type": "f"},
            {"name": "tr_y", "type": "f"},
            {"name": "r", "type": "f"},
            {"name": "sc_x", "type": "f"},
            {"name": "sc_y", "type": "f"},
        ],
        "outputs": [
            {"type": "f", "shortdesc": "Output"},
            {"type": "rgba", "shortdesc": "Instance map 1"},
            {"type": "rgba", "shortdesc": "Instance map 2"},
            {"type": "rgb", "shortdesc": "Instance UV"},
        ],
        "parameters": [
            {"name": "tx", "type": "float", "default": 4, "min": 1, "max": 64, "step": 1},
            {"name": "ty", "type": "float", "default": 4, "min": 1, "max": 64, "step": 1},
            {"name": "overlap", "type": "float", "default": 1, "min": 0, "max": 5, "step": 1},
            {"name": "inputs", "type": "enum", "default": 0, "values": ["1", "4", "16"]},
            {"name": "translate_x", "type": "float", "default": 0, "min": 0, "max": 1, "step": 0.01},
            {"name": "translate_y", "type": "float", "default": 0, "min": 0, "max": 1, "step": 0.01},
            {"name": "rotate", "type": "float", "default": 0, "min": 0, "max": 180, "step": 0.1},
            {"name": "scale_x", "type": "float", "default": 1, "min": 0, "max": 2, "step": 0.01},
            {"name": "scale_y", "type": "float", "default": 1, "min": 0, "max": 2, "step": 0.01},
            {"name": "variations", "type": "boolean", "default": False},
        ],
    },
    "tonality": {
        "kind": "shader",
        "shortdesc": "Tonality",
        "category": "Filter",
        "inputs": [{"name": "input#", "type": "f"}],
        "outputs": [{"name": "out0_#", "type": "f", "shortdesc": "Output#"}],
        "parameters": [
            {
                "name": "curve",
                "type": "curve",
                "default": {
                    "points": [
                        {"ls": 0, "rs": 1, "x": 0, "y": 0},
                        {"ls": 1, "rs": 0, "x": 1, "y": 1},
                    ],
                    "type": "Curve",
                },
            },
        ],
    },
    "transform2": {
        "kind": "shader",
        "shortdesc": "transform2",
        "category": "Transform",
        "generic_size": 1,
        "inputs": [
            {"name": "i#", "type": "rgba"},
            {"name": "tx", "type": "f"},
            {"name": "ty", "type": "f"},
            {"name": "r", "type": "f"},
            {"name": "sx", "type": "f"},
            {"name": "sy", "type": "f"},
        ],
        "outputs": [{"name": "out0_#", "type": "rgba", "shortdesc": "Output#"}],
        "parameters": [
            {"name": "translate_x", "type": "float", "default": 0, "min": -1, "max": 1, "step": 0.005},
            {"name": "translate_y", "type": "float", "default": 0, "min": -1, "max": 1, "step": 0.005},
            {"name": "rotate", "type": "float", "default": 0, "min": -720, "max": 720, "step": 0.005},
            {"name": "scale_x", "type": "float", "default": 1, "min": 0, "max": 50, "step": 0.005},
            {"name": "scale_y", "type": "float", "default": 1, "min": 0, "max": 50, "step": 0.005},
            {"name": "mode", "type": "enum", "default": 0, "values": ["Clamp", "Repeat", "Extend"]},
        ],
    },
}


def load_lenient_json(path: str | Path) -> Any:
    """Parse JSON allowing trailing commas before '}' or ']' outside quoted strings."""
    raw = Path(path).read_text(encoding="utf-8")
    return parse_lenient_json(raw)


def parse_lenient_json(raw: str) -> Any:
    """Strip trailing commas outside string literals and decode JSON."""
    out: list[str] = []
    in_str = False
    esc = False
    i = 0
    length = len(raw)
    while i < length:
        ch = raw[i]
        if in_str:
            out.append(ch)
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        else:
            if ch == '"':
                in_str = True
                out.append(ch)
            elif ch == ",":
                j = i + 1
                while j < length and raw[j] in " \t\r\n":
                    j += 1
                if j < length and raw[j] in "}]":
                    i += 1
                    continue
                out.append(ch)
            else:
                out.append(ch)
        i += 1
    return json.loads("".join(out))


def locate_material_maker() -> tuple[Path | None, Path | None]:
    """Return (binary_path, data_dir) for an installed Material Maker, or (None, None)."""
    candidates: list[str] = []
    env_bin = os.environ.get("MATERIAL_MAKER_BIN", "").strip()
    if env_bin:
        candidates.append(env_bin)
    for name in ("material-maker", "material_maker"):
        found = shutil.which(name)
        if found:
            candidates.append(found)
    candidates.extend(
        (
            "/opt/material-maker-bin/material_maker.x86_64",
            "/usr/local/bin/material_maker",
            "/usr/share/material-maker/material_maker.x86_64",
        )
    )
    for cand in candidates:
        p = Path(cand)
        if not p.is_file():
            continue
        real = Path(os.path.realpath(str(p)))
        if (real.parent / "nodes").is_dir():
            return real, real.parent
        if (p.parent / "nodes").is_dir():
            return real, p.parent
    return None, None


@dataclass
class PortDef:
    name: str
    type: str
    shortdesc: str = ""
    variadic: bool = False


@dataclass
class ParamDef:
    name: str
    type: str
    default: Any = None
    min: float | None = None
    max: float | None = None
    step: float | None = None
    values: list[dict[str, Any]] = field(default_factory=list)
    shortdesc: str = ""
    variadic: bool = False


@dataclass
class NodeDef:
    node_type: str
    kind: str  # shader | graph | material_export | builtin
    shortdesc: str = ""
    longdesc: str = ""
    category: str = ""
    aliases: str = ""
    inputs: list[PortDef] = field(default_factory=list)
    outputs: list[PortDef] = field(default_factory=list)
    parameters: list[ParamDef] = field(default_factory=list)
    exports: list[str] = field(default_factory=list)
    generic_size: int | None = None
    instance_defaults: dict[str, Any] = field(default_factory=dict)
    legacy: bool = False
    superseded_by: str | None = None

    def expand_inputs(self, generic_size: int | None = None) -> list[PortDef]:
        return _expand_ports(self.inputs, generic_size if generic_size is not None else self.generic_size)

    def expand_outputs(self, generic_size: int | None = None) -> list[PortDef]:
        return _expand_ports(self.outputs, generic_size if generic_size is not None else self.generic_size)

    def param_map(self, generic_size: int | None = None) -> dict[str, ParamDef]:
        size = generic_size if generic_size is not None else self.generic_size
        gs = validate_generic_size(size) if size is not None else 1
        out: dict[str, ParamDef] = {}
        for prm in self.parameters:
            if "#" in prm.name:
                for idx in range(1, gs + 1):
                    exp_name = prm.name.replace("#", str(idx))
                    out[exp_name] = ParamDef(
                        name=exp_name,
                        type=prm.type,
                        default=self.instance_defaults.get(exp_name, prm.default),
                        min=prm.min,
                        max=prm.max,
                        step=prm.step,
                        values=prm.values,
                        shortdesc=prm.shortdesc.replace("#", str(idx)),
                        variadic=True,
                    )
            else:
                out[prm.name] = prm
        return out

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.node_type,
            "kind": self.kind,
            "shortdesc": self.shortdesc,
            "longdesc": self.longdesc,
            "category": self.category,
            "aliases": self.aliases,
            "legacy": self.legacy,
            "superseded_by": self.superseded_by,
            "generic_size": self.generic_size,
            "inputs": [{"name": p.name, "type": p.type, "shortdesc": p.shortdesc} for p in self.inputs],
            "outputs": [{"name": p.name, "type": p.type, "shortdesc": p.shortdesc} for p in self.outputs],
            "parameters": [
                {
                    "name": p.name,
                    "type": p.type,
                    "default": p.default,
                    "min": p.min,
                    "max": p.max,
                    "step": p.step,
                    "values": [v.get("name", "") for v in p.values] if p.values else [],
                    "shortdesc": p.shortdesc,
                }
                for p in self.parameters
            ],
            "exports": self.exports,
        }


def _expand_ports(ports: list[PortDef], generic_size: int | None) -> list[PortDef]:
    count = validate_generic_size(generic_size) if generic_size is not None else 1
    if not any(p.variadic for p in ports):
        return list(ports)
    fixed_before: list[PortDef] = []
    var_group: list[PortDef] = []
    fixed_after: list[PortDef] = []
    seen_var = False
    for p in ports:
        if p.variadic:
            seen_var = True
            var_group.append(p)
        elif not seen_var:
            fixed_before.append(p)
        else:
            fixed_after.append(p)
    expanded: list[PortDef] = list(fixed_before)
    for idx in range(1, count + 1):
        for p in var_group:
            expanded.append(
                PortDef(
                    name=p.name.replace("#", str(idx)),
                    type=p.type,
                    shortdesc=p.shortdesc.replace("#", str(idx)),
                    variadic=True,
                )
            )
    expanded.extend(fixed_after)
    return expanded


def _parse_param(raw: dict[str, Any]) -> ParamDef:
    name = str(raw.get("name", ""))
    return ParamDef(
        name=name,
        type=str(raw.get("type", "float")),
        default=raw.get("default"),
        min=raw.get("min") if isinstance(raw.get("min"), (int, float)) else None,
        max=raw.get("max") if isinstance(raw.get("max"), (int, float)) else None,
        step=raw.get("step") if isinstance(raw.get("step"), (int, float)) else None,
        values=list(raw.get("values") or []) if isinstance(raw.get("values"), list) else [],
        shortdesc=str(raw.get("shortdesc") or ""),
        variadic="#" in name,
    )


def _parse_port(raw: dict[str, Any], fallback_name: str = "") -> PortDef:
    name = str(raw.get("name") or fallback_name)
    shortdesc = str(raw.get("shortdesc") or "")
    return PortDef(
        name=name,
        type=str(raw.get("type") or "rgba"),
        shortdesc=shortdesc,
        variadic="#" in name or "#" in shortdesc,
    )


def _object_list(data: dict[str, Any], key: str) -> list[dict[str, Any]]:
    items = data.get(key, [])
    if not isinstance(items, list):
        raise ValueError(f"{key} must be a list")
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValueError(f"{key}[{index}] must be an object")
    return items


def _validate_node(data: dict[str, Any]) -> None:
    if not isinstance(data, dict):
        raise ValueError("node must be an object")
    if "generic_size" in data:
        validate_generic_size(data["generic_size"])
    if not isinstance(data.get("parameters", {}), dict):
        raise ValueError("node parameters must be an object")
    _object_list(data, "ports")
    for widget in _object_list(data, "widgets"):
        _object_list(widget, "linked_widgets")
        _object_list(widget, "values")
    for child in _object_list(data, "nodes"):
        _validate_node(child)
    if "shader_model" in data:
        model = data["shader_model"]
        if not isinstance(model, dict):
            raise ValueError("shader_model must be an object")
        for key in ("inputs", "outputs", "parameters"):
            _object_list(model, key)
        for param in _object_list(model, "parameters"):
            _object_list(param, "values")


def _widget_schema(widget: dict[str, Any]) -> dict[str, Any]:
    """Return a graph control's own declaration, naming a config_control's choices in Material Maker's order."""
    configurations = widget.get("configurations")
    if widget.get("type") == "config_control" and isinstance(configurations, dict):
        return {**widget, "values": [{"name": name} for name in sorted(configurations)]}
    return widget


def _linked_param(
    node: dict[str, Any],
    name: str,
    definitions: dict[str, dict[str, Any]],
    seen: set[tuple[int, str]],
) -> dict[str, Any] | None:
    """Follow a graph control to its declared parameter, skipping cycles and missing links."""
    node_type = str(node.get("type", ""))
    if "nodes" not in node and "shader_model" not in node:
        # Engine buffers have no .mmg definition.
        if node_type in BUILTIN_NODE_SCHEMAS:
            return next((p for p in BUILTIN_NODE_SCHEMAS[node_type]["parameters"] if p["name"] == name), None)
        node = definitions.get(node_type, node)

    key = (id(node), name)
    if key in seen:
        return None
    seen.add(key)
    for param in node.get("shader_model", {}).get("parameters", []):
        template = str(param.get("name", ""))
        if template == name:
            return param
        if "#" in template:
            prefix, _, suffix = template.partition("#")
            index = name.removeprefix(prefix).removesuffix(suffix)
            if index.isdecimal() and template.replace("#", index) == name:
                return param

    children = {str(child.get("name")): child for child in node.get("nodes", [])}
    for widget in children.get("gen_parameters", {}).get("widgets", []):
        if widget.get("name") != name:
            continue
        if widget.get("type") != "linked_control":
            return _widget_schema(widget)
        for link in widget.get("linked_widgets", []):
            child = children.get(str(link.get("node")))
            if child is not None:
                resolved = _linked_param(child, str(link.get("widget")), definitions, seen)
                if resolved and resolved.get("type"):
                    return resolved
    return None


def _graph_parameters(data: dict[str, Any], definitions: dict[str, dict[str, Any]]) -> list[ParamDef]:
    defaults = data.get("parameters", {})
    remote = next((n for n in data.get("nodes", []) if n.get("name") == "gen_parameters"), {})
    params: list[ParamDef] = []
    for widget in remote.get("widgets", []):
        name = str(widget.get("name", ""))
        if not name:
            continue
        default = remote.get("parameters", {}).get(name, defaults.get(name))
        wtype = str(widget.get("type", "float"))
        schema = _widget_schema(widget)
        if wtype == "linked_control":
            resolved = _linked_param(data, name, definitions, set())
            if resolved and resolved.get("type"):
                wtype = str(resolved["type"])
                schema = {**resolved, **widget}
            elif isinstance(default, bool):
                wtype = "boolean"
            elif isinstance(default, dict):
                wtype = str(default.get("type", "float")).lower()
            elif isinstance(default, (int, float)):
                wtype = "float"
        params.append(
            _parse_param({**schema, "type": wtype, "default": default, "shortdesc": widget.get("shortdesc")})
        )

    # Ensure any top-level parameters not listed as widgets remain visible.
    seen = {p.name for p in params}
    for name, value in defaults.items():
        if name not in seen:
            params.append(ParamDef(name=name, type=type(value).__name__, default=value))
    return params


def parse_mmg_data(node_type: str, data: dict[str, Any]) -> NodeDef:
    """Parse an .mmg dictionary into a normalized NodeDef."""
    _validate_node(data)
    kind = str(data.get("type") or ("shader" if "shader_model" in data else "graph"))
    if node_type in MATERIAL_OUTPUT_TYPES and "shader_model" in data:
        kind = "material_export"
    generic_size = data.get("generic_size")
    defaults = data.get("parameters", {})

    if kind == "graph":
        inputs: list[PortDef] = []
        outputs: list[PortDef] = []
        for child in data.get("nodes", []):
            cname = child.get("name")
            if cname == "gen_inputs":
                inputs = [_parse_port(p, f"in{i}") for i, p in enumerate(child.get("ports", []))]
            elif cname == "gen_outputs":
                outputs = [_parse_port(p, f"out{i}") for i, p in enumerate(child.get("ports", []))]
        return NodeDef(
            node_type=node_type,
            kind="graph",
            shortdesc=str(data.get("shortdesc") or data.get("label") or node_type),
            longdesc=str(data.get("longdesc") or ""),
            inputs=inputs,
            outputs=outputs,
            parameters=_graph_parameters(data, {}),
            generic_size=generic_size,
            instance_defaults=defaults,
        )

    sm = data.get("shader_model", {})
    inputs = [_parse_port(p, f"in{i}") for i, p in enumerate(sm.get("inputs", []))]
    outputs = []
    for i, raw in enumerate(sm.get("outputs", [])):
        # Material Maker may put the only # in the shader expression (e.g. "f": "$v#").
        expression = raw.get(str(raw.get("type")), raw.get("expression", ""))
        variadic = isinstance(expression, str) and "#" in expression
        port = _parse_port(raw, f"out{i}_#" if variadic else f"out{i}")
        port.variadic = port.variadic or variadic
        outputs.append(port)
    params = [_parse_param(p) for p in sm.get("parameters", [])]
    for p in params:
        if p.name in defaults and p.default is None:
            p.default = defaults[p.name]
    exports_raw = sm.get("exports")
    exports = sorted(exports_raw.keys()) if isinstance(exports_raw, dict) else []
    return NodeDef(
        node_type=node_type,
        kind=kind,
        shortdesc=str(sm.get("shortdesc") or data.get("shortdesc") or node_type),
        longdesc=str(sm.get("longdesc") or data.get("longdesc") or ""),
        inputs=inputs,
        outputs=outputs,
        parameters=params,
        exports=exports,
        generic_size=generic_size,
        instance_defaults=defaults,
    )


def _schema_node(node_type: str, spec: dict[str, Any]) -> NodeDef:
    """Build a NodeDef from a compact built-in schema, whose enum values are plain labels."""
    return NodeDef(
        node_type=node_type,
        kind=str(spec.get("kind", "shader")),
        shortdesc=str(spec.get("shortdesc", node_type)),
        longdesc=str(spec.get("longdesc", "")),
        category=str(spec.get("category", "")),
        inputs=[_parse_port(p, f"in{i}") for i, p in enumerate(spec.get("inputs", []))],
        outputs=[_parse_port(p, f"out{i}") for i, p in enumerate(spec.get("outputs", []))],
        parameters=[
            _parse_param({**p, "values": [{"name": label} for label in p.get("values", [])]})
            for p in spec.get("parameters", [])
        ],
        exports=list(spec.get("exports", [])),
        generic_size=spec.get("generic_size"),
    )


def _normalize_name(text: str) -> str:
    return re.sub(r"[\W_]+", "", text.lower())


class Catalog:
    """In-memory Material Maker node catalog loaded from local .mmg files or built-in fallback."""

    def __init__(self, data_dir: Path | None = None, *, use_installed: bool = True) -> None:
        self.nodes: dict[str, NodeDef] = {}
        self.parse_errors: dict[str, str] = {}
        self.data_dir: Path | None = None
        self.source = "fallback"

        if data_dir is None and use_installed:
            _, found_dir = locate_material_maker()
            data_dir = found_dir

        if data_dir is not None and (data_dir / "nodes").is_dir():
            self.data_dir = data_dir
            self.source = "installed"
            self._load_dir(data_dir)
        else:
            self._load_fallback()
        self._mark_legacy()

    def _load_fallback(self) -> None:
        for ntype, spec in {**FALLBACK_NODE_SCHEMAS, **BUILTIN_NODE_SCHEMAS}.items():
            self.nodes[ntype] = _schema_node(ntype, spec)

    def _load_dir(self, data_dir: Path) -> None:
        nodes_dir = data_dir / "nodes"
        definitions: dict[str, dict[str, Any]] = {}
        for mmg in sorted(nodes_dir.glob("*.mmg")):
            ntype = mmg.stem
            try:
                raw = load_lenient_json(mmg)
                if not isinstance(raw, dict):
                    self.parse_errors[ntype] = "root is not a JSON object"
                    continue
                self.nodes[ntype] = parse_mmg_data(ntype, raw)
                definitions[ntype] = raw
            except (OSError, ValueError, TypeError, AttributeError, KeyError) as exc:
                self.parse_errors[ntype] = str(exc)

        # Resolve references to sibling definitions independently of filename order.
        for ntype, raw in definitions.items():
            if self.nodes[ntype].kind == "graph":
                self.nodes[ntype].parameters = _graph_parameters(raw, definitions)

        lib_dir = data_dir / "library"
        aliases: dict[str, str] = {}
        aliases_path = lib_dir / "aliases.json"
        if aliases_path.is_file():
            try:
                parsed = load_lenient_json(aliases_path)
                if isinstance(parsed, dict):
                    aliases = {str(k): str(v) for k, v in parsed.items()}
            except (OSError, ValueError):
                pass

        base_path = lib_dir / "base.json"
        if base_path.is_file():
            try:
                base = load_lenient_json(base_path)
                for item in base.get("lib", []) if isinstance(base, dict) else []:
                    if not isinstance(item, dict):
                        continue
                    ntype = str(item.get("type") or "")
                    tree_item = str(item.get("tree_item") or "")
                    if not ntype:
                        continue
                    # Builtins have no .mmg file; the library tree is what lists them.
                    if ntype in BUILTIN_NODE_SCHEMAS and ntype not in self.nodes:
                        self.nodes[ntype] = _schema_node(ntype, BUILTIN_NODE_SCHEMAS[ntype])
                    if ntype in self.nodes:
                        nd = self.nodes[ntype]
                        if not nd.category and tree_item:
                            nd.category = tree_item.rsplit("/", 1)[0] if "/" in tree_item else tree_item
                        alias_txt = aliases.get(tree_item, "")
                        if alias_txt:
                            nd.aliases = ", ".join(filter(None, (nd.aliases, alias_txt)))
            except (OSError, ValueError):
                pass

    def _mark_legacy(self) -> None:
        """Flag nodes that Material Maker replaced by a newer version or dropped from its library tree."""
        if not self.categories():
            return
        # Only a categorized node is still offered to users, so only it can supersede an older version.
        latest: dict[str, tuple[int, str]] = {}
        versions: dict[str, tuple[str, int]] = {}
        for ntype, nd in self.nodes.items():
            base = ntype.rstrip("0123456789")
            version = int(ntype[len(base):] or 1)
            versions[ntype] = (base, version)
            if nd.category:
                latest[base] = max(latest.get(base, (0, "")), (version, ntype))
        for ntype, nd in self.nodes.items():
            if ntype in _NEVER_LEGACY:
                continue
            successor = _EXPLICIT_SUCCESSORS.get(ntype)
            if successor is None and not nd.category:
                base, version = versions[ntype]
                newest, name = latest.get(base, (0, ""))
                successor = name if newest > version else None
            nd.superseded_by = successor if successor in self.nodes else None
            nd.legacy = not nd.category or nd.superseded_by is not None

    def has(self, node_type: str) -> bool:
        return node_type in self.nodes or node_type in BUILTIN_TYPES

    def inspect(self, node_type: str) -> NodeDef | None:
        return self.nodes.get(node_type)

    def categories(self) -> list[str]:
        return sorted({nd.category for nd in self.nodes.values() if nd.category})

    def search(self, query: str, category: str | None = None, limit: int = 25) -> list[NodeDef]:
        q = query.strip().lower()
        cat_filter = category.strip().lower() if category else ""
        scored: list[tuple[int, str, NodeDef]] = []
        for ntype, nd in self.nodes.items():
            if cat_filter and cat_filter not in nd.category.lower():
                continue
            if not q:
                scored.append((5, ntype, nd))
                continue
            score = 0
            if ntype.lower() == q:
                score = 100
            elif q in ntype.lower():
                score = 60
            elif q in nd.shortdesc.lower():
                score = 40
            elif q in nd.category.lower():
                score = 25
            elif q in nd.aliases.lower():
                score = 20
            elif q in nd.longdesc.lower():
                score = 10
            if score:
                scored.append((score, ntype, nd))
        scored.sort(key=lambda item: (-item[0], item[1]))
        return [item[2] for item in scored[:limit]]

    def suggest(self, query: str, limit: int = 5) -> list[str]:
        """Return node types whose name or short description resembles the query, current versions first."""
        q = _normalize_name(query)
        if not q:
            return []
        by_key: dict[str, set[str]] = {}
        for ntype, nd in self.nodes.items():
            for text in (ntype, nd.shortdesc):
                by_key.setdefault(_normalize_name(text), set()).add(ntype)
        matches: list[str] = []
        for key in difflib.get_close_matches(q, by_key, n=len(by_key), cutoff=0.6):
            for ntype in sorted(by_key[key], key=lambda name: (self.nodes[name].legacy, name)):
                matches += [self.nodes[ntype].superseded_by or ntype, ntype]
        matches += [nd.node_type for nd in self.search(query, limit=limit)]
        return list(dict.fromkeys(matches))[:limit]

    def export_targets(self) -> list[str]:
        mat = self.nodes.get("material")
        if mat and mat.exports:
            return list(mat.exports)
        return list(DEFAULT_EXPORT_TARGETS)
