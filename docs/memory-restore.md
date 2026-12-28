# Policy-aware memory restore (D5, unreleased)

Run `listening-stack restore-memory bundle.zip --store CURRENT_STORE` from an
installed core environment containing Akousmata/Earworm. The current initialized
store and its forgetting ledger must exist. The command delegates verified E17
import to Akousmata; it never replaces the database or installs an old ledger.

Identity/hash conflicts, unsupported reader contracts, current restricted consent
and forgotten IDs refuse restoration. Old/new reader negotiation is explicit;
canonical 1.6/1.7 payloads and unknown private extensions retain their identity.
An identical retry reuses records. Graph imports require the owner-selected
installed MASA validator/core modules documented by Akousmata.

Rollback means returning to a prior pinned runtime with its declared reader
capabilities. It never means rolling back revocations. An old reader must reject
new unsupported records before applying the bundle. Contract/identity checks run
before writes; an unexpected I/O/concurrent-policy failure during the additive
batch can leave earlier accepted records, so retry reuses them. This does not
promise atomic filesystem/database rollback or restoration of external audio.

The D5 evidence installs local wheel builds outside sibling checkouts and checks
manifest negotiation, repeated import, conflicts and restore through the current
ledger. Package runtime and synthetic evidence remain distinct from a loaded
model, physical-device or full platform installation gate.

## Auditum Record (`.auditum`) restore (`[source]` `[unit-tested]`)

`restore-memory` also detects `auditum/1` archives (by `.auditum` suffix or OCF-ZIP
`mimetype` entry `application/vnd.auditum+zip`) alongside legacy
`earworm/listening-memories/v1` `.zip` bundles. When running with `akousma>=0.12.0`
and `auditum>=0.2.0` (and `akousmata>=0.11.0` when installed), it verifies the
archive fail-closed, enforces the same monotonic forgetting ledger against both
forgotten `akousma_id`s and forgotten `genesis_id`s, and restores both
`org.sonicfieldlabs.akousma/1` archives and plain external Tier 0 `.auditum` files
without replacing the database or rolling back current revocations.

The Auditum reader requires a transactional store with persistent pruning and
revocation history. It checks all linked SFL logical IDs, admits canonical records
and overlays in the same transaction, and refuses identity conflicts. Embedded
audio needs prior host approval for the exact archive. A sender's declaration
alone does not authorize playback or import. Spectral material also requires
the local retention adapter and a current grant.

The result reports `projection`, `archive_only`, `reused` for identical archive
bytes, and `updated` for an accepted successor with the same genesis. A stale
snapshot cannot replace known cuts or revocations. The historical installer
wheels remain pinned and do not provide this reader.

Optional flags for `.auditum` archives:

- `--verify-signatures`: cryptographically verify Ed25519 signatures carried by
  the `.auditum` archive fail-closed (refused for legacy `.zip` bundles).
- `--archive-only`: verify and index the `.auditum` archive in `auditum_records`
  without admitting its canonical akousma record into `akousmata`, while still
  enforcing forgetting non-resurrection and cut/revocation monotonicity (refused
  for legacy `.zip` bundles).

When restoring a valid projected SFL `.auditum` archive (`projection` in
`redacted`, `thin`, or `absent`) whose `owner_local` disclosures or unapproved
offloaded features were stripped during projection, full canonical legacy-digest
reconstruction cannot succeed. `restore-memory` automatically indexes the
verified archive in archive-only mode (`archive_only: true`, reporting the
archive `projection`) instead of failing, while still failing closed on
tampered or corrupted `full` archives, forged non-full archives without stripped
fields, and any forgotten identity.
