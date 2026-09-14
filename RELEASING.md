# Releasing Tropo

*One flow, two human gestures. Nothing goes public until a human fires it; nothing claims LIVE until the remote confirms it; nothing stays silently unpublished.*

This procedure covers `tropo-publish-release.py`, the Tropo-OS publisher for GitHub and distribution channels. It does not cover `tropo-publish.py`, the federation team-vault publisher.

**Every command on this page is the subcommand form and has been run with `--help` to confirm it parses with the flags shown.** Until 2026-09-08 four of them were written in a retired flag form, and two of those omitted a required argument — `stage` needs `--activation-uid`, `defer` needs `--reason` — so a founder pasting them got an argparse error at the moment they were trying to ship. A printed command that fails when run is the same defect in a release doc as in a shipped box.

## The one gesture, when the candidate is already green

```bash
python3 vault/tools/tropo-publish-release.py promote --version X.Y.Z --activation-uid <uid>
```

`promote` resolves the named run rather than the newest file on disk, runs the fire preflight once
and `tropo-ship.py` once, prints **both** verdicts in full, and then asks once. On disagreement it
records the comparison and proceeds — the machinery wins and the disagreement is the finding.

## The flow

Before the build there is the release plan, and its member list fills itself: locking a dev-spec (`tropo-lock-dev-spec.py`) appends that spec's uid to the `dev_spec_uids` of the live release plan whose `release_version` matches the spec's `target_release`, so the plan owner no longer maintains the fan-in list by hand, and `tropo-validate.py` warns on any locked spec its plan does not list.

Before handing the founder the lock line, run `python3 vault/tools/tropo-lock-release-plan.py --release-plan-uid <plan> --check`: it names every unmet precondition at once and writes nothing; the lock line is not handed over on a red check.

Which gates and instruments a release owes is not a fixed list; it follows from the plan's declared claims. Read it from the generated table: `python3 vault/tools/tropo-release-preflight.py --requirements --vault . --plan-uid <plan>`. That page is a reference catalogue built from the live gate registry, and nothing on it has run; without `--plan-uid` it leaves out the instrument half and says so. What a run actually checked is its frozen policy, and the result views of that policy are the freeze's grouped disclosure and `python3 vault/tools/tropo-ship.py --run-dir <run folder> --candidate <zip> --json`.


### 1. Build — private

```bash
python3 vault/tools/tropo-build-release.py --bump <patch|feature|release>
```

The build produces the release folder and zip locally. It uploads nothing. Its publish-state preflight reports existing drift, refuses anomalous state, and records an explicit offline build.

### 1.5 Verify — before you sign

When this release's selection includes external-test (the generated table under The flow says whether it does), the pipeline's external-test step verifies the build before signoff. Verify the right things: the build is **not byte-reproducible**. It embeds wall-clock timestamps (in the manifest, `version.md`, and build provenance) and packages the zip with file modification times, so two builds of identical source produce **different** zip and manifest digests. A release's recorded `sha256` values are therefore **fixity** digests — they prove the integrity of that one artifact **on the host that built it**. They are not reproducible by rebuilding elsewhere, and "reproduce the recorded digest" is not a valid cross-machine acceptance check.

