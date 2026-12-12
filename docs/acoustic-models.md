# Optional CLAP provisioning

The optional acoustic retrieval adapter is owned by Akousmata; Station proxies private
operations and GERM continues to own the sound library. Provisioning is separate from use.

A deployment may select Python 3.12, Torch 2.10.0, Transformers 4.57.6 and
`laion/larger_clap_general` at revision `ada0c23a36c4e8582805bb38fec3905903f18b41`.
[The upstream model card](https://huggingface.co/laion/larger_clap_general) documents the
joint audio/text representation and Apache-2.0 label. Retain that pinned card, model config,
processor/tokenizer files and exact weight hashes together.

1. Create a separate Python environment at `<bundle>/.venv`; do not replace the MOSS or
   generation environment. Install the tested packages and audio preprocessing dependencies.
2. Download the pinned model's files into `<bundle>/model`, and retain the Hugging Face API
   revision response including LFS SHA-256 values as `<bundle>/upstream.json`.
3. Freeze the complete environment to `<bundle>/requirements.lock`.
4. Run the Akousmata CLAP worker on a fixed local evaluation set. Preserve the report with
   worker and weight hashes, measured peak memory, maximum tested segment duration and
   the text/tag comparison. This is a provisioning task, never an implicit download on listening.
5. From this repository with Python 3.11 or newer:

   ```sh
   PYTHONPATH=src python -m listening_stack.acoustic \
     --root /path/to/bundle --akousmata /path/to/akousmata \
     --evaluation /path/to/evaluation.json
   ```

The command refuses mismatched weights or stale/failed validation. It writes a private
`deployment.json` with the deployment manifest, distinct embedding-space identity and
artifact inventory. The owner verifies the interpreter, worker, installed CLAP implementation,
model files, environment versions and evaluation receipt before inference.

Use a private bundle directory. Its supervisor sets
`AKOUSMATA_CLAP_CONFIG`, the loopback GERM origin and allowed local audio roots. The existing
shared heavy-job directory remains unchanged. This limits active managed computation, not
resident MOSS/Stable Audio memory or physical RAM usage.

No cloud service or public deployment is configured. Model checkpoints and private evaluation
recordings remain outside the repositories. The derived index can be rebuilt without editing
original recordings or Auditums; stop indexing before changing its runtime files.


## Local analysis development profiles

The source checkouts also support a v2 deployment collection. Use this with
compatible development owners. An older installed owner may only understand
the original CLAP format above. The two formats can coexist.

1. Choose a private directory outside the source tree. Prepare an isolated
   Python 3.12 environment in `venv` with CPU Torch, torchaudio, Transformers,
   NumPy, SciPy, soundfile and the selected encoders or judges. Freeze its
   packages in `requirements.lock`. Supply a non-silent ten-second fixture
   named `probe.wav`.
2. Explicitly obtain and verify the pinned files listed in
   `src/listening_stack/analysis.py`. Keep each model in a separate directory
   under `bundles/<adapter>`, including its local configuration, processor
   files and upstream README. DNSMOS uses the upstream LICENSE instead.
   MuLan also requires the pinned `muq` and `xlm-roberta-base` directories.
   MERT runs reviewed and hash-pinned Python code in a child process.
3. Run the following command from the installer checkout. Set `ROOT` to
   the private directory and `SOURCES` to the parent of the owner checkouts.
   Omit the research flag and the last three adapters for a commercial setup.
   Review all component terms separately before use.

```sh
PYTHONPATH=src python3 -m listening_stack.analysis --root "$ROOT" --sources "$SOURCES" \
  --local-research clap-local dnsmos-p835 audiobox-aesthetics mert-95m muq muq-mulan
```

Each probe is offline and records an observed process peak, duration,
fixture digest, worker revision and checkpoint hash. It checks numerical
operation only. The peak excludes device memory outside process RSS.
Keep generated manifests private because they resolve local files.
Use separate roots for different usage permissions.

4. For the chosen service process, set `AKOUSMATA_EMBEDDINGS_CONFIG` to
   `$ROOT/embeddings.json` and `OIDA_JUDGES_CONFIG` to `$ROOT/judges.json`.
   To use the qualified CLAP bundle in the original navigator, set
   `AKOUSMATA_CLAP_CONFIG` to `$ROOT/clap-local-deployment.json`. Unset
   the corresponding variables and restart the owner to deactivate.
   Changing a worker, dependency lock or checkpoint requires requalification.
5. Run `python3 scripts/check_analysis_offline.py --sources "$SOURCES"`
   to check both source owners and the HTTP MCP handshake in temporary homes.

The service processes share a per-user reservation directory. Use the same
`LISTENINGSTACK_RESOURCE_DIR` override for each owner when customizing it.
Default limits are 24,576 MiB in managed reservations, one model over
6,144 MiB and a 60-second idle timeout. Explicit overrides use
`LISTENINGSTACK_MODEL_BUDGET_MIB`, `LISTENINGSTACK_HEAVY_RESIDENTS` and
`LISTENINGSTACK_MODEL_TTL_SECONDS`. Active jobs keep their reservations.
Single-use workers exit after each request. Memory consumed by unrelated
processes remains outside this accounting.
