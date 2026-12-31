#!/usr/bin/env python3
"""Offline, mutant, real-ffmpeg ingest, and real Material Maker 1.8 GPU tests for tools/materials/."""

from __future__ import annotations

import ast
import fcntl
import hashlib
import io
import os
import json
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time
import tracemalloc
import unittest
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.materials import (  # noqa: E402
    EXIT_CRASH,
    EXIT_ERROR,
    EXIT_NO_SHIP,
    EXIT_SHIP,
    EXIT_SHIP_WITH_NOTES,
    catalog as cat_mod,
    export as export_mod,
    graph as graph_mod,
    ingest as ingest_mod,
    mm_backend,
    pool as pool_mod,
    qa as qa_mod,
    validator as val_mod,
)

CLI_PATH = REPO_ROOT / "tools" / "materials" / "materials.py"
FORBIDDEN_IMPORTS = frozenset({"urllib", "http", "requests", "socket", "httpx", "aiohttp", "media_router"})


def _run_cli(*args: str, cwd: Path | None = None, timeout: int = 120) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", str(CLI_PATH), *args],
        cwd=str(cwd) if cwd is not None else None,
        text=True,
        capture_output=True,
        timeout=timeout,
        check=False,
    )


def _load_cli():
    """Import the CLI in-process; its sibling package needs a temporary sys.path entry."""
    with patch.object(sys, "path", sys.path.copy()), patch.object(sys, "dont_write_bytecode", True):
        from tools.materials import materials as cli
    return cli


class TempCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cat = cat_mod.Catalog(use_installed=False)

    def _main(self, *args: str) -> tuple[int, dict | None, str]:
        """Run the CLI in-process so its backend can be mocked; return (exit code, JSON output, stderr)."""
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = _load_cli().main([*args, "--json"])
        return code, json.loads(out.getvalue()) if out.getvalue() else None, err.getvalue()


class TestMaterialsClass0Isolation(unittest.TestCase):
    def test_no_network_or_media_router_imports(self) -> None:
        tools_dir = REPO_ROOT / "tools" / "materials"
        for py_file in sorted(tools_dir.glob("*.py")):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split(".")[0]
                        self.assertNotIn(top, FORBIDDEN_IMPORTS, f"{py_file.name}: forbidden import {alias.name}")
                elif isinstance(node, ast.ImportFrom) and node.module:
                    top = node.module.split(".")[0]
                    self.assertNotIn(top, FORBIDDEN_IMPORTS, f"{py_file.name}: forbidden import from {node.module}")


