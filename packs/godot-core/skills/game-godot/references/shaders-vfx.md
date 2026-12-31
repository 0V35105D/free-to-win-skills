# Godot 4.8: shaders-vfx

**Sections:** Shading language essentials · Particles · Trail3D (4.8): trails behind one moving object · Post-processing · Shader stutter (first-time compile hitches) · Common effects (code below) · Dissolve with glowing edge (spatial) · Hit flash per instance (no material duplication) · 2D sprite outline + hit flash (canvas_item) · Water: scrolling normals, depth fade, fresnel (Forward+ / Mobile) · Toon lighting with a custom light() function · Foliage wind sway driven by a global uniform · Full-screen vignette + chromatic aberration (ColorRect on a CanvasLayer) · Stencil x-ray: mask writer + revealed silhouette (4.5+) · Custom particle process shader (spiral emitter) · One-shot impact burst that cleans itself up · Hit flash driver for the instance-uniform shader · Particles spawned at arbitrary points (bullet impacts) from one emitter · Weapon trail with Trail3D (4.8, every renderer) · Compositor effect skeleton (compute post-process, Forward+/Mobile, experimental API)

**Check after every edit:** run the scene that uses the shader headless (`godot --headless --path . --quit-after 5`) and read the output for `SHADER ERROR`. Looks still need a real GPU, so ask the user to check them visually.

## Shading language essentials
- The first line is `shader_type spatial | canvas_item | particles | sky | fog;`. Entry points are `vertex()`, `fragment()`, `light()` (custom lighting) and `start()/process()` (particles).
- `render_mode` (spatial): `unshaded`, `cull_disabled`, `depth_draw_always`, `blend_add`, `diffuse_toon`, `specular_toon`, `world_vertex_coords`, … An invalid mode is a compile error, so the checker catches it.
- Uniform hints: `source_color` (**required on color and albedo textures**, or colors come out wrong), `hint_range(a, b, step)`, `hint_normal`, `hint_default_white/black`, `filter_nearest`, `repeat_enable`. Group them in the inspector with `group_uniforms Name;` … `group_uniforms;`.
- Screen reads: `uniform sampler2D s : hint_screen_texture, filter_linear_mipmap;`, `hint_depth_texture` and `hint_normal_roughness_texture` (Forward+). They replace `SCREEN_TEXTURE`/`DEPTH_TEXTURE` from Godot 3. canvas_item screen reads need a `BackBufferCopy` only when several effects stack.
- Per-instance values without duplicating materials: `instance uniform float flash;` set with `set_instance_shader_parameter("flash", 1.0)` (3D). Project-wide values: `global uniform vec4 wind;` declared in Project Settings → Shader Globals and set with `RenderingServer.global_shader_parameter_set`.
- `varying` passes data from vertex to fragment. `#include "res://shaders/lib.gdshaderinc"`, `#define` and `#ifdef` work. Godot shaders are GLSL-like but not GLSL: there are no `in`/`out` globals, and built-ins are UPPERCASE (`ALBEDO`, `UV`, `VERTEX`, `NORMAL`, `TIME`, `SCREEN_UV`, `MODEL_MATRIX`, `INV_VIEW_MATRIX`). Ported GLSL: `vec3(true)` and other bool-to-number constructors compile since 4.8.
- **Stencil (4.5+):** `stencil_mode write, compare_always, 1;` on the mask material, `stencil_mode read, compare_equal, 1;` on the revealed one (portals, x-ray, outlines). StandardMaterial3D has ready-made `STENCIL_MODE_OUTLINE`/`XRAY` presets.
- Visual shaders are for artists (4.8 adds reusable node groups, `VisualShaderGroup`). When writing shaders as an agent, use text `.gdshader` files: they're diffable and checkable. A `Shader` built in code resolves `#include` once you call `set_include_path()` (4.8).

## Particles
- Use `GPUParticles2D/3D` + `ParticleProcessMaterial` by default (they work on all renderers in 4.x). Use `CPUParticles*` only for exact CPU control or many tiny emitters in the Compatibility renderer (convert with `convert_from_particles`).
- One-shot bursts: `one_shot = true`, `explosiveness = 1`, `emitting = true`, then free on `finished`. Pre-warm ambient effects with `preprocess`.
- Shape the effect with `emission_shape`, `color_ramp` (Gradient), `scale_curve`, `turbulence_enabled`, sub-emitters (on collision or end) and particle trails (`trail_enabled` + ribbon or tube mesh; Forward+ and Mobile only). 3D particle scale and rotation: `use_scale_3d`, `use_rotation_3d` (4.7).
- Collision: `collision_mode` on the material, plus `GPUParticlesCollisionBox3D/Sphere3D/SDF3D/HeightField3D` nodes in the level. Attractors: `GPUParticlesAttractor*3D`.
- Set `visibility_aabb`/`visibility_rect` large enough, or particles pop out of view (Particles menu → Generate AABB). Use `amount_ratio` to scale intensity without a restart.
- Spawn from code: `emit_particle(xform, velocity, color, custom, flags)` with `amount` as the pool size, for impacts at arbitrary points. Set `particle_flag_preserve_color` (4.8) so the material keeps the color you pass.

