# Optional local generation

GERM owns generation requests, capabilities, queueing, cancellation, outputs and lineage. Station consumes `/workspace/capabilities` and continues to submit `/workspace/render` jobs. Existing model identifiers remain valid. The workspace resolves `ace-turbo` to `ace_step/acestep-v15-turbo`, and CPU preset identifiers to the existing `synthesis` provider.

The optional ACE bundle is `~/.local/share/listening-stack-local/ace/`: a separate Python 3.12 environment, pinned checkpoint/runtime inventory, notices, dependency lock and locally evaluated worker. GERM's smaller parent environment additionally needs the declared NumPy and SoundFile dependencies for format/interval validation. It does not import ACE's Torch or Transformers packages.

## Build and evaluate offline

Use a trusted GERM checkout and install the installer’s `ace-build` extra. The target is
Apple Silicon on macOS with a cached Python 3.12, uv, Git and all dependencies available
offline. `SOURCE` contains the clean pinned `upstream` checkout, `upstream.json` and
`checkpoints`. Choose a fresh local directory for `ROOT`. Keep it private and at the same
path throughout deployment. Allow one worker at a time and keep playback disabled.

```sh
python -m listening_stack.generation build --source "$SOURCE" --root "$ROOT" --germ "$GERM"
python -m listening_stack.generation evaluate --root "$ROOT" --germ "$GERM"
python -m listening_stack.generation prepare --root "$ROOT" --germ "$GERM"
```

The build verifies the requested ACE-Step/Ace-Step1.5 and resolved ACE-Music/Ace-Step1.5
identities, checks every component and records the two checkpoint Python modules supplied
by the pinned runtime. The platform marker excludes nano-vllm on arm64 macOS. A missing
required local dependency fails the build. Preserve component notices with the bundle.

Evaluation writes private text (10 seconds), maximum (30 seconds), cover and repaint
(3–6 seconds) results under `evaluation/`. It uses the same isolated worker as GERM.
Preparation remeasures the PCM16 files, verifies their inputs and compares the recorded
worker and runtime with the current installation. Changed workers or runtimes require a
fresh evaluation in a new bundle. Older unbound receipts cannot establish admission.
The report measures signal differences inside and outside the edit. It cannot establish
musical quality, sample-exact preservation or suitability for automated selection.

Set `GERM_ACE_CONFIG` to the resulting `ace/deployment.json` in the existing local supervisor. No extra network port is needed. Keep the host interface local or explicitly authenticated.

Rollback: remove `GERM_ACE_CONFIG` from the supervisor and restart the idle services. ACE becomes unavailable, while Stable Audio and CPU synthesis remain. Presets explicitly selecting ACE fail with an unavailable-model message; they are not silently rerouted. Keep the model files and generated artifacts unless deliberately uninstalling them.

Every fresh deployment requires its own artifact-bound evaluation.
