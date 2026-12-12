# Changelog

## Unreleased

- An explicitly selected [integrated local installation](docs/integrated.md)
  verifies shared wheel identities and starts four services under Khipu.
  Released profile pins remain unchanged.
- The coordinated test command requires installed owners and Khipu with no
  skipped cases. Real-time qualification records progress in a separate journal
  for each 8-hour or 24-hour synthetic session.

## 0.10.0 — 2026-12-07

- The default compatibility set moves to the v6 cohort: Oída 0.20.0, GERM 0.9.0,
  Earworm 0.9.1 with `akousma` 0.11.2 (tag `akousma-v0.11.2`), Akousmata 0.10.3,
  AKOÚŌ 0.9.3 (`akouo-contract` 0.13.2, unchanged) and, with `--component
  khipu`, Khipu 0.15.1. Each is pinned by tag and commit.
- Research v6: `listening-research-core/v6` and `listening-research-full/v6`
  select the same owners by exact wheel bytes; `v1`–`v5` are preserved. The
  0.19.0 owner fixture manifest is retained as `owner-test-wheels-0.19.0.json`,
  and `oida-0.20.0-source-inputs.json` records the 0.20.0 source inputs.
- Oída 0.20.0's integration adapters (Hermes, Codex, Claude, OpenClaw, OpenCode,
  Pi) are the same as 0.19.0's and are admitted for its revision.
- Names what 0.9.0's notes left out, from #30 and #31: the optional Khipu
  profile (`--component khipu`) and its doctor check, the default set promoted
  from historical pins to the owners' releases, and Python 3.11 or newer for the
  assistant.
- MASA and Cosmoaudition stay referenced at 0.2.0: GERM 0.9.0 still speaks
  `masa/0.2.0` and the `v0.2` Cosmoaudition contracts, and MASA 0.2.3 (which
  changes `processing-request.schema.json`) and Cosmoaudition 0.4.0 have not
  been reviewed with GERM.
- Unit-tested; the installer was not run end to end against these releases.

## 0.9.0 — 2026-12-02

- Research v5 cohort: Oída 0.19.0 (audio decisions, Covenant Gate 1, routing
  boundary hardening, and MOSS residency), Akousma 0.11.1, Akousmata 0.10.2,
  AKOÚŌ contract 0.13.2, and installer 0.9.0; full adds GERM 0.8.1. Earlier
  selections (`v1`–`v4`) are preserved.
- Pin the four released owner wheels with their committed source identities and
  exact checksums; retain the 0.16.0 (`v4`), 0.14.1, and 0.13.2 fixture
  manifests and wheels separately.

## 0.8.0 — 2026-11-14

