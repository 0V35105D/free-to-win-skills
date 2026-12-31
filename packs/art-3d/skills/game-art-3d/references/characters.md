# Characters, rigs and clips

## Proportion

| Look | Height in heads | Notes |
| --- | --- | --- |
| Realistic | 7.5-8 | chin 1, navel 3, crotch 4, knee 6; arms reach mid-thigh |
| Stylized | 4-5 | larger hands and feet, tapered limbs |
| Chibi | 2-3 | head is a third to half the height; simplify fingers |

Check the outline in a T-pose and in the main gameplay pose, from the real camera angle.

## Topology

- Quads wherever it bends. Triangles are fine on armour, props and hidden scalp.
- Three edge loops at elbows, knees and fingers; five or more around shoulders and hips.
- Face, only if it animates: 3 rings around each eye, 6-8 loops around the mouth, one loop from the mouth
  corner along the jaw. Keep poles away from the inner eye corner, lip centre and nose tip.
- Background characters need no face loops and can have mitten hands.
- Remove the body under clothes. It costs triangles and pokes through.

Retopology: shrinkwrap a clean cage onto the sculpt for hero meshes; use QuadriFlow remesh plus hand cleanup for the
rest. Bake the lost detail (see [surfacing.md](surfacing.md)).

## Skeleton

Name bones after Godot's `SkeletonProfileHumanoid` and animations retarget without a hand-made bone map.

- **Required:** `Hips`, `Spine`, `Head`, and for `Left` and `Right`: `Shoulder`, `UpperArm`, `LowerArm`, `Hand`,
  `UpperLeg`, `LowerLeg`, `Foot`.
- **Optional:** `Root`, `Chest`, `UpperChest`, `Neck`, `Jaw`, `LeftEye`, `RightEye`, `LeftToes`, `RightToes`,
  and fingers such as `LeftIndexProximal`, `LeftIndexIntermediate`, `LeftIndexDistal`.
- One root bone. Use `Root` on the floor with `Hips` as its child when the game wants root motion.
- Armature scale 1 and no bone scaling in the rest pose.
- Control and IK bones: turn off **Deform**. Give the deform chain its own baked keys, since constraints do
  not exist in a GLB.
- In Godot, open the advanced import settings, select the `Skeleton3D`, and assign a `BoneMap` with the humanoid
  profile.

Creatures: any clear hierarchy, one root, validated with `--non-humanoid`.
Machines: parent rigid parts to bones or empties. They need no skin at all.

## Weights

Four bone weights per vertex at most. The exporter silently keeps the four strongest, so a fifth changes the
deformation you approved.

```python
with bpy.context.temp_override(object=mesh, active_object=mesh):
    bpy.ops.object.vertex_group_limit_total(group_select_mode="BONE_DEFORM", limit=4)
    bpy.ops.object.vertex_group_normalize_all(group_select_mode="BONE_DEFORM", lock_active=False)
```

Automatic weights are a starting point. Pose and render: arms up, deep crouch, head turned, jaw open. The
validator counts weights but cannot see a collapsed shoulder.

## Clips

Blender 5.3 stores keys in layers. `action.fcurves` is gone; read them like this:

```python
for layer in action.layers:
    for strip in layer.strips:
        for slot in action.slots:
            bag = strip.channelbag(slot)
            for curve in (bag.fcurves if bag else ()):
                ...
```

- One action per clip. With a single armature, every action that fits the rig is exported.
- A plain object (door, lift) exports only its active action. Push each action onto its own NLA track; the
  export report notes any that went missing.
- End a clip name in `-loop` or `-cycle` (`Walk-loop`) and Godot sets it looping and drops the suffix.
  A name that merely starts with `loop` loops too.
- State whether each clip is in place or uses root motion, and keep the choice consistent.

| Clip | Frames at 30 fps |
| --- | --- |
| Walk cycle | 24-30; contact, down, passing, up, then mirrored |
| Attack | wind-up 4-8, strike 2-4, follow-through 4-8, recovery 8-16 |
| Hit reaction | impact pose within 2-4, recovery 8-12 |

Gameplay timing beats animation timing: agree the active frames first, then animate to them.

## Shape keys

Applying modifiers destroys shape keys, so apply every modifier except Armature before adding keys. The
exporter bakes modifiers on the other meshes itself.
