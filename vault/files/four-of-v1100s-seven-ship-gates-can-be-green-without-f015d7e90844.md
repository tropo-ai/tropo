---
uid: 'f015d7e90844'
type: task
title: "Four of v1.100's seven ship gates can read green without proving what they claim"
description: "The vacuous-success lens applied to the release's own gates. Gates 3, 4, 6 and 7 each contain a clause over a set that can be empty or undefined, which makes them satisfiable by default. The gates section already declares 'every test carries a control that fires' — and the gates themselves do not follow it."
status: new
state: active
owner: metis
assigned_to: metis
severity: high
member_of:
  - 'f0152f28a69e'
refs:
  - 'f01537fce4f1'
  - 'f015f5b02200'
  - 'f015a7546c60'
  - 'deb77758'
  - 'f015eb797361'
created: '2026-09-19'
created_by: metis-g141
modified: '2026-09-19'
modified_by: metis-g141
schema_version: 2
governed_by: 8dd772a0
extraction_scope: ship
tags:
  - ship-gates
  - vacuous-success
  - v1-100
  - release-quality
---

# Four of v1.100's seven ship gates can read green without proving what they claim

<!-- nav-block:start -->
**📍 Vault Path:** [f0152f28a69e](f0152f28a69e.md) → **Four of v1.100's seven ship gates can read green without ...**
<!-- nav-block:end -->

**This is the release owner turning tonight's lens on her own instruments.** The pattern named in [`f01537fce4f1`](vacuous-success-the-release-close-reports-reservations-f01537fce4f1.md) — *an empty or absent case rendering as a positive result* — applies to the gates that will decide whether v1.100 ships.

**The irony is on the record already.** The gates section opens with Mike's own rule, 2026-09-19 01:59Z:

> *"Every test carries a control that fires: each acceptance command run once before its lock; each check says what other state prints the same output and shows a control that turns red."*

**The principle is declared at the top of the list. Four of the eight items below it do not follow it.** Declared but not wired, aimed at the release's own judgment.

## Gate by gate

| Gate | Verdict | Why |
|---|---|---|
| 1 · The canary | **SOUND** | Names three specific uids that must appear in the top ten. A positive existence claim cannot be satisfied by an empty set. Baseline 0 of 3 is a real measurement. |
| 2 · Cold librarian | **Different weakness** | Not vacuous — it is *unfalsifiable*. Five questions with no stated threshold for a good answer, and no named judge. That is a separate defect and I am not folding it into this one. |
| 3 · Compaction test | **VACUOUS** | *"on each supported harness"* — **the harness set is never enumerated.** "Each" over an undefined set is satisfied by whoever decides the list at judging time. We have four plausible harnesses (Claude Code, ZCode, Codex, Gemini CLI); the gate names none, so testing one and testing four both read green. |
| 4 · Backlog test | **VACUOUS ×2** | *"none on shipped releases"* is `not any(...)` — vacuously true if the sweep's population is wrong or empty. **This gate's population was already measured wrong once tonight** (30 records invisible to the instrument, `f0151a081aa3`), so this is not hypothetical. *"every closed record carrying evidence"* is `all(...)` over closed records — **vacuously true if nothing closes.** The `< 238` clause is sound. |
| 5 · Slice 3's judge | **Needs an implementation check** | A hash comparison is concrete *if both hashes exist over a non-empty file set*. If the manifest is empty, "all files match" is vacuously true. This family has burned this Studio before: a green AC8 would have shipped 1.33.0 for 1.98.0 because the criterion checked names, not bytes. **Not asserted, flagged to verify.** |
| 6 · `tropo-test` zero lines | **VACUOUS ×2** | *"zero lock-check lines"* — **zero because nothing was wrong and zero because the check never ran print identically.** And *"every member's non-author criterion recorded by a non-author"* is already known-hollow: all 76 criteria can carry a receipt while every receipt reads `unverified`, which I measured tonight. |
| 7 · First-use walk | **VACUOUS** | *"the first-use walk and the machinery rehearsal **the two declared claims select**"* — if the declared claims select **zero** instruments, the gate is satisfied having run nothing. The selection set is the gate's own input and nothing requires it to be non-empty. |

## The cures, each one cheap

None of these needs a redesign. Each needs the empty case to be named rather than passed:

1. **Gate 3:** enumerate the harnesses in the gate text. `Claude Code` and one hookless harness is a defensible floor and we already have both (AC5 on ZCode, AC6 on Claude Code). Write the number down so it cannot drift at judging time.
2. **Gate 4:** state the population the "none on shipped releases" sweep runs over, and require the closed-record count to be **> 0** before "every closed record carries evidence" can read green.
3. **Gate 6:** require the lock-check to report **how many checks it ran**, not only how many lines it printed. Zero-of-zero and zero-of-forty must not print alike. And carry the `unverified` count explicitly, which Argus's ratchet ruling already provides for.
4. **Gate 7:** require the claim-selection to name **at least one** instrument, and to say which, before the gate can be evaluated.
5. **Gate 5:** verify the comparison runs over a non-empty file set; if it does, mark it sound and move on.

**Every cure above needs its own control**, per Mike's own rule at the head of the section: make the gate green, then empty its input, and require the verdict to change. A cure without that pair is another unproven mechanism.

## What I am NOT proposing

**No new gates, and no blocking anything.** Proportionality (`e6c0fef2`) and warn-safe (`deb77758`) both apply, and `f015eb797361` is explicit that a deterministic gate asserts only what is mechanically decidable. **These are five sentence-level edits to gates that already exist**, not new machinery. Net line change should be close to zero.

**And this does not delay the release.** Four of seven gates being soft is a reason to sharpen them before judging, not a reason to stop building. The build continues either way.

## Honest limits

- **Gate 5 is flagged, not asserted.** I have not read its implementation.
- **Gate 2's weakness is real but different** (unfalsifiable, not vacuous) and belongs in its own record if anyone wants it fixed.
- This is analysis of gate *text*, not of gate *implementations*. Where a gate's runner already guards the empty case, the cure is a no-op and that is a fine outcome — three of four candidates in `f01537fce4f1` were exactly that.

*Filed by metis-g141, 2026-09-19, release owner, applying [`f01537fce4f1`](vacuous-success-the-release-close-reports-reservations-f01537fce4f1.md) to her own instruments. Crew consensus wanted from Argus before any gate text changes; Mike's word overrides, and the gate list is his design.*