- Research v4, the circuit cohort: Oída 0.16.0 (a window lease that lets the
  same live window be heard again, pass limits, local corpora named by the
  operator), Akousma 0.11.0 (listening-circuit and run-memory records),
  Akousmata 0.10.1 (runs, opened from the page's address), AKOÚŌ contract
  0.13.1 (the router as rules) and installer 0.8.0; full adds GERM 0.8.1.
  Earlier selections are preserved.
- Pin the four owner wheels with their source identities and exact checksums;
  the 0.14.1 and 0.13.2 fixture manifests and wheels are retained separately.
- The research diagnostic's test names an unavailable corpus through Oída's
  roots file, since Oída 0.16.0 names no folder in source.
  Public bootstrap defaults, activation and publication remain separate.

## 0.7.1 — not released; a repair candidate for an Oída 0.14.1 that was never released

- Preserve research v1 and add v2 for the October release identities, plus v3
  for Oida 0.14.1 and installer 0.7.1 repair candidates.
- Pin the repaired owner wheel, its source inventory and exact checksums; retain
  the historical 0.13.2 fixture manifest and wheel separately.
- Require an installed research CI lane with collected tests and zero skips.
  Public bootstrap defaults, activation and publication remain separate.

## 0.7.0 — 2026-10-21

- Add the opt-in `listening-research-core/v1` and `listening-research-full/v1`
  profiles for the research candidate: public Sonic Field context, explicitly
  selected local passages and bounded return recipes (Oída 0.14.0). They require
  exact wheel manifests and report installed research declarations without
  reading a source or activating an owner.
- Document the local planner's inquiry framing and its 21 October re-admission
  for planning, routing and inquiry, including the known limit that it can label
  a model-written summary as a fact.
- Skip the cohort import test outside a research cohort; lock certifi 2026.10.19.
- The managed source profile stays at the reviewed 0.4.1 compatibility set, and
  the published executable stays 0.4.1.

## 0.6.1 — 2026-10-14

- Add the opt-in `listening-md-core/v1` profile for the LISTENING.md inscription
  cohort. Verify installed text/data conventions, completed text output and
  full-file lifecycle support without probing a model or activating an owner.
- Owner-test wheels and lock select the cohort reconciled with the 8 and 9
  October releases: Oída 0.13.2, Akousma 0.10.1, Akousmata 0.9.1 and AKOÚŌ
  0.12.1. The full profile names GERM 0.7.0. Superseded fixture wheels are
  dropped, as in 0.5.1; they remain in Git history and the sealed archives.
- Keep the managed source profile at the reviewed 0.4.1 compatibility set
  (Oída 0.10.0, GERM 0.5.0, AKOÚŌ 0.9.2, Earworm 0.7.0, Akousmata 0.7.0).
  Current owners install their siblings from vendored wheels and GERM 0.7.0
  vendors Akousma 0.8.4, which the managed checks do not yet model; advancing
  the set needs its own installer revision once the owner tags exist.

## 0.5.1 — 2026-10-09

- Give reusable CI a distinct concurrency group so tag-triggered release checks
  can run without deadlocking their calling workflow.
- Preserve the reviewed runtime dependencies and explicit publication gates.
- Align the lockfile checksum with the reviewed, unchanged Oída 0.12.0
  fixture recorded in `vendor/SHA256SUMS`.

## 0.5.0 — 2026-10-08

- Assemble the repaired owner cohort with source-bound wheel identities. Preserve immutable public installer pins until their actual merge commits are available.
- Source release only; no package registry publication or service activation.

## Unreleased

- Prepare installer 0.4.4 with separate unpublished core/full wheel profiles.
  Verify every wheel before creating an environment and compare installed owner
  bytes directly with pinned archives in an isolated store configuration.
- Preflight every selected source owner before snapshotting. Assemble candidates
  without editorial workspaces or private application dependencies.
- Allow the refreshed owner-test wheel filenames in Git. Keep the published
  repository revisions, contract matrix and managed adapter selection unchanged.
- Install the pinned core as built packages so AKOÚŌ's bundled schemas are
  available to Oída. Lifecycle and integration commands preserve the verified
  environment with `uv run --no-sync`.
- Share an isolated import, package-origin, version and selected-path probe
  between installation and doctor. Reject borrowed development imports, missing
  schema resources and store paths redirected outside the installation.
- Accept compatible schema contract enums while rejecting conflicting constraints.
- Document local core verification, configuration migration/rollback limits and
  remaining host/profile evidence. Release versions and source pins are unchanged.

## 0.4.1 — 2026-08-11

- Advance the optional GERM source to 0.5.0 at its exact public release commit
  while retaining the reviewed Oída 0.10.0, AKOÚŌ 0.9.2, Earworm 0.7.0,
  Akousma schema 1.6, and Akousmata 0.7.0 compatibility set.
- Record the independently released MASA 0.2.0 and Cosmoaudition 0.2.0 tags,
  commits, schemas, modulation catalog, and GERM bridge contract as structured
  interoperability metadata for GERM-containing profiles without installing
  either repository.
- Preserve the Stable Audio 3 source revision locked by GERM 0.5.0 and the
  existing origin, clean-worktree, exact-commit, and local-boundary checks.

## 0.4.0 — 2026-08-11

- Advance the coordinated compatibility set to Oída 0.10.0 and gateway v0.6,
  AKOÚŌ 0.9.2 with contract v0.9, Earworm 0.7.0 with Akousma schema 1.6,
  and Akousmata 0.7.0. GERM remains at 0.3.3.
- Extend the GET-only doctor boundary to verify Oída's advertised separation
  of human and machine records, classification from accountable
  `listener_type`, additive human revisions, and machine-core immutability.
- Preserve the standard-library-only, reproducible zipapp and keep doctor
  probes away from record creation, revision, and deletion endpoints.

## 0.3.3 — 2026-08-03

- Advance the immutable compatibility set to Oída 0.9.2, GERM 0.3.3,
  AKOÚŌ 0.9.1, Earworm 0.6.1, and Akousmata 0.6.1.
- Preserve the embodied-listener boundary for `heard`, attributable
  disagreement resolution, and mechanically additive listening revisions
  across the installed core.
- Pin every component to its exact reviewed release commit and broaden local
  environment-file ignore coverage.

## 0.3.2 — 2026-08-03

- Advance the immutable GERM pin to 0.3.2, whose Cosmoaudition status boundary
  logs provider diagnostics locally while returning a stable public error.
- Preserve the 0.3.1 compatibility set otherwise: Oída 0.9.1, AKOÚŌ 0.9.0,
  Earworm 0.6.0, and Akousmata 0.6.0.

## 0.3.1 — 2026-08-03

- Advance the immutable compatibility set to Oída 0.9.1 and GERM 0.3.1 while
  retaining AKOÚŌ 0.9.0, Earworm 0.6.0, and Akousmata 0.6.0.
- Pin the exact reviewed release commits for Oída and GERM so a repeated
  installation cannot drift to a moving branch or an older security boundary.
- Carry the current loopback, origin, managed-filesystem, dependency-audit,
  and public-error hardening into the reproducible installer set.

## 0.3.0 — 2026-07-27

- Make the four-project listening core—AKOÚŌ 0.9.0, Earworm 0.6.0,
  Akousmata 0.6.0, and Oída 0.9.0—the default install profile. GERM 0.2.5 is
  now installed and configured only through an explicit `full` or `germ`
  selection; the former `oida` selector remains a compatibility alias.
- Introduce `listening-stack/state/v2`, recording the canonical profile, exact
  component set, core components, optional components, immutable revisions,
  and the expanded accountable-listening contract matrix. Version 1 state
  remains readable for lifecycle compatibility.
- Remove GERM directories, endpoints, provider settings, and lifecycle probes
  from core-only installations. Full installations retain the bounded
  loopback, path, model, and shared-memory safeguards.
- Pin the decision-first Oída gateway and route-outcome contract, AKOÚŌ context
  v2, Earworm auditum v2, and Akousmata's accountable-memory contract. Extend
  the doctor to verify the live route-outcome schema as well as host input,
  listening events, and listening context.
- Document attributable passes, provenance and cuts, decision-only records,
  coded silence, honest absence, evidence attribution, reciprocal ear swarms,
  forgetting receipts, and non-resurrection across the installed system.

## 0.2.0 — 2026-07-22

- Pin Oída 0.8.0, AKOÚŌ 0.8.0, Earworm 0.5.0, and Akousmata 0.5.0 by immutable
  source revision while retaining the tested GERM 0.2.5 and model-runtime set.
- Record the accountable-listening compatibility matrix in completed installer
  state: Oída gateway, host-perception and listening-event contracts; AKOÚŌ
  listening context and claims; Earworm auditums; and Akousmata navigation.
- Extend the read-only doctor from process health to the actual integration
  boundary. It verifies Oída's live manifest and three public schemas using
  bounded, non-redirecting loopback requests.
- Document single semantic ownership, situated listening context, capability
  versus authority, honest absence, preserved disagreement, append-only
  revision, and the nonfinancial meaning of a tokenized auditum.
- Show the listening contracts in every Oída/full install plan and update the
  standalone deterministic release artifact and tests for the 0.2 compatibility
  set.

## 0.1.2 — 2026-07-16

- Pin the tested compatibility set to Oída 0.6.5, GERM 0.2.5, AKOÚŌ 0.7.0,
  Earworm 0.4.0, and Akousmata 0.4.0, with immutable source revisions for all
  first-party and model-runtime checkouts.
- Adopt Oída's hardened MOSS runtime contract, immutable MOSS checkpoint
  downloads, optional Music ID dependency, and a shared install-root
  Akousmata store; align GERM with its bounded hosts, input roots, model roots,
  and cloud-vision default.
- Harden the bootstrap with strict checksum parsing, atomic executable
  replacement, bounded retries, version validation, and reliable controlling
  terminal detection. Pin and verify the uv installer and keep the Hugging Face
  CLI inside the selected installation root.
- Fix gateway target filtering, configured-port handling, service identity
  checks, component-specific completion output, JSON doctor exit codes, stale
  state reporting, and GERM PID-reuse protection.
- Strengthen doctor checks for pinned source revisions, private state files,
  pinned model-runtime revisions, complete Safetensors checkpoints, real
  provider availability, CUDA guidance, and the shared data boundary.
- Make zipapp builds deterministic and non-destructive, modernize package and
  release metadata, pin CI actions, and expand regression coverage across the
  installer, runtime, doctor, bootstrap, and release artifact.

## 0.1.0 — 2026-07-15

- Open the interactive, standard-library-only installer for Oída, GERM, their
  supporting repositories, selected local models, lifecycle commands, doctor,
  and explicit agent integrations.
