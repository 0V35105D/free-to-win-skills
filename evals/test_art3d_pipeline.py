#!/usr/bin/env python3
"""Live Blender 5.3 -> Godot 4.8 round trip for tools/art3d, plus planted-fault mutants.

Every fixture is built in a temp folder. Blender jobs are independent, so they run side by side.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
ART3D = REPO_ROOT / "tools" / "art3d"
RUNNER = ART3D / "run_art3d.py"
sys.path.insert(0, str(ART3D))
sys.dont_write_bytecode = True

import glb_check  # noqa: E402

FLAGS = ["--background", "--factory-startup", "--disable-autoexec", "--python-exit-code", "3"]

# Runs inside Blender. Each case starts from the same clean asset and changes one thing.
BUILDER = r'''
import sys
from pathlib import Path
import bpy
from mathutils import Matrix

OUT = Path(sys.argv[-1])

def image(name, data, size=2048):
    path = OUT / f"{name}.png"
    if not path.exists():
        new = bpy.data.images.new(name, size, size)
        new.generated_color = (0.9, 0.5, 0.1, 1)
        new.filepath_raw = str(path)
        new.file_format = "PNG"
        new.save()
        bpy.data.images.remove(new)
    img = bpy.data.images.load(str(path))
    img.colorspace_settings.name = "Non-Color" if data else "sRGB"
    return img

def material(orm_data=True, ao=True):
    mat = bpy.data.materials.new("MAT_Crate")
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    bsdf = next(n for n in nodes if n.type == "BSDF_PRINCIPLED")
    base = nodes.new("ShaderNodeTexImage"); base.image = image("T_Crate_BC", False)
    orm = nodes.new("ShaderNodeTexImage"); orm.image = image("T_Crate_ORM", orm_data)
    split = nodes.new("ShaderNodeSeparateColor")
    links.new(base.outputs["Color"], bsdf.inputs["Base Color"])
    links.new(orm.outputs["Color"], split.inputs[0])
    links.new(split.outputs["Green"], bsdf.inputs["Roughness"])
    links.new(split.outputs["Blue"], bsdf.inputs["Metallic"])
    if ao:
        tree = bpy.data.node_groups.new("glTF Material Output", "ShaderNodeTree")
        tree.interface.new_socket("Occlusion", socket_type="NodeSocketFloat")
        group = nodes.new("ShaderNodeGroup"); group.node_tree = tree
        links.new(split.outputs["Red"], group.inputs["Occlusion"])
    return mat

def cube(name, size=0.8, mat=None, at=(0, 0, 0)):
    bpy.ops.mesh.primitive_cube_add(size=size, location=at)
    obj = bpy.context.object
    obj.name = name
    obj.data.name = "Geo"
    if mat:
        obj.data.materials.append(mat)
    return obj

def rig(names, parents):
    data = bpy.data.armatures.new("Rig")
    arm = bpy.data.objects.new("ARM_Hero", data)
    bpy.context.scene.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    for i, name in enumerate(names):
        bone = data.edit_bones.new(name)
        bone.head, bone.tail = (0, 0, i * 0.1), (0, 0, i * 0.1 + 0.1)
    for name in names:
        if parents.get(name):
            data.edit_bones[name].parent = data.edit_bones[parents[name]]
    bpy.ops.object.mode_set(mode="OBJECT")
    return arm

def skin(obj, arm, bones):
    for bone in bones:
        obj.vertex_groups.new(name=bone).add(range(len(obj.data.vertices)), 1 / len(bones), "REPLACE")
    obj.parent = arm
    obj.modifiers.new("Armature", "ARMATURE").object = arm

def clean(**kwargs):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    crate = cube("SM_Crate", mat=material(**kwargs))
    proxy = cube("SM_Crate-convcolonly")
    proxy["godot_suffix"] = "convcolonly"
    return crate, proxy

def save(name):
    bpy.ops.wm.save_as_mainfile(filepath=str(OUT / f"{name}.blend"))

clean(); save("clean")
clean()[0].scale = (2, 1, 1); save("scale")
clean()[0].name = "SM_Car_Wheel"; save("wheel")
clean()[0].name = "Tyre_wheel.001"; save("wheel_numbered")
clean()[0].data.name = "Crate_col"; save("mesh_col")
clean()[1].name = "SM_Crate_proxy"; save("lost_suffix")
clean(orm_data=False); save("orm_srgb")
clean(ao=False); save("no_ao")
crate, _ = clean(); crate.data.polygons[0].flip(); save("flipped")
crate, _ = clean(); crate.data.flip_normals(); save("inside_out")
crate, _ = clean(); crate.data.uv_layers.remove(crate.data.uv_layers[0]); save("no_uv")
crate, _ = clean(); m = crate.modifiers.new("Sub", "SUBSURF"); m.subdivision_type = "SIMPLE"; m.levels = 7; save("over_budget")
crate, _ = clean(); crate.name = "SM_Crate_LOD0"
low = cube("SM_Crate_LOD1", mat=crate.data.materials[0]); save("lod_same")

bpy.ops.wm.read_factory_settings(use_empty=True); cube("SM_Bare"); save("bare")

clean()
coll = bpy.data.collections.new("Kit")
coll.objects.link(bpy.data.objects.new("Part", bpy.data.meshes.new("Part")))
empty = bpy.data.objects.new("KitInstance", None)
empty.instance_type = "COLLECTION"; empty.instance_collection = coll
bpy.context.scene.collection.objects.link(empty); save("instance")

five = [f"B{i}" for i in range(5)]
chain = {b: five[i - 1] for i, b in enumerate(five) if i}
crate, _ = clean(); skin(crate, rig(five, chain), five); save("five_weights")
crate, _ = clean(); skin(crate, rig(five, chain), five[:4]); save("four_weights")
crate, _ = clean(); skin(crate, rig(five, {}), five[:4]); save("many_roots")

parents = {"Hips": "Root", "Spine": "Hips", "Head": "Spine"}
for s in ("Left", "Right"):
    parents |= {s + "Shoulder": "Spine", s + "UpperArm": s + "Shoulder", s + "LowerArm": s + "UpperArm",
                s + "Hand": s + "LowerArm", s + "UpperLeg": "Hips", s + "LowerLeg": s + "UpperLeg", s + "Foot": s + "LowerLeg"}
crate, _ = clean(); arm = rig(["Root", *parents], parents); skin(crate, arm, ["Hips", "Spine"])
arm.animation_data_create()
arm.animation_data.action = bpy.data.actions.new("Idle")
bone = arm.pose.bones["Head"]
for frame, angle in ((1, 0.0), (20, 0.5)):
    bone.rotation_quaternion = Matrix.Rotation(angle, 3, "X").to_quaternion()
    bone.keyframe_insert("rotation_quaternion", frame=frame)
save("humanoid")

# Shape keys on one mesh and a live modifier on another: export_apply would destroy the first.
crate, _ = clean()
crate.shape_key_add(name="Basis"); crate.shape_key_add(name="Open").data[0].co.z += 0.1
lid = cube("SM_Lid", mat=crate.data.materials[0], at=(2, 0, 0)); lid.modifiers.new("Bevel", "BEVEL")
save("shape_keys")

# Only the active action of a plain object reaches the GLB.
crate, _ = clean(); crate.animation_data_create()
for name in ("Open", "Shut"):
    crate.animation_data.action = bpy.data.actions.new(name)
    crate.animation_data.action.use_fake_user = True
    crate.keyframe_insert("location", frame=1); crate.keyframe_insert("location", frame=9)
save("object_actions")

# The same faults must be seen in a GLB, where every hard edge splits its vertices.
def glb(name):
    bpy.ops.export_scene.gltf(filepath=str(OUT / f"{name}.glb"), export_format="GLB")
clean(); glb("glb_clean")
crate, _ = clean(); crate.data.polygons[0].flip(); glb("glb_flipped")

clean()
bpy.ops.export_scene.gltf(filepath=str(OUT / "draco.glb"), export_format="GLB", export_draco_mesh_compression_enable=True)
'''

GODOT_DUMP = """extends SceneTree
func _init() -> void:
	var rows: Array = []
	var root: Node = (load("res://asset.glb") as PackedScene).instantiate()
	_walk(root, root, rows)
	root.free()
	print("TREE ", JSON.stringify(rows))
	quit(0)