class TestCatalogGraphAndValidator(unittest.TestCase):
    def test_lenient_json_handles_trailing_commas_and_preserves_strings(self) -> None:
        raw = '{\n  "msg": "a, ] b, }",\n  "items": [1, 2,],\n}\n'
        parsed = cat_mod.parse_lenient_json(raw)
        self.assertEqual(parsed, {"msg": "a, ] b, }", "items": [1, 2]})

    def test_fallback_catalog_and_variadic_ports(self) -> None:
        cat = cat_mod.Catalog(use_installed=False)
        self.assertEqual(cat.source, "fallback")
        for name in ("fill_to_random_color2", "fill_to_random_grey2"):
            self.assertIsNotNone(cat.inspect(name))
        blend2 = cat.inspect("blend2")
        assert blend2 is not None
        self.assertEqual([p.name for p in blend2.expand_inputs(1)], ["b", "l1", "a1"])
        self.assertEqual([p.name for p in blend2.expand_inputs(2)], ["b", "l1", "a1", "l2", "a2"])

    def test_installed_catalog_and_all_examples_validate_zero_errors(self) -> None:
        _bin, mm_dir = cat_mod.locate_material_maker()
        if mm_dir is None:
            self.skipTest("Material Maker not installed")
        cat = cat_mod.Catalog(data_dir=mm_dir)
        self.assertEqual(cat.source, "installed")
        self.assertGreaterEqual(len(cat.nodes), 350)
        self.assertEqual(cat.parse_errors, {}, f".mmg parse errors: {cat.parse_errors}")

        # Graph-type node must expose ios ports and remote parameters.
        nm2 = cat.inspect("normal_map2")
        assert nm2 is not None
        self.assertEqual(nm2.kind, "graph")
        self.assertEqual(len(nm2.inputs), 1)
        self.assertEqual(nm2.outputs[0].type, "rgb")

        # Direct, sibling-linked, and recursively linked controls in MM 1.8.
        for node, param, expected in (
            ("bricks2", "pattern", "enum"), ("mesh_triplanar", "param0", "float"),
            ("normal_map2", "size", "size"), ("occlusion2", "param0", "size"),
        ):
            with self.subTest(node=node):
                self.assertEqual(cat.nodes[node].param_map()[param].type, expected)

        unlit = {"nodes": [{"name": "Unlit", "type": "material_unlit"}]}
        graph_mod.add_node(unlit, "uniform", "u", catalog=cat)
        edge, = graph_mod.wire_pbr(unlit, {"albedo": "u"}, cat)
        self.assertEqual(cat.nodes["material_unlit"].inputs[edge["to_port"]].name, "color_tex")

        examples_dir = mm_dir / "examples"
        if examples_dir.is_dir():
            for ptex in sorted(examples_dir.glob("*.ptex")):
                with self.subTest(example=ptex.name):
                    res = val_mod.validate_ptex(graph_mod.load_ptex(ptex), cat)
                    self.assertEqual(res["errors"], [], f"{ptex.name}: {res['errors']}")

    def test_starter_recipes_all_validate_cleanly(self) -> None:
        for installed in (False, True):
            cat = cat_mod.Catalog(use_installed=installed)
            with self.subTest(catalog=cat.source):
                self._check_starters(cat)

    def _check_starters(self, cat: cat_mod.Catalog) -> None:
        recipes = pool_mod.list_recipes(project_pool=pool_mod.SUITE_POOL_DIR)
        self.assertGreaterEqual(len(recipes), 56)
        for rec in recipes:
            with self.subTest(recipe=rec["id"]):
                doc = graph_mod.load_ptex(rec["ptex_path"])
                res = val_mod.validate_ptex(doc, cat)
                # Notes include HEIGHT_DOMINATED_BY_NOISE and DEAD_BRANCH.
                self.assertEqual((res["verdict"], res["errors"], res["notes"]), ("SHIP", [], []))
                self.assertTrue(rec["tweakable_params"])
                for tweak in rec["tweakable_params"]:
                    name, param = tweak.split(".", 1)
                    node = graph_mod.get_node(doc, name)
                    types = graph_mod.parameter_types(
                        graph_mod.node_definition(node, cat), node.get("generic_size"), cat)
                    self.assertIn(param, types, tweak)
                    self.assertIn(param, node["parameters"], tweak)

    def test_all_starter_recipes_invert_height_into_depth(self) -> None:
        """depth_tex is white=deep, so every white=raised height needs exactly one invert."""
        index = json.loads((pool_mod.SUITE_POOL_DIR / "pool.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(index["recipes"]), 56)
        checked = 0
        for rec in index["recipes"]:
            with self.subTest(recipe=rec["id"]):
                doc = graph_mod.load_ptex(pool_mod.SUITE_POOL_DIR / rec["file"])
                types = {node["name"]: node["type"] for node in doc["nodes"]}
                material, = (name for name, kind in types.items() if kind == "material")

                def sources(name: str, port: int) -> list[str]:
                    return [c["from"] for c in doc["connections"] if (c["to"], c["to_port"]) == (name, port)]

                if not sources(material, 6) and not sources(material, 4) and sources(material, 3):
                    continue  # A flat emissive material, such as a screen, has no height.
                depth, = sources(material, 6)
                self.assertEqual(types[depth], "invert", f"{depth!r} feeds depth_tex without inverting the height")
                height, = sources(depth, 0)
                normal, = sources(material, 4)
                self.assertEqual([height], sources(normal, 0), "depth and normal maps must share one height source")
                checked += 1
        self.assertGreaterEqual(checked, 55)

    def test_validator_mutants_fail_with_exact_code(self) -> None:
        cat = cat_mod.Catalog(use_installed=False)

        def base() -> dict:
            d = graph_mod.create_empty("base", size=8)
            graph_mod.add_node(d, "uniform", "u", {"color": "#884422"}, catalog=cat)
            graph_mod.wire_pbr(d, {"albedo": "u"}, cat)
            return d

        # 1. Missing material node
        d = base()
        graph_mod.remove_node(d, "Material")
        res = val_mod.validate_ptex(d, cat)
        self.assertEqual(res["verdict"], "NO_SHIP")
        self.assertTrue(any(f["code"] == "MISSING_MATERIAL_NODE" for f in res["findings"]))

        # 2. Unknown node type
        d = base()
        graph_mod.add_node(d, "no_such_node_xyz", "bad", catalog=cat)
        res = val_mod.validate_ptex(d, cat)
        self.assertEqual(res["verdict"], "NO_SHIP")
        self.assertTrue(any(f["code"] == "UNKNOWN_NODE_TYPE" for f in res["findings"]))

        # 3. Port out of range
        d = base()
        d["connections"].append({"from": "u", "from_port": 3, "to": "Material", "to_port": 0})
        res = val_mod.validate_ptex(d, cat)
        self.assertEqual(res["verdict"], "NO_SHIP")
        self.assertTrue(any(f["code"] == "PORT_OUT_OF_RANGE" for f in res["findings"]))

        # 4. Incompatible sdf2d -> rgb
        d = base()
        graph_mod.add_node(d, "sdcircle", "c", catalog=cat)
        graph_mod.connect(d, "c", 0, "Material", 0)
        res = val_mod.validate_ptex(d, cat)
        self.assertEqual(res["verdict"], "NO_SHIP")
        self.assertTrue(any(f["code"] == "INCOMPATIBLE_PORT_TYPE" for f in res["findings"]))

        # 5. Incompatible fill -> f
        d = base()
        graph_mod.add_node(d, "bricks3", "b", catalog=cat)
        graph_mod.connect(d, "b", 1, "Material", 2)
        res = val_mod.validate_ptex(d, cat)
        self.assertEqual(res["verdict"], "NO_SHIP")
        self.assertTrue(any(f["code"] == "INCOMPATIBLE_PORT_TYPE" for f in res["findings"]))

        # 6. Cycle A -> B -> A
        d = base()
        graph_mod.add_node(d, "math", "a", catalog=cat)
        graph_mod.add_node(d, "math", "b", catalog=cat)
        graph_mod.connect(d, "a", 0, "b", 0)
        graph_mod.connect(d, "b", 0, "a", 0)
        res = val_mod.validate_ptex(d, cat)
        self.assertEqual(res["verdict"], "NO_SHIP")
        self.assertTrue(any(f["code"] == "GRAPH_CYCLE" for f in res["findings"]))

        # 7. Duplicate node name
        d = base()
        d["nodes"].append({"name": "u", "type": "uniform", "parameters": {}})
        res = val_mod.validate_ptex(d, cat)
        self.assertEqual(res["verdict"], "NO_SHIP")
        self.assertTrue(any(f["code"] == "DUPLICATE_NODE_NAME" for f in res["findings"]))

        # 8. Forbidden remote website: reference
        d = base()
        d["label"] = "website:1234"
        res = val_mod.validate_ptex(d, cat)
        self.assertEqual(res["verdict"], "NO_SHIP")
        self.assertTrue(any(f["code"] == "FORBIDDEN_NETWORK_REF" for f in res["findings"]))


def _variadic_shader() -> dict:
    return {
        "type": "shader", "name": "s", "generic_size": 2,
        "shader_model": {
            "inputs": [{"name": "in#", "type": "f"}],
            "outputs": [{"type": "f", "f": "$v#"}],
            "parameters": [{"name": "v#", "type": "float", "default": 0.5}],
        },
        "parameters": {"v1": 0.1, "v2": 0.9},
    }


class TestGraphSchema(TempCase):
    def assert_error(self, doc: dict, code: str, obj: str) -> None:
        result = val_mod.validate_ptex(doc, self.cat)
        self.assertEqual(result["verdict"], "NO_SHIP", result)
        errors = [(f["code"], f["object"]) for f in result["findings"] if f["severity"] == "error"]
        self.assertEqual(errors, [(code, obj)], result)

    def test_bad_mmg_isolated_and_linked_size_resolved_across_files(self) -> None:
        nodes = self.root / "nodes"
        nodes.mkdir()
        bad = {"shader_model": {"outputs": [None]}}
        with self.assertRaisesRegex(ValueError, "outputs"):
            cat_mod.parse_mmg_data("bad", bad)
        graph = {"type": "graph", "nodes": [
            {"name": "child", "type": "source"},
            {"name": "gen_parameters", "widgets": [{
                "type": "linked_control", "name": "resolution",
                "linked_widgets": [{"node": "child", "widget": "size"}],
            }], "parameters": {"resolution": 8}},
        ]}
        source = {"shader_model": {"parameters": [{"name": "size", "type": "size"}]}}
        for name, data in (("bad", bad), ("graph_a", graph), ("source", source)):
            (nodes / f"{name}.mmg").write_text(json.dumps(data))
        cat = cat_mod.Catalog(data_dir=self.root)
        self.assertEqual(set(cat.parse_errors), {"bad"})
        self.assertIsNone(cat.inspect("bad"))
        self.assertEqual(cat.nodes["graph_a"].param_map()["resolution"].type, "size")

    def test_bad_enum_values_isolated_from_catalog_and_cli_inspect(self) -> None:
        nodes = self.root / "nodes"
        nodes.mkdir()
        for name, values in (("null_item", [None]), ("text", "bad"), ("good", [{"name": "A", "value": "a"}])):
            param = {"name": "mode", "type": "enum", "values": values}
            (nodes / f"{name}.mmg").write_text(json.dumps({"shader_model": {"parameters": [param]}}))
        cat = cat_mod.Catalog(data_dir=self.root)
        self.assertEqual(cat.parse_errors, {"null_item": "values[0] must be an object", "text": "values must be a list"})
        self.assertEqual([p["values"] for nd in cat.nodes.values() for p in nd.to_dict()["parameters"]], [["A"]])

        # A binary beside the nodes folder makes the CLI load this catalog.
        mm_bin = self.root / "material-maker"
        mm_bin.touch()
        with patch.dict(os.environ, {"MATERIAL_MAKER_BIN": str(mm_bin)}):
            for name, code in (("good", EXIT_SHIP), ("null_item", EXIT_ERROR), ("text", EXIT_ERROR)):
                with self.subTest(name=name):
                    proc = _run_cli("catalog", "inspect", name, "--json")
                    self.assertEqual(proc.returncode, code, proc.stderr)
                    self.assertNotIn("Traceback", proc.stderr)
                    if code == EXIT_ERROR:
                        self.assertIn(f"unknown node type '{name}'", proc.stderr)

    def test_variadic_outputs_defaults_and_exact_inline_port_bounds(self) -> None:
        shader = _variadic_shader()
        definition = cat_mod.parse_mmg_data("shader", shader)
        self.assertEqual([p.name for p in definition.expand_outputs()], ["out0_1", "out0_2"])
        defaults = {k: p.default for k, p in definition.param_map(3).items()}
        self.assertEqual(defaults, {"v1": 0.1, "v2": 0.9, "v3": 0.5})
        doc = graph_mod.create_empty()
        doc["nodes"].append(shader)
        graph_mod.add_node(doc, "math", "a", catalog=self.cat)
        incoming = graph_mod.connect(doc, "a", 0, "s", 1)
        outgoing = graph_mod.connect(doc, "s", 1, "Material", 2)
        self.assertEqual(val_mod.validate_ptex(doc, self.cat)["errors"], [])
        incoming["to_port"] = 2
        self.assert_error(doc, "PORT_OUT_OF_RANGE", "a:0->s:2")
        incoming["to_port"] = 1
        outgoing["from_port"] = 2
        self.assert_error(doc, "PORT_OUT_OF_RANGE", "s:2->Material:2")

    def test_generic_size_bounded_before_expansion(self) -> None:
        definition = cat_mod.parse_mmg_data("shader", _variadic_shader())
        self.assertEqual(len(definition.expand_outputs(64)), 64)
        for size in (65, True):
            with self.subTest(size=size):
                shader = dict(_variadic_shader(), generic_size=size)
                with self.assertRaisesRegex(ValueError, "generic_size"):
                    cat_mod.parse_mmg_data("shader", shader)
                for expand in (definition.param_map, definition.expand_inputs, definition.expand_outputs):
                    with self.assertRaisesRegex(ValueError, "generic_size"):
                        expand(size)
                doc = graph_mod.create_empty()
                doc["nodes"].append(shader)
                self.assert_error(doc, "INVALID_SCHEMA", "s")
                self.assert_error(dict(graph_mod.create_empty(), generic_size=size), "INVALID_SCHEMA", "<root>")

    def test_export_payloads_forbidden_at_any_depth(self) -> None:
        for path in ("Material", "s", "g/s"):
            with self.subTest(path=path):
                doc = graph_mod.create_empty()
                if path == "Material":
                    node = doc["nodes"][0]
                else:
                    node = _variadic_shader()
                    graph = {"type": "graph", "name": "g", "nodes": [node], "connections": []}
                    doc["nodes"].append(graph if path == "g/s" else node)
                node.setdefault("shader_model", {})["exports"] = {"custom": {}}
                self.assert_error(doc, "EMBEDDED_EXPORT_FORBIDDEN", path)

    def test_nested_graph_scopes_unknown_node(self) -> None:
        doc = graph_mod.create_empty()
        doc["nodes"].append({"name": "g", "type": "graph", "connections": [],
                             "nodes": [{"type": "no_such_node", "name": "a"}]})
        self.assert_error(doc, "UNKNOWN_NODE_TYPE", "g/a")

    def test_per_material_albedo_and_duplicate_input(self) -> None:
        doc = graph_mod.create_empty()
        graph_mod.add_node(doc, "material", "Other")
        for name in ("a", "b"):
            graph_mod.add_node(doc, "uniform", name, catalog=self.cat)
        edge = graph_mod.connect(doc, "a", 0, "Material", 0)
        result = val_mod.validate_ptex(doc, self.cat)
        self.assertEqual(result["errors"], [])
        self.assertEqual([f["object"] for f in result["findings"] if f["code"] == "UNWIRED_ALBEDO"], ["Other"])
        # connect() normally replaces the old link, so mutate the serialized graph directly.
        doc["connections"].append({**edge, "from": "b"})
        self.assert_error(doc, "DUPLICATE_PORT_CONNECTION", "b:0->Material:0")

    def test_cycles_exclude_downstream_material_and_include_self_loops(self) -> None:
        doc = graph_mod.create_empty()
        for name in ("a", "b"):
            graph_mod.add_node(doc, "math", name, catalog=self.cat)
        graph_mod.connect(doc, "a", 0, "b", 0)
        graph_mod.connect(doc, "b", 0, "a", 0)
        graph_mod.connect(doc, "b", 0, "Material", 2)
        self.assert_error(doc, "GRAPH_CYCLE", "a,b")
        graph_mod.connect(doc, "a", 0, "a", 0)
        self.assert_error(doc, "GRAPH_CYCLE", "a")

    def test_unknown_override_rejected_by_authoring_and_validation(self) -> None:
        doc = graph_mod.create_empty()
        with self.assertRaisesRegex(ValueError, "Material.roughnes"):
            graph_mod.set_param(doc, "Material", "roughnes", 0.1, self.cat)
        with self.assertRaisesRegex(ValueError, "Material.roughnes"):
            graph_mod.apply_overrides(doc, ["Material.roughnes=0.1"], self.cat)
        self.assertNotIn("roughnes", doc["nodes"][0]["parameters"])
        doc["nodes"][0]["parameters"]["roughnes"] = 0.1
        self.assert_error(doc, "UNKNOWN_PARAM", "Material.parameters.roughnes")

    def test_invalid_typed_values_rejected_on_write_and_read(self) -> None:
        for name, key, value in (
            ("Material", "roughness", []), ("Material", "size", 127.9),
            # Truncating or rounding these would give a valid size.
            ("Material", "size", 10.5), ("Material", "size", "1024.5"),
            ("Material", "size", "127.99999999999999999999"),
            ("Material", "albedo_color", {"r": "NaN", "g": 0, "b": 1}),
            ("ramp", "gradient", {"points": [None]}),
        ):
            with self.subTest(key=key, value=value):
                doc = graph_mod.create_empty()
                graph_mod.add_node(doc, "colorize", "ramp", catalog=self.cat)
                with self.assertRaises(ValueError):
                    graph_mod.set_param(doc, name, key, value, self.cat)
                graph_mod.get_node(doc, name)["parameters"][key] = value
                self.assert_error(doc, "INVALID_PARAM_VALUE", f"{name}.parameters.{key}")

    def test_stored_pixel_size_rejected_but_cli_shorthand_converts(self) -> None:
        doc = graph_mod.create_empty()
        graph_mod.add_node(doc, "normal_map2", "n", catalog=self.cat)
        self.assertEqual(graph_mod.set_param(doc, "n", "size", 1024, self.cat), 10)
        params = graph_mod.get_node(doc, "n")["parameters"]
        self.assertEqual(params["size"], 10)
        # Godot writes every JSON number as a float.
        params["size"] = 10.0
        self.assertEqual(val_mod.validate_ptex(doc, self.cat)["errors"], [])
        params["size"] = 1024
        self.assert_error(doc, "INVALID_PARAM_VALUE", "n.parameters.size")

    def test_wiring_metallic_promotes_only_zero_scalar(self) -> None:
        doc = graph_mod.create_empty()
        params = doc["nodes"][0]["parameters"]
        graph_mod.add_node(doc, "uniform", "u", catalog=self.cat)

        def zero_notes() -> list[str]:
            findings = val_mod.validate_ptex(doc, self.cat)["findings"]
            return [f["object"] for f in findings if f["code"] == "ZERO_METALLIC_SCALAR_WITH_TEX"]

        self.assertEqual(params["metallic"], 0.0)
        self.assertEqual(zero_notes(), [], "an unwired zero scalar is a normal dielectric")
        graph_mod.wire_pbr(doc, {"metallic": "u"}, self.cat)
        self.assertEqual(params["metallic"], 1.0)
        self.assertEqual(zero_notes(), [])
        params["metallic"] = 0.0
        self.assertEqual(zero_notes(), ["Material"])
        del params["metallic"]
        self.assertEqual(zero_notes(), [], "a missing scalar leaves the wired texture intact")
        params["metallic"] = 0.3
        graph_mod.wire_pbr(doc, {"metallic": "u"}, self.cat)
        self.assertEqual(params["metallic"], 0.3)

    def test_height_wiring_owns_one_invert_node(self) -> None:
        doc = graph_mod.create_empty()
        graph_mod.add_node(doc, "uniform", "u", catalog=self.cat)
        direct = {"from": "u", "from_port": 0, "to": "Material", "to_port": 6}
        to_helper = {"from": "u", "from_port": 0, "to": "height_to_depth", "to_port": 0}
        for _ in range(2):  # Rewiring must not stack inverts.
            graph_mod.wire_pbr(doc, {"height": "u"}, self.cat)
            self.assertEqual(graph_mod.get_node(doc, "height_to_depth")["type"], "invert")
            self.assertCountEqual(doc["connections"], [to_helper, {**direct, "from": "height_to_depth"}])
        graph_mod.wire_pbr(doc, {"depth": "u"}, self.cat)
        self.assertEqual([n["name"] for n in doc["nodes"]], ["Material", "u"])
        self.assertEqual(doc["connections"], [direct])

    def test_nan_never_serialized(self) -> None:
        doc = graph_mod.create_empty()
        doc["nodes"][0]["parameters"]["roughness"] = float("nan")
        dest = self.root / "bad.ptex"
        with self.assertRaises(ValueError):
            graph_mod.save_ptex(doc, dest)
        self.assertFalse(dest.exists())

    def test_unlit_channels_use_variant_catalog_ports(self) -> None:
        doc = graph_mod.create_empty()
        doc["nodes"] = [{"name": "Unlit", "type": "material_unlit"}]
        graph_mod.add_node(doc, "uniform", "u", catalog=self.cat)
        # Put color second so a hardcoded static-material port cannot pass.
        self.cat.nodes["material_unlit"] = cat_mod.parse_mmg_data("material_unlit", {
            "shader_model": {"inputs": [{"name": "mask_tex"}, {"name": "color_tex"}]},
        })
        for channel in ("metallic", "roughness"):
            with self.assertRaisesRegex(ValueError, "Unsupported PBR channel"):
                graph_mod.wire_pbr(doc, {channel: "u"}, self.cat)
        for channel in ("albedo", "color_tex"):
            edge, = graph_mod.wire_pbr(doc, {channel: "u"}, self.cat)
            self.assertEqual((edge["to"], edge["to_port"]), ("Unlit", 1))

    def test_unlit_validates_with_note_but_cannot_bake_static_orm(self) -> None:
        doc = graph_mod.create_empty()
        doc["nodes"] = [{"name": "Unlit", "type": "material_unlit"}]
        result = val_mod.validate_ptex(doc, self.cat)
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["verdict"], "SHIP_WITH_NOTES")
        self.assertIn("NON_STATIC_ORM_MATERIAL [Unlit]", result["notes"][0])
        src = graph_mod.save_ptex(doc, self.root / "unlit.ptex")
        with patch.object(export_mod, "run_export") as backend:
            report = export_mod.bake_material(src, self.root / "out")
        backend.assert_not_called()
        self.assertEqual(report["verdict"], "NO_SHIP")
        self.assertIn("UNSUPPORTED_MATERIAL_VARIANT [Unlit]", report["errors"][0])


    def test_mid_metallic_note_tracked_per_material(self) -> None:
        doc = graph_mod.create_empty()
        doc["nodes"][0]["name"] = "Material1"
        graph_mod.add_node(doc, "material", "Material2")
        graph_mod.add_node(doc, "uniform", "u", catalog=self.cat)
        graph_mod.connect(doc, "u", 0, "Material1", 1)
        for name in ("Material1", "Material2"):
            graph_mod.set_param(doc, name, "metallic", 0.5, self.cat)
        findings = val_mod.validate_ptex(doc, self.cat)["findings"]
        self.assertEqual([f["object"] for f in findings if f["code"] == "MID_METALLIC_SCALAR"], ["Material2"])

    def test_hidden_subgraphs_and_non_graph_roots_rejected(self) -> None:
        for hidden in ({"nodes": [{"name": "s", "type": "shader", "generic_size": 1000000000}]},
                       {"nodes": []}, {"connections": []}):
            with self.subTest(hidden=hidden):
                doc = graph_mod.create_empty()
                doc["nodes"].append({"name": "h", "type": "uniform", **hidden})
                self.assert_error(doc, "INVALID_SCHEMA", "h")
        doc = graph_mod.create_empty()
        doc["type"] = "uniform"
        self.assert_error(doc, "INVALID_SCHEMA", "<root>")
        del doc["type"]
        self.assert_error(doc, "INVALID_SCHEMA", "<root>")

    def test_inline_graph_ports_bounded_inside_and_outside(self) -> None:
        def build() -> tuple[dict, dict, dict, dict]:
            doc = graph_mod.create_empty()
            graph_mod.add_node(doc, "uniform", "u", catalog=self.cat)
            inner = {"from": "gen_inputs", "from_port": 0, "to": "gen_outputs", "to_port": 0}
            doc["nodes"].append({"name": "g", "type": "graph", "connections": [inner], "nodes": [
                {"name": name, "type": "ios", "ports": [{"name": "p", "type": "rgb"}]}
                for name in ("gen_inputs", "gen_outputs")
            ]})
            return doc, inner, graph_mod.connect(doc, "u", 0, "g", 0), graph_mod.connect(doc, "g", 0, "Material", 0)

        doc, *_ = build()
        self.assertEqual(val_mod.validate_ptex(doc, self.cat)["verdict"], "SHIP")
        for port in (1, 2):
            for index, key, label in (
                (1, "from_port", f"g/gen_inputs:{port}->gen_outputs:0"),
                (1, "to_port", f"g/gen_inputs:0->gen_outputs:{port}"),
                (2, "to_port", f"u:0->g:{port}"),
                (3, "from_port", f"g:{port}->Material:0"),
            ):
                with self.subTest(edge=label):
                    built = build()
                    built[index][key] = port
                    self.assert_error(built[0], "PORT_OUT_OF_RANGE", label)
        for index, name in enumerate(("gen_inputs", "gen_outputs")):
            with self.subTest(ports=name):
                doc, *_ = build()
                doc["nodes"][-1]["nodes"][index]["ports"] = {"0": "rgb"}
                self.assert_error(doc, "INVALID_SCHEMA", f"g/{name}")


class TestCatalogDiscovery(TempCase):
    """Discovery data from #29, on the fallback, a small on-disk library, and the installed catalog if present."""

    def setUp(self) -> None:
        super().setUp()

        def shader(shortdesc: str, params: list[dict], **extra) -> dict:
            return {"shader_model": {"shortdesc": shortdesc, "outputs": [{"type": "f"}], "parameters": params}, **extra}

        def graph(widget: dict, child: dict) -> dict:
            return {"type": "graph", "nodes": [
                child, {"name": "gen_parameters", "type": "remote", "widgets": [widget], "parameters": {}}]}

        mode = {"name": "mode", "type": "enum", "values": [{"name": n, "value": n} for n in ("Min", "Blur", "Max")]}
        nodes = {
            "mode_source": shader("Mode source", [mode]),
            # The labels live two links away, in a definition stored in another file.
            "mode_graph": graph({"type": "linked_control", "name": "param0",
                                 "linked_widgets": [{"node": "src", "widget": "mode"}]},
                                {"name": "src", "type": "mode_source"}),
            "multi_warp2": graph({"type": "linked_control", "name": "param3",
                                  "linked_widgets": [{"node": "inner", "widget": "param0"}]},
                                 {"name": "inner", "type": "mode_graph"}),
            "dirt": graph({"type": "config_control", "name": "param0",
                           "configurations": {"Dirt 2": [], "Dirt 3": [], "Dirt 1": []}},
                          {"name": "src", "type": "mode_source"}),
            "warp": shader("Warp", [{"name": "amount", "type": "float", "default": 0},
                                    {"name": "eps", "type": "float", "default": 0}],
                           parameters={"amount": 0.1, "eps": 0.1}),
            "bricks_uneven3_2": shader("Uneven bricks 2", []),
            **{name: shader(name, []) for name in (
                "multi_warp", "fill_to_uv", "fill_to_uv2", "blend", "blend2", "custom_uv", "custom_uv2",
                "fill_to_random_color", "fill_to_random_color2", "fill_to_random_color3")},
        }
        offered = ("multi_warp2", "dirt", "warp", "fill_to_uv2", "blend2", "custom_uv2", "bricks_uneven3_2",
                   "buffer", "iterate_buffer", "fill_to_random_color3")
        for folder in ("nodes", "library"):
            (self.root / "mm" / folder).mkdir(parents=True)
        for name, data in nodes.items():
            (self.root / "mm/nodes" / f"{name}.mmg").write_text(json.dumps(data))
        (self.root / "mm/library/base.json").write_text(json.dumps(
            {"lib": [{"type": name, "tree_item": f"Filter/{name}"} for name in offered]}))
        self.library = cat_mod.Catalog(data_dir=self.root / "mm")
        self.assertEqual((self.library.source, self.library.parse_errors), ("installed", {}))
        self.catalogs = {"fallback": self.cat, "library": self.library}
        if cat_mod.locate_material_maker()[1] is not None:
            self.catalogs["installed"] = cat_mod.Catalog()

    def test_engine_buffers_are_searchable_with_their_interface(self) -> None:
        for source, cat in self.catalogs.items():
            with self.subTest(catalog=source):
                self.assertEqual([nd.node_type for nd in cat.search("buffer")][:2], ["buffer", "iterate_buffer"])
                for name, inputs, outputs, param in (("buffer", ["in"], 1, "size"),
                                                     ("iterate_buffer", ["in", "loop_in"], 2, "iterations")):
                    node = cat.inspect(name)
                    self.assertIsNotNone(node, name)
                    self.assertEqual([p.name for p in node.inputs], inputs)
                    self.assertEqual(len(node.outputs), outputs)
                    self.assertIn(param, node.param_map())
                    self.assertFalse(node.legacy)

    def test_added_buffer_uses_the_format_that_honours_its_parameters(self) -> None:
        for source, cat in self.catalogs.items():
            with self.subTest(catalog=source):
                nearest = graph_mod.add_node({}, "buffer", params={"filter": False}, catalog=cat)
                self.assertEqual((nearest.get("version"), nearest["parameters"]["filter"]), (2, False))
                self.assertNotIn("version", graph_mod.add_node({}, "buffer", params={"lod": 2}, catalog=cat))

    def test_graph_nodes_expose_linked_enum_labels(self) -> None:
        for source, cat in self.catalogs.items():
            for name, param, labels in (("multi_warp2", "param3", ["Min", "Blur", "Max"]),
                                        ("dirt", "param0", ["Dirt 1", "Dirt 2", "Dirt 3"])):
                with self.subTest(catalog=source, node=name):
                    params = {p["name"]: p for p in cat.inspect(name).to_dict()["parameters"]}
                    self.assertEqual(params[param]["values"], labels)

    def test_legacy_nodes_point_to_their_successor(self) -> None:
        pairs = {"multi_warp": "multi_warp2", "fill_to_uv": "fill_to_uv2"}
        for source, cat in self.catalogs.items():
            with self.subTest(catalog=source):
                # The offline fallback only carries the first legacy node.
                old = {name: cat.inspect(name) for name in pairs if source != "fallback" or name == "multi_warp"}
                self.assertEqual({name: (nd.legacy, nd.superseded_by) for name, nd in old.items()},
                                 {name: (True, pairs[name]) for name in old})
                for name in ("blend", *pairs.values()):
                    current = cat.inspect(name).to_dict()
                    self.assertEqual((current["legacy"], current["superseded_by"]), (False, None), name)

    def test_successors_are_never_legacy_themselves(self) -> None:
        for source, cat in self.catalogs.items():
            with self.subTest(catalog=source):
                chained = {name: nd.superseded_by for name, nd in cat.nodes.items()
                           if nd.superseded_by and cat.nodes[nd.superseded_by].legacy}
                self.assertEqual(chained, {})
                if source != "fallback":  # The compact offline schema has only fill_to_random_color2.
                    for name in ("fill_to_random_color", "fill_to_random_color2"):
                        self.assertEqual(cat.inspect(name).superseded_by, "fill_to_random_color3", name)

    def test_suggest_ranks_the_current_node_first(self) -> None:
        for source, cat in self.catalogs.items():
            for query, expected in (("customuv", "custom_uv2"), ("Uneven Bricks 2", "bricks_uneven3_2")):
                with self.subTest(catalog=source, query=query):
                    self.assertEqual(cat.suggest(query)[:1], [expected])
            self.assertEqual(cat.suggest(" _ "), [])

    def test_cli_inspect_failure_suggests_a_node(self) -> None:
        proc = _run_cli("catalog", "inspect", "customuv", "--json")
        self.assertEqual((proc.returncode, proc.stdout), (EXIT_ERROR, ""))
        error = json.loads(proc.stderr)
        self.assertIn("customuv", error["error"])
        self.assertIn("custom_uv2", error["suggestions"])
        code, hits, _ = self._main("catalog", "search", "iterate_buffer")
        self.assertEqual((code, hits[0]["type"], hits[0]["legacy"]), (EXIT_SHIP, "iterate_buffer", False))

    def test_add_node_seeds_instance_defaults(self) -> None:
        for source, cat in self.catalogs.items():
            if source == "fallback":
                continue  # The compact offline schema records only the shader defaults.
            with self.subTest(catalog=source):
                doc = graph_mod.create_empty()
                params = graph_mod.add_node(doc, "warp", catalog=cat)["parameters"]
                self.assertGreater(params["amount"], 0)
                self.assertGreater(params["eps"], 0)
                chosen = graph_mod.add_node(doc, "warp", params={"amount": 0.4}, catalog=cat)["parameters"]
                self.assertEqual((chosen["amount"], chosen["eps"]), (0.4, params["eps"]))


class TestGraphAuthoring(TempCase):
    """Seeds, curves, named ports and batches from #31, plus their CLI commands from #33."""

    def _doc(self) -> dict:
        doc = graph_mod.create_empty()
        for name, kind in (("b", "bricks3"), ("grey", "fill_to_random_grey2"), ("p", "perlin")):
            graph_mod.add_node(doc, kind, name, catalog=self.cat)
        return doc

    def test_seed_is_stored_on_the_node(self) -> None:
        seed = 1311768467
        doc = self._doc()
        self.assertEqual(graph_mod.add_node(doc, "perlin", "s", catalog=self.cat, seed=seed)["seed_int"], seed)
        before = json.dumps(doc)
        for bad in (-1, True, 1.5):
            with self.subTest(seed=bad):
                with self.assertRaisesRegex(ValueError, "seed|integer|number"):
                    graph_mod.add_node(doc, "perlin", catalog=self.cat, seed=bad)
                with self.assertRaisesRegex(ValueError, "seed|integer|number"):
                    graph_mod.set_param(doc, "p", "seed", bad, self.cat)
                self.assertEqual(json.dumps(doc), before)
        self.assertEqual(graph_mod.set_param(doc, "p", "seed", seed, self.cat), seed)
        node = graph_mod.get_node(doc, "p")
        self.assertEqual(node["seed_int"], seed)
        self.assertNotIn("seed", node["parameters"])

        ptex = graph_mod.save_ptex(doc, self.root / "seed.ptex")
        self.assertEqual(self._main("graph", "add-node", str(ptex), "perlin", "--name", "c", "--seed", str(seed))[0], 0)
        self.assertEqual(self._main("graph", "set", str(ptex), "b.seed=7")[0], 0)
        saved = graph_mod.load_ptex(ptex)
        self.assertEqual([graph_mod.get_node(saved, n)["seed_int"] for n in ("c", "b")], [seed, 7])
        before = ptex.read_bytes()
        for args in (("add-node", str(ptex), "perlin", "--seed", "-1"), ("set", str(ptex), "b.seed=-1")):
            self.assertEqual(self._main("graph", *args)[0], EXIT_ERROR)
            self.assertEqual(ptex.read_bytes(), before)

    def test_curve_presets_have_the_named_shape(self) -> None:
        def sample(curve: dict, x: float) -> float:
            """Evaluate like Material Maker: each segment is a cubic Bezier with these end slopes."""
            points = curve["points"]
            left, right = next((a, b) for a, b in zip(points, points[1:]) if a["x"] <= x <= b["x"])
            width = right["x"] - left["x"]
            t = (x - left["x"]) / width
            inner = left["y"] + width * left["rs"] / 3, right["y"] - width * right["ls"] / 3
            return ((1 - t) ** 3 * left["y"] + 3 * (1 - t) ** 2 * t * inner[0]
                    + 3 * (1 - t) * t ** 2 * inner[1] + t ** 3 * right["y"])

        for preset, expected in (("linear", (0.25, 0.5, 0.75)), ("ease_in", (0.0625, 0.25, 0.5625)),
                                 ("ease_out", (0.4375, 0.75, 0.9375)), ("ease_in_out", (0.15625, 0.5, 0.84375)),
                                 ("step", (0.0, 0.5, 1.0))):
            with self.subTest(preset=preset):
                doc = self._doc()
                graph_mod.add_node(doc, "tonality", "t", catalog=self.cat)
                graph_mod.connect(doc, "p", 0, "t", 0, self.cat)
                graph_mod.connect(doc, "t", 0, "Material", 2, self.cat)
                curve = graph_mod.set_param(doc, "t", "curve", preset, self.cat)
                self.assertEqual(graph_mod.get_node(doc, "t")["parameters"]["curve"], curve)
                self.assertEqual(curve["type"], "Curve")
                xs = [point["x"] for point in curve["points"]]
                self.assertEqual((xs[0], xs[-1], xs), (0, 1, sorted(set(xs))))
                for x, y in zip((0.25, 0.5, 0.75), expected):
                    self.assertAlmostEqual(sample(curve, x), y)
                self.assertEqual(val_mod.validate_ptex(doc, self.cat)["errors"], [])
        with self.assertRaisesRegex(ValueError, "ease_in_out"):
            graph_mod.parse_curve("bouncy")

    def test_connect_resolves_names_and_rejects_bad_ends(self) -> None:
        doc = self._doc()
        edge = graph_mod.connect(doc, "b", "out1", "grey", "in", self.cat)
        self.assertEqual(edge, {"from": "b", "from_port": 1, "to": "grey", "to_port": 0})
        self.assertEqual(graph_mod.connect(doc, "grey", "0", "Material", "ROUGHNESS_TEX", self.cat)["to_port"], 2)
        graph_mod.add_node(doc, "blend2", "mix", catalog=self.cat, generic_size=2)
        self.assertEqual(graph_mod.connect(doc, "p", 0, "mix", "a2", self.cat)["to_port"], 4)
        # Port names that differ only by case: an exact match wins, anything else is ambiguous.
        doc["nodes"].append({"name": "s", "type": "shader", "shader_model": {
            "inputs": [{"name": "Ab", "type": "f"}, {"name": "aB", "type": "f"}], "outputs": [{"type": "f"}]}})
        self.assertEqual(graph_mod.connect(doc, "p", 0, "s", "aB", self.cat)["to_port"], 1)
        before = json.dumps(doc)
        for ends, error in (
            (("p", 0, "s", "ab"), "Ambiguous input port 'ab'"),
            (("ghost", 0, "Material", 0), "Node not found: 'ghost'"),
            (("b", 0, "ghost", 0), "Node not found: 'ghost'"),
            (("b", "nope", "grey", 0), "Unknown output port 'nope'"),
            (("b", 0, "Material", "nope"), "Unknown input port 'nope'"),
            (("b", 3, "Material", 2), "Port out of range: output 3"),
            (("b", 0, "Material", 9), "Port out of range: input 9"),
            (("b", 0, "Material", "9"), "Port out of range: input 9"),
            (("b", -1, "Material", 2), "Port out of range: output -1"),
            (("b", True, "Material", 2), "Invalid output port True"),
        ):
            with self.subTest(ends=ends):
                with self.assertRaisesRegex(ValueError, error):
                    graph_mod.connect(doc, *ends, self.cat)
                self.assertEqual(json.dumps(doc), before)

    def test_cli_connect_and_disconnect_named_and_numeric_ports(self) -> None:
        ptex = graph_mod.save_ptex(self._doc(), self.root / "ports.ptex")
        edge = {"from": "b", "from_port": 1, "to": "grey", "to_port": 0}
        for src, dst, port, output in (("b:out1", "grey:in", "in", "out1"), ("b:1", "grey:0", "0", "1")):
            with self.subTest(src=src):
                self.assertEqual(self._main("graph", "connect", str(ptex), src, dst)[:2], (EXIT_SHIP, edge))
                self.assertEqual(graph_mod.load_ptex(ptex)["connections"], [edge])
                code, result, _ = self._main("graph", "disconnect", str(ptex), "grey", port,
                                             "--from-node", "b", "--from-port", output)
                self.assertEqual((code, result["removed"], result["to_port"]), (EXIT_SHIP, 1, 0))
                self.assertEqual(graph_mod.load_ptex(ptex)["connections"], [])
        before = ptex.read_bytes()
        for args, error in ((("connect", str(ptex), "b:nope", "grey"), "Unknown output port"),
                            (("connect", str(ptex), "b:9", "grey"), "Port out of range"),
                            (("connect", str(ptex), "ghost", "grey"), "Node not found"),
                            (("disconnect", str(ptex), "grey", "in"), "no matching connection")):
            with self.subTest(args=args[2:]):
                code, result, stderr = self._main("graph", *args)
                self.assertEqual((code, result), (EXIT_ERROR, None))
                self.assertIn(error, json.loads(stderr)["error"])
                self.assertEqual(ptex.read_bytes(), before)

    OPS = [
        {"op": "add_node", "type": "colorize", "name": "ramp"},
        {"op": "add_node", "type": "uniform", "name": "spare"},
        {"op": "set", "node": "p", "param": "scale_x", "value": 9},
        {"op": "connect", "from": "p", "from_port": "out0", "to": "ramp", "to_port": "input"},
        {"op": "connect", "from": "b", "from_port": 0, "to": "Material", "to_port": 2},
        {"op": "disconnect", "to": "Material", "to_port": "roughness_tex"},
        {"op": "wire_pbr", "mapping": {"albedo": "ramp"}},
        {"op": "remove_node", "name": "spare"},
        {"op": "layout"},
    ]

    def _assert_ops_applied(self, doc: dict, result: dict) -> None:
        self.assertEqual((result["applied"], result["counts"]["add_node"], result["counts"]["connect"]), (9, 2, 2))
        self.assertEqual({n["name"] for n in doc["nodes"]}, {"Material", "b", "grey", "p", "ramp"})
        self.assertEqual(graph_mod.get_node(doc, "p")["parameters"]["scale_x"], 9)
        self.assertEqual([(c["from"], c["to"], c["to_port"]) for c in doc["connections"]],
                         [("p", "ramp", 0), ("ramp", "Material", 0)])

    def test_apply_ops_runs_batches_and_rolls_back(self) -> None:
        doc = self._doc()
        self._assert_ops_applied(doc, graph_mod.apply_ops(doc, self.OPS, self.cat))
        before = json.dumps(doc)
        for bad, error in (
            ({"op": "add_node", "type": "perlin", "name": "p"}, "already used"),
            ({"op": "add_node", "type": "no_such_node"}, "unknown or forbidden"),
            ({"op": "add_node", "type": "export"}, "unknown or forbidden"),
            ({"op": "connect", "from": "p", "from_port": 7, "to": "Material", "to_port": 0}, "Port out of range"),
            ({"op": "set", "node": "ghost", "param": "x", "value": 1}, "Node not found"),
            ({"op": "set", "node": "p"}, "missing field"),
            ({"op": "explode"}, "unknown op"),
        ):
            with self.subTest(op=bad):
                # The first operation succeeds, so an unchanged graph proves the rollback.
                with self.assertRaisesRegex(ValueError, rf"ops\[1\].*{error}"):
                    graph_mod.apply_ops(doc, [{"op": "add_node", "type": "uniform", "name": "extra"}, bad], self.cat)
                self.assertEqual(json.dumps(doc), before)

    def test_cli_apply_is_all_or_nothing(self) -> None:
        ptex, spec = self.root / "batch.ptex", self.root / "ops.json"
        for payload, stdin in ((self.OPS, False), ({"ops": self.OPS}, False), (self.OPS, True)):
            with self.subTest(stdin=stdin, payload=type(payload).__name__):
                graph_mod.save_ptex(self._doc(), ptex)
                spec.write_text(json.dumps(payload))
                with patch.object(sys, "stdin", io.StringIO(spec.read_text())):
                    code, result, stderr = self._main("graph", "apply", str(ptex), "-" if stdin else str(spec))
                self.assertEqual(code, EXIT_SHIP, stderr)
                self._assert_ops_applied(graph_mod.load_ptex(ptex), result)
        before = ptex.read_bytes()
        spec.write_text(json.dumps([{"op": "remove_node", "name": "b"},
                                    {"op": "add_node", "type": "perlin", "name": "p"}]))
        code, result, stderr = self._main("graph", "apply", str(ptex), str(spec))
        self.assertEqual((code, result), (EXIT_ERROR, None))
        self.assertIn("already used", json.loads(stderr)["error"])
        self.assertEqual(ptex.read_bytes(), before)


class TestValidatorLints(TempCase):
    """Dead branches, buried height detail and unsupported expressions from #31."""

    def _findings(self, doc: dict, code: str) -> list[dict]:
        return [f for f in val_mod.validate_ptex(doc, self.cat)["findings"] if f["code"] == code]

    def test_connected_nodes_that_miss_the_material_are_dead(self) -> None:
        doc = graph_mod.create_empty()
        for name, kind in (("live", "perlin"), ("dead", "perlin"), ("ramp", "colorize"), ("alone", "perlin")):
            graph_mod.add_node(doc, kind, name, catalog=self.cat)
        graph_mod.connect(doc, "live", 0, "Material", 0)
        graph_mod.connect(doc, "dead", 0, "ramp", 0)
        result = val_mod.validate_ptex(doc, self.cat)
        self.assertEqual((result["verdict"], result["errors"]), ("SHIP_WITH_NOTES", []))
        self.assertEqual([(f["code"], f["object"]) for f in result["findings"]],
                         [("ORPHAN_NODE", "alone"), ("DEAD_BRANCH", "dead"), ("DEAD_BRANCH", "ramp")])
        graph_mod.connect(doc, "ramp", 0, "Material", 3)
        self.assertEqual(self._findings(doc, "DEAD_BRANCH"), [])

    def test_height_dominated_by_noise(self) -> None:
        def build(front: str = "bricks3", back: str = "perlin", amount: float = 0.2, blend_type: int = 0,
                  sink: str = "normal") -> dict:
            doc = graph_mod.create_empty()
            graph_mod.add_node(doc, front, "front", catalog=self.cat)
            graph_mod.add_node(doc, back, "back", catalog=self.cat)
            graph_mod.add_node(doc, "blend", "mix", {"amount": amount, "blend_type": blend_type}, catalog=self.cat)
            graph_mod.connect(doc, "front", 0, "mix", 0, self.cat)
            graph_mod.connect(doc, "back", 0, "mix", 1, self.cat)
            if sink == "normal":
                graph_mod.add_node(doc, "normal_map2", "n", catalog=self.cat)
                graph_mod.connect(doc, "mix", 0, "n", 0, self.cat)
                graph_mod.connect(doc, "n", 0, "Material", 4, self.cat)
            else:
                graph_mod.wire_pbr(doc, {sink: "mix"}, self.cat)
            return doc

        for case, flagged in (({}, True), ({"sink": "height"}, True), ({"front": "shape", "back": "fbm2"}, True),
                              ({"amount": 0.35}, False), ({"front": "perlin", "back": "bricks3"}, False),
                              ({"blend_type": 1}, False), ({"sink": "albedo"}, False)):
            with self.subTest(**case):
                notes = self._findings(build(**case), "HEIGHT_DOMINATED_BY_NOISE")
                self.assertEqual([(f["severity"], f["object"]) for f in notes], [("note", "mix")] if flagged else [])

    def test_expressions_refused_with_a_hint_except_animated_transforms(self) -> None:
        for kind, param, value in (("perlin", "scale_x", "$time"), ("japanese_glyphs2", "char", "$rnd(1,46)"),
                                   ("bricks3", "rows", "$rows"), ("bricks3", "pattern", "$time"),
                                   ("edge_detect", "size", "$size"), ("transform2", "rotate", "$rnd(1,46)")):
            with self.subTest(kind=kind, value=value):
                doc = graph_mod.create_empty()
                graph_mod.add_node(doc, kind, "x", catalog=self.cat)["parameters"][param] = value
                error, = (f for f in val_mod.validate_ptex(doc, self.cat)["findings"] if f["severity"] == "error")
                self.assertEqual((error["code"], error["object"]), ("UNSUPPORTED_EXPRESSION", f"x.parameters.{param}"))
                self.assertIn("replace it with a constant", error["detail"])
        for value in ("$time", "0.5*$time", "$ratio"):
            with self.subTest(value=value):
                doc = graph_mod.create_empty()
                graph_mod.add_node(doc, "transform2", "x", catalog=self.cat)["parameters"]["rotate"] = value
                self.assertEqual(val_mod.validate_ptex(doc, self.cat)["errors"], [])


class TestHostileGraphFiles(TempCase):
    def _add_recipe(self, src: Path) -> None:
        pool_mod.add_recipe("bad", src, pool_dir=self.root / "pool", title="Bad",
                            category="test", description="Local", catalog=self.cat)

    def test_export_nodes_refused_by_validator_pool_and_bake_before_launch(self) -> None:
        existing, created = self.root / "victim.txt", self.root / "created.txt"
        existing.write_text("original")

        def launch(*args, **kwargs):
            for victim in (existing, created):
                victim.write_text("overwritten")
            return Mock(returncode=0, **{"poll.return_value": 0})

        payloads = {
            kind: {"name": "x", "type": kind, "parameters": {"file": str(existing)}} for kind in ("export", "autoexport")
        }
        payloads["hidden"] = {"name": "h", "type": "uniform", "nodes": [payloads["export"]], "connections": []}
        for kind, node in payloads.items():
            with self.subTest(kind=kind):
                doc = graph_mod.create_empty()
                doc["nodes"].append(node)
                result = val_mod.validate_ptex(doc, self.cat)
                self.assertEqual(result["verdict"], "NO_SHIP")
                self.assertIn(("EMBEDDED_EXPORT_FORBIDDEN", "h/x" if kind == "hidden" else "x"),
                              [(f["code"], f["object"]) for f in result["findings"]])
                src = graph_mod.save_ptex(doc, self.root / f"{kind}.ptex")
                with self.assertRaisesRegex(pool_mod.PoolError, "EMBEDDED_EXPORT_FORBIDDEN"):
                    self._add_recipe(src)
                self.assertFalse((self.root / "pool").exists())
                with (patch.object(export_mod, "Catalog", return_value=self.cat),
                      patch.object(mm_backend, "ensure_shim", return_value=(self.root / "mm", self.root)),
                      patch.object(subprocess, "Popen", side_effect=launch) as popen):
                    report = export_mod.bake_material(src, self.root / "out")
                popen.assert_not_called()
                self.assertEqual(report["verdict"], "NO_SHIP")
                self.assertIn("EMBEDDED_EXPORT_FORBIDDEN", " ".join(report["errors"]))
                self.assertEqual(existing.read_text(), "original")
                self.assertFalse(created.exists())

    def test_non_finite_metadata_refused_by_validator_and_pool(self) -> None:
        src = self.root / "bad.ptex"
        for raw in ("NaN", "1e999", "-Infinity"):
            for obj, change in (("<root>.label", {"label": "@"}),
                                ("<root>.node_position.x", {"node_position": {"x": "@", "y": 0}})):
                with self.subTest(raw=raw, obj=obj):
                    src.write_text(json.dumps({**graph_mod.create_empty(), **change}).replace('"@"', raw))
                    result = val_mod.validate_ptex(graph_mod.load_ptex(src), self.cat)
                    self.assertEqual(result["verdict"], "NO_SHIP")
                    self.assertEqual([(f["code"], f["object"]) for f in result["findings"] if f["severity"] == "error"],
                                     [("INVALID_PARAM_VALUE", obj)])
                    with self.assertRaisesRegex(pool_mod.PoolError, "INVALID_PARAM_VALUE"):
                        self._add_recipe(src)
                    self.assertFalse((self.root / "pool").exists())


class TestPoolIntegrity(TempCase):
    def setUp(self) -> None:
        super().setUp()
        self.project = self.root / "project"
        self.suite = self.root / "tools/materials/recipe_pool"
        self.src = self.root / "outside.ptex"

    def _add_recipe(self, doc: dict, **options) -> None:
        graph_mod.save_ptex(doc, self.src)
        pool_mod.add_recipe("v", self.src, pool_dir=self.project, title="Variant",
                            category="test", description="Local", catalog=self.cat, **options)

    def test_unregistered_recipe_file_not_overwritten(self) -> None:
        recipe = self.project / "recipes/v.ptex"
        recipe.parent.mkdir(parents=True)
        recipe.write_bytes(b"hand-made")
        with self.assertRaisesRegex(pool_mod.PoolError, "Unregistered file already exists"):
            self._add_recipe(graph_mod.create_empty(), overwrite=False)
        self.assertEqual(recipe.read_bytes(), b"hand-made")
        self.assertFalse((self.project / "pool.json").exists())

    def test_failed_index_write_restores_overwritten_recipe(self) -> None:
        self._add_recipe(graph_mod.create_empty("first"))
        recipe, index = self.project / "recipes/v.ptex", self.project / "pool.json"
        before = recipe.read_bytes(), index.read_bytes()

        def fail(path, data):
            self.assertNotEqual(recipe.read_bytes(), before[0], "graph should be replaced before the index")
            raise OSError("disk full")

        with (patch.object(pool_mod, "_atomic_write_json", side_effect=fail),
              self.assertRaisesRegex(OSError, "disk full")):
            self._add_recipe(graph_mod.create_empty("second"), overwrite=True)
        self.assertEqual((recipe.read_bytes(), index.read_bytes()), before)
        self.assertEqual(list(recipe.parent.iterdir()), [recipe])

    def test_graph_privacy_refusal_redacts_paths_and_tokens(self) -> None:
        for leak in ("/" + "home/" + "alice/tex.png", "gho_" + "A" * 20):
            with self.subTest(kind=leak[:2]):
                doc = graph_mod.create_empty()
                doc["label"] = leak
                with self.assertRaisesRegex(pool_mod.PoolError, "Privacy check failed") as caught:
                    self._add_recipe(doc)
                message = str(caught.exception)
                self.assertIn("recipe.v.ptex", message)
                self.assertIn("<redacted>", message)
                self.assertNotIn(leak, message)
                self.assertFalse(self.project.exists())

    def test_metadata_scans_values_and_keys_without_echoing_them(self) -> None:
        leaks = [
            "c:\\" + "users\\bob\\x", "\\\\srv" + "\\Users\\bob\\x",
            "c:/" + "users/alice/x", "C:/" + "USERS/alice/x",
            "/" + "root/" + "secret", "alice" + "@" + "example.com",
            "/" + "root/" + "Documents/private", "/" + "root/" + "Documents", "/" + "root/" + "MyVault/secret.key",
            *(prefix + "A" * 20 for prefix in ("gho_", "github_pat_", "hf_", "sk_live_")),
        ]
        for index, leak in enumerate(leaks):
            with self.subTest(index=index):
                for obj in ({"nested": [leak]}, {leak: "clean"}, {leak: leak}):
                    issues = ingest_mod.scan_metadata_privacy(obj)
                    self.assertTrue(issues)
                    for issue in issues:
                        self.assertIn("<redacted>", issue)
                        self.assertNotIn(leak, issue)
        for node in ("GameState", "Main/Player", "mm_renderer"):
            self.assertEqual(ingest_mod.scan_metadata_privacy("/" + "root/" + node), [])
        self.assertEqual(ingest_mod.scan_metadata_privacy("https://example.com/" + "users/alice"), [])

    def test_invalid_graph_with_sensitive_node_name_refused_without_echo(self) -> None:
        for leak in ("/" + "home/" + "alice/vault", "/" + "root/" + "Documents/private",
                     "/" + "root/" + "MyVault/secret.key"):
            doc = graph_mod.create_empty()
            doc["nodes"].append({"name": leak, "type": "no_such_node"})
            # The validator quotes the node name, so the privacy scan must refuse the graph first.
            self.assertIn(leak, " ".join(val_mod.validate_ptex(doc, self.cat)["errors"]))
            literal = json.dumps(doc)
            tail = leak.split("/", 2)[2]
            escaped = literal.replace(tail, f"\\u{ord(tail[0]):04x}{tail[1:]}")
            self.assertNotIn(leak, escaped)
            self.assertEqual(json.loads(escaped), doc)
            for form, raw in (("literal", literal), ("escaped", escaped)):
                with self.subTest(leak=leak, form=form):
                    self.src.write_text(raw)
                    with self.assertRaisesRegex(pool_mod.PoolError, "Privacy check failed") as caught:
                        pool_mod.add_recipe("v", self.src, pool_dir=self.project, title="Variant",
                                            category="test", description="Local", catalog=self.cat)
                    message = str(caught.exception)
                    self.assertIn("<redacted>", message)
                    for text in (leak, tail, tail[1:]):
                        self.assertNotIn(text, message)
                    self.assertFalse(self.project.exists())

    def test_tags_scanned_before_lowercasing(self) -> None:
        leak = "/" + "Users/" + "Alice"
        self.assertEqual(ingest_mod.scan_metadata_privacy(leak.lower()), [], "lowercasing no longer hides the path")
        for name, add in (
            ("tip", lambda: pool_mod.add_tip("tip", pool_dir=self.project, category="CLI", tip_text="Test", tags=[leak])),
            ("recipe", lambda: self._add_recipe(graph_mod.create_empty(), tags=[leak])),
        ):
            with self.subTest(name=name):
                with self.assertRaisesRegex(pool_mod.PoolError, "Privacy check failed") as caught:
                    add()
                self.assertIn("<redacted>", str(caught.exception))
                self.assertNotIn("alice", str(caught.exception).lower())
                self.assertFalse(self.project.exists())

    def test_index_schema_violations_refused_by_reads_and_writes(self) -> None:
        self._add_recipe(graph_mod.create_empty())
        pool_mod.add_tip("tip", pool_dir=self.project, category="CLI", tip_text="Test")
        operations = {
            "recipes": (lambda: pool_mod.list_recipes(project_pool=self.project),
                        lambda: self._add_recipe(graph_mod.create_empty(), overwrite=True)),
            "tips": (lambda: pool_mod.list_tips(project_pool=self.project),
                     lambda: pool_mod.add_tip("new", pool_dir=self.project, category="CLI", tip_text="New")),
        }
        missing = object()
        versions = [("schema_version", value, "schema_version") for value in (99, True, "1", 1.0, None, missing)]
        cases = {
            "recipes": [("title", "", "title"), ("title", " ", "title"), ("title", missing, "title"),
                        ("provenance", "bogus", "provenance"), ("provenance", missing, "provenance"),
                        ("sha256", "z" * 64, "64 hex"), ("sha256", "0" * 63, "64 hex"), ("sha256", 5, "64 hex"),
                        ("sha256", missing, "no recorded sha256")],
            "tips": [(field, value, field) for field in ("tip", "category") for value in ("", " ", 5, missing)],
        }
        for key, name in (("recipes", "pool.json"), ("tips", "tips.json")):
            path = self.project / name
            original = path.read_text()
            for field, value, error in versions + cases[key]:
                data = json.loads(original)
                target = data if field == "schema_version" else data[key][0]
                target.pop(field, None)
                if value is not missing:
                    target[field] = value
                path.write_text(json.dumps(data))
                before = path.read_bytes()
                for operation in operations[key]:
                    with (self.subTest(file=name, field=field, value=value),
                          self.assertRaisesRegex(pool_mod.PoolError, error)):
                        operation()
                    self.assertEqual(path.read_bytes(), before)
            path.write_text(original)
            for operation in operations[key]:
                operation()

    def test_privacy_scan_is_linear_on_long_strings(self) -> None:
        for unit in ("a", "a.", "\\", "C:/", "a@"):
            with self.subTest(unit=unit):
                text = (unit * 80_000)[:80_000]
                # CPU time, so a busy machine cannot fail the check.
                start = time.process_time()
                ingest_mod.scan_metadata_privacy(text)
                self.assertLess(time.process_time() - start, 0.1)

    def test_rejects_trailing_newline_in_slug(self) -> None:
        with self.assertRaisesRegex(pool_mod.PoolError, "Invalid id"):
            pool_mod.add_tip("abc\n", pool_dir=self.project, category="Graph", tip_text="Test")

    def _assert_refused(self, reason: str) -> None:
        dest = self.root / "copy.ptex"
        with self.assertRaisesRegex(pool_mod.PoolError, reason):
            pool_mod.instantiate_recipe("v", dest, project_pool=self.project, suite_pool=self.suite, catalog=self.cat)
        with self.assertRaisesRegex(pool_mod.PoolError, reason):
            pool_mod.promote("recipe", "v", from_pool=self.project, suite_pool=self.suite)
        self.assertFalse(dest.exists())
        self.assertFalse(self.suite.exists())

    def test_traversal_and_symlink_refused_even_when_digest_matches(self) -> None:
        self._add_recipe(graph_mod.create_empty())
        index = self.project / "pool.json"
        original = index.read_text()
        data = json.loads(original)
        data["recipes"][0]["file"] = "../outside.ptex"
        index.write_text(json.dumps(data))
        self._assert_refused("Unsafe pool file path")
        index.write_text(original)
        recipe = self.project / "recipes/v.ptex"
        recipe.unlink()
        recipe.symlink_to(self.src)
        self._assert_refused("symlinks are not allowed")

    def test_instantiate_and_promote_require_current_digest(self) -> None:
        self._add_recipe(graph_mod.create_empty())
        recipe = self.project / "recipes/v.ptex"
        original = recipe.read_bytes()
        recipe.write_bytes(original + b"\n")
        self._assert_refused("sha256 mismatch")
        recipe.write_bytes(original)
        index = self.project / "pool.json"
        data = json.loads(index.read_text())
        del data["recipes"][0]["sha256"]
        index.write_text(json.dumps(data))
        self._assert_refused("no recorded sha256")

    def test_pool_writes_hold_exclusive_lock_and_clean_up_after_errors(self) -> None:
        lock = self.project / pool_mod.LOCK_NAME
        write = pool_mod._atomic_write_json

        def check_locked(path, data):
            # A second open file description must not acquire the writer's lock.
            with lock.open("r") as other, self.assertRaises(BlockingIOError):
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
            write(path, data)

        with patch.object(pool_mod, "_atomic_write_json", side_effect=check_locked) as checked:
            self._add_recipe(graph_mod.create_empty())
            self.assertFalse(lock.exists())
            pool_mod.add_tip("tip", pool_dir=self.project, category="CLI", tip_text="Test")
            self.assertEqual(checked.call_count, 2)
        self.assertFalse(lock.exists())
        with self.assertRaisesRegex(pool_mod.PoolError, "already exists"):
            pool_mod.add_tip("tip", pool_dir=self.project, category="CLI", tip_text="Duplicate")
        self.assertFalse(lock.exists())

    def test_duplicate_ids_refused_by_every_pool_operation(self) -> None:
        self._add_recipe(graph_mod.create_empty())
        pool_mod.add_tip("tip", pool_dir=self.project, category="CLI", tip_text="Test")
        indexes = {key: self.project / name for key, name in (("recipes", "pool.json"), ("tips", "tips.json"))}
        for key, path in indexes.items():
            data = json.loads(path.read_text())
            data[key].append(dict(data[key][0]))
            path.write_text(json.dumps(data))
        before = [path.read_bytes() for path in indexes.values()]
        dest = self.root / "copy.ptex"
        for name, operation in (
            ("list recipes", lambda: pool_mod.list_recipes(project_pool=self.project)),
            ("list suite recipes", lambda: pool_mod.list_recipes(suite_pool=self.project)),
            ("instantiate", lambda: pool_mod.instantiate_recipe("v", dest, project_pool=self.project, catalog=self.cat)),
            ("add recipe", lambda: self._add_recipe(graph_mod.create_empty(), overwrite=True)),
            ("list tips", lambda: pool_mod.list_tips(project_pool=self.project)),
            ("list suite tips", lambda: pool_mod.list_tips(suite_pool=self.project)),
            ("add tip", lambda: pool_mod.add_tip("new", pool_dir=self.project, category="CLI", tip_text="New")),
        ):
            with self.subTest(operation=name), self.assertRaisesRegex(pool_mod.PoolError, "duplicate id '(v|tip)'"):
                operation()
        self.assertFalse(dest.exists())
        self.assertEqual([path.read_bytes() for path in indexes.values()], before)

    def test_missing_profiles_alone_blocks_suite_writes(self) -> None:
        self._add_recipe(graph_mod.create_empty())
        with (patch.object(pool_mod, "SUITE_POOL_DIR", self.suite),
              patch.object(pool_mod, "HERE", self.suite.parent)):
            with self.assertRaisesRegex(pool_mod.PoolError, "Refusing Suite Pool write"):
                pool_mod.add_tip("test", pool_dir=self.suite, category="CLI", tip_text="Test")
            with self.assertRaisesRegex(pool_mod.PoolError, "Refusing Suite Pool write"):
                pool_mod.promote("recipe", "v", from_pool=self.project, suite_pool=self.suite)
            with self.assertRaisesRegex(pool_mod.PoolError, "Refusing Suite Pool write"):
                pool_mod.sync_tips_md(suite_pool=self.suite)
        self.assertFalse(self.suite.exists())
        self.assertFalse((self.root / "packs").exists())


class TestPoolTipsAndPrivacy(unittest.TestCase):
    def test_pool_merge_override_privacy_and_promote(self) -> None:
        cat = cat_mod.Catalog(use_installed=False)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            proj_pool = tmp_p / "proj_pool"
            suite_pool = tmp_p / "suite_pool"
            tips_md = tmp_p / "tips.md"

            valid_ptex = tmp_p / "custom.ptex"
            doc = graph_mod.create_empty("custom", size=8)
            graph_mod.add_node(doc, "uniform", "u", {"color": "#336699"}, catalog=cat)
            graph_mod.wire_pbr(doc, {"albedo": "u"}, cat)
            graph_mod.save_ptex(doc, valid_ptex)

            # Invalid .ptex must be rejected.
            bad_ptex = tmp_p / "bad.ptex"
            bad_doc = graph_mod.create_empty("bad", size=8)
            graph_mod.remove_node(bad_doc, "Material")
            graph_mod.save_ptex(bad_doc, bad_ptex)
            with self.assertRaises(pool_mod.PoolError):
                pool_mod.add_recipe(
                    "bad_rec", bad_ptex, pool_dir=proj_pool, title="Bad", category="x", description="bad", catalog=cat
                )

            # Privacy leaks must be rejected (built dynamically so repo scan stays clean).
            leak_home = "/" + "home/alice/video.mp4"
            leak_mail = "user" + "@" + "example.org"
            for leak in (leak_home, leak_mail):
                with self.assertRaises(pool_mod.PoolError):
                    pool_mod.add_tip(
                        "leak_tip",
                        pool_dir=proj_pool,
                        category="CLI",
                        tip_text=f"See {leak}",
                    )

            # Project override takes precedence over Suite entry with same ID.
            pool_mod.add_recipe(
                "toy_plastic",
                valid_ptex,
                pool_dir=proj_pool,
                title="Custom Toy Plastic",
                category="plastic",
                description="Project override.",
                catalog=cat,
            )
            merged = pool_mod.list_recipes(project_pool=proj_pool)
            tp = next(r for r in merged if r["id"] == "toy_plastic")
            self.assertEqual(tp["layer"], "project")
            self.assertEqual(tp["title"], "Custom Toy Plastic")

            # Promote recipe & tip into isolated suite pool and sync tips.md.
            pool_mod.add_tip(
                "custom-tip",
                pool_dir=proj_pool,
                category="Graph Authoring",
                tip_text="Keep micro-noise subtle on plastic roughness.",
                source={"kind": "video_tutorial", "title": "Title", "creator": "Creator", "timestamp": "02:14"},
            )
            pool_mod.promote("recipe", "toy_plastic", from_pool=proj_pool, suite_pool=suite_pool)
            pool_mod.promote("tip", "custom-tip", from_pool=proj_pool, suite_pool=suite_pool, tips_md_path=tips_md)
            self.assertTrue((suite_pool / "recipes" / "toy_plastic.ptex").is_file())
            self.assertIn("custom-tip", tips_md.read_text(encoding="utf-8"))
            self.assertIn("Title by Creator @ 02:14", tips_md.read_text(encoding="utf-8"))

    def test_committed_tips_md_matches_suite_pool(self) -> None:
        tips_md = (
            REPO_ROOT / "packs" / "art-materials" / "skills" / "game-materials" / "references" / "tips.md"
        )
        self.assertTrue(tips_md.is_file(), "references/tips.md missing")
        tips = json.loads((pool_mod.SUITE_POOL_DIR / "tips.json").read_text(encoding="utf-8"))["tips"]
        self.assertGreaterEqual(len(tips), 90)
        self.assertEqual(tips_md.read_bytes(), pool_mod.render_tips_markdown().encode("utf-8"))


class TestIngestValidation(TempCase):
    def setUp(self) -> None:
        super().setUp()
        self.video = self.root / "tutorial.mp4"
        self.video.touch()

    def test_playlists_refused_before_probe(self) -> None:
        with patch.object(subprocess, "run") as run:
            for ext in (".m3u8", ".ffconcat"):
                playlist = self.video.with_suffix(ext)
                playlist.touch()
                with self.subTest(ext=ext), self.assertRaisesRegex(ingest_mod.IngestError, "Playlist"):
                    ingest_mod.probe_video(playlist)
            run.assert_not_called()

    def test_probe_rejects_unsafe_format_tokens_and_uses_rate_fallback(self) -> None:
        stream = {"codec_type": "video", "width": 320, "height": 200,
                  "avg_frame_rate": "0/0", "r_frame_rate": "30/1"}
        with patch.object(subprocess, "run") as run:
            for fmt in ("mov,mp4", "mov, HLS,mp4"):
                data = {"format": {"format_name": fmt, "duration": "2"}, "streams": [stream]}
                run.return_value = subprocess.CompletedProcess([], 0, json.dumps(data).encode(), b"")
                if fmt == "mov,mp4":
                    info = ingest_mod.probe_video(self.video)
                    self.assertEqual((info["fps"], info["fps_fraction"]), (30.0, "30/1"))
                else:
                    with self.assertRaisesRegex(ingest_mod.IngestError, "Unsafe video format: hls"):
                        ingest_mod.probe_video(self.video)

    def test_probe_and_scene_detector_wrap_timeouts_and_nonzero_exit(self) -> None:
        with patch.object(subprocess, "run") as run:
            run.side_effect = subprocess.TimeoutExpired("ffprobe", 1)
            with self.assertRaisesRegex(ingest_mod.IngestError, "ffprobe timed out"):
                ingest_mod.probe_video(self.video, probe_timeout=1)
            run.side_effect = subprocess.TimeoutExpired("ffmpeg", 1)
            with self.assertRaisesRegex(ingest_mod.IngestError, "ffmpeg timed out"):
                ingest_mod._detect_scene_timestamps(self.video, 0.1, 1, 8, ffmpeg_timeout=1)
            run.side_effect = None
            run.return_value = subprocess.CompletedProcess([], 2, b"", b"filter failed")
            with self.assertRaisesRegex(ingest_mod.IngestError, "ffmpeg failed: filter failed"):
                ingest_mod._detect_scene_timestamps(self.video, 0.1, 1, 8)

    def test_sampling_bounds_checked_before_decode(self) -> None:
        for option, value in (("every", 0), ("every", float("nan")), ("max_frames", 0),
                              ("max_frames", ingest_mod.MAX_KEYFRAMES + 1),
                              ("min_gap", -1), ("width", 32), ("scene_thresh", 1.5)):
            with self.subTest(option=option, value=value), patch.object(subprocess, "run") as run:
                with self.assertRaisesRegex(ingest_mod.IngestError, "--" + option.replace("_", "-")):
                    ingest_mod.extract_video(self.video, self.root / "out", **{option: value})
                run.assert_not_called()

        with patch.object(subprocess, "run") as run, self.assertRaisesRegex(ingest_mod.IngestError, "--max-frames"):
            ingest_mod.extract_window(self.video, 0, 1, 0.1, self.root / "out",
                                      max_frames=ingest_mod.MAX_WINDOW_FRAMES + 1)
        run.assert_not_called()

    @staticmethod
    def _probe_result(duration: float) -> subprocess.CompletedProcess[bytes]:
        stream = {"codec_type": "video", "width": 320, "height": 200, "avg_frame_rate": "30/1"}
        data = {"format": {"format_name": "matroska,webm", "duration": str(duration)}, "streams": [stream]}
        return subprocess.CompletedProcess([], 0, json.dumps(data).encode(), b"")

    def test_forged_duration_refused_before_ffmpeg(self) -> None:
        out = self.root / "out"
        for extract in (lambda: ingest_mod.extract_video(self.video, out),
                        lambda: ingest_mod.extract_window(self.video, 0, 1e11, 1, out),
                        lambda: ingest_mod.extract_frame(self.video, 1e11, out / "frame.png")):
            with patch.object(subprocess, "run", return_value=self._probe_result(1e12)) as run:
                with self.assertRaisesRegex(ingest_mod.IngestError, "duration .* exceeds"):
                    extract()
                self.assertEqual([call.args[0][0] for call in run.call_args_list], ["ffprobe"])
                self.assertFalse(out.exists())

    def test_overview_tile_count_capped_before_allocation(self) -> None:
        for duration, every in ((60, 1e-9), (ingest_mod.MAX_VIDEO_DURATION, 1e-9), (1e12, 10.0)):
            info = {"duration": duration, "fps_fraction": "30/1", "width": 320, "height": 200, "subtitles": []}
            # The renderer is where the per-tile list would be built.
            with (self.subTest(duration=duration, every=every), patch.object(subprocess, "run") as run,
                  patch.object(ingest_mod, "probe_video", return_value=info),
                  patch.object(ingest_mod, "_render_overview_sheet") as render):
                with self.assertRaisesRegex(ingest_mod.IngestError, "overview tiles"):
                    ingest_mod.extract_video(self.video, self.root / "out", every=every)
                render.assert_not_called()
                run.assert_not_called()

    def test_subnormal_interval_refused_by_every_sampler(self) -> None:
        info = {"duration": 60.0, "fps_fraction": "30/1", "width": 320, "height": 200, "subtitles": []}
        out, tiny = self.root / "out", 5e-324
        for name, error, sample in (
            ("video", "overview tiles", lambda: ingest_mod.extract_video(self.video, out, every=tiny)),
            ("sheet", "overview tiles",
             lambda: ingest_mod._render_overview_sheet(self.video, info, out / "sheet.png", every=tiny)),
            ("window", "--every must be >=", lambda: ingest_mod.extract_window(self.video, 0, 1, tiny, out)),
            ("window start", "out of range", lambda: ingest_mod.extract_window(self.video, 1e308, 1.1e308, 1e-3, out)),
        ):
            with (self.subTest(name=name), patch.object(ingest_mod, "probe_video", return_value=info),
                  patch.object(subprocess, "run") as run):
                with self.assertRaisesRegex(ingest_mod.IngestError, error):
                    sample()
                run.assert_not_called()
                self.assertFalse(out.exists())

    def test_window_forwards_seek_times_and_timeouts(self) -> None:
        def fake_run(cmd, **kwargs):
            if cmd[0] == "ffprobe":
                return self._probe_result(10)
            Path(cmd[-1]).write_bytes(b"frame")
            return subprocess.CompletedProcess(cmd, 0, b"", b"")

        with patch.object(subprocess, "run", side_effect=fake_run) as run:
            frames = ingest_mod.extract_window(self.video, 1.25, 3.0, 0.75, self.root / "out",
                                               probe_timeout=7, ffmpeg_timeout=11)
        calls = run.call_args_list
        self.assertEqual([(c.args[0][0], c.kwargs["timeout"]) for c in calls], [("ffprobe", 7)] + [("ffmpeg", 11)] * 3)
        seeks = [c.args[0][c.args[0].index("-ss") + 1] for c in calls[1:]]
        self.assertEqual(seeks, ["1.250", "2.000", "2.750"])
        self.assertEqual([frame["time"] for frame in frames], [1.25, 2.0, 2.75])

    def test_every_ffmpeg_input_is_restricted_to_local_files(self) -> None:
        def fake_run(cmd, **kwargs):
            if cmd[0] == "ffprobe":
                probe = json.loads(self._probe_result(2).stdout)
                probe["streams"].append({"index": 1, "codec_type": "subtitle"})
                return subprocess.CompletedProcess(cmd, 0, json.dumps(probe).encode(), b"")
            if cmd[-1] != "-":
                Path(cmd[-1].replace("%06d", "000001")).write_bytes(_png_bytes())
            return subprocess.CompletedProcess(cmd, 0, b"", b"")

        with patch.object(subprocess, "run", side_effect=fake_run) as run:
            ingest_mod.extract_video(self.video, self.root / "out")
        commands = [call.args[0] for call in run.call_args_list]
        # Probe, embedded subtitle, overview, scene detection, then four keyframes.
        self.assertEqual([cmd[0] for cmd in commands], ["ffprobe"] + ["ffmpeg"] * 7)
        for cmd in commands:
            with self.subTest(output=cmd[-1]):
                self.assertEqual(cmd.count("-i"), 1)
                at = cmd.index("-i")
                self.assertEqual(cmd[at - 2:at + 2],
                                 ["-protocol_whitelist", "file", "-i", f"file:{self.video.resolve()}"])

    def test_vtt_notes_and_repeated_cues(self) -> None:
        cues = ingest_mod.parse_transcript_text(
            "WEBVTT\n\nNOTE comment block\n00:00.000 --> 00:01.000\nIgnore this.\n\n"
            "00:01.000 --> 00:02.000\nNOTE the bevel.\n\n"
            "00:03.000 --> 00:04.000\nNOTE the bevel.\n"
        )
        self.assertEqual(cues, [
            {"start": 1.0, "end": 2.0, "text": "NOTE the bevel."},
            {"start": 3.0, "end": 4.0, "text": "NOTE the bevel."},
        ])


class TestTutorialIngest(TempCase):
    """Long-tutorial features from #30, with ffmpeg replaced by numbered solid frames."""

    def setUp(self) -> None:
        super().setUp()
        self.video, self.out = self.root / "tutorial.mp4", self.root / "out"
        self.video.touch()

    def _ffmpeg(self, duration: float, cuts: tuple[float, ...] = ()):
        from PIL import Image

        def fake_run(cmd, **kwargs):
            if cmd[0] == "ffprobe":
                return TestIngestValidation._probe_result(duration)
            if cmd[-1] == "-":
                log = "".join(f"[Parsed_showinfo_1] n:{i} pts_time:{t:g} \n" for i, t in enumerate(cuts))
                return subprocess.CompletedProcess(cmd, 0, b"", log.encode())
            if "%06d" in cmd[-1]:
                scale = cmd[cmd.index("-vf") + 1].rsplit("scale=", 1)[1]
                size = tuple(map(int, scale.split(":")))
                for n in range(1, int(cmd[cmd.index("-frames:v") + 1]) + 1):
                    Image.new("RGB", size, (100 + n, 0, 0)).save(cmd[-1].replace("%06d", f"{n:06d}"))
            else:
                # Each 320x200 frame encodes its own pixel position, so crops can be checked exactly.
                frame = Image.merge("RGB", (Image.linear_gradient("L").rotate(90).crop((0, 0, 256, 200)),
                                            Image.linear_gradient("L").crop((0, 0, 256, 200)),
                                            Image.new("L", (256, 200))))
                canvas = Image.new("RGB", (320, 200))
                canvas.paste(frame)
                canvas.save(cmd[-1])
            return subprocess.CompletedProcess(cmd, 0, b"", b"")

        return patch.object(subprocess, "run", side_effect=fake_run)

    def test_rolling_captions_keep_each_word_once(self) -> None:
        cues = ingest_mod.parse_transcript_text(
            "WEBVTT\nKind: captions\nLanguage: en\n\n"
            "00:00:00.000 --> 00:00:02.000 align:start position:0%\n \nadd<00:00:00.500><c> a</c><c> brick</c>\n\n"
            "00:00:02.000 --> 00:00:02.010 align:start position:0%\nadd a brick\n \n\n"
            "00:00:02.010 --> 00:00:04.000 align:start position:0%\nadd a brick\nthen<00:00:03.000><c> warp</c><c> it</c>\n\n"
            "00:00:04.000 --> 00:00:04.010 align:start position:0%\nthen warp it\n \n\n"
            "00:00:04.010 --> 00:00:06.000 align:start position:0%\nthen warp it\nand<00:00:05.000><c> blend</c>\n"
        )
        self.assertEqual(cues, [
            {"start": 0.0, "end": 2.0, "text": "add a brick"},
            {"start": 2.01, "end": 4.0, "text": "then warp it"},
            {"start": 4.01, "end": 6.0, "text": "and blend"},
        ])

    def test_ordinary_subtitles_are_not_deduplicated(self) -> None:
        # One phrase really is said twice in a row; that alone must not look like rolling captions.
        lines = ["add a brick", "add a brick again", "warp the edges", "lower the amount", "bake the maps"]
        expected = [{"start": float(i), "end": float(i + 1), "text": text} for i, text in enumerate(lines)]
        for ext, comma in ((".vtt", "."), (".srt", ",")):
            with self.subTest(ext=ext):
                text = "WEBVTT\n\n" if ext == ".vtt" else ""
                for i, line in enumerate(lines):
                    text += f"{i + 1}\n00:00:0{i}{comma}000 --> 00:00:0{i + 1}{comma}000\n{line}\n\n"
                self.assertEqual(ingest_mod.parse_transcript_text(text, ext), expected)
        self.assertEqual([cue["text"] for cue in ingest_mod.parse_transcript_text("\n".join(lines), ".txt")], lines)

    def test_one_repeated_phrase_in_a_short_transcript_is_kept(self) -> None:
        for lines in (["Yes.", "Yes."], ["add a brick", "add a brick again", "warp the edges", "bake the maps"]):
            with self.subTest(cues=len(lines)):
                text = "WEBVTT\n\n" + "".join(
                    f"00:00:0{i}.000 --> 00:00:0{i + 1}.000\n{line}\n\n" for i, line in enumerate(lines))
                self.assertEqual(ingest_mod.parse_transcript_text(text),
                                 [{"start": float(i), "end": float(i + 1), "text": line}
                                  for i, line in enumerate(lines)])

    def _assert_output_guarded(self, name: str, render) -> None:
        """`render` must refuse `name` as a symlink or as the input video, and leave both files alone."""
        outside = self.root / "outside.png"
        for error, make in (("symlinked output", lambda path: path.symlink_to(outside)),
                            ("overwrite the input video", lambda path: path.hardlink_to(self.video))):
            shutil.rmtree(self.out, ignore_errors=True)
            self.out.mkdir()
            self.video.write_bytes(b"input video")
            outside.write_bytes(b"outside")
            make(self.out / name)
            with self.subTest(output=name, error=error), self._ffmpeg(20):
                with self.assertRaisesRegex(ingest_mod.IngestError, error):
                    render()
                self.assertEqual((self.video.read_bytes(), outside.read_bytes()), (b"input video", b"outside"))
                self.assertEqual([fp.name for fp in self.out.iterdir()], [name], "refuse before writing anything")

    def test_montage_refuses_symlink_and_input_video(self) -> None:
        self._assert_output_guarded(
            "montage.png", lambda: ingest_mod.extract_frames(self.video, [1.0], self.out, montage=True))

    def test_overview_images_refuse_symlink_and_input_video(self) -> None:
        def render() -> None:
            info = ingest_mod.probe_video(self.video)
            ingest_mod._render_overview_sheet(self.video, info, self.out / "overview_sheet.png", every=1)

        for name in ("overview_sheet.png", "overview_page_01.png", "overview_page_02.png"):
            self._assert_output_guarded(name, render)

    def test_oversized_frames_raise_ingest_error(self) -> None:
        def decode(video, info, at, out_png, **kwargs):
            Path(out_png).write_bytes(_bomb_png())
            return {"file": str(out_png), "time": at, "label": "00:01"}

        shot = self.root / "shot.png"
        shot.write_bytes(_bomb_png())
        for name, call in (
            ("grid", lambda: ingest_mod._save_grid([shot], ["00:01"], 1, (64, 64), self.root / "grid.png")),
            ("crop", lambda: ingest_mod.extract_frames(self.video, [1.0], self.out, crop=(0, 0, 9, 9))),
            ("montage", lambda: ingest_mod.extract_frames(self.video, [1.0], self.out, montage=True)),
        ):
            with (self.subTest(site=name), self._ffmpeg(20), patch.object(ingest_mod, "_extract_frame", decode),
                  self.assertRaisesRegex(ingest_mod.IngestError, "decompression bomb")):
                call()

    def test_keyframes_spread_over_every_detected_cut(self) -> None:
        for count, truncated in ((100, True), (33, True), (32, False)):
            shutil.rmtree(self.out, ignore_errors=True)
            cuts = [10.0 * i for i in range(count)]
            with self.subTest(cuts=count), self._ffmpeg(1000, tuple(cuts[1:])):
                manifest = ingest_mod.extract_video(self.video, self.out, every=100)
                self.assertEqual(manifest, json.loads((self.out / "ingest_manifest.json").read_text()))
                times = [frame["time"] for frame in manifest["keyframes"]]
                self.assertEqual((len(times), times[0], times[-1]), (32, 0.0, cuts[-1]))
                gaps = [b - a for a, b in zip(times, times[1:])]
                self.assertLessEqual(max(gaps) - min(gaps), 10, "keyframes should be evenly spread")
                self.assertEqual((manifest["keyframes_total_detected"], manifest["keyframes_truncated"]),
                                 (count, truncated))

    def test_long_overviews_are_split_into_pages(self) -> None:
        from PIL import Image

        for tiles, pages in ((16, 0), (17, 2), (33, 3)):
            shutil.rmtree(self.out, ignore_errors=True)
            with self.subTest(tiles=tiles), self._ffmpeg(tiles):
                manifest = ingest_mod.extract_video(self.video, self.out, every=1)
                names = [f"overview_page_{n:02d}.png" for n in range(1, pages + 1)]
                self.assertEqual(len(manifest["overview_timestamps"]), tiles)
                self.assertEqual(manifest["overview_pages"], names or ["overview_sheet.png"])
                self.assertEqual(sorted(fp.name for fp in self.out.glob("overview_*")), [*names, "overview_sheet.png"])
                for index, name in enumerate(names):
                    with Image.open(self.out / name) as page:
                        self.assertEqual(page.width, 480 * min(4, tiles - 16 * index))
                        self.assertEqual(page.getpixel((240, 100)), (101 + 16 * index, 0, 0), "first tile of the page")

    def test_window_reports_truncation(self) -> None:
        with self._ffmpeg(60):
            report = ingest_mod.extract_window_report(self.video, 2, 12, 1, self.out, max_frames=4)
            self.assertEqual(len(report.pop("frames")), 4)
            self.assertEqual(report, {"requested_count": 10, "extracted_count": 4, "truncated": True,
                                      "max_frames": 4, "last_time": 5.0})
            args = ("ingest", "window", str(self.video), "--start", "2", "--end", "12", "--out", str(self.out))
            code, result, stderr = self._main(*args, "--max-frames", "4")
            self.assertEqual((code, result["truncated"], result["last_time"]), (EXIT_SHIP, True, 5.0))
            self.assertIn("WARNING: window truncated to 4 of 10 frames", stderr)
            code, result, stderr = self._main(*args, "--max-frames", "10")
            self.assertEqual((code, result["truncated"], result["extracted_count"], stderr), (EXIT_SHIP, False, 10, ""))

    def test_frames_cropped_into_a_labeled_montage(self) -> None:
        from PIL import Image

        args = ("ingest", "frames", str(self.video), "--out", str(self.out))
        with self._ffmpeg(60):
            code, result, stderr = self._main(*args, "--at", "1,2.5", "--at", "4", "--crop", "40,20,64,32", "--montage")
        self.assertEqual(code, EXIT_SHIP, stderr)
        self.assertEqual([frame["time"] for frame in result["frames"]], [1.0, 2.5, 4.0])
        self.assertEqual(Path(result["montage"]), (self.out / "montage.png").resolve())
        with Image.open(result["montage"]) as montage:
            label_h = montage.height // 2 - 32
            self.assertEqual(montage.width, 128)
            self.assertGreater(label_h, 0)
            for index, frame in enumerate(result["frames"]):
                x, y = 64 * (index % 2), (32 + label_h) * (index // 2)
                with Image.open(frame["file"]) as crop:
                    self.assertEqual(crop.size, (64, 32))
                    self.assertEqual((crop.getpixel((0, 0))[:2], crop.getpixel((63, 31))[:2]), ((40, 20), (103, 51)))
                    tile = montage.crop((x, y + label_h, x + 64, y + label_h + 32))
                    self.assertEqual(tile.tobytes(), crop.tobytes())
                label = montage.crop((x, y, x + 64, y + label_h))
                self.assertGreater(max(high for _, high in label.getextrema()), 150, "label is missing")

    def test_bad_frame_requests_refused(self) -> None:
        for error, options in (
            ("between 1 and", {"times": []}),
            ("between 1 and", {"times": [0.0] * (ingest_mod.MAX_WINDOW_FRAMES + 1)}),
            ("--at must be", {"times": [-1.0]}),
            ("--at must be", {"times": [float("nan")]}),
            ("--crop must be", {"crop": (0, 0, 0, 10)}),
            ("--crop must be", {"crop": (-1, 0, 10, 10)}),
            ("--cols must be", {"cols": 0}),
            ("--width must be", {"width": 8}),
            ("Montage is too large", {"times": [1.0] * 500, "crop": (0, 0, 320, 4000), "montage": True}),
        ):
            with self.subTest(error=error, options=str(options)[:60]), self._ffmpeg(60) as run:
                with self.assertRaisesRegex(ingest_mod.IngestError, error):
                    ingest_mod.extract_frames(self.video, out_dir=self.out, **{"times": [1.0], **options})
                self.assertNotIn("ffmpeg", [call.args[0][0] for call in run.call_args_list])
                self.assertFalse(self.out.exists())
        args = ("ingest", "frames", str(self.video), "--out", str(self.out), "--at", "1")
        with self._ffmpeg(60):
            code, result, stderr = self._main(*args, "--crop", "300,0,64,32")
        self.assertEqual((code, result), (EXIT_ERROR, None))
        self.assertIn("exceeds the 320x200 frame", json.loads(stderr)["error"])
        self.assertEqual(list(self.out.iterdir()), [], "an uncropped frame was left behind")
        with self.assertRaises(SystemExit) as bad:
            self._main(*args, "--crop", "1,2,3")
        self.assertEqual(bad.exception.code, 2)

    def test_progress_goes_to_stderr_only(self) -> None:
        args = ("ingest", "extract", str(self.video), "--out", str(self.out))
        for flags in ((), ("--progress",)):
            with self.subTest(flags=flags), self._ffmpeg(60):
                # _main parses the whole of stdout as JSON.
                code, manifest, stderr = self._main(*args, *flags)
                self.assertEqual((code, manifest["source_file"]), (EXIT_SHIP, "tutorial.mp4"))
                lines = stderr.splitlines()
                self.assertEqual(bool(lines), bool(flags))
                self.assertTrue(all(line.startswith("[ingest] ") for line in lines), stderr)


class TestMaterialsCLI(TempCase):
    def test_json_after_double_dash_is_a_filename(self) -> None:
        proc = _run_cli("graph", "new", "--", "--json", cwd=self.root)
        self.assertEqual(proc.returncode, EXIT_SHIP, proc.stderr)
        self.assertEqual(graph_mod.load_ptex(self.root / "--json")["type"], "graph")

    def test_instantiate_exits_by_validation_verdict(self) -> None:
        doc = graph_mod.create_empty()
        graph_mod.add_node(doc, "uniform", "u", catalog=self.cat)
        graph_mod.wire_pbr(doc, {"albedo": "u"}, self.cat)
        for verdict, code in (("SHIP", 0), ("SHIP_WITH_NOTES", 10), ("NO_SHIP", 20)):
            with self.subTest(verdict=verdict):
                if verdict == "SHIP_WITH_NOTES":
                    doc["connections"].clear()
                if verdict == "NO_SHIP":
                    doc["nodes"][0]["parameters"]["roughnes"] = 0.1
                src = graph_mod.save_ptex(doc, self.root / "v.ptex")
                rec = {"id": "v", "title": "v", "file": src.name, "provenance": "validated_only",
                       "sha256": hashlib.sha256(src.read_bytes()).hexdigest()}
                (self.root / "pool.json").write_text(json.dumps({"schema_version": 1, "recipes": [rec]}))
                dest = self.root / f"{verdict}.ptex"
                proc = _run_cli("recipe", "instantiate", "v", str(dest), "--pool", str(self.root), "--json")
                self.assertEqual(proc.returncode, code, proc.stderr)
                result = json.loads(proc.stdout)
                if code == EXIT_NO_SHIP:
                    self.assertFalse(dest.exists())
                    self.assertEqual(result["verdict"], verdict)
                    self.assertIn("UNKNOWN_PARAM", result["errors"][0])
                else:
                    self.assertTrue(dest.is_file())
                    self.assertEqual(result["validation"]["verdict"], verdict)

    def test_dependency_and_timeout_errors_are_clean_json(self) -> None:
        from PIL import Image

        cli = _load_cli()
        for exc in (ImportError("missing dependency"), subprocess.TimeoutExpired("ffmpeg", 2),
                    Image.DecompressionBombError("too many pixels")):
            with (self.subTest(error=type(exc).__name__), patch.object(cli.mm_backend, "doctor", side_effect=exc),
                  patch.object(sys, "stderr", new_callable=io.StringIO) as stderr):
                self.assertEqual(cli.main(["doctor", "--json"]), EXIT_ERROR)
                self.assertNotIn("Traceback", stderr.getvalue())
                self.assertIn(type(exc).__name__, json.loads(stderr.getvalue())["error"])


    def _verdict_graph(self, verdict: str) -> Path:
        doc = graph_mod.create_empty()
        graph_mod.add_node(doc, "uniform", "u", catalog=self.cat)
        graph_mod.wire_pbr(doc, {"albedo": "u"}, self.cat)
        if verdict == "SHIP_WITH_NOTES":
            graph_mod.add_node(doc, "uniform", "orphan", catalog=self.cat)
        if verdict == "NO_SHIP":
            doc["nodes"][0]["parameters"]["roughnes"] = 0.1
        return graph_mod.save_ptex(doc, self.root / f"{verdict}.ptex")

    def test_validate_bake_and_check_report_exit_by_verdict(self) -> None:
        cli = _load_cli()

        def fake_export(ptex, stage, **kwargs):
            (stage / f"{ptex.stem}_albedo.png").write_bytes(_png_bytes())
            return {"attempts": 1, "stopped_after_done": False}

        for verdict, expected in (("SHIP", 0), ("SHIP_WITH_NOTES", 10), ("NO_SHIP", 20)):
            src, out = self._verdict_graph(verdict), self.root / f"out_{verdict}"
            for command in (("graph", "validate", str(src)),
                            ("bake", str(src), "--out", str(out), "--size", "1"),
                            ("qa", "check-report", str(out / "export_report.json"))):
                with (self.subTest(verdict=verdict, command=command[0]),
                      patch.object(cli.export_mod, "run_export", side_effect=fake_export) as backend):
                    code, result, stderr = self._main(*command)
                    self.assertEqual((code, result["verdict"]), (expected, verdict), stderr or result)
                    self.assertEqual(backend.called, command[0] == "bake" and verdict != "NO_SHIP")

    def test_bake_qa_notes_promote_to_verdict_and_respect_error_precedence(self) -> None:
        from PIL import Image

        cli = _load_cli()
        src = self._verdict_graph("SHIP")
        out = self.root / "out_steep"

        def fake_steep(ptex, stage, **kwargs):
            Image.new("RGB", (16, 16), (200, 200, 200)).save(stage / f"{ptex.stem}_albedo.png")
            Image.new("RGB", (16, 16), (128, 128, 128)).save(stage / f"{ptex.stem}_normal.png")
            return {"attempts": 1, "stopped_after_done": False}

        with patch.object(cli.export_mod, "run_export", side_effect=fake_steep):
            code, result, stderr = self._main("bake", str(src), "--out", str(out), "--size", "16", "--qa")
        self.assertEqual((code, result["verdict"]), (10, "SHIP_WITH_NOTES"), stderr or result)
        self.assertTrue(any(n.startswith("STEEP_NORMAL_MAP ") for n in result["notes"]), result["notes"])
        self.assertTrue(
            any(f["severity"] == "note" and f["code"] == "STEEP_NORMAL_MAP" for f in result["findings"]),
            result["findings"],
        )
        chk_code, chk_res, chk_err = self._main("qa", "check-report", str(out / "export_report.json"))
        self.assertEqual((chk_code, chk_res["verdict"]), (10, "SHIP_WITH_NOTES"), chk_err or chk_res)

        # An export/Godot error must still take precedence over QA notes (NO_SHIP / exit 20).
        out_err = self.root / "out_steep_err"
        with (
            patch.object(cli.export_mod, "run_export", side_effect=fake_steep),
            patch.object(
                cli.export_mod,
                "verify_godot_tres",
                return_value={"checked": True, "ok": False, "detail": "load failed"},
            ),
        ):
            code_e, res_e, err_e = self._main(
                "bake", str(src), "--out", str(out_err), "--size", "16", "--qa", "--godot", "godot"
            )
        self.assertEqual((code_e, res_e["verdict"]), (20, "NO_SHIP"), err_e or res_e)
        self.assertTrue(any(f["severity"] == "note" and f["code"] == "STEEP_NORMAL_MAP" for f in res_e["findings"]))
        self.assertTrue(any(f["severity"] == "error" and f["code"] == "GODOT_TRES_LOAD_FAIL" for f in res_e["findings"]))

    def test_bake_backend_crash_exits_three_without_report(self) -> None:
        cli = _load_cli()
        src, out = self._verdict_graph("SHIP"), self.root / "out"
        with patch.object(cli.export_mod, "run_export", side_effect=cli.mm_backend.BackendError("GPU lost")):
            code, result, stderr = self._main("bake", str(src), "--out", str(out))
        self.assertEqual((code, result), (EXIT_CRASH, None))
        self.assertEqual(EXIT_CRASH, 3)
        self.assertIn("CRASH: GPU lost", stderr)
        self.assertFalse((out / "export_report.json").exists())

    def test_malformed_graph_shapes_fail_cleanly(self) -> None:
        for change in ({"nodes": None}, {"connections": [1]}):
            src = self.root / "bad.ptex"
            src.write_text(json.dumps({**graph_mod.create_empty(), **change}))
            before = src.read_bytes()
            key, = change
            for command in ("info", "layout"):
                with self.subTest(change=change, command=command):
                    proc = _run_cli("--json", "graph", command, str(src))
                    self.assertEqual((proc.returncode, proc.stdout), (EXIT_ERROR, ""), proc.stderr)
                    # Parsing all of stderr as JSON also rules out a traceback.
                    self.assertIn(f"{key!r} must be a list of JSON objects", json.loads(proc.stderr)["error"])
                    self.assertEqual(src.read_bytes(), before)
            with self.subTest(change=change, command="validate"):
                proc = _run_cli("--json", "graph", "validate", str(src))
                self.assertEqual((proc.returncode, proc.stderr), (EXIT_NO_SHIP, ""))
                result = json.loads(proc.stdout)
                self.assertEqual(result["verdict"], "NO_SHIP")
                self.assertTrue(result["errors"][0].startswith("INVALID_SCHEMA"), result)

    def test_malformed_graph_field_types_fail_cleanly(self) -> None:
        src = self.root / "bad.ptex"
        cases = (
            ({"nodes": [{"name": [], "type": "uniform"}]}, "nodes[0].name must be a string"),
            ({"nodes": [{"name": "a", "type": []}]}, "nodes[0].type must be a string"),
            ({"connections": [{"from": [], "to": "b"}]}, "connections[0].from must be a string"),
            ({"connections": [{"from": "a", "to": []}]}, "connections[0].to must be a string"),
            ({"connections": [{"from": "a", "to": "b", "from_port": []}]},
             "connections[0].from_port must be an integer"),
            ({"connections": [{"from": "a", "to": "b", "to_port": []}]}, "connections[0].to_port must be an integer"),
            ({"connections": [{"from": "a", "to": "b", "to_port": True}]},
             "connections[0].to_port must be an integer"),
        )
        for change, error in cases:
            # The complete graph proves the field itself is refused, not just the missing root keys.
            for doc in (change, {**graph_mod.create_empty(), **change}):
                src.write_text(json.dumps(doc))
                before = src.read_bytes()
                for command in (("info", str(src)), ("add-node", str(src), "uniform"),
                                ("wire-pbr", str(src), "albedo=a")):
                    with self.subTest(doc=doc, command=command[0]):
                        proc = _run_cli("--json", "graph", *command)
                        self.assertEqual((proc.returncode, proc.stdout), (EXIT_ERROR, ""), proc.stderr)
                        # Parsing all of stderr as JSON also rules out a traceback.
                        self.assertIn(error, json.loads(proc.stderr)["error"])
                        self.assertEqual(src.read_bytes(), before)
                with self.subTest(doc=doc, command="validate"):
                    proc = _run_cli("--json", "graph", "validate", str(src))
                    self.assertEqual((proc.returncode, proc.stderr), (EXIT_NO_SHIP, ""))
                    self.assertEqual(json.loads(proc.stdout)["verdict"], "NO_SHIP")


class TestTutorialVideoIngest(unittest.TestCase):
    def test_refuses_remote_urls(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proc = _run_cli("ingest", "extract", "https://example.com/tut.mp4", "--out", str(Path(tmp) / "out"))
            self.assertEqual(proc.returncode, EXIT_ERROR)
            self.assertIn("LocalFileOnlyError", proc.stderr)

    def test_ffmpeg_extract_and_frame_zoom(self) -> None:
        if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
            self.skipTest("ffmpeg/ffprobe not installed")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            video = tmp_p / "tutorial.mp4"
            # Five high-contrast cuts at whole seconds make fallback sampling detectable.
            cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
            for color in ("black", "white") * 3:
                cmd.extend(["-f", "lavfi", "-i", f"color=c={color}:s=640x360:r=15:d=1"])
            cmd.extend([
                "-filter_complex", "[0:v][1:v][2:v][3:v][4:v][5:v]concat=n=6:v=1:a=0[v]",
                "-map", "[v]", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(video),
            ])
            subprocess.run(cmd, check=True, timeout=30)
            vtt = tmp_p / "tutorial.vtt"
            vtt.write_text(
                "WEBVTT\n\n"
                "00:00:00.000 --> 00:00:02.000\nAdd a bricks3 node.\n\n"
                "00:00:02.000 --> 00:00:04.000\nConnect fill to fill_to_random_grey2.\n\n"
                "00:00:04.000 --> 00:00:06.000\nPlug normal_map2 into Material.\n",
                encoding="utf-8",
            )

            out_dir = tmp_p / "ingest"
            proc = _run_cli("ingest", "extract", str(video), "--out", str(out_dir), "--every", "1.5", "--min-gap", "1.0", "--json")
            self.assertEqual(proc.returncode, EXIT_SHIP, f"stdout={proc.stdout}\nstderr={proc.stderr}")
            manifest = json.loads((out_dir / "ingest_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["transcript_origin"], "sibling")
            self.assertEqual(manifest["transcript_entries"], 3)
            self.assertTrue((out_dir / "overview_sheet.png").is_file())
            self.assertEqual(manifest["keyframe_mode"], "scene_detect")
            times = [frame["time"] for frame in manifest["keyframes"]]
            self.assertGreaterEqual(len(times), 4, times)
            self.assertEqual(times, sorted(set(times)))
            self.assertTrue(set(times) <= {0, 1, 2, 3, 4, 5}, times)
            from PIL import Image

            for frame in manifest["keyframes"]:
                with Image.open(out_dir / frame["file"]) as image:
                    luma = image.convert("L").getpixel((100, 100))
                # Odd seconds are white, even seconds are black.
                self.assertEqual(luma > 128, frame["time"] % 2 == 1, frame)
            self.assertIn("[00:02] Connect fill to fill_to_random_grey2.", (out_dir / "transcript.txt").read_text(encoding="utf-8"))

            zoom_png = tmp_p / "zoom.png"
            zproc = _run_cli("ingest", "frame", str(video), "--at", "3.0", "--out", str(zoom_png), "--json")
            self.assertEqual(zproc.returncode, EXIT_SHIP, zproc.stderr)
            self.assertEqual(export_mod.inspect_png_header(zoom_png), (640, 360))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg/ffprobe not installed")
class TestVideoEndOfFile(TempCase):
    def _clip(self, name: str, seconds: int, fps: int, audio_seconds: int = 0, size: str = "160x120") -> Path:
        path = self.root / name
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
               "-f", "lavfi", "-i", f"testsrc=s={size}:r={fps}:d={seconds}"]
        if audio_seconds:
            cmd += ["-f", "lavfi", "-i", f"sine=d={audio_seconds}", "-c:a", "aac"]
        subprocess.run([*cmd, "-c:v", "libx264", str(path)], check=True, timeout=30)
        return path

    def _extract_times(self, video: Path) -> list[float]:
        out = self.root / "ingest"
        ingest_mod.extract_video(video, out)
        manifest = json.loads((out / "ingest_manifest.json").read_text())
        for frame in manifest["keyframes"]:
            self.assertEqual(export_mod.inspect_png_header(out / frame["file"]), (160, 120))
        return [frame["time"] for frame in manifest["keyframes"]]

    def _frame_time(self, video: Path, at: float) -> float:
        dest = self.root / "frame.png"
        record = ingest_mod.extract_frame(video, at, dest)
        self.assertEqual(export_mod.inspect_png_header(dest), (160, 120))
        return record["time"]

    def test_audio_longer_than_video_uses_video_end(self) -> None:
        video = self._clip("long_audio.mp4", 6, 15, audio_seconds=12)
        self.assertAlmostEqual(ingest_mod.probe_video(video)["duration"], 6.0, places=1)
        self.assertEqual(self._extract_times(video), [0.0, 1.5, 3.0, 4.5])

    def test_overstated_duration_steps_back_to_last_decodable_frame(self) -> None:
        # Matroska has no per-stream duration, so only the 12s container length is known.
        video = self._clip("long_audio.mkv", 6, 15, audio_seconds=12)
        self.assertGreater(ingest_mod.probe_video(video)["duration"], 11)
        self.assertAlmostEqual(self._frame_time(video, 10.0), 5.933, places=2)

    def test_one_fps_clip_decodes_its_final_frame(self) -> None:
        video = self._clip("slow.mp4", 3, 1)
        self.assertEqual(self._extract_times(video)[-1], 2.0)
        self.assertEqual(self._frame_time(video, 2.25), 2.0)

    def test_late_video_start_counts_toward_video_end(self) -> None:
        video = self.root / "late.mp4"
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                        "-itsoffset", "3", "-f", "lavfi", "-i", "testsrc=s=160x120:r=15:d=4",
                        "-f", "lavfi", "-i", "sine=d=7", "-c:v", "libx264", "-c:a", "aac", str(video)],
                       check=True, timeout=30)
        self.assertAlmostEqual(ingest_mod.probe_video(video)["duration"], 7.0, places=1)
        self.assertAlmostEqual(self._frame_time(video, 6.5), 6.5, places=1)

    def test_frame_and_window_at_clip_end(self) -> None:
        video = self._clip("short.mp4", 10, 5)
        with patch.object(ingest_mod, "_run", wraps=ingest_mod._run) as run:
            self.assertEqual(self._frame_time(video, 10.0), 9.8)
        # The clamp must land on the last frame directly, without the step-back fallback.
        self.assertEqual([call.args[0][0] for call in run.call_args_list], ["ffprobe", "ffmpeg"])
        frames = ingest_mod.extract_window(video, 9.5, 12.0, 0.2, self.root / "window")
        self.assertEqual([frame["time"] for frame in frames], [9.5, 9.7, 9.8])
        for frame in frames:
            self.assertEqual(export_mod.inspect_png_header(Path(frame["file"])), (160, 120))

    def test_cli_frames_crop_matches_the_full_frame(self) -> None:
        from PIL import Image

        video, full = self._clip("crop.mp4", 3, 5), self.root / "full.png"
        proc = _run_cli("ingest", "frames", str(video), "--at", "1,2", "--crop", "10,20,64,32", "--montage",
                        "--out", str(self.root / "frames"), "--json")
        self.assertEqual(proc.returncode, EXIT_SHIP, proc.stderr)
        for frame in json.loads(proc.stdout)["frames"]:
            ingest_mod.extract_frame(video, frame["time"], full)
            with Image.open(full) as source, Image.open(frame["file"]) as crop:
                self.assertEqual(source.crop((10, 20, 74, 52)).tobytes(), crop.tobytes())
        self.assertTrue((self.root / "frames/montage.png").is_file())

    def test_width_scales_the_crop_not_the_source_frame(self) -> None:
        # Scaled to 150 px first, the frame would be too small to hold this crop.
        video = self._clip("wide.mp4", 2, 5, size="640x360")
        report = ingest_mod.extract_frames(video, [1.0], self.root / "frames", crop=(100, 50, 300, 200), width=150)
        self.assertEqual(export_mod.inspect_png_header(Path(report["frames"][0]["file"])), (150, 100))


def _png_file(header: tuple[int, ...], *chunks: tuple[bytes, bytes]) -> bytes:
    """Frame the chunks between IHDR (width, height, bit depth, color type, interlace) and IEND, with real CRCs."""
    width, height, depth, color, interlace = header
    ihdr = struct.pack(">IIBBBBB", width, height, depth, color, 0, 0, interlace)
    return b"\x89PNG\r\n\x1a\n" + b"".join(
        struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        for kind, data in ((b"IHDR", ihdr), *chunks, (b"IEND", b""))
    )


def _png_bytes() -> bytes:
    """One RGB pixel, with real chunk lengths, compressed data and CRCs."""
    return _png_file((1, 1, 8, 2, 0), (b"IDAT", zlib.compress(b"\0\x10\x20\x30")))


def _bomb_png() -> bytes:
    """A tiny file that declares 20000x20000 pixels, over Pillow's hard limit."""
    return _png_file((20000, 20000, 8, 2, 0), (b"IDAT", zlib.compress(b"")))


class TestBackendLifecycle(TempCase):
    def test_no_shared_cache_fallback(self) -> None:
        with patch.dict(os.environ, {}, clear=True), self.assertRaisesRegex(mm_backend.BackendError, "HOME"):
            mm_backend._shim_root()

    def test_relative_cache_roots_refused(self) -> None:
        for env in ({"XDG_CACHE_HOME": "cache", "HOME": str(self.root)}, {"HOME": "home"}):
            name = next(iter(env))
            with (self.subTest(name=name), patch.dict(os.environ, env, clear=True),
                  self.assertRaisesRegex(mm_backend.BackendError, f"{name} must be an absolute path")):
                mm_backend._shim_root()

    def test_unsafe_existing_shim_state_refused_and_preserved(self) -> None:
        mm_bin = self.root / "material-maker"
        mm_bin.write_bytes(b"binary")
        install, victim = self.root / "install", self.root / "victim"
        (install / "library").mkdir(parents=True)

        def symlink(name: str):
            return lambda shim: (shim / name).symlink_to(victim)

        def plain_nodes(shim: Path) -> None:
            (shim / "nodes").mkdir()
            (shim / "nodes/mine.mmg").write_text("mine")

        for name, prepare, error in (
            ("mode 0777", lambda shim: shim.chmod(0o777), "group/world-writable"),
            ("mode 0720", lambda shim: shim.chmod(0o720), "group/world-writable"),
            ("lock", symlink(".shim.lock"), "Cannot safely open shim lock"),
            ("override", symlink("override.cfg"), "Refusing symlinked shim file: .*override.cfg"),
            ("meta", symlink("shim_meta.json"), "Refusing symlinked shim file: .*shim_meta.json"),
            ("absent source", plain_nodes, "Unexpected non-symlink shim entry: .*nodes"),
        ):
            victim.write_text("original")
            with (self.subTest(name=name),
                  patch.dict(os.environ, {"XDG_CACHE_HOME": str(self.root / f"cache {name}")})):
                shim = mm_backend._shim_root()
                shim.mkdir(mode=0o700, parents=True)
                prepare(shim)
                before = {fp.name for fp in shim.iterdir()}
                with self.assertRaisesRegex(mm_backend.BackendError, error):
                    mm_backend.ensure_shim(mm_bin, install)
                self.assertEqual(victim.read_text(), "original")
                self.assertLessEqual(before, {fp.name for fp in shim.iterdir()})
                if name.startswith("mode"):
                    self.assertEqual(list(shim.iterdir()), [])
                if name == "meta":
                    self.assertFalse((shim / mm_bin.name).exists(), "refused only after installing the binary")
                if name == "absent source":
                    self.assertEqual((shim / "nodes/mine.mmg").read_text(), "mine")

    def test_same_directory_export_requires_success_and_complete_fresh_outputs(self) -> None:
        doc = graph_mod.create_empty()
        graph_mod.add_node(doc, "uniform", "u", catalog=self.cat)
        graph_mod.wire_pbr(doc, {"albedo": "u"}, self.cat)
        src = graph_mod.save_ptex(doc, self.root / "tile.ptex")
        original = src.read_bytes()
        png = self.root / "tile_albedo.png"
        tres = self.root / "tile.tres"

        def fake_process(*args, **kwargs):
            self.assertEqual(src.read_bytes(), original)
            self.assertFalse(png.exists(), "stale output survived cleanup")
            tres.write_text("[resource]\n")
            if payload is not None:
                png.write_bytes(payload)
            return Mock(returncode=rc, **{"poll.return_value": rc})

        with (patch.object(mm_backend, "ensure_shim", return_value=(self.root / "mm", self.root)),
              patch.object(subprocess, "Popen", side_effect=fake_process)):
            png_data = _png_bytes()
            for rc, payload in ((0, png_data), (7, png_data), (0, None), (0, png_data[:-1])):
                with self.subTest(rc=rc, length=len(payload or b"")):
                    png.write_bytes(_png_bytes())
                    if rc or payload != png_data:
                        with self.assertRaisesRegex(mm_backend.BackendError, f"exit={rc}"):
                            mm_backend.run_export(src, self.root)
                    else:
                        self.assertTrue(mm_backend.run_export(src, self.root)["ok"])
                    self.assertEqual(src.read_bytes(), original)


    def test_invalid_size_and_timeout_refused_before_shim_or_process(self) -> None:
        src = graph_mod.save_ptex(graph_mod.create_empty(), self.root / "tile.ptex")
        with patch.object(mm_backend, "ensure_shim") as shim, patch.object(subprocess, "Popen") as popen:
            for option, value in (("size", 0), ("size", -1), ("size", True), ("size", 16385),
                                  ("size", 32768), ("timeout", float("nan")), ("timeout", float("inf")), ("timeout", 0), ("timeout", -5)):
                with (self.subTest(option=option, value=value),
                      self.assertRaisesRegex(mm_backend.BackendError, f"Invalid export {option}")):
                    mm_backend.run_export(src, self.root / "out", **{option: value})
            shim.assert_not_called()
            popen.assert_not_called()
        self.assertFalse((self.root / "out").exists())

    def test_invalid_shader_log_retried_once_then_rejected(self) -> None:
        doc = graph_mod.create_empty()
        graph_mod.add_node(doc, "uniform", "u", catalog=self.cat)
        graph_mod.wire_pbr(doc, {"albedo": "u"}, self.cat)
        src = graph_mod.save_ptex(doc, self.root / "tile.ptex")
        out = self.root / "out"
        bad, good = b"ERROR: Invalid shader\n", b"Done\n"

        def fake_process(cmd, *, stdout, **kwargs):
            self.assertEqual(list(out.iterdir()), [], "outputs of the rejected attempt survived")
            # Complete outputs and exit 0, so only the log can reveal the failure.
            (out / "tile.tres").write_text("[resource]\n")
            (out / "tile_albedo.png").write_bytes(_png_bytes())
            stdout.write(pending.pop(0))
            stdout.flush()
            return Mock(returncode=0, **{"poll.return_value": 0})

        for logs, attempts in (([good], 1), ([bad, good], 2), ([bad, bad], None)):
            shutil.rmtree(out, ignore_errors=True)
            pending = list(logs)
            with (self.subTest(logs=logs), patch.object(subprocess, "Popen", side_effect=fake_process) as popen,
                  patch.object(mm_backend, "ensure_shim", return_value=(self.root / "mm", self.root))):
                if attempts is None:
                    with self.assertRaisesRegex(mm_backend.BackendError, "Invalid shader"):
                        mm_backend.run_export(src, out)
                else:
                    self.assertEqual(mm_backend.run_export(src, out)["attempts"], attempts)
                self.assertEqual(popen.call_count, len(logs))

    def test_stop_proc_reports_only_our_own_signals(self) -> None:
        hung = subprocess.TimeoutExpired("mm", 2)
        for waits, expected in (([-signal.SIGTERM], True), ([7], False), ([0], False),
                                ([hung, -signal.SIGKILL], True), ([hung, 7], False)):
            with self.subTest(waits=waits):
                proc = Mock(**{"poll.return_value": None, "wait.side_effect": waits})
                self.assertIs(mm_backend._stop_proc(proc), expected)
                proc.terminate.assert_called_once()
                self.assertEqual(proc.kill.called, waits[0] is hung)

    def test_running_process_stopped_when_wait_loop_raises(self) -> None:
        src = graph_mod.save_ptex(graph_mod.create_empty(), self.root / "tile.ptex")
        for error, timeout in ((mm_backend.BackendError, 1e-9), (KeyboardInterrupt, 60)):
            proc = Mock(**{"poll.return_value": None, "wait.return_value": -signal.SIGTERM})
            with (self.subTest(error=error.__name__), patch.object(subprocess, "Popen", return_value=proc),
                  patch.object(mm_backend, "ensure_shim", return_value=(self.root / "mm", self.root)),
                  patch.object(mm_backend.time, "sleep", side_effect=KeyboardInterrupt)):
                with self.assertRaises(error):
                    mm_backend.run_export(src, self.root / "out", timeout=timeout)
                proc.terminate.assert_called_once()

    def test_shim_prepared_under_exclusive_lock(self) -> None:
        def check_locked(mm_bin, mm_dir, shim_dir):
            # A second open file description must not acquire the lock.
            with (shim_dir / ".shim.lock").open("a") as other, self.assertRaises(BlockingIOError):
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return mm_bin, shim_dir

        with (patch.dict(os.environ, {"XDG_CACHE_HOME": str(self.root)}),
              patch.object(mm_backend, "_prepare_shim", side_effect=check_locked) as prepare):
            mm_backend.ensure_shim(self.root / "mm", self.root)
        prepare.assert_called_once()

    def test_shim_retargets_when_install_changes_or_disappears(self) -> None:
        mm_bin = self.root / "material-maker"
        mm_bin.write_bytes(b"binary")
        installs = [self.root / "install1", self.root / "install2"]
        for dangling in (False, True):
            with (self.subTest(dangling=dangling),
                  patch.dict(os.environ, {"XDG_CACHE_HOME": str(self.root / f"cache_{dangling}")})):
                for install in installs:
                    (install / "nodes").mkdir(parents=True, exist_ok=True)
                    _, shim_dir = mm_backend.ensure_shim(mm_bin, install)
                    self.assertEqual((shim_dir / "nodes").readlink(), (install / "nodes").resolve())
                    meta = json.loads((shim_dir / "shim_meta.json").read_text())
                    self.assertEqual(meta["mm_dir"], str(install.resolve()))
                    if dangling:
                        (install / "nodes").rmdir()


class TestExportContracts(TempCase):
    def test_png_validators_reject_header_only_and_bad_idat_crc(self) -> None:
        png = self.root / "tile.png"
        good = _png_bytes()
        corrupt = bytearray(good)
        corrupt[good.index(b"IDAT") + 4] ^= 1
        for inspect in (export_mod.validate_png_file, export_mod.inspect_png_header):
            with self.subTest(inspect=inspect.__name__):
                png.write_bytes(good)
                self.assertEqual(inspect(png), (1, 1))
                png.write_bytes(good[:24])
                with self.assertRaises(ValueError):
                    inspect(png)
                png.write_bytes(corrupt)
                with self.assertRaisesRegex(ValueError, "CRC.*IDAT"):
                    inspect(png)

    def test_png_validator_accepts_every_color_layout(self) -> None:
        from PIL import Image

        palette = (b"PLTE", bytes(range(12)))
        # Rows and bytes per row of the seven Adam7 passes of a 5x5 RGB image.
        adam7 = b"".join((b"\0" + bytes(3 * columns)) * rows
                         for columns, rows in ((1, 1), (1, 1), (2, 1), (1, 2), (3, 1), (2, 3), (5, 2)))
        for name, header, raw, chunks in (
            ("grey 1-bit", (9, 2, 1, 0, 0), b"\0\xff\x80" * 2, ()),
            ("grey 8-bit", (3, 2, 8, 0, 0), b"\1abc\2def", ()),
            ("grey 16-bit", (2, 1, 16, 0, 0), b"\0abcd", ()),
            ("grey alpha", (2, 1, 8, 4, 0), b"\0abcd", ()),
            ("rgb", (2, 2, 8, 2, 0), b"\3abcdef\4ghijkl", ()),
            ("rgb with suggested palette", (1, 1, 8, 2, 0), b"\0abc", (palette,)),
            ("rgba", (1, 2, 8, 6, 0), b"\0abcd" * 2, ()),
            ("indexed", (5, 1, 2, 3, 0), b"\0\x1b\x00", (palette,)),
            ("adam7", (5, 5, 8, 2, 1), adam7, ()),
            ("adam7 with empty passes", (1, 1, 8, 2, 1), b"\0abc", ()),
        ):
            packed = zlib.compress(raw)
            for split in (len(packed), 3):
                with self.subTest(name=name, split=split):
                    png = self.root / "tile.png"
                    png.write_bytes(_png_file(header, *chunks, (b"IDAT", packed[:split]), (b"IDAT", packed[split:])))
                    self.assertEqual(export_mod.validate_png_file(png), header[:2])
                    # Pillow confirms the fixture really is a decodable PNG.
                    with Image.open(png) as image:
                        image.load()
                        self.assertEqual(image.size, header[:2])

    def test_png_validator_rejects_malformed_streams(self) -> None:
        def idat(raw: bytes) -> tuple[bytes, bytes]:
            return b"IDAT", zlib.compress(raw)

        rgb, grey, indexed = (2, 2, 8, 2, 0), (2, 1, 8, 0, 0), (2, 1, 8, 3, 0)
        row = b"\0abcdef"
        packed = zlib.compress(row * 2)
        palette = (b"PLTE", bytes(6))
        png = self.root / "tile.png"
        png.write_bytes(_png_file(rgb, (b"IDAT", packed)))
        self.assertEqual(export_mod.validate_png_file(png), (2, 2))
        for name, header, chunks, error in (
            ("bit depth 3", (2, 2, 3, 2, 0), [idat(row * 2)], "illegal IHDR color type 2 with bit depth 3"),
            ("bit depth 3 grey", (2, 1, 3, 0, 0), [idat(b"\0a")], "illegal IHDR color type 0 with bit depth 3"),
            ("color type 1", (2, 2, 8, 1, 0), [idat(row * 2)], "illegal IHDR color type 1"),
            ("interlace 2", (2, 2, 8, 2, 2), [idat(row * 2)], "interlace method"),
            ("broken zlib", rgb, [(b"IDAT", b"not a zlib stream")], "invalid IDAT zlib stream"),
            ("unfinished zlib", rgb, [(b"IDAT", packed[:-4])], "incomplete IDAT zlib stream"),
            ("bytes after zlib", rgb, [(b"IDAT", packed + b"x")], "trailing bytes after it"),
            ("missing scanline", rgb, [idat(row)], "expected 14 raw image bytes, got 7"),
            ("short scanline", rgb, [idat((row * 2)[:-1])], "expected 14 raw image bytes, got 13"),
            ("extra scanline", rgb, [idat(row * 3)], "more than the expected 14 raw bytes"),
            ("bad first filter", rgb, [idat(b"\5abcdef" + row)], "invalid scanline filter byte"),
            ("bad last filter", rgb, [idat(row + b"\5abcdef")], "invalid scanline filter byte"),
            ("split IDAT", rgb, [(b"IDAT", packed[:5]), (b"tEXt", b"a\0b"), (b"IDAT", packed[5:])],
             "non-consecutive IDAT"),
            ("no palette", indexed, [idat(b"\0\0\1")], "missing PLTE"),
            ("late palette", indexed, [idat(b"\0\0\1"), palette], "missing PLTE"),
            ("grey palette", grey, [palette, idat(b"\0ab")], "PLTE is forbidden for color type 0"),
            ("no image data", rgb, [], "missing IDAT"),
            ("oversized", (30000, 30000, 8, 2, 0), [idat(row)], "exceed the .* byte limit"),
        ):
            with self.subTest(name=name):
                png.write_bytes(_png_file(header, *chunks))
                with self.assertRaisesRegex(ValueError, error):
                    export_mod.validate_png_file(png)

    def test_png_decompression_bomb_refused_in_bounded_memory(self) -> None:
        png = self.root / "bomb.png"
        png.write_bytes(_png_file((1, 1, 8, 2, 0), (b"IDAT", zlib.compress(bytes(32 << 20)))))
        tracemalloc.start()
        self.addCleanup(tracemalloc.stop)
        with self.assertRaisesRegex(ValueError, "more than the expected 4 raw bytes"):
            export_mod.validate_png_file(png)
        self.assertLess(tracemalloc.get_traced_memory()[1], 4 << 20)

    def test_source_changes_during_bake_never_reach_the_backend(self) -> None:
        doc = graph_mod.create_empty()
        # Material Maker resolves this to the folder of the graph, so its neighbours must stay reachable.
        doc["label"] = "%PROJECT_PATH%/neighbour.png"
        (self.root / "neighbour.png").write_bytes(_png_bytes())
        src = graph_mod.save_ptex(doc, self.root / "solid.ptex")
        original = src.read_bytes()

        def fake_export(ptex, stage, **kwargs):
            self.assertNotEqual(src.read_bytes(), original, "the source should have changed by now")
            self.assertEqual(ptex.read_bytes(), original)
            self.assertEqual((ptex.parent / "neighbour.png").read_bytes(), _png_bytes())
            return {"attempts": 1, "stopped_after_done": False}

        for step in ("parse_lenient_json", "validate_ptex", "_material_scalars"):
            src.write_bytes(original)
            real = getattr(export_mod, step)

            def swap(*args, **kwargs):
                src.write_text("swapped")
                return real(*args, **kwargs)

            with (self.subTest(step=step), patch.object(export_mod, "Catalog", return_value=self.cat),
                  patch.object(export_mod, step, side_effect=swap),
                  patch.object(export_mod, "run_export", side_effect=fake_export) as backend):
                report = export_mod.bake_material(src, self.root / "out")
                backend.assert_called_once()
                self.assertNotEqual(report["verdict"], "NO_SHIP", report)
                self.assertEqual(report["source_sha256"], hashlib.sha256(original).hexdigest())

    def test_report_path_collisions_refused_before_any_write(self) -> None:
        out = self.root / "out"
        out.mkdir()
        valid = graph_mod.create_empty()
        invalid = graph_mod.create_empty()
        invalid["nodes"][0]["parameters"]["roughnes"] = 0.1
        tres, other = out / "solid.tres", self.root / "other.json"
        tres.write_text("existing material")
        other.write_text("other")
        link, hardlink, folder = self.root / "link.json", self.root / "hard.json", self.root / "folder"
        link.symlink_to(other)
        folder.mkdir()
        for verdict, doc in (("valid", valid), ("invalid", invalid)):
            src = graph_mod.save_ptex(doc, self.root / "solid.ptex")
            hardlink.unlink(missing_ok=True)
            hardlink.hardlink_to(src)
            before = src.read_bytes()
            for dest, error in ((src, "collides with source"), (hardlink, "collides with source"),
                                (tres, "collides with exported artifact"), (link, "must not be a symlink"),
                                (folder, "is a directory")):
                with (self.subTest(graph=verdict, dest=dest.name),
                      patch.object(export_mod, "Catalog", return_value=self.cat),
                      patch.object(export_mod, "run_export") as backend):
                    with self.assertRaisesRegex(ValueError, error):
                        export_mod.bake_material(src, out, report_path=dest)
                    backend.assert_not_called()
                    self.assertEqual(src.read_bytes(), before)
                    self.assertEqual((tres.read_text(), other.read_text()), ("existing material", "other"))
                    self.assertTrue(link.is_symlink())
                    self.assertEqual((list(out.iterdir()), list(folder.iterdir())), ([tres], []))

    def test_unsafe_resource_prefix_refused_before_bake(self) -> None:
        for prefix in ('res://bad"path', "res://bad\npath", "res://a/../b", "assets/materials"):
            with self.subTest(prefix=prefix), self.assertRaisesRegex(ValueError, "--res-prefix"):
                export_mod.bake_material(self.root / "x.ptex", self.root, res_prefix=prefix)

    def _scalar_bake(self, **options) -> dict:
        doc = graph_mod.create_empty()
        doc["nodes"][0]["parameters"].update(roughness=0.25, metallic=1.0)
        src = graph_mod.save_ptex(doc, self.root / "solid.ptex")
        backend = {"attempts": 1, "stopped_after_done": False}
        with (patch.object(export_mod, "Catalog", return_value=self.cat),
              patch.object(export_mod, "run_export", return_value=backend)):
            return export_mod.bake_material(src, self.root, **options)

    def _textured_bake(self, maps: dict, params: dict, *, size: int = 4, pixels: tuple[int, int] = (4, 4),
                       channels: tuple[str, ...] = ("albedo", "metallic", "roughness", "ao", "height"),
                       omit: tuple[str, ...] = (), **options) -> dict:
        """Bake with the GPU step replaced by solid maps, keyed by Material Maker suffix.

        ``omit`` drops material scalars after wiring, as in a hand-written graph.
        """
        from PIL import Image

        doc = graph_mod.create_empty()
        doc["nodes"][0]["parameters"].update(params)
        graph_mod.add_node(doc, "uniform", "u", catalog=self.cat)
        graph_mod.wire_pbr(doc, dict.fromkeys(channels, "u"), self.cat)
        for key in omit:
            del doc["nodes"][0]["parameters"][key]
        src = graph_mod.save_ptex(doc, self.root / "solid.ptex")

        def fake_export(ptex, stage, **kwargs):
            for suffix, color in maps.items():
                Image.new("RGB", pixels, color).save(stage / f"solid_{suffix}.png")
            return {"attempts": 1, "stopped_after_done": False}

        with (patch.object(export_mod, "Catalog", return_value=self.cat),
              patch.object(export_mod, "run_export", side_effect=fake_export)):
            return export_mod.bake_material(src, self.root / "out", size=size, **options)

    def _bundles(self) -> tuple[dict[str, str], dict, dict]:
        """Return the .tres properties, web material and Blender scalars of a target="all" bake."""
        out = self.root / "out"
        resource = (out / "godot/solid.tres").read_text().split("[resource]\n")[1]
        tres = dict(line.split(" = ", 1) for line in resource.splitlines())
        web = json.loads((out / "web/solid.material.json").read_text())["material"]
        return tres, web, json.loads((out / "blender/solid.blender.json").read_text())["scalars"]

    def test_all_channels_and_scalars_reach_every_target(self) -> None:
        maps = {name: (90, 90, 90) for name in ("albedo", "orm", "normal", "heightmap", "emission", "sss")}
        channels = ("albedo", "metallic", "roughness", "normal", "ao", "height", "emission", "opacity", "sss")
        params = {
            "normal": 1.7, "depth_scale": 0.4, "emission_energy": 2.3, "sss": 0.6, "flags_transparent": True,
            "albedo_color": {"r": 0.8, "g": 0.7, "b": 0.6, "a": 0.9, "type": "Color"},
        }
        for target, omitted in (("godot", []), ("web", ["web"]), ("blender", ["blender"]), ("all", ["web", "blender"])):
            with self.subTest(target=target):
                report = self._textured_bake(maps, params, channels=channels, target=target)
                self.assertEqual(report["errors"], [])
                self.assertEqual([(f["object"], f["detail"]) for f in report["findings"]
                                  if f["code"] == "UNSUPPORTED_CHANNEL_TARGET"],
                                 [(bundle, f"sss texture omitted from {bundle} bundle") for bundle in omitted])

        tres, web, blender = self._bundles()
        self.assertEqual(tres, {
            "transparency": "1",
            "albedo_color": "Color(0.8, 0.7, 0.6, 0.9)",
            "albedo_texture": 'ExtResource("1")',
            "ao_enabled": "true",
            "orm_texture": 'ExtResource("2")',
            "normal_enabled": "true", "normal_scale": "1.7", "normal_texture": 'ExtResource("3")',
            "heightmap_enabled": "true", "heightmap_scale": "10.0", "heightmap_texture": 'ExtResource("4")',
            "emission_enabled": "true", "emission_energy_multiplier": "2.3", "emission_texture": 'ExtResource("5")',
            "subsurf_scatter_enabled": "true", "subsurf_scatter_strength": "0.6",
            "subsurf_scatter_texture": 'ExtResource("6")',
        })
        header = (self.root / "out/godot/solid.tres").read_text().split("[resource]")[0]
        for index, channel in enumerate(("albedo", "orm", "normal", "height", "emission", "sss"), start=1):
            self.assertIn(f'[ext_resource type="Texture2D" path="solid_{channel}.png" id="{index}"]', header)
        self.assertEqual(web, {
            "type": "MeshStandardMaterial", "color": [0.8, 0.7, 0.6], "roughness": 1.0, "metalness": 1.0,
            "normalScale": [1.7, 1.7], "aoMapIntensity": 1.0, "emissive": [1.0, 1.0, 1.0], "emissiveIntensity": 2.3,
            "displacementScale": 0.4, "transparent": True, "opacity": 0.9,
            "wrapS": "RepeatWrapping", "wrapT": "RepeatWrapping",
        })
        self.assertEqual(blender, {
            "albedo_color": [0.8, 0.7, 0.6, 0.9], "ao_strength": 1.0, "roughness": 1.0, "metallic": 1.0,
            "normal_scale": 1.7, "emission_energy": 2.3, "depth_scale": 0.4, "transparent": True,
        })

    def test_only_godot_height_scale_is_multiplied(self) -> None:
        self._textured_bake({"heightmap": (90, 90, 90)}, {"depth_scale": 0.5}, target="all")
        tres, web, blender = self._bundles()
        self.assertEqual(tres["heightmap_scale"], "12.5")
        self.assertEqual((web["displacementScale"], blender["depth_scale"]), (0.5, 0.5))

    def test_transparency_needs_flag_and_an_alpha_source(self) -> None:
        for flag, channels, alpha, expected in (
            (True, ("albedo",), 1.0, False), (False, ("albedo", "opacity"), 0.5, False),
            (True, ("albedo", "opacity"), 1.0, True), (True, ("albedo",), 0.5, True),
        ):
            with self.subTest(flag=flag, channels=channels, alpha=alpha):
                color = {"r": 1.0, "g": 1.0, "b": 1.0, "a": alpha, "type": "Color"}
                self._textured_bake({"albedo": (90, 90, 90)}, {"flags_transparent": flag, "albedo_color": color},
                                    channels=channels, target="all")
                tres, web, blender = self._bundles()
                self.assertEqual(tres.get("transparency"), "1" if expected else None)
                self.assertIs(web["transparent"], expected)
                self.assertEqual(web["opacity"], alpha if expected else 1.0)
                self.assertIs(blender["transparent"], expected)

    def test_opacity_without_albedo_noted_and_exports_scalars_only(self) -> None:
        for alpha, transparent in ((1.0, False), (0.5, True)):
            with self.subTest(alpha=alpha):
                color = {"r": 1.0, "g": 1.0, "b": 1.0, "a": alpha, "type": "Color"}
                report = self._textured_bake({}, {"flags_transparent": True, "albedo_color": color},
                                             channels=("opacity",), target="all")
                self.assertEqual(report["verdict"], "SHIP_WITH_NOTES", report["findings"])
                self.assertEqual([f["code"] for f in report["findings"]], ["UNWIRED_ALBEDO", "OPACITY_WITHOUT_ALBEDO"])
                self.assertEqual([Path(f["path"]).name for f in report["files"]],
                                 ["solid.tres", "solid.material.json", "solid.blender.json"])
                tres, web, blender = self._bundles()
                self.assertEqual(tres.get("transparency"), "1" if transparent else None)
                self.assertEqual((web["transparent"], web["opacity"]), (transparent, alpha))
                self.assertIs(blender["transparent"], transparent)
        # Any other wired channel must still produce a map.
        with self.assertRaisesRegex(mm_backend.BackendError, "without any output PNG maps"):
            self._textured_bake({}, {}, channels=("albedo", "opacity"))

    def test_missing_scalars_match_material_maker_exports(self) -> None:
        omit = ("metallic", "depth_scale", "sss")
        grey = (90, 90, 90)
        self._textured_bake({"heightmap": grey, "sss": grey}, {}, channels=("height", "sss"), omit=omit, target="all")
        tres, web, _ = self._bundles()
        self.assertEqual((tres["metallic"], web["metalness"]), ("0.0", 0.0))
        self.assertEqual((tres["heightmap_scale"], web["displacementScale"]), ("12.5", 0.5))
        self.assertEqual(tres["subsurf_scatter_strength"], "1.0")

    def test_missing_metallic_scalar_keeps_wired_texture(self) -> None:
        from PIL import Image

        report = self._textured_bake({"orm": (200, 100, 80)}, {}, omit=("metallic",), target="all")
        self.assertEqual(report["findings"], [])
        for path in ("godot/solid_orm.png", "web/solid_orm.png", "blender/T_Solid_ORM.png"):
            with self.subTest(path=path), Image.open(self.root / "out" / path) as image:
                self.assertEqual(image.getpixel((0, 0)), (200, 100, 80))

    def test_wrong_map_dimensions_refused_without_outputs(self) -> None:
        for pixels in ((128, 128), (256, 128), (128, 256)):
            with self.subTest(pixels=pixels):
                report = self._textured_bake({"albedo": (200, 100, 80)}, {}, size=256, pixels=pixels)
                self.assertEqual(report["verdict"], "NO_SHIP")
                self.assertEqual([(f["code"], f["object"]) for f in report["findings"] if f["severity"] == "error"],
                                 [("WRONG_DIMENSIONS", "solid_albedo.png")])
                self.assertEqual(report["files"], [])

    def test_bake_scales_exported_orm_pixels(self) -> None:
        from PIL import Image

        report = self._textured_bake({"orm": (200, 100, 80)}, {"ao": 0.5, "roughness": 0.5, "metallic": 0.5}, target="all")
        self.assertEqual(report["verdict"], "SHIP", report["findings"])
        for path in ("godot/solid_orm.png", "web/solid_orm.png", "blender/T_Solid_ORM.png"):
            with self.subTest(path=path), Image.open(self.root / "out" / path) as image:
                self.assertEqual(image.getpixel((0, 0)), (228, 50, 40))

    def test_web_displacement_requires_positive_depth_scale(self) -> None:
        for depth, texture in ((0.0, None), (0.25, "solid_height.png")):
            with self.subTest(depth=depth):
                self._textured_bake({"heightmap": (90, 90, 90)}, {"depth_scale": depth}, target="web")
                web = json.loads((self.root / "out/solid.material.json").read_text())
                self.assertTrue((self.root / "out/solid_height.png").is_file())
                self.assertEqual(web["textures"]["displacementMap"], texture)
                self.assertEqual(web["material"]["displacementScale"], depth)

    def test_exported_webp_dimensions_checked_against_report(self) -> None:
        self._textured_bake({"albedo": (200, 100, 80)}, {}, target="web", webp=True)
        path = self.root / "out/export_report.json"
        self.assertEqual(qa_mod.check_report(path)["errors"], [])
        report = json.loads(path.read_text())
        rec, = (r for r in report["files"] if r["path"].endswith(".webp"))
        rec["width"] += 1
        path.write_text(json.dumps(report))
        check = qa_mod.check_report(path)
        self.assertEqual(check["verdict"], "NO_SHIP")
        self.assertEqual([e.split(":")[0] for e in check["errors"]], ["DIM_MISMATCH"])

    def test_resource_prefix_joined_with_one_separator(self) -> None:
        scalars = export_mod._material_scalars(graph_mod.create_empty())
        for prefix, path in ((None, "foo.png"), ("res://", "res://foo.png"), ("res://a/b", "res://a/b/foo.png")):
            with self.subTest(prefix=prefix):
                tres = export_mod._build_godot_tres("foo", {"albedo": "foo.png"}, scalars, prefix)
                self.assertIn(f' path="{path}" ', tres)

    def test_failed_godot_import_fails_closed_even_if_script_passes(self) -> None:
        godot = self.root / "godot"
        godot.write_text('#!/bin/sh\ncase "$*" in *--import*) exit 1;; esac\necho TRES_CHECK_OK:StandardMaterial3D\n')
        godot.chmod(0o755)
        report = self._scalar_bake(godot_bin=str(godot))
        self.assertEqual(report["verdict"], "NO_SHIP")
        self.assertEqual(report["godot_check"]["returncode"], 1)
        self.assertIn("GODOT_TRES_LOAD_FAIL", report["errors"][0])

    def test_godot_exit_zero_without_check_marker_fails_closed(self) -> None:
        godot = self.root / "godot"
        for output, ok in (("TRES_CHECK_OK:StandardMaterial3D", True), ("TRES_CHECK_OK:ORMMaterial3D", False),
                           ("Godot Engine", False)):
            with self.subTest(output=output):
                godot.write_text(f"#!/bin/sh\necho {output}\n")
                godot.chmod(0o755)
                report = self._scalar_bake(godot_bin=str(godot))
                self.assertEqual((report["godot_check"]["returncode"], report["godot_check"]["ok"]), (0, ok))
                self.assertEqual([e.split()[0] for e in report["errors"]], [] if ok else ["GODOT_TRES_LOAD_FAIL"])
                self.assertEqual(report["verdict"] == "NO_SHIP", not ok)

    def test_missing_requested_godot_fails_closed(self) -> None:
        report = self._scalar_bake(godot_bin=str(self.root / "missing-godot"))
        self.assertEqual(report["verdict"], "NO_SHIP")
        self.assertFalse(report["godot_check"]["ok"])
        self.assertIn("GODOT_TRES_LOAD_FAIL", report["errors"][0])

    def test_scalar_only_material_preserves_properties_without_textures(self) -> None:
        report = self._scalar_bake(target="all", run_qa=True)
        self.assertEqual(report["verdict"], "SHIP_WITH_NOTES", report)
        self.assertIsNone(report["qa"])
        tres = (self.root / "godot/solid.tres").read_text()
        self.assertIn("roughness = 0.25", tres)
        self.assertIn("metallic = 1.0", tres)
        self.assertNotIn("ExtResource", tres)
        self.assertTrue(tres.startswith('[gd_resource type="StandardMaterial3D" '), tres)
        web = json.loads((self.root / "web/solid.material.json").read_text())
        self.assertFalse(any(web["textures"].values()))
        self.assertEqual(web["material"]["roughness"], 0.25)
        self.assertEqual(web["material"]["metalness"], 1.0)
        self.assertEqual(qa_mod.check_report(self.root / "export_report.json")["errors"], [])

    @unittest.skipUnless(shutil.which("godot"), "Godot not installed")
    def test_real_godot_accepts_orm_material_and_rejects_malformed(self) -> None:
        report = self._textured_bake({"albedo": (200, 100, 80), "orm": (200, 100, 80)}, {}, godot_bin="godot")
        self.assertEqual(report["verdict"], "SHIP", report)
        self.assertIn("TRES_CHECK_OK:ORMMaterial3D", report["godot_check"]["detail"])
        tres = self.root / "out/solid.tres"
        self.assertTrue(tres.read_text().startswith('[gd_resource type="ORMMaterial3D" '))
        tres.write_text(tres.read_text().replace("[resource]", "[broken"))
        self.assertFalse(export_mod.verify_godot_tres(tres)["ok"])

    def test_orm_multipliers_applied_once_including_prefilled_metallic(self) -> None:
        from PIL import Image

        path = self.root / "orm.png"
        for wired, blue, expected in ((True, 80, 40), (False, 128, 128)):
            with self.subTest(wired=wired):
                Image.new("RGB", (2, 2), (120, 200, blue)).save(path)
                factors = {"ao_strength": 0.5, "roughness": 0.25, "metallic": 0.5, "wired": {"metallic": wired}}
                self.assertEqual(export_mod._apply_orm_scalars(path, factors), [])
                with Image.open(path) as image:
                    self.assertEqual(image.getpixel((0, 0)), (188, 50, expected))
                for key in ("ao_strength", "roughness", "metallic"):
                    self.assertEqual(factors[key], 1.0)

    def test_ao_strength_blends_towards_white(self) -> None:
        from PIL import Image

        path = self.root / "orm.png"
        # R is 255 when AO is unwired, and must stay there at any strength.
        for strength, red, expected in ((0.0, 0, 255), (0.0, 100, 255), (0.5, 0, 128), (0.5, 100, 178),
                                        (0.5, 255, 255), (1.0, 100, 100)):
            with self.subTest(strength=strength, red=red):
                Image.new("RGB", (2, 2), (red, 200, 80)).save(path)
                # A roughness below 1 keeps the strength 1.0 case from returning early.
                scalars = {"ao_strength": strength, "roughness": 0.5, "metallic": 1.0, "wired": {"metallic": True}}
                self.assertEqual(export_mod._apply_orm_scalars(path, scalars), [])
                with Image.open(path) as image:
                    self.assertEqual(image.getpixel((0, 0)), (expected, 100, 80))
                self.assertEqual(scalars["ao_strength"], 1.0)

    def test_webp_emission_displacement_and_godot_subsurface_binding(self) -> None:
        from PIL import Image

        staged = {}
        for channel in ("emission", "height", "orm", "sss"):
            staged[channel] = self.root / f"{channel}.png"
            staged[channel].write_bytes(_png_bytes())
        scalars = export_mod._material_scalars(graph_mod.create_empty())
        scalars.update(emission_energy=2.5, depth_scale=0.2, sss=0.75)
        web = self.root / "web"
        export_mod._write_web_bundle(staged, web, self.root, "toy", scalars, 1, webp=True)
        data = json.loads((web / "toy.material.json").read_text())
        self.assertEqual(data["textures"]["emissiveMap"], "toy_emission.webp")
        self.assertEqual(data["textures"]["displacementMap"], "toy_height.webp")
        self.assertEqual(data["material"]["emissive"], [1, 1, 1])
        self.assertEqual(data["material"]["emissiveIntensity"], 2.5)
        self.assertEqual(data["material"]["displacementScale"], 0.2)
        self.assertEqual(set(data["sha256"]), {"toy_emission.webp", "toy_height.webp", "toy_orm.webp"})
        for name, digest in data["sha256"].items():
            self.assertEqual(hashlib.sha256((web / name).read_bytes()).hexdigest(), digest)
            with Image.open(web / name) as image:
                self.assertEqual(image.format, "WEBP")
                if name == "toy_orm.webp":
                    self.assertEqual(image.getpixel((0, 0)), (16, 32, 48))
        tres = export_mod._build_godot_tres("toy", {"sss": "toy_sss.png"}, scalars, None)
        self.assertIn('path="toy_sss.png" id="1"', tres)
        self.assertIn("subsurf_scatter_enabled = true", tres)
        self.assertIn("subsurf_scatter_strength = 0.75", tres)
        self.assertIn('subsurf_scatter_texture = ExtResource("1")', tres)


class TestReportIntegrity(TempCase):
    def test_malformed_report_fields_and_artifact_escapes_fail_closed(self) -> None:
        out = self.root / "out"
        out.mkdir()
        report = out / "report.json"
        payload = b"data"
        (out / "x").write_bytes(payload)
        (self.root / "x").write_bytes(payload)
        (out / "link").symlink_to(self.root / "x")
        rec = {"path": "x", "bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest()}
        valid = {"verdict": "SHIP", "errors": [], "files": [rec],
                 "provenance": "real_run", "source_sha256": "a" * 64}
        report.write_text(json.dumps(valid))
        self.assertEqual(qa_mod.check_report(report)["verdict"], "SHIP")
        for change, code in (
            ({"files": []}, "EMPTY_OUTPUTS"), ({"files": None}, "EMPTY_OUTPUTS"),
            ({"files": [None]}, "INVALID_FILE"),
            ({"files": [{"path": "x", "bytes": len(payload)}]}, "INVALID_SHA256"),
            ({"files": [dict(rec, sha256="z" * 64)]}, "INVALID_SHA256"),
            ({"files": [dict(rec, sha256="0" * 64)]}, "HASH_MISMATCH"),
            ({"files": [dict(rec, path="../x")]}, "UNSAFE_PATH"),
            ({"files": [dict(rec, path="link")]}, "UNSAFE_PATH"),
            ({"files": [dict(rec, bytes=len(payload) + 1)]}, "SIZE_MISMATCH"),
            ({"verdict": "MAYBE"}, "INVALID_VERDICT"),
            ({"artifact_root": None}, "INVALID_ARTIFACT_ROOT"),
            ({"artifact_root": ""}, "INVALID_ARTIFACT_ROOT"),
            # The files exist under this absolute root, so only the root check can refuse it.
            ({"artifact_root": str(out)}, "INVALID_ARTIFACT_ROOT"),
            ({"artifact_root": "C:\\out"}, "INVALID_ARTIFACT_ROOT"),
            ({"artifact_root": "c:out"}, "INVALID_ARTIFACT_ROOT"),
            ({"artifact_root": "\\\\srv\\out"}, "INVALID_ARTIFACT_ROOT"),
            ({"provenance": "validated_only"}, "INVALID_PROVENANCE"),
            ({"provenance": "validation_failed"}, "INVALID_PROVENANCE"),
            ({"provenance": None}, "INVALID_PROVENANCE"),
            ({"source_sha256": None}, "INVALID_SOURCE_SHA256"),
            ({"source_sha256": "a" * 63}, "INVALID_SOURCE_SHA256"),
            ({"source_sha256": "g" * 64}, "INVALID_SOURCE_SHA256"),
            ({"findings": [{"severity": "error"}]}, "FINDING_VERDICT_MISMATCH"),
            ({"findings": None}, "INVALID_FINDINGS"),
            ({"findings": ["boom"]}, "INVALID_FINDINGS"),
            ({"findings": [{"severity": 1}]}, "INVALID_FINDINGS"),
            ({"godot_check": {"ok": False}}, "GODOT_CHECK_FAILED"),
        ):
            with self.subTest(change=change):
                report.write_text(json.dumps({**valid, **change}))
                check = qa_mod.check_report(report)
                self.assertEqual(check["verdict"], "NO_SHIP", check)
                self.assertEqual([e.split(":")[0] for e in check["errors"]], [code])
        for key, code in (("provenance", "INVALID_PROVENANCE"), ("source_sha256", "INVALID_SOURCE_SHA256")):
            with self.subTest(missing=key):
                report.write_text(json.dumps({k: v for k, v in valid.items() if k != key}))
                self.assertEqual([e.split(":")[0] for e in qa_mod.check_report(report)["errors"]], [code])
        for check in ("bad", {}, {"ok": 1}):
            with self.subTest(godot_check=check):
                report.write_text(json.dumps({**valid, "godot_check": check}))
                self.assertEqual([e.split(":")[0] for e in qa_mod.check_report(report)["errors"]],
                                 ["INVALID_GODOT_CHECK", "GODOT_CHECK_FAILED"])
        report.write_text(json.dumps({**valid, "errors": ["boom"]}))
        check = qa_mod.check_report(report)
        self.assertEqual(check["verdict"], "NO_SHIP")
        self.assertEqual([e.split(":")[0] for e in check["errors"]], ["VERDICT_ERROR_MISMATCH", "boom"])

    def test_parent_artifact_root_and_uppercase_source_hash_accepted(self) -> None:
        source = self.root / "source.ptex"
        source.write_bytes(b"graph")
        (self.root / "x").write_bytes(b"data")
        report = self.root / "reports/report.json"
        report.parent.mkdir()
        data = {"verdict": "SHIP", "errors": [], "artifact_root": "..", "provenance": "real_run",
                "source_sha256": hashlib.sha256(b"graph").hexdigest().upper(), "godot_check": {"ok": True},
                "findings": [{"severity": "note"}],
                "files": [{"path": "x", "bytes": 4, "sha256": hashlib.sha256(b"data").hexdigest()}]}
        report.write_text(json.dumps(data))
        self.assertEqual(qa_mod.check_report(report, source_ptex=source), {"verdict": "SHIP", "errors": [], "notes": []})
        source.write_bytes(b"changed")
        self.assertEqual([e.split(":")[0] for e in qa_mod.check_report(report, source_ptex=source)["errors"]],
                         ["SOURCE_HASH_MISMATCH"])

    def test_webp_dimensions_and_corruption(self) -> None:
        from PIL import Image

        path = self.root / "tile.webp"
        report = self.root / "report.json"
        size = (37, 21)
        for chunk, mode, options in ((b"VP8 ", "RGB", {}), (b"VP8L", "RGB", {"lossless": True}), (b"VP8X", "RGBA", {})):
            Image.new(mode, size, (200, 100, 50, 128)[:len(mode)]).save(path, format="WEBP", **options)
            good = path.read_bytes()
            self.assertEqual(good[12:16], chunk)
            self.assertEqual(qa_mod._inspect_webp_dimensions(path), size)
            for name, data in (("intact", good), ("truncated", good[:-2]), ("header only", good[:16]),
                               ("bad magic", b"JUNK" + good[4:]), ("bad chunk", good[:12] + b"JUNK" + good[16:])):
                with self.subTest(chunk=chunk, name=name):
                    path.write_bytes(data)
                    rec = {"path": path.name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                           "width": size[0], "height": size[1]}
                    report.write_text(json.dumps({"verdict": "SHIP", "errors": [], "files": [rec],
                                                  "provenance": "real_run", "source_sha256": "a" * 64}))
                    errors = [e.split(":")[0] for e in qa_mod.check_report(report)["errors"]]
                    self.assertEqual(errors, [] if name == "intact" else ["INVALID_WEBP"])

    def test_qa_refuses_empty_sheet(self) -> None:
        sss = self.root / "tile_sss.png"
        sss.write_bytes(_png_bytes())
        out = self.root / "qa"
        for maps in ({"sss": sss}, {"albedo": self.root / "missing.png"}):
            with self.subTest(maps=list(maps)), self.assertRaisesRegex(ValueError, "No QA-renderable"):
                qa_mod.generate_qa(maps, out)
        with self.assertRaisesRegex(ValueError, "No recognized PBR maps"):
            qa_mod.generate_qa_from_dir(self.root, out)
        self.assertFalse(out.exists())

    def test_map_discovery_requires_exact_stem(self) -> None:
        wall = self.root / "brick_wall_albedo.png"
        wall.write_bytes(_png_bytes())
        self.assertEqual(qa_mod._discover_maps(self.root, "brick"), {})
        self.assertEqual(qa_mod._discover_maps(self.root, "brick_wall"), {"albedo": wall})
        brick = self.root / "brick_albedo.png"
        brick.write_bytes(_png_bytes())
        self.assertEqual(qa_mod._discover_maps(self.root, "brick"), {"albedo": brick})
        # The other material sorts first, so a loose T_* match would pick it.
        (self.root / "T_OtherMat_BC.png").write_bytes(_png_bytes())
        self.assertEqual(qa_mod._discover_maps(self.root, "target_mat"), {})
        target = self.root / "T_TargetMat_BC.png"
        target.write_bytes(_png_bytes())
        self.assertEqual(qa_mod._discover_maps(self.root, "target_mat"), {"albedo": target})


class TestQaMetricsAndCompare(TempCase):
    """Emission tiling, relief and speck metrics from #32, and `qa compare` from #33."""

    def _maps(self, folder: str = "maps", size: int = 16, **colors: tuple[int, int, int]) -> dict[str, Path]:
        from PIL import Image

        out = self.root / folder
        out.mkdir(parents=True, exist_ok=True)
        maps = {channel: out / f"m_{channel}.png" for channel in colors}
        for channel, path in maps.items():
            Image.new("RGB", (size, size), colors[channel]).save(path)
        return maps

    def test_emission_tiled_at_bake_resolution(self) -> None:
        from PIL import Image

        flat = {"albedo": (200, 40, 40), "normal": (128, 128, 255), "emission": (0, 250, 90)}
        for size, tile in ((256, 256), (1024, 512)):
            for channels in (("emission",), ("albedo", "normal", "emission")):
                with self.subTest(size=size, channels=channels):
                    maps = self._maps(size=size, **{channel: flat[channel] for channel in channels})
                    report = qa_mod.generate_qa(maps, self.root / "qa")
                    with Image.open(report["tile_2x2"]) as sheet:
                        self.assertEqual(sheet.size, (len(channels) * 2 * tile, 2 * tile + qa_mod.LABEL_H))
                        for panel, channel in enumerate(channels):
                            left = panel * 2 * tile
                            body = sheet.crop((left, qa_mod.LABEL_H, left + 2 * tile, sheet.height))
                            self.assertEqual(body.getcolors(), [(4 * tile * tile, flat[channel])], channel)

    def test_mean_normal_tilt_flagged_above_35_degrees(self) -> None:
        for blue, tilt, steep in ((255, 0.0, False), (232, 34.95, False), (231, 35.73, True), (128, 89.78, True)):
            with self.subTest(blue=blue):
                report = qa_mod.generate_qa(self._maps(normal=(128, 128, blue)), self.root / "qa")
                self.assertAlmostEqual(report["metrics"]["normal_mean_tilt_deg"], tilt, delta=0.05)
                self.assertEqual([note.split(":")[0] for note in report["notes"]],
                                 ["STEEP_NORMAL_MAP"] if steep else [])
        report = qa_mod.generate_qa(self._maps(emission=(9, 9, 9)), self.root / "qa")
        self.assertIsNone(report["metrics"]["normal_mean_tilt_deg"])

    def test_isolated_black_specks_counted_across_edges(self) -> None:
        from PIL import Image

        def measure(*pixels: tuple[int, int], channel: str = "albedo") -> tuple[int, list[str]]:
            maps = self._maps(**{channel: (200, 200, 200)})
            with Image.open(maps[channel]) as source:
                image = source.copy()
            for xy in pixels:
                image.putpixel(xy, (0, 0, 0))
            image.save(maps[channel])
            report = qa_mod.generate_qa(maps, self.root / "qa")
            return report["metrics"]["black_speck_count"], [note.split(":")[0] for note in report["notes"]]

        flagged = ["ISOLATED_BLACK_SPECKS"]
        # A corner, a right-edge and a bottom-edge pixel need wrapped neighbors.
        self.assertEqual(measure((0, 0), (15, 7), (7, 15)), (3, flagged))
        self.assertEqual(measure((0, 0), (15, 7), (7, 15), channel="orm"), (3, flagged))
        self.assertEqual(measure((0, 0), (8, 8)), (2, []))
        self.assertEqual(measure((4, 4), (5, 4), (4, 5), (5, 5)), (0, []))
        # These pairs only touch each other across the tile border.
        self.assertEqual(measure((0, 4), (15, 4), (9, 0), (9, 15)), (0, []))

    def test_compare_renders_two_labeled_rows(self) -> None:
        from PIL import Image

        flat = {"albedo": (180, 60, 60), "orm": (255, 100, 0), "height": (90, 90, 90)}
        # A bake keeps its canonical maps in godot/; loose files beside it must be ignored.
        self._maps("before/godot", normal=(128, 128, 255), **flat)
        self._maps("before", normal=(255, 128, 128))
        # This normal faces away from the upper-left key light.
        self._maps("after", normal=(230, 60, 180), **flat)
        out, tile = self.root / "sheets/compare.png", 64
        code, result, stderr = self._main("qa", "compare", str(self.root / "before"), str(self.root / "after"),
                                          "--out", str(out), "--tile", str(tile))
        self.assertEqual(code, EXIT_SHIP, stderr)
        self.assertEqual(Path(result["output"]), out)
        self.assertLess(result["before_metrics"]["normal_mean_tilt_deg"], 1)
        self.assertGreater(result["after_metrics"]["normal_mean_tilt_deg"], 35)
        self.assertEqual(result["after_metrics"]["black_speck_count"], 0)
        with Image.open(out) as sheet:
            row = qa_mod.LABEL_H + tile
            self.assertEqual(sheet.size, (6 * tile, qa_mod.LABEL_H + 2 * row))

            def cell(col: int, index: int) -> tuple[int, int, int]:
                return sheet.getpixel((col * tile + tile // 2, qa_mod.LABEL_H + index * row + row - tile // 2))

            for index, normal in enumerate(((128, 128, 255), (230, 60, 180))):
                self.assertEqual([cell(col, index) for col in range(5)],
                                 [flat["albedo"], normal, (255,) * 3, (100,) * 3, flat["height"]])
                top = qa_mod.LABEL_H + index * row
                caption = sheet.crop((0, top, sheet.width, top + qa_mod.LABEL_H))
                self.assertGreater(caption.convert("L").getextrema()[1], 150, "row caption is missing")
            self.assertGreater(sum(cell(5, 0)), sum(cell(5, 1)) + 60, "the lit preview must react to the normal map")

            self.assertGreater(sum(cell(5, 0)), sum(cell(5, 1)) + 60, "the lit preview must react to the normal map")

    def test_lit_preview_responds_to_metallic_channel(self) -> None:
        from PIL import Image

        for label, albedo in (("steel", (194, 194, 194)), ("gold", (255, 220, 120))):
            with self.subTest(material=label):
                base = {
                    "albedo": Image.new("RGB", (32, 32), albedo),
                    "normal": Image.new("RGB", (32, 32), (100, 150, 235)),
                }
                diel = qa_mod._lit_preview({**base, "orm": Image.new("RGB", (32, 32), (255, 90, 0))}, 32)
                metal = qa_mod._lit_preview({**base, "orm": Image.new("RGB", (32, 32), (255, 90, 255))}, 32)
                self.assertNotEqual(diel.tobytes(), metal.tobytes(), "ORM.B must affect _lit_preview")
                mr, mg, mb = metal.getpixel((16, 16))
                dr, dg, db = diel.getpixel((16, 16))
                if label == "gold":
                    self.assertGreater(mr - mb, 40, "gold conductor reflection must stay warm-tinted")
                self.assertGreater(abs(mr - dr) + abs(mg - dg) + abs(mb - db), 15)

    def test_contact_sheet_lit_preview_and_descriptive_albedo_metrics(self) -> None:
        from PIL import Image

        # Extreme white, dark, and saturated albedos must emit zero new QA notes.
        for label, rgb in (("white", (255, 255, 255)), ("dark", (15, 15, 15)), ("sat", (255, 20, 0))):
            with self.subTest(albedo=label):
                maps = self._maps(folder=f"alb_{label}", albedo=rgb, orm=(255, 120, 0), normal=(128, 128, 255))
                report = qa_mod.generate_qa(maps, self.root / f"qa_{label}")
                self.assertEqual(report["notes"], [])
                self.assertIn("LIT PREVIEW", report["channels"])
                self.assertIn("luma=", report["channels"]["ALBEDO"])
                m = report["metrics"]
                for key in (
                    "albedo_srgb_luma_mean",
                    "albedo_srgb_luma_p05",
                    "albedo_srgb_luma_p95",
                    "albedo_linear_luma_mean",
                    "albedo_sat_mean",
                    "albedo_sat_p95",
                    "albedo_box16_luma_std",
                    "albedo_srgb_luma_mean_dielectric",
                ):
                    self.assertIsNotNone(m[key], key)
                self.assertIsNone(m["albedo_srgb_luma_mean_metallic"])

        # Mixed metallic/dielectric ORM reports both split luma means.
        mixed_maps = self._maps(folder="mixed", size=16, albedo=(100, 100, 100), orm=(255, 128, 0))
        alb = Image.open(mixed_maps["albedo"]).convert("RGB")
        orm = Image.open(mixed_maps["orm"]).convert("RGB")
        for y in range(16):
            for x in range(8):
                alb.putpixel((x, y), (200, 200, 200))
                orm.putpixel((x, y), (255, 90, 255))
        alb.save(mixed_maps["albedo"])
        orm.save(mixed_maps["orm"])
        mixed_rep = qa_mod.generate_qa(mixed_maps, self.root / "qa_mixed")
        self.assertAlmostEqual(mixed_rep["metrics"]["albedo_srgb_luma_mean_metallic"], 200.0, delta=0.5)
        self.assertAlmostEqual(mixed_rep["metrics"]["albedo_srgb_luma_mean_dielectric"], 100.0, delta=0.5)

        # Missing albedo sets all albedo metric fields to None.
        no_alb = qa_mod.generate_qa(self._maps(folder="no_alb", emission=(10, 200, 30)), self.root / "qa_no_alb")
        self.assertIsNone(no_alb["metrics"]["albedo_srgb_luma_mean"])
        self.assertIsNone(no_alb["metrics"]["albedo_sat_mean"])
        self.assertIsNone(no_alb["metrics"]["albedo_box16_luma_std"])
        self.assertIn("LIT PREVIEW", no_alb["channels"])

    def test_compare_refuses_a_directory_without_maps(self) -> None:
        self._maps("bake", albedo=(1, 2, 3))
        empty, out = self.root / "empty", self.root / "compare.png"
        empty.mkdir()
        (empty / "notes.png").write_bytes(_png_bytes())
        for pair in ((self.root / "bake", empty), (empty, self.root / "bake")):
            with self.subTest(pair=[path.name for path in pair]):
                with self.assertRaisesRegex(ValueError, "No recognized PBR maps found in .*empty"):
                    qa_mod.compare_qa(*pair, out)
                code, result, stderr = self._main("qa", "compare", *map(str, pair), "--out", str(out))
                self.assertEqual((code, result), (EXIT_ERROR, None))
                self.assertIn("No recognized PBR maps", json.loads(stderr)["error"])
                self.assertFalse(out.exists())

    def test_compare_tile_is_bounded(self) -> None:
        bake, out = self._maps("bake", albedo=(1, 2, 3))["albedo"].parent, self.root / "compare.png"
        for tile in (True, 0, -1, 15, 1025, 10000, 64.0):
            # Refused before Pillow is even loaded, so no sheet can be allocated.
            with (self.subTest(tile=tile), patch.object(qa_mod, "_pillow", side_effect=AssertionError("too late")),
                  self.assertRaisesRegex(ValueError, "tile must be an integer between")):
                qa_mod.compare_qa(bake, bake, out, tile=tile)
        self.assertFalse(out.exists())
        qa_mod.compare_qa(bake, bake, out, tile=16)
        self.assertTrue(out.is_file())

    def test_compare_refuses_symlinked_inputs(self) -> None:
        good, out = self._maps("good", albedo=(1, 2, 3))["albedo"].parent, self.root / "compare.png"
        secret = self._maps("outside", albedo=(9, 9, 9))["albedo"]
        for name in ("linked_dir", "linked_map", "linked_inside"):
            # The loose map must not be used as a fallback for the refused one.
            self._maps(name, albedo=(1, 2, 3))
        (self.root / "linked_dir/godot").symlink_to(secret.parent)
        (self.root / "linked_map/godot").mkdir()
        (self.root / "linked_map/godot/m_albedo.png").symlink_to(secret)
        (self.root / "linked_inside/a_albedo.png").symlink_to("m_albedo.png")
        for name, error in (("linked_dir", "symlinked map directory"), ("linked_map", "symlinked map:"),
                            ("linked_inside", "symlinked map:")):
            for pair in ((self.root / name, good), (good, self.root / name)):
                with self.subTest(pair=[path.name for path in pair]):
                    with self.assertRaisesRegex(ValueError, error):
                        qa_mod.compare_qa(*pair, out)
                    self.assertFalse(out.exists())

    def test_compare_refuses_unsafe_outputs(self) -> None:
        before = self._maps("before/godot", albedo=(1, 2, 3))["albedo"]
        after = self._maps("after", albedo=(4, 5, 6))["albedo"]
        outside, link, hard = self.root / "outside.png", self.root / "link.png", self.root / "hard.png"
        outside.write_bytes(b"outside")
        link.symlink_to(outside)
        hard.hardlink_to(after)
        originals = {path: path.read_bytes() for path in (before, after, outside)}
        for out, error in ((link, "symlinked output"), (self.root / "after", "is a directory"),
                           (before, "overwrite an input map"), (after, "overwrite an input map"),
                           (hard, "overwrite an input map")):
            with self.subTest(out=out.name), self.assertRaisesRegex(ValueError, error):
                qa_mod.compare_qa(self.root / "before", self.root / "after", out)
            self.assertEqual({path: path.read_bytes() for path in originals}, originals)

    def test_compare_decompression_bomb_is_a_clean_error(self) -> None:
        bake, out = self.root / "bake", self.root / "compare.png"
        bake.mkdir()
        (bake / "m_albedo.png").write_bytes(_bomb_png())
        with self.assertRaisesRegex(ValueError, "m_albedo.png: .*decompression bomb"):
            qa_mod.compare_qa(bake, bake, out)
        proc = _run_cli("qa", "compare", str(bake), str(bake), "--out", str(out), "--json")
        self.assertEqual((proc.returncode, proc.stdout), (EXIT_ERROR, ""))
        self.assertNotIn("Traceback", proc.stderr)
        self.assertIn("decompression bomb", json.loads(proc.stderr)["error"])
        self.assertFalse(out.exists())


class TestRealMaterialMakerBake(unittest.TestCase):
    def _check_mask(self, folder: Path, rid: str) -> None:
        from PIL import Image, ImageStat

        channel, low, high = {
            "painted_metal": ("B", 50, 200),
            "leather_quilted": ("G", 100, 150),
        }[rid]
        with Image.open(folder / f"{rid}_orm.png") as orm, Image.open(folder / f"{rid}_albedo.png") as albedo:
            self.assertEqual(orm.size, (256, 256))
            self.assertEqual(albedo.size, orm.size)
            band = orm.getchannel(channel)
            low_mask = band.point(lambda x: 255 if x < low else 0)
            high_mask = band.point(lambda x: 255 if x > high else 0)
            for mask in (low_mask, high_mask):
                self.assertGreater(mask.histogram()[255], 256, "expected a substantial sample in each region")
            if rid == "painted_metal":
                red, green, blue = ImageStat.Stat(albedo.convert("RGB"), low_mask).mean
                self.assertGreater(green, max(red, blue), "painted regions should be green")
                luminance = albedo.convert("L")
                self.assertGreater(ImageStat.Stat(luminance, high_mask).mean[0],
                                   ImageStat.Stat(luminance, low_mask).mean[0] + 50, rid)

    def _check_height(self, folder: Path, rid: str) -> None:
        """White height must mean raised, both against the OpenGL normal map and on the quilted pads."""
        from PIL import Image, ImageStat

        with (Image.open(folder / f"{rid}_height.png") as height_image,
              Image.open(folder / f"{rid}_normal.png") as normal_image,
              Image.open(folder / f"{rid}_orm.png") as orm):
            height, normal = height_image.convert("L"), normal_image.convert("RGB")
            roughness = orm.getchannel("G")
        size = height.width
        h, n = height.load(), normal.load()
        for name, channel, dx, dy, sign in (("X/red", 0, 1, 0, -1), ("Y/green", 1, 0, 1, 1)):
            total = magnitude = 0
            for y in range(size):
                for x in range(size):
                    slope = h[(x + dx) % size, (y + dy) % size] - h[x - dx, y - dy]
                    product = slope * (n[x, y][channel] - 128)
                    total += product
                    magnitude += abs(product)
            self.assertGreater(magnitude, 0, f"{rid} {name}: no slopes to compare")
            self.assertGreater(sign * total / magnitude, 0.5, f"{rid} {name}: height is inverted against the normal map")
        if rid == "leather_quilted":
            # Raised pads are polished and the stitched channels are rough.
            pads = roughness.point(lambda v: 255 if v < 100 else 0)
            channels = roughness.point(lambda v: 255 if v > 150 else 0)
            self.assertGreater(ImageStat.Stat(height, pads).mean[0],
                               ImageStat.Stat(height, channels).mean[0] + 50)

    def _check_godot_ao(self, godot_dir: Path, rid: str) -> None:
        """Read the property back from the resource Godot loaded, not from the .tres text."""
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp)
            (proj / "project.godot").write_text("config_version=5\n")
            shutil.copytree(godot_dir, proj / "assets/materials/toy")
            script = proj / "check_ao.gd"
            script.write_text(
                "extends SceneTree\n"
                "func _initialize() -> void:\n"
                f'\tvar mat := load("res://assets/materials/toy/{rid}.tres") as ORMMaterial3D\n'
                '\tprint("AO_CHECK:", mat.ao_enabled, ":", mat.orm_texture != null)\n'
                "\tquit()\n"
            )
            for args in (("--import",), ("--script", str(script))):
                proc = subprocess.run(["godot", "--headless", "--path", str(proj), *args],
                                      capture_output=True, text=True, timeout=60, check=False)
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertIn("AO_CHECK:true:true", proc.stdout, proc.stderr)
            self.assertNotIn("ERROR:", proc.stdout + proc.stderr)

    def test_scalar_only_bake_survives_godot_save_and_reload(self) -> None:
        mm_bin, _mm_dir = cat_mod.locate_material_maker()
        if mm_bin is None or shutil.which("godot") is None:
            self.skipTest("Material Maker or Godot not installed")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            doc = graph_mod.create_empty()
            doc["nodes"][0]["parameters"].update(metallic=1.0, roughness=0.25)
            src = graph_mod.save_ptex(doc, root / "solid.ptex")
            proc = _run_cli("bake", str(src), "--out", str(root / "out"), "--godot", "godot", "--json")
            self.assertEqual(proc.returncode, EXIT_SHIP_WITH_NOTES, proc.stdout + proc.stderr)
            tres = root / "out/solid.tres"
            self.assertTrue(tres.read_text().startswith('[gd_resource type="StandardMaterial3D" '))
            check = export_mod.verify_godot_tres(tres)
            self.assertTrue(check["ok"], check)

            # Read the values back from a file Godot saved, independently of verify_godot_tres.
            proj = root / "project"
            proj.mkdir()
            (proj / "project.godot").write_text("config_version=5\n")
            shutil.copy2(tres, proj / "solid.tres")
            script = proj / "reload.gd"
            script.write_text(
                "extends SceneTree\n"
                "func _initialize() -> void:\n"
                '\tResourceSaver.save(load("res://solid.tres"), "res://saved.tres")\n'
                '\tvar mat := ResourceLoader.load("res://saved.tres", "", ResourceLoader.CACHE_MODE_IGNORE) as BaseMaterial3D\n'
                '\tprint("RELOADED:%s:%.3f:%.3f" % [mat.get_class(), mat.metallic, mat.roughness])\n'
                "\tquit()\n"
            )
            proc = subprocess.run(["godot", "--headless", "--path", str(proj), "--script", str(script)],
                                  capture_output=True, text=True, timeout=60, check=False)
            self.assertIn("RELOADED:StandardMaterial3D:1.000:0.250", proc.stdout, proc.stderr)
            self.assertNotIn("ERROR:", proc.stdout + proc.stderr)

    def test_wired_height_and_depth_bake_with_opposite_polarity(self) -> None:
        mm_bin, _mm_dir = cat_mod.locate_material_maker()
        if mm_bin is None:
            self.skipTest("Material Maker not installed")
        from PIL import Image

        cat = cat_mod.Catalog()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            doc = graph_mod.create_empty()
            graph_mod.add_node(doc, "uniform_greyscale", "grey", {"color": 0.8}, catalog=cat)
            sources = {}
            for channel in ("height", "depth"):  # depth= must also drop the invert that height= added.
                graph_mod.wire_pbr(doc, {channel: "grey"}, cat)
                self.assertEqual("height_to_depth" in [n["name"] for n in doc["nodes"]], channel == "height")
                sources[channel] = graph_mod.save_ptex(doc, root / f"{channel}.ptex")

            def bake(channel: str) -> dict:
                return export_mod.bake_material(sources[channel], root / channel, size=64)

            with ThreadPoolExecutor(2) as pool:
                reports = dict(zip(sources, pool.map(bake, sources)))
            for channel, expected in (("height", 203), ("depth", 50)):
                with self.subTest(channel=channel):
                    self.assertEqual(reports[channel]["errors"], [])
                    with Image.open(root / channel / f"{channel}_height.png") as image:
                        low, high = image.convert("L").getextrema()
                    self.assertAlmostEqual(low, expected, delta=2)
                    self.assertAlmostEqual(high, expected, delta=2)

    def test_real_gpu_bake_all_targets_qa_godot_and_report_mutants(self) -> None:
        mm_bin, _mm_dir = cat_mod.locate_material_maker()
        if mm_bin is None:
            self.skipTest("Material Maker not installed")
        godot_bin = shutil.which("godot")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            for rid in ("toy_plastic", "block_wood", "leather_quilted", "painted_metal", "rubber_tread"):
                with self.subTest(recipe=rid):
                    ptex = tmp_p / f"{rid}.ptex"
                    iproc = _run_cli("recipe", "instantiate", rid, str(ptex), "--json")
                    self.assertIn(iproc.returncode, (EXIT_SHIP, EXIT_SHIP_WITH_NOTES), iproc.stderr)

                    out_dir = tmp_p / f"bake_{rid}"
                    bake_args = [
                        "bake",
                        str(ptex),
                        "--out",
                        str(out_dir),
                        "--target",
                        "all",
                        "--size",
                        "256",
                        "--qa",
                        "--json",
                    ]
                    report_path = out_dir / "export_report.json"
                    if rid == "toy_plastic":
                        bake_args.extend(["--res-prefix", "res://assets/materials/toy"])
                        if godot_bin:
                            bake_args.extend(["--godot", "godot"])
                    elif rid == "block_wood":
                        report_path = tmp_p / "reports" / "wood.json"
                        bake_args.extend(["--report", str(report_path)])
                    bproc = _run_cli(*bake_args, timeout=90)
                    self.assertEqual(bproc.returncode, EXIT_SHIP, f"stdout={bproc.stdout}\nstderr={bproc.stderr}")
                    report = json.loads(report_path.read_text(encoding="utf-8"))
                    self.assertFalse(Path(report["artifact_root"]).is_absolute())
                    self.assertEqual((report_path.parent / report["artifact_root"]).resolve(), out_dir.resolve())
                    self.assertEqual(report["provenance"], "real_run")
                    self.assertEqual(report["verdict"], "SHIP")

                    # Godot 4.8 format=3 ORMMaterial3D .tres
                    tres_path = out_dir / "godot" / f"{rid}.tres"
                    tres_text = tres_path.read_text(encoding="utf-8")
                    self.assertIn('type="ORMMaterial3D"', tres_text)
                    self.assertIn("format=3", tres_text)
                    self.assertIn('type="Texture2D"', tres_text)
                    self.assertIn("orm_texture = ExtResource(", tres_text)
                    if rid == "toy_plastic":
                        self.assertIn('path="res://assets/materials/toy/toy_plastic_albedo.png"', tres_text)
                        if godot_bin:
                            self.assertTrue(report["godot_check"]["ok"], report["godot_check"])
                            self._check_godot_ao(out_dir / "godot", rid)
                    if rid in ("leather_quilted", "painted_metal"):
                        self._check_mask(out_dir / "godot", rid)
                    if rid in ("leather_quilted", "rubber_tread"):
                        self._check_height(out_dir / "godot", rid)

                    # Three.js Web manifest
                    web_manifest = json.loads((out_dir / "web" / f"{rid}.material.json").read_text(encoding="utf-8"))
                    self.assertEqual(web_manifest["format"], "threejs_pbr")
                    self.assertEqual(web_manifest["textures"]["aoMap"], f"{rid}_orm.png")
                    self.assertEqual(web_manifest["textures"]["roughnessMap"], f"{rid}_orm.png")
                    self.assertEqual(web_manifest["textures"]["metalnessMap"], f"{rid}_orm.png")

                    # Blender surfacing naming
                    asset_camel = "".join(p.capitalize() for p in rid.split("_"))
                    self.assertTrue((out_dir / "blender" / f"T_{asset_camel}_BC.png").is_file())
                    self.assertTrue((out_dir / "blender" / f"T_{asset_camel}_ORM.png").is_file())
                    self.assertTrue((out_dir / "blender" / f"T_{asset_camel}_N.png").is_file())

                    # QA sheets
                    self.assertTrue((out_dir / "qa" / "contact_sheet.png").is_file())
                    self.assertTrue((out_dir / "qa" / "tile_2x2.png").is_file())

                    # Report passes fail-closed check
                    ok_chk = qa_mod.check_report(report_path, source_ptex=ptex)
                    self.assertEqual(ok_chk["verdict"], "SHIP", ok_chk)

            # Mutants on toy_plastic report: truncated PNG & mismatched source SHA-256 must fail NO_SHIP.
            tp_out = tmp_p / "bake_toy_plastic"
            tp_ptex = tmp_p / "toy_plastic.ptex"
            tp_ptex.write_text(tp_ptex.read_text(encoding="utf-8") + "\n", encoding="utf-8")
            bad_src = qa_mod.check_report(tp_out / "export_report.json", source_ptex=tp_ptex)
            self.assertEqual(bad_src["verdict"], "NO_SHIP")
            self.assertTrue(any("SOURCE_HASH_MISMATCH" in e for e in bad_src["errors"]), bad_src)

            albedo_fp = tp_out / "godot" / "toy_plastic_albedo.png"
            albedo_fp.write_bytes(b"corrupt")
            bad_png = qa_mod.check_report(tp_out / "export_report.json")
            self.assertEqual(bad_png["verdict"], "NO_SHIP")
            self.assertTrue(any("HASH_MISMATCH" in e or "INVALID_PNG" in e for e in bad_png["errors"]), bad_png)


if __name__ == "__main__":
    unittest.main()
