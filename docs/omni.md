# Offline deep specialist provisioning

Use a private directory and the Python environment of the intended Oída owner
with the matching Listening Stack package installed. Run from outside both
source trees for an installed owner. A checkout-based owner must use the same
checkout and worker paths for validation and use. Keep each release in place.
A path change, a new worker, a changed interpreter or package, or a different
ffmpeg requires fresh validation. Retain the previous owner and environment.

These recipes use reviewed local research snapshots on Apple silicon with
MPS, the pinned CPython 3.13.18 build, a populated offline uv
cache and ffmpeg on PATH. The flag is for an operator already authorized for
noncommercial research. It grants no rights. Read the pinned licence and model card first. Each variant requires an
independent directory and validation. The full worker lock includes Torch
2.15.0, Transformers 5.24.1, PEFT 0.18.1 and qwen-omni-utils 0.0.9.

| Variant | Repository | Revision | Staged files |
|---|---|---|---|
| omni | Qwen/Qwen2.5-Omni-3B | f75b40e3da2003cdd6e1829b1f420ca70797c34e | 18 |
| standard | nvidia/audio-flamingo-3-hf | 7d4bae64ee29878af6504ae6f6bb3e40492838ad | 18 |
| think | nvidia/audio-flamingo-3-hf | 7d4bae64ee29878af6504ae6f6bb3e40492838ad | 22 |
| music | nvidia/music-flamingo-2601-hf | 6b5be086d52f65a1e204cb0faf70bf54e2741ecd | 11 |

The NVIDIA snapshots use the OneWay Noncommercial License. The installer
copies only pinned runtime files, model cards and licences. Download caches,
illustrations and the alternative single-file AF3 export stay outside the
release. Only Think stages its four adapter files. For AF3, provision
Standard first. Think always needs its explicit deployment ID.

Set SOURCE to that local snapshot, RELEASE to a new absolute directory under
an existing private parent, and SELECTION to a separate private collection
path. Use a dedicated resource directory for a completely isolated trial.
Share the owner's resource directory when coordinating with other workers.
Keep enough space for a full copy of the weights and worker environment.

```sh
VARIANT=omni
provision_omni() {
  python -m listening_stack.omni --root "$RELEASE" --variant "$VARIANT" --noncommercial-research "$@"
}
provision_omni acquire --source "$SOURCE" --repository Qwen/Qwen2.5-Omni-3B \
  --revision f75b40e3da2003cdd6e1829b1f420ca70797c34e
provision_omni build
provision_omni validate
provision_omni verify --selection "$RELEASE/candidate.json"
```

For another variant, change VARIANT, SOURCE, RELEASE, repository and revision
together. Use the same SELECTION to add a second deployment.

Acquisition copies reviewed bytes locally. Build pins the installed payload
under env/lib, including native code, preprocessing and package data. It
excludes installer RECORD files whose script digests depend on the path.
The worker uses isolated Python with bytecode writes off. The review binds
the upstream licence and card. The receipt binds the worker, owner code,
environment, inputs and ffmpeg executable. System libraries and operating
system integrity remain host responsibilities.

The fixture six-sections-pcm16-16000-v1.wav uses seed 20261216, mono 16 kHz
little-endian PCM16 WAV. Its ten-second sections are A4, Voss-McCartney pink
noise, C major, clicks at 120 BPM, FM chirps and a 40 Hz to 7 kHz log sweep.
The expected float32 view is derived from PCM samples independently of ffmpeg.
The 60-second run checks transport, two windows, elapsed time and process RSS.
Free text remains uncalibrated and may include incorrect events and times.
The worker records process RSS separately from MPS driver samples at load,
prefill and decode. Keep the 14 GiB Omni reservation, 22 GiB for Standard
and Music, and 23 GiB for Think. Do not sum the two peak measurements.

Only promote after inspecting the receipt. A failed or interrupted probe
can leave a partial release directory. Use a fresh directory for another try.
Keep the selection and backups private and use the same lock for every writer.

```sh
provision_omni promote --selection "$SELECTION"
provision_omni verify --selection "$SELECTION"
```

An existing identity needs an explicit `--replace`. Other rows retain their
order. AF3 Standard stays the default even when Think is listed first. The old collection is
saved beside the selection under its printed digest. To restore that collection
with its matching owner and unchanged files, use
`provision_omni rollback --selection "$SELECTION" --digest "$PREVIOUS_SHA256"`.
Reopen the result with `verify`. For a first deployment with no previous
selection, keep the original unconfigured profile available.

Promotion updates only the named file. It never edits launcher settings or
restarts services. A separate operator decision is needed to configure
`deep` with the absolute selection path and `noncommercial_research = true`
under `[analysis]`. Leave `deep_fixtures` off for real use. The integrated
stub and mock defaults stay unchanged.

### Comparing descriptions separately from admission

The private execution receipt records the permitted model answer. Inspect
`measurement.generation` for the actual input size, decoder capacity, token
budget, returned tokens, stop reason and feature frames. Metal can take
one extra step before observing a stop. A discarded step still counts
toward the device samples. A complete input and an end token do not
establish that an answer covered every section.

The optional offline review helper `listening_stack.quality_fixture.render_quality`
returns WAV bytes and half-open sample labels at 16 kHz. Use `silence`,
`short` and `boundary` for the silent gate, a quarter-second tone and
a 30.01-second sequence with a processor boundary, repeated clicks, a
chord, a transition and a masked pair of tones. Keep `held_out` independent.
It uses another seed, different pitches, a different pulse rate and a
different order. Score the checked hypotheses against these labels before
deciding whether any application can rely on a deployment. These files
cannot replace the exact 60-second admission fixture.
