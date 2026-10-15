# Releasing Tropo

*One commit in, one folder out, then one human publication decision. Nothing goes public until a human fires it; nothing claims LIVE until the remote confirms it; nothing stays silently unpublished.*

This procedure covers `tropo-release-folder.py`, which builds the release, and `tropo-publish-release.py`, which publishes it. It does not cover `tropo-publish.py`, the federation team-vault publisher.

**Every command printed here is checked by the test suite** (`test_releasing_doc_commands_parse.py`): each one is run with `--help` and must accept the flags shown. A printed command that fails when pasted is the same defect in a release doc as in a shipped box, so it is a test rather than a promise — an earlier version of this page carried the promise, and the commands under it went stale anyway.

---

## The order, and the one trap in it

**The release IS a commit.** `tropo-release-folder.py` reads that commit out of the object store and builds from it. It never reads a working tree, and **it never stamps a version** — it only checks that the commit already names the one the plan claims.

That single fact sets the order, and getting it wrong is the failure this section exists to prevent:

1. **Stamp the repo** — `.tropo/version.md`, the `CHANGELOG.md` section, the briefing notes.
2. **Commit that stamp.**
3. **Name THAT commit in the release plan** as `release_commit`, a full 40-hex sha. Not a short sha, not a branch, not `HEAD`.
4. **Push the plan**, so the commit the plan names is reachable by whatever builds it.
5. Then, and only then: **build → verify → stage → promote** (or `fire` directly after staging). `promote` performs the fire path; it is not followed by a second fire.

> **The trap:** the program never stamps, so the stamp must ALREADY be in the commit the plan names. Stamp after you name the commit and the box carries the old version while `version.md` in your tree carries the new one — and a zero-change rebuild cannot see the difference, because for it old and new are the same.

---

## The two commands

**Build the release folder:**

```bash
python3 vault/tools/tropo-release-folder.py --plan <plan-uid> --built-by <who>
```

It produces one folder holding the release — `tropo-os-vX.Y.Z.zip`, `packing-list.jsonl`, and `release-proof.json` — and prints `stops: N`. **`stops: 0` is the pass.** Any other number means it refused, and it names the check, the file and the cure on the way out.

Pass `--built-by` with a real label. It is a declared value, never guessed from the machine's user, so omitting it records `built_by: unrecorded`.

**Suite evidence is part of the build.** Once the proof is written, the same command runs the full test suite once for the release commit, in a fresh clone, and leaves `suite-evidence.json` and `suite-evidence.tar` beside the proof. It prints one `suites:` line. It is elapsed machine time (hours, for a large suite), not an extra step. The run compares against the accepted-failures list at `vault/tools/tests/accepted-failures.json`: a failure the list names reads as accepted, any other reads as new, and no flag is needed (the capture archives the list from the release commit and classifies against that copy). An intermediate rebuild can skip the run with `--no-suite-evidence --reason "<why>"`, and the reason is shown at the decision. An interrupted run is retried without a rebuild:

```bash
python3 vault/tools/tropo-release-folder.py --suite-evidence <path-to-folder>
```

**Verify a folder — including one you did not build:**

```bash
python3 vault/tools/tropo-release-folder.py --verify <path-to-folder> --repo <repo>
```

Verify re-exports the proof's own `release_commit`, re-runs every check against the zip on disk, and refuses a folder whose zip or packing list is not the one the proof was written for. It prints the folder's `suites:` line first; that line never changes verify's result.

