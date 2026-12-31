# Look and style

Choose one style per project and write it into the art bible: shape rule, triangle range, texture size,
palette, shading, camera. Mixing two styles by accident is the most common failure.

Describe a look by its traits, never by a game, studio or console name. Traits can be built and checked, and
they keep other people's brands out of prompts, file names and assets. No real logos on decals.

## Eight styles in depth

### 1. Grounded realistic
- **Shape:** measured real sizes (door 2.05 m, table 0.75 m). Nothing perfectly straight or clean.
- **Surface:** correct PBR values, wear where hands and weather reach, detail in normal and roughness maps.
- **Light:** one motivated key, soft fill, reflections for every metal.
- **Fails when:** everything has the same roughness, or edges are razor sharp. Bevel every visible edge.

### 2. Shape-driven stylized
- **Shape:** round reads friendly, square stable, triangular dangerous. Exaggerate one feature per object.
- **Surface:** 3-5 hues plus neutrals, about 70/20/10. Broad gradients; roughness in two or three steps.
- **Light:** warm key, cool shadow, gentle rim.
- **Fails when:** realistic textures sit on exaggerated shapes.

### 3. Flat-facet low-poly
- **Shape:** every face visible and deliberate. Props 50-500 triangles, characters 500-3,000.
- **Surface:** flat shading, one small palette texture or vertex colours. No normal maps, no bevels.
- **Light:** strong sun and coloured ambient, because light does the texturing.
- **Fails when:** facet sizes vary at random. Keep them even and put small ones at the focal point.

### 4. 32-bit-era crunchy low-poly
- **Shape:** 50-400 triangle props, 200-800 triangle characters, modular rooms, chunky hands.
- **Surface:** 64-256 px textures, nearest filtering, 16-64 colours, dither. No normal maps.
- **Light:** vertex-style light, short view distance, fog in the palette's darkest colour.
- **Engine:** vertex snapping, affine texture warp and low resolution belong in a Godot shader, not the mesh.
- **Fails when:** textures are high resolution but blurred, or dark scenes hide the way forward.

### 5. Fog-and-rust industrial
- **Shape:** familiar rooms slightly wrong: low ceilings, long corridors, repeated doors.
- **Surface:** stained concrete, peeling paint, wet metal, yellowed plastic. Desaturated greens and browns.
- **Light:** one weak practical source per space. Fog hides distance; silence and emptiness do the rest.
- **Fails when:** gore replaces mood, or the player cannot read exits. Keep one clear value contrast per goal.

### 6. Cel-shaded animation look
- **Shape:** clean outlines, hair and cloth as large masses, small noses, large eyes.
- **Surface:** flat colour with 2-3 hard light steps. Highlights are drawn shapes.
- **Light:** one key light. Outlines from an inverted hull of about 1-2 cm on a character, or a shader.
- **Engine:** toon shading is a Godot shader. Export plain base colour and edit normals for clean shadow shapes.
- **Fails when:** soft ambient light melts the steps, or tiny bumps break the shadow line.

### 7. Hand-painted
- **Shape:** soft bevels that catch painted highlights, thick readable forms.
- **Surface:** light, shadow and edge wear painted into base colour: values first, then hue, then accents.
- **Light:** simple and even, since the paint already holds the light.
- **Fails when:** engine light fights painted light. Paint from above and keep roughness high.

### 8. Block-grid voxel
- **Shape:** choose one voxel size (for example 0.1 m) and put every edge on it. Curves become steps.
- **Surface:** 16-32 colours, flat faces, merged coplanar faces.
- **Light:** sun plus strong ambient occlusion to separate steps.
- **Fails when:** pieces with different voxel sizes meet, or rotations leave the grid.

## More styles at a glance

| Style | Shape | Surface | Light and camera |
| --- | --- | --- | --- |
| Bold cartoon | few large curves, thick limbs | flat bright colours | even light, wide poses |
| Chibi | head a third to half the height | clean, few details | soft, slightly from above |
| Ink comic | strong contours, hero angles | halftone and hatching sparingly | hard contrast |
| Monochrome manga | value first, colour last | black, white, two greys, tone patterns | graphic shadow shapes |
| Film noir | clear silhouettes | wet ground, smoke | hard slatted key, little fill |
| Painterly | soft edges, simple masses | pigment or paper texture | gentle falloff |
| Isometric tiles | readable from one angle, fixed footprint | strong top and side planes | orthographic, one sun |
| Pixel sprites in 3D dioramas | soft 3D set, billboard actors | one texel size everywhere | tilted camera, shallow focus, warm key |
| 8-bit to 16-bit-era pixel look | blocky, axis-aligned | 4-64 colours, nearest filtering | fixed angle, whole-number scaling |
| Vector flat | icon shapes | solid fills, no gradients | almost unlit |
| Minimalist | remove until it breaks, add one back | 2-3 colours | large empty space |
| Liminal interiors | repeated empty modules | stained carpet, plain walls | flat fluorescent light |
| Clay or paper craft | uneven handmade edges | fingerprints, fibres, folds | small practical lamps, stepped motion |
| Neon retrofuture | grids, chrome, long horizons | dark base, two neon hues | dusk gradient, strong rim |
| Glossy bubble tech | rounded, soft bevels | gloss, glass, fresh green and blue | bright, clean reflections |
| Brutalist | huge plain masses, deep recesses | raw concrete, few colours | hard sun, tiny figures for scale |
| Cozy | rounded, slightly oversized furniture | warm mid-tones, fabric, wood | lamp pools, low contrast |
| Cosmic horror | wrong symmetry, unreadable scale | wet and matte side by side | hide most of it |

## Matching a reference picture: three passes

Use only pictures the user supplied or may use, and match the look, not a protected character or logo.

**First, write the analysis:** subject and size, main masses and their proportions, camera angle and lens,
key-light direction, 5-8 hex colours, surface types, and the three features it must have.

**Then set the camera to match.** A wrong angle makes every later comparison worthless.

| Pass | Change only | Compare |
| --- | --- | --- |
| 1. Form | camera, masses, proportions | `clay` render against the picture's outline |
| 2. Depth and surface | recesses, bevels, materials, palette | `beauty` render, value range first, then hue |
| 3. Light and finish | light direction, contrast, missing features | final angle side by side |

After each pass: render, open both pictures, list at most five gaps with the biggest first (camera, outline,
flatness, materials, light, missing features, small detail), and fix those. Stop after three passes. Tell the
user what still differs instead of claiming a match.

`run_art3d.py render` uses its own neutral lights and fixed angles so runs can be compared. For the matched
camera and light, render your own scene, with `AgX - Medium High Contrast` as the starting look.
