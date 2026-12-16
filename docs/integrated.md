# Integrated local qualification

This opt-in profile runs the Khipu supervisor with Akousmata, Oída in stub
mode and GERM in mock mode. It enables the local processing handoff. It
leaves acoustic indexing, external providers, model downloads and host
adapters off. The existing released profiles keep their published pins.

Use a trusted local checkout of each owner. The snapshot includes uncommitted
work and untracked files that Git sees. Review the source inventory before
installation. The hashes detect drift after selection. They do not certify
authorship or make an untrusted installer safe to run.

## Prepare

Use Python 3.13, uv, npm and Node 20.19+ within 20.x or 22.12+. Run the
commands from the installer checkout with all six owners in sibling
directories. Use a private directory outside any checkout.

```sh
work="$(mktemp -d)"
export PYTHONPATH="$PWD/src"
python3.13 scripts/prepare_local_candidate.py --root .. \
  --owners earworm akouo akousmata oida germ khipu \
  --output "$work/candidate"
python3.13 -m listening_stack install --component integrated \
  --candidate "$work/candidate" --root "$work/system" --dry-run
```

The dry run reads the inventoried sources, wheel bytes, project paths and
lock hashes. It creates no installation. Check the inventory digest and
review the selected files before continuing. Installation uses the locked
Python and npm dependencies. With populated caches, set `UV_OFFLINE=1` and
`npm_config_offline=true` to require offline package installation.

## Exercise a fresh system

```sh
python3.13 scripts/check_integrated.py --candidate "$work/candidate" \
  --root "$work/qualification"
```

The check creates its own installation and testing workspace on four free
loopback ports. It verifies both readers, the four live services and their
workspace bindings. It generates two seconds of synthetic audio, requests
mock enhancement through Oída, and checks the GERM output hash. A second
start must change the generation, reject the old binding, and return the
original output without rewriting it. The check stops the services and
leaves the installation for inspection. It performs no playback. Model
quality and human listening remain separate.

## Operate a separate installation

```sh
python3.13 -m listening_stack install --component integrated \
  --candidate "$work/candidate" --root "$work/system" --yes
python3.13 -m listening_stack start --root "$work/system" --json
python3.13 -m listening_stack doctor --root "$work/system" --json
python3.13 -m listening_stack status --root "$work/system" --json
python3.13 -m listening_stack stop --root "$work/system" --json
```

The default local ports are 5188 for Khipu, 8765 for Oída, 5178 for GERM
and 8766 for Akousmata. Set distinct available ports in
`.listening-stack/stack.toml` while stopped if needed. Use the default target
`all`. Only the Khipu supervisor manages the group. Doctor reports a stopped
installation separately from a live verification.

Every installation needs a fresh root. To roll back, stop this root and
start the previously verified one. Preserve each root's data separately.
The installation neither migrates an existing library nor publishes a release.

## Coordinated checks before a release

The local selection uses working source snapshots. A version alone cannot
distinguish two snapshots or two different wheels of the same version. Keep the
source inventory, installed payload checks and release checksums together.

| Component | Local candidate | Responsibility |
| --- | --- | --- |
| Listening Stack | 0.10.0 with the integrated profile | Installation, environment checks and Doctor |
| Khipu | 0.15.1 with local changes | Supervisor, queue, sessions, owner requests and interface |
| Oída | 0.20.0 with local changes | Listening, specialist evidence and processing requests |
| GERM | 0.10.0 | Generation, evaluation, transformations and lineage |
| Akousma from Earworm | 0.11.4 | Shared contracts and resource admission |
| Akousmata | 0.10.6 | Storage, acoustic index and retrieval |
| AKOÚŌ contract | 0.13.2 | Packaged schemas, routing and representation contracts |

This matrix describes the local selection. The default published profile
retains its pinned revisions. RTLStation and optional model runtimes are
separate installations.

First produce a Khipu package from the same source snapshot with its offline
candidate check. Set `release` to its verified release directory. Use a fresh
Python prefix so a sibling checkout cannot supply a missing import. From the
installer checkout, with the candidate and work directory prepared above, run

```sh
UV_PROJECT_ENVIRONMENT="$work/cohort" uv sync --locked --no-editable \
  --project "$work/candidate/sources/oida" --extra dev
uv pip install --python "$work/cohort/bin/python" --no-deps . \
  "$release"/sonicfield_khipu-*.whl
uv pip check --python "$work/cohort/bin/python"
"$work/cohort/bin/python" -I -B scripts/check_tests.py integrated \
  --khipu-root "$work/candidate/sources/khipu" --junitxml "$work/combined.xml"
```

The integrated run selects the installer owner tests and Khipu's inscription,
owner boundary, Eco bridge and train transport tests. It fails if the package
origin escapes the prefix, a required module contributes no passing test or a
case skips. Keep the standalone unit suite separate.

## Real-time endurance

Each invocation requires an unused installation root and journal. Use the same
candidate and the installer environment from the preparation step. Start with
a smoke run. For each long run, keep the machine awake and leave sufficient
disk space for the session floor and the new environment.

```sh
python3.13 scripts/qualify_endurance.py --candidate "$work/candidate" \
  --root "$work/smoke" --journal "$work/smoke.jsonl" --smoke
for hours in 8 24; do
  python3.13 scripts/qualify_endurance.py --candidate "$work/candidate" \
    --root "$work/run-$hours" --journal "$work/run-$hours.jsonl" --hours "$hours" || exit 1
done
```

The smoke run takes 26 seconds after startup. The longer runs use a real
pulsed session, one synthetic file every five minutes, with private relay,
stub listening and mock generation. They expect 96 and 288 completed windows.
The check samples progress, rejects observation gaps, missed or failed windows,
compares the session and brief, runs Doctor before and after, and checks for a
clean stop. Only a terminal `passed` event for the requested duration qualifies.
Keep interrupted journals and use a fresh root to retry.

For a coordinated release, also exercise the desired local model deployments,
a physical phone, disconnection and storage recovery. Review the exact
distribution artifacts and authorization for publication separately. Synthetic
fixtures cannot establish listening quality, recording behavior on a phone or
permission to release audio.

### Independent encoder selections

Qualify each revision in its own root with the offline analysis command.
Use `--deployment-id` for a single encoder to give it a distinct name. Supply
`--alternate /absolute/path/to/clap-local-deployment.json` once per additional
qualified bundle when creating the primary profile. Keep both roots mounted.
Duplicate IDs fail before either profile is written. The generated
`embeddings.json` is the optional collection for `AKOUSMATA_EMBEDDINGS_CONFIG`.
It does not replace the default setting. Akousmata rechecks each deployment
and reports any unavailable selection to the operator.
