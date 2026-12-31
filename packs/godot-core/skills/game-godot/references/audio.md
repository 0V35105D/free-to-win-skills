# Godot 4.8: audio

**Sections:** Bus layout (`default_bus_layout.tres`) · Players · Music systems (no code-side crossfading hacks) · Import · Procedural and analysis · Web and mobile · Audio autoload: linear volume settings, SFX pool, positional one-shots · Adaptive music with AudioStreamInteractive · Building an interactive stream in code (normally done in the inspector) · Vertical layering with AudioStreamSynchronized · Procedural square-wave beep (AudioStreamGenerator)

Headless runs use the Dummy audio driver, so code paths execute but nothing is heard. Ask the user to listen.

## Bus layout (`default_bus_layout.tres`)
`Master` ← `Music`, `SFX` (← `UI`, `Footsteps`), `Voice`, `Ambience`. Players pick a bus (`bus = &"SFX"`). Put effects on buses, not per player: Reverb on an `SFX_Reverb` bus fed by sends, a Compressor on Music with a voice sidechain (ducking), and `AudioEffectHardLimiter` on Master (`AudioEffectLimiter` is deprecated).
Code: `AudioServer.get_bus_index(&"Music")`, `set_bus_volume_linear(i, 0.8)` (4.4+; use it for sliders), `set_bus_volume_db`, `set_bus_mute`, `add_bus_effect` and `set_bus_effect_enabled`.
Settings sliders should be **linear 0..1**. `linear_to_db()`/`db_to_linear()` convert when needed. Never put dB on a slider directly.
**UI sounds (4.8):** button clicks, hovers and focus moves come from theme sound items ([ui.md](ui.md)), not from players you wire by hand. They play on the bus named by `audio/buses/gui_theme_bus` (default `Master`): set it to `UI` so the UI volume slider controls them.

## Players
- `AudioStreamPlayer` (UI and music), `AudioStreamPlayer2D` and `AudioStreamPlayer3D` (positional). `volume_linear` exists too.
- Overlapping SFX (gunshots, footsteps): raise `max_polyphony` on one player instead of spawning players. Use `AudioStreamRandomizer` (random pitch in semitones, 4.7 `random_pitch_semitones`, random volume, several variations) as the stream.
- Fire and forget: spawn a player, `play()`, then `finished.connect(queue_free)`. Pool them for heavy use (code below).
- 3D: tune `unit_size` and `max_distance`, `attenuation_model` (inverse, inverse square, log, disabled), `attenuation_filter_cutoff_hz` (muffles distance), `doppler_tracking` on the player **and** the `AudioListener3D`/camera, and `panning_strength`. Reverb zones: `Area3D.reverb_bus_enabled` + `reverb_bus_name`, or `audio_bus_override`.
- `AudioStreamPlayer2D/3D.area_mask` defaults to 0 since 4.7. If you rely on Area bus overrides, set the mask to the areas' layer.

## Music systems (no code-side crossfading hacks)
- `AudioStreamInteractive`: clips (intro, explore, combat, boss) plus transition rules (`add_transition(from, to, from_time, to_time, fade_mode, fade_beats, …)`) with beat- or bar-synced switches. Switch at runtime with `(player.get_stream_playback() as AudioStreamPlaybackInteractive).switch_to_clip_by_name(&"combat")`. Set BPM, beat count and bar beats on the imported Ogg/WAV for musical timing.
- `AudioStreamSynchronized`: layered stems that play in sync. Fade layers with `set_sync_stream_volume(i, db)` (vertical layering).
- `AudioStreamPlaylist`: sequential or shuffled tracks with fades.
- Keep music on its own player under the `Music` bus. Set `process_mode = PROCESS_MODE_ALWAYS` if it should keep playing in pause menus.

## Import
Use Ogg Vorbis for music and long ambience (streamed) and WAV for short SFX (low latency). Set loops in the Import dock (`loop` for Ogg, `edit/loop_mode` for WAV) instead of in code. Trim silence on import for snappy SFX.

## Procedural and analysis
- `AudioStreamGenerator` + `push_frame()`/`push_buffer()` in `_process`, for synths and retro beeps.
- `AudioEffectCapture` on a bus records or streams audio. `AudioEffectSpectrumAnalyzer` + `get_magnitude_for_frequency_range` makes visualizers.
- Microphone: `AudioStreamMicrophone` needs `audio/driver/enable_input = true` and OS permission on mobile.

## Web and mobile
- Web: browsers block audio until the first user input, so start music after a click or tap. The default playback type can be set to Sample (`audio/general/default_playback_type`, experimental) for lower latency on web.
- Mobile: keep simultaneous voices low. Pause audio on `NOTIFICATION_APPLICATION_PAUSED`.