To verify a build — especially one you did not produce yourself (another machine, a teammate's clone) — check three things, never the digest-across-machines:

1. **Content-equivalence.** Rebuild from the release's recorded source commit and confirm the substrate is green: `tropo-validate.py` reports 0 failed, and `tropo-rebuild-vault.py` exits 0. This proves the shipped content is sound, independent of packaging timestamps.
2. **Fail-closed evidence.** Confirm the release machinery *refuses* on a red validator, a missing pipeline-activation key, or a stale/uncurrent substrate — and that the refusal is not bypassable. Observing a guard fire is positive evidence the gate works.
3. **Fixity — on the build host only.** Verify a recorded `sha256` against the canonical artifact on the machine that built it. That is the only place the digit-for-digit match is meaningful.

*(A future deterministic build mode — pinned timestamps and normalized archive mtimes — would make digest reproduction a real cross-machine gate. Until it ships, do not write "reproduce the digest" into any acceptance criterion.)*

### 2. Sign — Mike's first gesture

Mike supplies the human signoff through the pipeline ceremony. The builder cannot grant this approval to itself. Signoff follows verification, not the reverse.

### 3. Stage — still private

```bash
python3 vault/tools/tropo-publish-release.py stage --activation-uid <uid> --version X.Y.Z
```

Stage:

- synchronizes the release extract into the publish clone;
- preserves repository-community files;
- prints and validates every would-delete path;
- requires the extract and source `CHANGELOG.md` files to match;
- commits and tags locally;
- disables the clone's push URL as a physical guard; and
- records the staged commit, tag, and version.

Nothing is public after staging.

### 4a. Fire — Mike's second gesture

```bash
python3 vault/tools/tropo-publish-release.py fire --version X.Y.Z
```

Fire requires an interactive terminal confirmation whose default is **No**. Piped input is refused. It re-runs the outward gate, refuses a stale stage, then:

1. pushes main and tags;
2. creates the GitHub Release with the zip asset;
3. uploads the Supabase zip and update manifest; and
4. verifies the live remote tag, main commit, and release object.

Only complete remote proof earns `publish_state: live`.

### 4b. Defer — Mike's alternative gesture

```bash
python3 vault/tools/tropo-publish-release.py defer --version X.Y.Z --reason "..."
```

Defer uses the same interactive discipline. It records who deferred, when, and why. A deferred release stays fireable later and does not produce a recurring boot warning.

## Named outcomes

| State | Meaning | Cure |
|---|---|---|
| `STAGED` | Committed and tagged locally; push disabled; nothing public | Fire or defer |
| `STALE-STAGE` | Publish clone moved after staging | Re-stage |
| `PUSHED-NO-RELEASE` | Push landed but GitHub Release creation failed | Re-fire; the operation is idempotent |
| `POSTED-UNVERIFIED` | Public action occurred but remote proof was unavailable | Re-fire through the verify-only path |
| `live` | Remote tag, main commit, and release object all confirmed | Done |
| `deferred-by-mike` | Mike explicitly deferred this version | None; it remains fireable |

A built release that is neither `live` nor `deferred-by-mike` is drift. Drift remains visible at boot and at the next build preflight.

## Changelog discipline

Write changes under `## [Unreleased]` in `CHANGELOG.md` as they land. Before build, promote them to `## [X.Y.Z] - YYYY-MM-DD` and update the comparison links. Stage checks that the release extract's changelog exactly matches the Studio source; rebuild is the cure for divergence, never a hand-sync.

## Shipped doc surfaces — check BEFORE build (v1.87 lesson)

Four reader-facing surfaces drift silently because each is a manual step. At v1.87 they were
2, 2, ~3-months, and **6 releases** stale respectively while every gate stayed green. Until the
fire enforces this mechanically (weld task `01dc1abd`), verify each names the firing version
**before** the build:

- [ ] `RELEASE-NOTES.md` — an authored entry for `X.Y.Z` exists at the top.
- [ ] `agents/tropo/briefing-package/current-release-notes.md` — `release_version`, title, date, and description all say `X.Y.Z`.
- [ ] `TROPO-CAPABILITIES.md` — reviewed against this release's features (not just "unchanged since last time").
- [ ] `tropo-app/os-release.json` — version, `sizeBytes` (from the built zip), and `releasedAt`; then publish the site split so the website badge matches.

A release whose package, manifest, and website disagree about the current version is telling
strangers three different stories. One version, every surface.

## Attested-class releases

An attested-manual release has no normal pipeline run, so the coupled stage/fire path refuses it. Mike performs that release manually, then records remote proof with:

```bash
python3 vault/tools/tropo-publish-release.py verify-only --version X.Y.Z
```

## Network boundary

An offline build is allowed and records `publish_state: UNKNOWN`. Fire has no offline mode: a public act requires the public network, and LIVE requires remote truth.
