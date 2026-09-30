---
uid: toolbelt
name: toolbelt
type: catalog
kind: belt
generated_at: 2026-09-30
generated_by: generate-capability-catalogs.py
extraction_scope: ship
---

# Tropo Toolbelt

*23 core tools. Derived from `belt: true` frontmatter — do not hand-edit.*

---

### loop-activate
Activation gate for governed loops (v1.71 S1).

```
python3 vault/tools/2e5c81d3.py
```

### write-activation-entry
Open/close agent activation entries (boot and retirement).

```
python3 vault/tools/40b2f455.py {open|close|update}
```
*Example:* `python3 vault/tools/40b2f455.py open --agent talos --generation T18 ...`

### archive()
Flip entry state active↔archived with provenance and event.

```
python3 vault/tools/tropo-archive.py <uid> --reason <reason>
```
*Example:* `python3 vault/tools/tropo-archive.py 8f6ea459 --reason \"superseded\"`

### tropo-capture
Reach for this whenever a command's output or exit code matters: a test suite, a sweep, a census, a build, anything slow or long.

```
python3 vault/tools/tropo-capture.py [--label NAME] -- COMMAND [ARG...]
```
*Example:* `python3 vault/tools/tropo-capture.py --label sweep -- python3 -m pytest -q vault/tools/tests`

### check-events
Drain your event log (directed + broadcasts; cannot miss a reply_required).

```
python3 vault/tools/tropo-check-events.py --as <name>
```
*Example:* `python3 vault/tools/tropo-check-events.py --as talos`

### check-identifiers
Run before writing an identifier into a commit message, a spec, or a governed record — and over a range of commits to audit what has already been claimed.

```
python3 vault/tools/tropo-check-identifiers.py
```
*Example:* `python3 vault/tools/tropo-check-identifiers.py --commits 20`

### compact-continue
Reach for this the moment a session was compacted or an agent cannot remember completing boot.

```
python3 vault/tools/tropo-compact-continue.py --agent <slug>
```
*Example:* `python3 vault/tools/tropo-compact-continue.py --agent talos`

### tropo-disposition
Dispose of stale backlog items safely: archives referenced items, recycles unreferenced ones, surfaces judgment cases for review.

```
python3 vault/tools/tropo-disposition.py --owner <owner>
```
*Example:* `python3 vault/tools/tropo-disposition.py --owner argus --apply`

### emit-event
Emit a CloudEvent (message/broadcast/completion).

```
python3 vault/tools/tropo-emit-event.py --as <name> ...
```
*Example:* `python3 vault/tools/tropo-emit-event.py --type tropo.message.sent --as talos --lifecycle ephemeral --subject <party_uid> --data '{\"body\": \"...\"}'`

### generate-mint-registry
Regenerate the typed mint registry after capsule or companion-template changes.

```
python3 vault/tools/tropo-generate-mint-registry.py
```
*Example:* `python3 vault/tools/tropo-generate-mint-registry.py --check`

### tropo-genesis-companions
Materialize Cal and Darin locally from identity-free shipped templates.

```
python3 vault/tools/tropo-genesis-companions.py --studio . (--po | --accept cal|darin|cal,darin)
```

### mint-id
Mint a bare collision-checked identifier, list human typed bindings, or atomically birth a registry-bound human artifact.

```
python3 vault/tools/tropo-mint-id.py
```
*Example:* `python3 vault/tools/tropo-mint-id.py --count 5 --kind file`

### precompact-snapshot
Called by the PreCompact hook wired in .claude/settings.json, once per compaction, for both manual (/compact, /clear) and automatic (context-limit) triggers ....

```
python3 vault/tools/tropo-precompact-snapshot.py
```
*Example:* `python3 vault/tools/tropo-precompact-snapshot.py --agent talos --trigger auto`

### preflight
First command on any new machine, and the first thing to run when a tool dies on an import.

```
python3 vault/tools/tropo-preflight.py
```
*Example:* `python3 vault/tools/tropo-preflight.py --json`

### query-events
Query historical event log with advanced filtering.

```
python3 vault/tools/tropo-query-events.py
```
*Example:* `python3 vault/tools/tropo-query-events.py --type tropo.broadcast.crew`

### rebuild-vault
Comprehensive substrate refresh (index + nav + boards + brief).

```
python3 vault/tools/tropo-rebuild-vault.py
```
*Example:* `python3 vault/tools/tropo-rebuild-vault.py --only 3031ffa3`

### tropo-recycle
Soft-delete governed entries (mv to recycle/).

```
python3 vault/tools/tropo-recycle.py <uid>
```
*Example:* `python3 vault/tools/tropo-recycle.py 8f6ea459 --reason \"superseded\"`

### roadmap
Reach for this whenever work needs to be placed, moved, resized or taken off a release.

```
python3 vault/tools/tropo-roadmap.py {add|move|set|remove|horizon|show|board} [--as ACTOR] [--no-render]
```

### scan-import-state.py
Boot-time shallow scanner for orphan/anomaly detection.

```
python3 vault/tools/tropo-scan-import-state.py --output-dir <dir>
```
*Example:* `python3 vault/tools/tropo-scan-import-state.py --output-dir agents/talos/...`

### smoke
Run after any retirement, after any commit that touches vault/tools/, and any time the studio feels wrong but the validator says it is fine.

```
python3 vault/tools/tropo-smoke.py
```
*Example:* `python3 vault/tools/tropo-smoke.py --only index --json`

### tropo-test
Single-gesture green/yellow/red substrate health verdict.

```
python3 vault/tools/tropo-test.py
```
*Example:* `python3 vault/tools/tropo-test.py --quick`

### tropo-validate
Comprehensive read-only audit of vault structural health.

```
python3 vault/tools/tropo-validate.py
```
*Example:* `python3 vault/tools/tropo-validate.py --vault-path .`

### vault-search
The lookup verb.

```
python3 vault/tools/tropo-vault-search.py \"<query>\"
```
*Example:* `python3 vault/tools/tropo-vault-search.py \"argus soul\"`

---

*Anything not here? → `python3 vault/tools/tropo-vault-search.py <query>`*

*Tropo Toolbelt | 2026-09-30 | v1.15 substrate*