## Audio autoload: linear volume settings, SFX pool, positional one-shots
```gdscript
extends Node

const POOL_SIZE := 12

var _pool: Array[AudioStreamPlayer] = []
var _next := 0

func _ready() -> void:
	process_mode = Node.PROCESS_MODE_ALWAYS
	for i in POOL_SIZE:
		var p := AudioStreamPlayer.new()
		p.bus = &"SFX"
		add_child(p)
		_pool.append(p)

func set_volume(bus_name: StringName, linear: float) -> void:
	var idx := AudioServer.get_bus_index(bus_name)
	AudioServer.set_bus_volume_linear(idx, clampf(linear, 0.0, 1.0))
	AudioServer.set_bus_mute(idx, linear <= 0.001)

func play_sfx(stream: AudioStream, volume_db := 0.0, pitch := 1.0) -> void:
	var p := _pool[_next]
	_next = (_next + 1) % POOL_SIZE
	p.stream = stream
	p.volume_db = volume_db
	p.pitch_scale = pitch
	p.play()

func play_at(stream: AudioStream, world_pos: Vector3, parent: Node) -> void:
	var p := AudioStreamPlayer3D.new()
	p.stream = stream
	p.bus = &"SFX"
	p.attenuation_filter_cutoff_hz = 6000.0
	parent.add_child(p)
	p.global_position = world_pos
	p.finished.connect(p.queue_free)
	p.play()
```

## Adaptive music with AudioStreamInteractive
```gdscript
extends AudioStreamPlayer

@export var combat_clip := &"combat"
@export var explore_clip := &"explore"

var _in_combat := false

func _ready() -> void:
	bus = &"Music"
	process_mode = Node.PROCESS_MODE_ALWAYS
	play()

func set_combat(active: bool) -> void:
	if active == _in_combat or not playing:
		return
	_in_combat = active
	var pb := get_stream_playback() as AudioStreamPlaybackInteractive
	if pb:
		pb.switch_to_clip_by_name(combat_clip if active else explore_clip)  # transitions defined on the stream
```

## Building an interactive stream in code (normally done in the inspector)
```gdscript
extends Node

func build(explore: AudioStream, combat: AudioStream) -> AudioStreamInteractive:
	var s := AudioStreamInteractive.new()
	s.clip_count = 2
	s.set_clip_name(0, &"explore")
	s.set_clip_stream(0, explore)
	s.set_clip_name(1, &"combat")
	s.set_clip_stream(1, combat)
	s.initial_clip = 0
	s.add_transition(0, 1, AudioStreamInteractive.TRANSITION_FROM_TIME_NEXT_BAR,
			AudioStreamInteractive.TRANSITION_TO_TIME_START, AudioStreamInteractive.FADE_CROSS, 1.0)
	s.add_transition(1, 0, AudioStreamInteractive.TRANSITION_FROM_TIME_NEXT_BAR,
			AudioStreamInteractive.TRANSITION_TO_TIME_SAME_POSITION, AudioStreamInteractive.FADE_CROSS, 2.0)
	return s
```

## Vertical layering with AudioStreamSynchronized
```gdscript
extends AudioStreamPlayer

## stream must be an AudioStreamSynchronized: 0 = base, 1 = percussion, 2 = strings
var _targets: Array[float] = [0.0, -80.0, -80.0]

func set_intensity(level: int) -> void:
	_targets = [0.0, 0.0 if level >= 1 else -80.0, 0.0 if level >= 2 else -80.0]

func _process(delta: float) -> void:
	var sync := stream as AudioStreamSynchronized
	if sync == null:
		return
	for i in mini(sync.stream_count, _targets.size()):
		var current := sync.get_sync_stream_volume(i)
		sync.set_sync_stream_volume(i, move_toward(current, _targets[i], 60.0 * delta))
```

## Procedural square-wave beep (AudioStreamGenerator)
```gdscript
extends AudioStreamPlayer

@export var frequency := 440.0

var _phase := 0.0
var _playback: AudioStreamGeneratorPlayback

func _ready() -> void:
	var gen := AudioStreamGenerator.new()
	gen.mix_rate = 44100.0
	gen.buffer_length = 0.1
	stream = gen
	play()
	_playback = get_stream_playback()

func _process(_delta: float) -> void:
	if _playback == null:
		return
	var increment := frequency / 44100.0
	for i in _playback.get_frames_available():
		var s := 0.2 if _phase < 0.5 else -0.2
		_playback.push_frame(Vector2(s, s))
		_phase = fmod(_phase + increment, 1.0)
```