## Trail3D (4.8): trails behind one moving object
- Sword slashes, tire tracks, rockets, dashes. It works in **every renderer** (particle trails don't), and replaces trail addons.
- `limit_mode`: `LIMIT_MODE_LIFETIME` (fades after `lifetime` seconds, longer when faster) or `LIMIT_MODE_MAX_LENGTH` (fixed `max_length`, stays while the node is still).
- Shape and color: `width`, `width_curve`, `color`, `color_gradient` (both along the trail, start at 0). Lower `min_section_length` when curves look blocky.
- `mesh_alignment`: `LineBase3D.MESH_ALIGNMENT_BILLBOARD` (the default, faces the camera: smoke, rockets) or `MESH_ALIGNMENT_LOCAL` (follows the node's orientation: blades, tire marks).
- `material_mode`: `MATERIAL_MODE_MIX`, `MATERIAL_MODE_ADD` (energy, magic), or `MATERIAL_MODE_CUSTOM` with a spatial `ShaderMaterial` in `material` for textures. Multiply `ALBEDO`/`ALPHA` by `COLOR` there; `tiling_mode` and `pin_uv` control the UVs.
- `emitting = false` lets the trail fade out. Turning it on again clears it and starts at the node's position; `clear()` does that at once (after a teleport).

## Post-processing
- Simple: a full-screen `ColorRect` (canvas_item shader with `hint_screen_texture`) on a `CanvasLayer`. That's enough for vignettes, CRT and color grading LUTs.
- Proper 3D post: `Compositor` + `CompositorEffect` (experimental; Forward+ and Mobile) running a compute shader through `RenderingDevice` at `EFFECT_CALLBACK_TYPE_POST_TRANSPARENT` and similar points. With MSAA, set `access_resolved_depth = true` to read depth after the transparent pass (4.8 resolves it only on request). Code below.
- Prefer Environment features (glow, fog, adjustments with a LUT, DOF) before writing custom post effects.

## Shader stutter (first-time compile hitches)
- 4.4+ uses ubershaders and pipeline precompilation automatically.
- 4.5+ has the **shader baker**: turn on the export option `shader_baker/enabled` per preset (`api_lookup.py --search shader_baker`). It pre-compiles for the target driver, with much faster first loads on D3D12 and Metal.
- Keep the number of unique shaders and material variants low. Toggling `#define`-style features at runtime creates new pipelines. Uniform changes are free.

## Common effects (code below)
dissolve with an edge glow, hit flash (instance uniform), 2D outline, spatial rim and fresnel, scrolling-UV water with depth fade, toon `light()`, vertex wind sway with a global uniform, full-screen vignette, stencil x-ray.

## Dissolve with glowing edge (spatial)
```gdshader
shader_type spatial;

uniform sampler2D albedo_tex : source_color, hint_default_white;
uniform sampler2D noise_tex : hint_default_white;
uniform float progress : hint_range(0.0, 1.0) = 0.0;
uniform float edge_width : hint_range(0.0, 0.2) = 0.05;
uniform vec4 edge_color : source_color = vec4(1.0, 0.45, 0.1, 1.0);
uniform float edge_energy : hint_range(0.0, 16.0) = 4.0;

void fragment() {
	float n = texture(noise_tex, UV).r;
	if (n < progress) {
		discard;
	}
	ALBEDO = texture(albedo_tex, UV).rgb;
	float edge = 1.0 - smoothstep(0.0, edge_width, n - progress);
	EMISSION = edge_color.rgb * edge * edge_energy;
}
```

## Hit flash per instance (no material duplication)
```gdshader
shader_type spatial;

uniform sampler2D albedo_tex : source_color, hint_default_white;
instance uniform float flash : hint_range(0.0, 1.0) = 0.0;
instance uniform vec4 flash_color : source_color = vec4(1.0);

void fragment() {
	vec3 base = texture(albedo_tex, UV).rgb;
	ALBEDO = mix(base, flash_color.rgb, flash);
	EMISSION = flash_color.rgb * flash * 2.0;
}
```

## 2D sprite outline + hit flash (canvas_item)
```gdshader
shader_type canvas_item;

uniform vec4 outline_color : source_color = vec4(0.0, 0.0, 0.0, 1.0);
uniform float outline_px : hint_range(0.0, 8.0, 1.0) = 1.0;
uniform float flash : hint_range(0.0, 1.0) = 0.0;

void fragment() {
	vec4 c = texture(TEXTURE, UV);
	vec2 px = TEXTURE_PIXEL_SIZE * outline_px;
	float a = texture(TEXTURE, UV + vec2(px.x, 0.0)).a + texture(TEXTURE, UV - vec2(px.x, 0.0)).a
			+ texture(TEXTURE, UV + vec2(0.0, px.y)).a + texture(TEXTURE, UV - vec2(0.0, px.y)).a;
	vec4 outlined = mix(vec4(outline_color.rgb, min(a, 1.0) * outline_color.a), c, c.a);
	COLOR = vec4(mix(outlined.rgb, vec3(1.0), flash * c.a), outlined.a);
}
```

## Water: scrolling normals, depth fade, fresnel (Forward+ / Mobile)
```gdshader
shader_type spatial;
render_mode cull_disabled;

uniform vec4 shallow : source_color = vec4(0.2, 0.7, 0.8, 0.6);
uniform vec4 deep : source_color = vec4(0.02, 0.15, 0.3, 0.95);
uniform sampler2D normal_a : hint_normal;
uniform sampler2D normal_b : hint_normal;
uniform sampler2D depth_tex : hint_depth_texture, filter_linear_mipmap;
uniform float depth_fade : hint_range(0.1, 10.0) = 2.5;
uniform vec2 flow = vec2(0.03, 0.02);

void fragment() {
	vec3 na = texture(normal_a, UV * 4.0 + flow * TIME).rgb;
	vec3 nb = texture(normal_b, UV * 6.0 - flow * TIME * 0.7).rgb;
	NORMAL_MAP = normalize(na + nb - 1.0);
	float scene_depth = texture(depth_tex, SCREEN_UV).r;
	vec4 world = INV_PROJECTION_MATRIX * vec4(SCREEN_UV * 2.0 - 1.0, scene_depth, 1.0);
	float dist = -world.z / world.w + VERTEX.z;
	float t = clamp(dist / depth_fade, 0.0, 1.0);
	vec4 col = mix(shallow, deep, t);
	float fresnel = pow(1.0 - clamp(dot(NORMAL, VIEW), 0.0, 1.0), 4.0);
	ALBEDO = col.rgb + fresnel * 0.2;
	ALPHA = clamp(col.a + fresnel * 0.3, 0.0, 1.0);
	ROUGHNESS = 0.05;
	SPECULAR = 0.6;
}
```

## Toon lighting with a custom light() function
```gdshader
shader_type spatial;
render_mode diffuse_toon, specular_toon;

uniform vec4 base_color : source_color = vec4(0.8, 0.5, 0.4, 1.0);
uniform int bands : hint_range(1, 6) = 3;
uniform float rim_amount : hint_range(0.0, 1.0) = 0.3;

void fragment() {
	ALBEDO = base_color.rgb;
}

void light() {
	float ndotl = clamp(dot(NORMAL, LIGHT), 0.0, 1.0);
	float stepped = floor(ndotl * float(bands)) / float(bands);
	DIFFUSE_LIGHT += stepped * ATTENUATION * LIGHT_COLOR / PI;
	float rim = smoothstep(1.0 - rim_amount, 1.0, 1.0 - dot(NORMAL, VIEW)) * ndotl;
	DIFFUSE_LIGHT += rim * LIGHT_COLOR * 0.5;
}
```

## Foliage wind sway driven by a global uniform
Declare `wind_strength` (float) in Project Settings → Shader Globals first; it then works in every material.
```gdshader
shader_type spatial;
render_mode cull_disabled;

uniform sampler2D albedo_tex : source_color, filter_linear_mipmap;
uniform float alpha_cutoff : hint_range(0.0, 1.0) = 0.5;
uniform float sway : hint_range(0.0, 1.0) = 0.15;

void vertex() {
	vec3 world = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
	float h = clamp(VERTEX.y, 0.0, 1.0);  // anchor the base
	VERTEX.x += sin(TIME * 1.7 + world.x * 0.4 + world.z * 0.3) * sway * h;
}

void fragment() {
	vec4 c = texture(albedo_tex, UV);
	ALBEDO = c.rgb;
	ALPHA = c.a;
	ALPHA_SCISSOR_THRESHOLD = alpha_cutoff;
}
```

## Full-screen vignette + chromatic aberration (ColorRect on a CanvasLayer)
```gdshader
shader_type canvas_item;

uniform sampler2D screen_tex : hint_screen_texture, filter_linear_mipmap;
uniform float vignette : hint_range(0.0, 1.0) = 0.35;
uniform float aberration : hint_range(0.0, 0.02) = 0.003;

void fragment() {
	vec2 dir = SCREEN_UV - 0.5;
	vec3 c;
	c.r = texture(screen_tex, SCREEN_UV + dir * aberration).r;
	c.g = texture(screen_tex, SCREEN_UV).g;
	c.b = texture(screen_tex, SCREEN_UV - dir * aberration).b;
	float v = 1.0 - smoothstep(0.4, 0.9, length(dir) * (1.0 + vignette));
	COLOR = vec4(c * mix(1.0, v, vignette * 2.0), 1.0);
}
```

## Stencil x-ray: mask writer + revealed silhouette (4.5+)
```gdshader
shader_type spatial;
render_mode unshaded, depth_draw_never;
stencil_mode write, compare_always, 1;

void fragment() {
	ALBEDO = vec3(0.0);
	ALPHA = 0.0;
}
```
```gdshader
shader_type spatial;
render_mode unshaded, depth_test_disabled;
stencil_mode read, compare_equal, 1;

uniform vec4 silhouette : source_color = vec4(0.3, 0.8, 1.0, 0.6);

void fragment() {
	ALBEDO = silhouette.rgb;
	ALPHA = silhouette.a;
}
```

## Custom particle process shader (spiral emitter)
```gdshader
shader_type particles;

uniform float radius = 1.0;
uniform float rise_speed = 1.5;
uniform float spin = 3.0;

void start() {
	float a = float(INDEX) * 0.618 * 6.2831853;
	TRANSFORM[3].xyz = EMISSION_TRANSFORM[3].xyz + vec3(cos(a), 0.0, sin(a)) * radius;
	CUSTOM.x = a;
	VELOCITY = vec3(0.0, rise_speed, 0.0);
}

void process() {
	CUSTOM.x += spin * DELTA;
	vec3 center = EMISSION_TRANSFORM[3].xyz;
	TRANSFORM[3].x = center.x + cos(CUSTOM.x) * radius;
	TRANSFORM[3].z = center.z + sin(CUSTOM.x) * radius;
	COLOR.a = 1.0 - LIFETIME;
}
```

## One-shot impact burst that cleans itself up
```gdscript
class_name ImpactBurst
extends GPUParticles3D

static func spawn(parent: Node, at: Vector3, normal: Vector3, packed: PackedScene) -> void:
	var fx := packed.instantiate() as GPUParticles3D
	parent.add_child(fx)
	fx.global_position = at
	if not normal.is_equal_approx(Vector3.UP) and not normal.is_equal_approx(Vector3.DOWN):
		fx.look_at(at + normal, Vector3.UP)
	fx.one_shot = true
	fx.explosiveness = 1.0
	fx.emitting = true
	fx.finished.connect(fx.queue_free)
```

## Hit flash driver for the instance-uniform shader
```gdscript
extends GeometryInstance3D

@export var flash_time := 0.12

var _tween: Tween

func flash(color := Color.WHITE) -> void:
	set_instance_shader_parameter(&"flash_color", color)
	if _tween:
		_tween.kill()
	_tween = create_tween()
	_tween.tween_method(func(v: float) -> void: set_instance_shader_parameter(&"flash", v), 1.0, 0.0, flash_time)
```

## Particles spawned at arbitrary points (bullet impacts) from one emitter
```gdscript
extends GPUParticles3D

func _ready() -> void:
	emitting = true
	amount_ratio = 0.0  # emitter stays alive; emit_particle() spawns on demand

func impact(at: Vector3, normal: Vector3) -> void:
	var xform := Transform3D(Basis.IDENTITY, at)
	for i in 6:
		var vel := (normal + Vector3(randf_range(-0.5, 0.5), randf_range(-0.5, 0.5), randf_range(-0.5, 0.5))) * 4.0
		emit_particle(xform, vel, Color.WHITE, Color.BLACK,
				GPUParticles3D.EMIT_FLAG_POSITION | GPUParticles3D.EMIT_FLAG_VELOCITY)
```

## Weapon trail with Trail3D (4.8, every renderer)
```gdscript
extends Node3D

## Put this node on the blade tip and call set_swinging() from the attack animation's method track.

@export var slash_color := Color(1.0, 0.85, 0.4)

var _trail := Trail3D.new()

func _ready() -> void:
	_trail.emitting = false
	_trail.limit_mode = Trail3D.LIMIT_MODE_LIFETIME
	_trail.lifetime = 0.25
	_trail.width = 0.6
	_trail.min_section_length = 0.05  # more segments: smoother arcs and curves
	_trail.mesh_alignment = LineBase3D.MESH_ALIGNMENT_LOCAL  # follows the blade; BILLBOARD faces the camera
	_trail.material_mode = LineBase3D.MATERIAL_MODE_ADD
	var taper := Curve.new()
	taper.add_point(Vector2(0.0, 1.0))
	taper.add_point(Vector2(1.0, 0.0))
	_trail.width_curve = taper
	var fade := Gradient.new()
	fade.set_color(0, slash_color)
	fade.set_color(1, Color(slash_color, 0.0))
	_trail.color_gradient = fade
	add_child(_trail)

func set_swinging(on: bool) -> void:
	_trail.emitting = on  # off: the trail fades out. On again: it restarts from the current position.
```

## Compositor effect skeleton (compute post-process, Forward+/Mobile, experimental API)
```gdscript
@tool
class_name GrayscaleEffect
extends CompositorEffect

var rd: RenderingDevice
var shader: RID
var pipeline: RID

func _init() -> void:
	effect_callback_type = EFFECT_CALLBACK_TYPE_POST_TRANSPARENT
	rd = RenderingServer.get_rendering_device()
	RenderingServer.call_on_render_thread(_init_compute)

func _init_compute() -> void:
	if rd == null:
		return
	var src := RDShaderSource.new()
	src.language = RenderingDevice.SHADER_LANGUAGE_GLSL
	src.source_compute = """
#version 450
layout(local_size_x = 8, local_size_y = 8, local_size_z = 1) in;
layout(rgba16f, set = 0, binding = 0) uniform image2D color_image;
layout(push_constant, std430) uniform Params { vec2 size; vec2 pad; } params;
void main() {
	ivec2 uv = ivec2(gl_GlobalInvocationID.xy);
	if (uv.x >= int(params.size.x) || uv.y >= int(params.size.y)) return;
	vec4 c = imageLoad(color_image, uv);
	float g = dot(c.rgb, vec3(0.2126, 0.7152, 0.0722));
	imageStore(color_image, uv, vec4(vec3(g), c.a));
}
"""
	var spirv := rd.shader_compile_spirv_from_source(src)
	if not spirv.compile_error_compute.is_empty():
		push_error(spirv.compile_error_compute)
		return
	shader = rd.shader_create_from_spirv(spirv)
	pipeline = rd.compute_pipeline_create(shader)

func _render_callback(callback_type: int, render_data: RenderData) -> void:
	if rd == null or not pipeline.is_valid() or callback_type != EFFECT_CALLBACK_TYPE_POST_TRANSPARENT:
		return
	var buffers := render_data.get_render_scene_buffers() as RenderSceneBuffersRD
	if buffers == null:
		return
	var size := buffers.get_internal_size()
	var push := PackedFloat32Array([size.x, size.y, 0.0, 0.0]).to_byte_array()
	for view in buffers.get_view_count():
		var image := buffers.get_color_layer(view)
		var uniform := RDUniform.new()
		uniform.uniform_type = RenderingDevice.UNIFORM_TYPE_IMAGE
		uniform.binding = 0
		uniform.add_id(image)
		var set := UniformSetCacheRD.get_cache(shader, 0, [uniform])
		var list := rd.compute_list_begin()
		rd.compute_list_bind_compute_pipeline(list, pipeline)
		rd.compute_list_bind_uniform_set(list, set, 0)
		rd.compute_list_set_push_constant(list, push, push.size())
		rd.compute_list_dispatch(list, (size.x - 1) / 8 + 1, (size.y - 1) / 8 + 1, 1)
		rd.compute_list_end()

func _notification(what: int) -> void:
	if what == NOTIFICATION_PREDELETE and shader.is_valid() and rd:
		rd.free_rid(shader)  # also frees the pipeline
```
Attach it: `camera.compositor = Compositor.new()` then `camera.compositor.compositor_effects = [GrayscaleEffect.new()]` (or assign in the inspector on Camera3D/WorldEnvironment).