func _walk(node: Node, root: Node, rows: Array) -> void:
	var row: Dictionary = {"path": str(root.get_path_to(node)), "class": node.get_class()}
	if node is CollisionShape3D:
		row["shape"] = (node as CollisionShape3D).shape.get_class()
	rows.append(row)
	for child: Node in node.get_children():
		_walk(child, root, rows)
"""

VALIDATE = {
    # fixture: (profile, exit code, finding that must be present)
    "clean": ("prop", 0, None),
    "scale": ("prop", 20, "UNAPPLIED_SCALE"),
    "wheel": ("prop", 20, "GODOT_SUFFIX"),
    "wheel_numbered": ("prop", 20, "GODOT_SUFFIX"),
    "mesh_col": ("prop", 20, "GODOT_SUFFIX_MESH"),
    "lost_suffix": ("prop", 20, "GODOT_SUFFIX_LOST"),
    "orm_srgb": ("prop", 20, "DATA_MAP_NOT_NON_COLOR"),
    "no_ao": ("prop", 10, "AO_NOT_EXPORTED"),
    "flipped": ("prop", 20, "FLIPPED_FACES"),
    "inside_out": ("prop", 20, "INVERTED_NORMALS"),
    "no_uv": ("prop", 20, "UV_MISSING"),
    "over_budget": ("prop", 20, "TRIANGLES_OVER_MAX"),
    "lod_same": ("prop", 20, "LOD_NOT_REDUCED"),
    "instance": ("prop", 20, "UNREALIZED_INSTANCES"),
    "five_weights": ("prop", 20, "BONE_WEIGHTS"),
    "four_weights": ("prop", 0, None),
    "many_roots": ("prop", 20, "RIG_ROOTS"),
    "humanoid": ("character", 0, None),
    "glb_clean": ("prop", 0, None),
    "glb_flipped": ("prop", 20, "FLIPPED_FACES"),
    "four_weights_as_character": ("character", 20, "NOT_HUMANOID"),
}


def run_art3d(*args: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", str(RUNNER), *map(str, args)], capture_output=True, text=True, timeout=300, check=False
    )


class TestSuffixRules(unittest.TestCase):
    def test_names_match_godot_behaviour(self) -> None:
        cases = {
            "SM_Car_Wheel": "wheel", "Door-colonly": "colonly", "Door-convcolonly": "convcolonly", "A_col": "col",
            "Tyre_wheel.001": "wheel", "Tyre-wheel_01": "wheel", "Box$rigidX": "rigid", "Rock-Occ": "occ",
            "Wheel": None, "Colony": None, "Protocol": None, "Hut_colony": None, "Wheel_Front": None,
        }
        self.assertEqual({n: glb_check.godot_suffix(n) for n in cases}, cases)

    def test_strip(self) -> None:
        self.assertEqual(glb_check.strip_godot_suffix("Crate-col"), "Crate")
        self.assertEqual(glb_check.strip_godot_suffix("Tyre_wheel.001"), "Tyre")


class TestGlbHeader(unittest.TestCase):
    @staticmethod
    def glb(doc: dict[str, Any], magic: int = 0x46546C67, version: int = 2, extra: int = 0) -> bytes:
        body = json.dumps(doc).encode()
        body += b" " * (-len(body) % 4)
        return struct.pack("<5I", magic, version, 20 + len(body) + extra, len(body), 0x4E4F534A) + body

    def check(self, data: bytes, target: str = "godot") -> dict[str, Any]:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.glb"
            path.write_bytes(data)
            return glb_check.inspect_glb(path, target)

    def test_header_faults(self) -> None:
        self.assertEqual(self.check(self.glb({}))["triangles"], 0)
        for data, reason in (
            (self.glb({}, magic=1), "bad magic"),
            (self.glb({}, version=1), "version 1"),
            (self.glb({}, extra=4), "header length"),
            (self.glb({})[:12], "too short"),
        ):
            with self.subTest(reason), self.assertRaisesRegex(glb_check.GlbError, reason):
                self.check(data)

    def test_draco_only_refused_for_godot(self) -> None:
        data = self.glb({"extensionsRequired": [glb_check.DRACO], "extensionsUsed": [glb_check.DRACO]})
        with self.assertRaisesRegex(glb_check.GlbError, "Draco"):
            self.check(data)
        self.assertEqual(self.check(data, "web")["extensions_required"], [glb_check.DRACO])

    def test_web_refuses_leftover_proxy_names(self) -> None:
        with self.assertRaisesRegex(glb_check.GlbError, "Godot-only"):
            self.check(self.glb({"nodes": [{"name": "Crate-convcolonly"}]}), "web")


class TestRunnerDistrustsBlender(unittest.TestCase):
    """The wrapper with a fake Blender: the exit code alone must never pass an asset."""

    def run_fake(self, body: str) -> tuple[int, list[str]]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake = root / "blender"
            fake.write_text(f"#!{sys.executable}\nimport sys, json, pathlib\nargs = sys.argv\n"
                            f"pathlib.Path({str(root / 'argv.json')!r}).write_text(json.dumps(args))\n"
                            f"report = pathlib.Path(args[args.index('--report') + 1])\n{body}\n", encoding="utf-8")
            fake.chmod(0o755)
            source, report = root / "a.blend", root / "r.json"
            source.write_bytes(b"x")
            report.write_text('{"verdict": "SHIP"}', encoding="utf-8")  # stale
            proc = run_art3d("--blender", fake, "validate", source, "--profile", "prop", "--report", report)
            return proc.returncode, json.loads((root / "argv.json").read_text(encoding="utf-8"))

    def write(self, verdict: str, payload: bytes = b"x") -> str:
        data = {"verdict": verdict, "source_sha256": hashlib.sha256(payload).hexdigest()}
        return f"report.write_text({json.dumps(data)!r})\n"

    def test_missing_json_is_no_ship_and_flags_are_enforced(self) -> None:
        code, argv = self.run_fake("sys.exit(0)")
        self.assertEqual(code, 20)
        self.assertEqual(argv[1:6], FLAGS)

    def test_verdict_must_match_exit_code_and_source(self) -> None:
        self.assertEqual(self.run_fake(self.write("SHIP") + "sys.exit(0)")[0], 0)
        self.assertEqual(self.run_fake(self.write("NO_SHIP") + "sys.exit(0)")[0], 20)
        self.assertEqual(self.run_fake(self.write("SHIP", b"other") + "sys.exit(0)")[0], 20)

    def test_crashes(self) -> None:
        self.assertEqual(self.run_fake("sys.exit(3)")[0], 3)
        self.assertEqual(self.run_fake(self.write("SHIP") + "import os; os.kill(os.getpid(), 11)")[0], 3)


class TestLivePipeline(unittest.TestCase):
    """Real Blender and Godot. Missing tools fail here: a skipped check is not a pass."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="art3d_eval_")
        cls.addClassCleanup(cls._tmp.cleanup)
        cls.root = root = Path(cls._tmp.name)
        for tool in ("blender", "godot"):
            if not shutil.which(tool):
                raise AssertionError(f"{tool} is not installed; the live 3D pipeline was not checked")
        builder = root / "builder.py"
        builder.write_text(BUILDER, encoding="utf-8")
        proc = subprocess.run(
            ["blender", *FLAGS, "--python", str(builder), "--", str(root)], capture_output=True, text=True, timeout=180
        )
        if proc.returncode:
            raise AssertionError(f"fixture build failed:\n{(proc.stdout + proc.stderr)[-3000:]}")
        (root / "corrupt.blend").write_bytes(b"BLENDER garbage")
        shutil.copyfile(root / "four_weights.blend", root / "four_weights_as_character.blend")
        cls.clean_hash = cls.sha(root / "clean.blend")

        jobs: dict[str, list[object]] = {
            name: ["validate", root / f"{name}{'.glb' if name.startswith('glb_') else '.blend'}", "--profile", profile,
                   "--report", root / f"{name}.json", *(["--declare", "SM_Crate-convcolonly"] if name.startswith("glb_") else [])]
            for name, (profile, _, _) in VALIDATE.items()
        }
        jobs["corrupt"] = ["validate", root / "corrupt.blend", "--profile", "prop", "--report", root / "corrupt.json"]
        for name in ("render_a", "render_b"):
            jobs[name] = ["render", root / "clean.blend", "--out", root / name, "--size", 128, "--samples", 8,
                          "--angles", "front", "three_quarter"]
        jobs["render_bare"] = ["render", root / "bare.blend", "--out", root / "render_bare", "--size", 64, "--samples", 4,
                               "--angles", "front"]
        for name, source, target, profile in (
            ("godot", "clean", "godot", "prop"), ("web", "clean", "web", "prop"), ("refused", "wheel", "godot", "prop"),
            ("rigged", "humanoid", "godot", "character"), ("morph", "shape_keys", "godot", "prop"),
            ("actions", "object_actions", "godot", "prop"),
        ):
            (root / name).mkdir()
            (root / name / "asset.glb").write_bytes(b"stale")
            jobs[f"export_{name}"] = ["export", root / f"{source}.blend", "--profile", profile, "--target", target,
                                      "--out", root / name / "asset.glb", "--report", root / name / "report.json", *(["--godot", "godot"] if name == "godot" else [])]
        with ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 1)) as pool:
            cls.done = dict(zip(jobs, pool.map(lambda a: run_art3d(*a), jobs.values())))
            draco = pool.submit(glb_check.godot_import_check, root / "draco.glb")
            cls.trees = dict(zip(("godot", "rigged"), pool.map(cls.godot_tree, ("godot", "rigged"))))
            cls.draco = draco.result()

    @staticmethod
    def sha(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def report(self, rel: str) -> dict[str, Any]:
        return json.loads((self.root / rel).read_text(encoding="utf-8"))

    def output(self, job: str) -> str:
        return self.done[job].stdout + self.done[job].stderr

    def test_validation_matrix(self) -> None:
        for name, (_, code, finding) in VALIDATE.items():
            with self.subTest(name):
                self.assertEqual(self.done[name].returncode, code, self.output(name))
                data = self.report(f"{name}.json")
                codes = [f["code"] for f in data["findings"]]
                if finding:
                    self.assertIn(finding, codes)
                    # One planted fault must not set off unrelated errors.
                    errors = {f["code"] for f in data["findings"] if f["severity"] == "error"}
                    self.assertLessEqual(errors, {finding})
                else:
                    self.assertEqual(codes, [])

    def test_clean_report_contract(self) -> None:
        data = self.report("clean.json")
        self.assertLessEqual({"schema", "blender", "source_sha256", "verdict", "totals", "objects", "findings"}, set(data))
        self.assertEqual(data["source_sha256"], self.clean_hash)
        self.assertTrue(data["blender"].startswith("5.3"))
        self.assertEqual(data["totals"]["triangles"], 12)
        self.assertEqual(data["totals"]["engine_only_triangles"], 12)
        crate = next(o for o in data["objects"] if o["name"] == "SM_Crate")
        # 2048 px * sqrt(6 * 0.25^2 UV / 6 * 0.8^2 m2) = 640 px/m
        self.assertAlmostEqual(crate["texel_density"][0]["px_per_m"], 640, delta=1)
        self.assertEqual(self.report("five_weights.json")["objects"][1]["max_influences"], 5)

    def test_layered_action_is_read(self) -> None:
        actions = self.report("humanoid.json")["totals"]["actions"]
        self.assertEqual(actions, [{"name": "Idle", "frames": [1.0, 20.0], "channels": 4}])

    def test_crashing_script_exits_3(self) -> None:
        self.assertEqual(self.done["corrupt"].returncode, 3, self.output("corrupt"))
        self.assertFalse((self.root / "corrupt.json").exists())

    def test_renders_repeat_exactly(self) -> None:
        for job in ("render_a", "render_b"):
            self.assertEqual(self.done[job].returncode, 0, self.output(job))
        first, second = self.report("render_a/manifest.json"), self.report("render_b/manifest.json")
        self.assertEqual(len(first["images"]), 7)  # 2 angles x 3 passes + scale view
        self.assertEqual(first["images"], second["images"])
        self.assertEqual(len({i["sha256"] for i in first["images"]}), 7)
        self.assertEqual((first["engine"], first["device"], first["look"]), ("CYCLES", "CPU", "AgX - Medium High Contrast"))
        self.assertEqual(first["blank_frames"], [])
        for folder in ("render_a", "render_b"):
            for item in first["images"]:
                self.assertEqual(self.sha(self.root / folder / item["file"]), item["sha256"])
            self.assertTrue((self.root / folder / "contact_sheet.png").is_file())

    def test_mesh_without_material_renders(self) -> None:
        self.assertEqual(self.done["render_bare"].returncode, 0, self.output("render_bare"))
        self.assertEqual(self.report("render_bare/manifest.json")["blank_frames"], [])

    def glb_json(self, name: str) -> dict[str, Any]:
        data = (self.root / name / "asset.glb").read_bytes()
        return json.loads(data[20 : 20 + struct.unpack_from("<I", data, 12)[0]])

    @classmethod
    def godot_tree(cls, name: str) -> list[dict[str, str]] | str:
        """Import one exported GLB in a fresh project and list its nodes, or return what went wrong."""
        glb = cls.root / name / "asset.glb"
        if not glb.is_file():
            return "no GLB was exported"
        project = cls.root / f"project_{name}"
        project.mkdir()
        (project / "project.godot").write_text('config_version=5\n[application]\nconfig/name="t"\n', encoding="utf-8")
        shutil.copyfile(glb, project / "asset.glb")
        (project / "dump.gd").write_text(GODOT_DUMP, encoding="utf-8")
        env = os.environ | {k: str(project / k) for k in ("XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME")}
        base = ["godot", "--headless", "--path", str(project)]
        subprocess.run([*base, "--import"], capture_output=True, timeout=120, env=env, check=False)
        if "valid=false" in (project / "asset.glb.import").read_text(encoding="utf-8"):
            return "Godot marked the import invalid"
        out = subprocess.run([*base, "--script", "res://dump.gd"], capture_output=True, text=True, timeout=60, env=env).stdout
        return next((json.loads(row[5:]) for row in out.splitlines() if row.startswith("TREE ")), out)

    def test_godot_gets_collision_only_body(self) -> None:
        self.assertEqual(self.done["export_godot"].returncode, 0, self.output("export_godot"))
        data = self.report("godot/report.json")
        self.assertEqual(data["glb"]["extensions_required"], [])
        self.assertEqual({n["name"] for n in data["glb"]["nodes"]}, {"SM_Crate", "SM_Crate-convcolonly"})
        self.assertTrue(data["godot"]["ok"])
        self.assertEqual(data["godot"]["invalid"], [])
        self.assertEqual(self.sha(self.root / "clean.blend"), self.clean_hash)
        material = self.glb_json("godot")["materials"][0]
        orm = material["pbrMetallicRoughness"]["metallicRoughnessTexture"]["index"]
        self.assertEqual(material["occlusionTexture"]["index"], orm)  # one ORM image, AO wired in
        tree = self.trees["godot"]
        self.assertIsInstance(tree, list, tree)
        self.assertEqual([r["path"] for r in tree if r["class"] == "MeshInstance3D"], ["SM_Crate"])
        bodies = [r["path"] for r in tree if r["class"] == "StaticBody3D"]
        self.assertEqual(len(bodies), 1)
        shapes = [r for r in tree if r["class"] == "CollisionShape3D"]
        self.assertEqual([(s["shape"], s["path"].startswith(bodies[0] + "/")) for s in shapes], [("ConvexPolygonShape3D", True)])

    def test_web_export_drops_the_proxy(self) -> None:
        self.assertEqual(self.done["export_web"].returncode, 0, self.output("export_web"))
        data = self.report("web/report.json")
        self.assertEqual(data["stripped"], ["SM_Crate-convcolonly"])
        self.assertEqual(data["glb"]["nodes"], [{"name": "SM_Crate", "triangles": 12}])
        self.assertEqual(glb_check.inspect_glb(self.root / "web" / "asset.glb", "web")["triangles"], 12)

    def test_no_ship_exports_nothing(self) -> None:
        self.assertEqual(self.done["export_refused"].returncode, 20, self.output("export_refused"))
        self.assertFalse((self.root / "refused" / "asset.glb").exists())

    def test_rig_and_action_survive(self) -> None:
        self.assertEqual(self.done["export_rigged"].returncode, 0, self.output("export_rigged"))
        self.assertEqual(self.report("rigged/report.json")["glb"]["animations"], ["Idle"])
        self.assertIsInstance(self.trees["rigged"], list, self.trees["rigged"])
        classes = {r["class"] for r in self.trees["rigged"]}
        self.assertLessEqual({"Skeleton3D", "AnimationPlayer"}, classes)

    def test_lost_action_is_reported(self) -> None:
        self.assertEqual(self.done["export_actions"].returncode, 10, self.output("export_actions"))
        self.assertIn("['Open']", self.report("actions/report.json")["notes"][0])

    def test_shape_keys_survive_next_to_modifiers(self) -> None:
        self.assertEqual(self.done["export_morph"].returncode, 0, self.output("export_morph"))
        nodes = {n["name"]: n["triangles"] for n in self.report("morph/report.json")["glb"]["nodes"]}
        self.assertEqual(nodes["SM_Crate"], 12)
        self.assertGreater(nodes["SM_Lid"], 12)
        self.assertTrue(any("targets" in p for m in self.glb_json("morph")["meshes"] for p in m["primitives"]))

    def test_draco_glb_is_rejected(self) -> None:
        proc = run_art3d("check-glb", self.root / "draco.glb", "--target", "godot")
        self.assertEqual(proc.returncode, 20)
        self.assertIn(glb_check.DRACO, proc.stderr)
        # Godot agrees: it exits 0 but marks the import invalid.
        self.assertEqual((self.draco["ok"], self.draco["exit_code"], self.draco["invalid"]), (False, 0, ["draco.glb.import"]))


if __name__ == "__main__":
    unittest.main()