*(`--last-shipped` builds the last shipped plan instead of a named one — that is the nightly lane's zero-change rebuild, not a step in this procedure.)*

---

## What the digests mean, exactly

The proof carries three, and they make **different promises**. Confusing them has cost real time, so they are spelled out:

| Field | The claim | Use it for |
|---|---|---|
| `content_sha256` | **The promise.** One commit yields one packing list. Comparable across runs, machines and days. | Proving two builds of one commit produced the same release. This is a valid acceptance criterion. |
| `zip_sha256` | **Recorded, not promised.** The same members through another zlib build may deflate to different bytes. | Fixity of one artifact — that this zip is the one this proof describes. |
| `packing_list_sha256` | Fixity of the list the proof was written for. | Detecting a folder whose parts were mixed from different builds. |

**Never make zip-digest equality across machines an acceptance criterion.** Two builds of one commit agree on `content_sha256` and need not agree on `zip_sha256`.

---

## Verify — before you fire

Verifying a build, especially one you did not produce:

1. **Rebuild the commit and compare `content_sha256`.** Same commit, same content digest.
2. **`--verify` the folder** against the repo. It re-runs every check on the zip as it sits on disk, and refuses a folder whose parts came from different builds.
3. **Watch a guard fire.** Confirm the program *refuses* on something it should refuse — a version the commit does not carry, a zip that does not match its proof — and that the refusal names a check, a file and a cure. A guard observed refusing is positive evidence it works; a guard never seen to refuse is an assumption.

**Read the proof's `checks` before you publish.** Every check records a verdict, and three of them are not `pass`:

- `blind` — the check ran and honestly reported that it cannot discriminate here. Fine to ship.
- `could-not-run` — the check never executed, because something about **this machine** was missing (the verdict's detail names what). The box may be perfectly good; this proof does not say so.
- anything else — the build would have stopped and written `release-stop.json` instead of a proof.

**A proof carrying any `could-not-run` is not shippable.** Rebuild on a machine that can run every check, then publish. `promote`, `stage` and `fire` refuse such a proof and name the check; `verify-only` does not, because it records what happened to a release that is already public.

---

## The human moment

There is one, and it is the typed confirmation at `fire`. The prompt defaults to **No**, piped input is refused, and the answer is recorded as `operator_confirmed` in the run journal alongside the version, the zip digest and the time.

Above that prompt, `fire` shows the same `suites:` line that `--verify` prints, for example `suites: COMPLETE vs v1.100.1 — 432 files, 381 green, 42 red (40 pre-existing, 1 new: <ids>, 1 unknown), 9 empty, 0 timeout, 12 skipped in 3 suites; probes ok; writes: 2 generated`. Skipped tests are counted on the line, so a skip never reads as clean, and `suite-evidence.json` lists each suite that skipped with the first reason it printed. A suite whose every test was skipped counts as empty, not green, and the state reads `INCOMPLETE` naming it. Counts come only from each test framework's own final summary line. When that state is anything but `COMPLETE`, or any failure is new or unknown, the same moment also asks `Reason to publish with this suite state:`. An empty answer is a No. The state, the counts and the reason are journaled with the yes. Failures that already failed in the named baseline are shown and need no reason. Nothing here refuses: the suites are information for the one decision, not a new gate.

Building, verifying and staging a release folder are machine steps that either pass or refuse with a named cure. The one human decision is the typed confirmation that `fire` asks; `promote` reaches the same prompt after its preflight. There is no separate upstream signoff.

## Stage — still private

```bash
python3 vault/tools/tropo-publish-release.py stage --version X.Y.Z
```

Stage synchronizes the release into the publish clone, preserves repository-community files, prints and validates every would-delete path, requires the extract and source `CHANGELOG.md` to match, commits and tags locally, disables the clone's push URL as a physical guard, and records the staged commit, tag and version. **Nothing is public after staging.**

## Promote, when the candidate is already green

```bash
python3 vault/tools/tropo-publish-release.py promote --version X.Y.Z
```

Run `stage` first. `promote` requires that private staged state and resolves the release FOLDER for that version. If that version was published but its administrative close was interrupted, `promote` closes from the existing receipt and stops there, without publishing again. If that version is already fully published, it warns and asks at a terminal whether to publish it again (the default is no, and with no terminal it stops); if an earlier publication of that version stopped partway, it warns, names the missing steps and goes on without that question. It then runs the fire preflight once. A red preflight ends the run: the fire confirmation is never asked and nothing is published, even when the re-publication question was answered yes. On a green preflight it fires: it reads the folder's `release-proof.json` as the one judgment, prints what it is about to publish (the folder, the zip's hash, the release commit, and how many checks the proof carries), and asks the fire confirmation.

**`promote` and `stage` take no `--activation-uid`.** The publisher's input contract is version → release folder → proof: it resolves no pipeline run and takes no activation. If you are working from an older note that passes one, the tool refuses and prints the current form.

## Fire — the publication decision

```bash
python3 vault/tools/tropo-publish-release.py fire --version X.Y.Z
```

Fire requires an interactive terminal confirmation whose default is **No**; piped input is refused. It reads the release folder — version, then folder, then proof — re-runs the outward gate, refuses a stale stage, then: pushes main and tags; creates the GitHub Release with the zip asset; uploads the Supabase zip and update manifest; and verifies the live remote tag, main commit and release object. Only complete remote proof earns `publish_state: live`.

## Defer — Mike's alternative gesture

```bash
python3 vault/tools/tropo-publish-release.py defer --version X.Y.Z --reason "..."
```

Same interactive discipline. It records who deferred, when, and why. A deferred release stays fireable later and produces no recurring boot warning.

---

## Named outcomes

| State | Meaning | Cure |
|---|---|---|
| `stops: 0` | The folder built and every check passed | Proceed to verify |
| `STAGED` | Committed and tagged locally; push disabled; nothing public | Promote or fire, or defer |
| `STALE-STAGE` | Publish clone moved after staging | Re-stage |
| `PUSHED-NO-RELEASE` | Push landed but GitHub Release creation failed | Re-fire; the operation is idempotent |
| `POSTED-UNVERIFIED` | Public action occurred but remote proof was unavailable | Re-fire through the verify-only path |
| `live` | Remote tag, main commit, and release object all confirmed | Done |
| `deferred-by-mike` | Mike explicitly deferred this version | None; it remains fireable |

A built release that is neither `live` nor `deferred-by-mike` is drift. Drift stays visible at boot and at the next build preflight.

## What the plan has to say, and what it does not

**Two fields.** `tropo-release-folder.py` reads `release_version` and `release_commit` from the plan and nothing else. A plan missing `release_commit` refuses, naming the field; a short sha refuses, because a ref is not an identity.

Everything else a release plan carries — its member list, its declared claims, its status — is bookkeeping for the people planning the release. It does not change what the program builds. One commit yields one set of bytes, so the plan cannot widen or narrow that; it can only name which commit.

**The gates the box is judged by** are the ones the preflight runs at the candidate boundary, and you can read the full registry without running anything:

```bash
python3 vault/tools/tropo-release-preflight.py --requirements --vault .
```

That is a reference catalogue built from the live gate registry, and **nothing on it has run**. What a given box actually passed is in its own `release-proof.json`, under `checks`.

## Changelog discipline

Write changes under `## [Unreleased]` in `CHANGELOG.md` as they land. Before you stamp the commit, promote them to `## [X.Y.Z] - YYYY-MM-DD` and update the comparison links — that promotion is part of step 1 above, so it lands in the commit the plan names. Stage checks that the extract's changelog exactly matches the Studio source; rebuild is the cure for divergence, never a hand-sync.

## Shipped doc surfaces — check BEFORE you stamp

Four reader-facing surfaces drift silently because each is a manual step. At v1.87 they were 2, 2, ~3-months and **6 releases** stale respectively while every gate stayed green. Until the fire enforces this mechanically (weld task `01dc1abd`), verify each names the firing version **before** the commit the plan will name:

- [ ] `RELEASE-NOTES.md` — an authored entry for `X.Y.Z` at the top.
- [ ] `agents/tropo/briefing-package/current-release-notes.md` — `release_version`, title, date and description all say `X.Y.Z`.
- [ ] `TROPO-CAPABILITIES.md` — reviewed against this release's features, not just "unchanged since last time".
- [ ] `tropo-app/os-release.json` — version, `sizeBytes` (from the built zip), `releasedAt`; then publish the site split (see **Publish the website** below) so the website badge matches.

A release whose package, manifest and website disagree about the current version is telling strangers three different stories. One version, every surface.

## Publish the website

The website is `tropo-app/`, split out of this repository and pushed to the public app repository. That is a separate act from the release above, and one command stands between the split and the push. Run it on the commit you mean to publish, and publish only if it does not refuse:

```bash
python3 vault/tools/tropo-publish-scope-gate.py --source-commit <commit-sha>
```

The page scans run inside that command. Nothing else calls them, so there is nothing to remember to run first. It pins `<commit-sha>` (never a floating HEAD), checks the split against the app-ship declaration and the docs snapshot, then builds that commit's `tropo-app/` as a production site (`npm ci` without the browser download the app's puppeteer would otherwise attempt, `next build`, `next start`), finds **every public route** of that build (the knowledge-base pages, every published article, the docs, the sitemap and a crawl of the site's own links), hands the whole list to the privacy scan and the voice scan, and stops the server. It takes a few minutes and needs Node, npm and the network. It is never run against a dev server: a dev server is not the build you would publish.

- **Private content on a public page refuses.** The refusal names the page and the match. Once pushed, a disclosure cannot be taken back, so a scan that could not run (the build failed, the server never came up, the scan printed nothing readable) is a refusal too, and so is a privacy scan that did not read every route it was handed, or a run that discovers no routes at all: a page the scan did not read cannot be called clean. Fix the page and run the command again.
- **Banned vocabulary warns.** One loud line per page, with the matches, printed above the verdict. The result stays clean and the decision to publish is yours, with the warning in front of you. The pages the voice scan exempts on purpose (today the changelog, which quotes past releases in their own words) are declared in `tropo-app/tests/cases/PR2-voice-quality.ts` and nowhere else; the command reads that list from the scan.

Exit 0 means the split and the pages passed (read any warnings above it). Exit 2 means a refusal, and exit 3 means the app-ship declaration or the pin is missing. Do not publish on either.

## Attested-class releases

An attested-manual release has no normal pipeline run, so the coupled stage/fire path refuses it. Mike performs that release manually, then records remote proof with:

```bash
python3 vault/tools/tropo-publish-release.py verify-only --version X.Y.Z
```

## Network boundary

An offline build is allowed. Fire has no offline mode: a public act requires the public network, and LIVE requires remote truth.
