---
uid: f6a967fd
type: release
agent: tropo
title: Tropo Release Notes — v1.98.0
description: Current Tropo release notes for delivery through the release-liaison role. v1.98.0 fixes the shipped Vault write instructions a first-time user follows, refuses to seal a box carrying the previous release's notes, and restores release verification, with the carried limitations stated below.
release_version: v1.98.0
release_date: '2026-09-14'
last_delivered_version: null
audience: Studio user (whoever opened this Studio)
read_first_at: Group 2 boot (release-state awareness check)
delivered_at: Pattern 1 returning user OR Pattern 3 scheduled summary; suppressed if last_delivered_version matches
created: '2026-05-10'
created_by: argus-a55
modified: '2026-09-14'
modified_by: metis-g133
schema_version: 2
extraction_scope: ship
governance_class: kernel-managed
governed_by: 222873b9
member_of:
  - 03ccd072
tags:
  - tropo-release-notes
  - v1.98.0
  - kernel-managed
  - release-liaison-content
  - refreshed-each-release
subsystem_hub:
  - 99ed55fd
---

# Tropo-OS v1.98.0

A small, deliberate release. Three fixes, one of which you would have met in your first ten minutes.

- **The Vault write instructions now send you only to files your box contains.** In v1.97 the shipped guide made reading a design document mandatory before your first write, and that document was never in the box — so the first thing a new Studio asked of you could not be done. The guide now points at *How the Tropo Vault Works*, which ships, and its broken capsule link and uid are corrected.
- **A box whose release notes name the wrong version can no longer be sealed.** The fast build path never stamped this file and never looked at it, so v1.97's package was assembled carrying v1.96's notes, and only the publisher caught it — after publication had begun. Both build paths now ask the same question before sealing, and refuse in seconds if the answer is wrong.
- **Release verification can reach green again.** A published event recorded in August declared no version, and the completion gate counted it against every later release — so no release could be verified complete, including v1.97, which was live the whole time. Attribution now reads the release tag the event itself declares.

See the included CHANGELOG.md for the full change list.

## Carried limitations — what v1.97 said would come in v1.98, and what actually did

v1.97's notes named four corrections as planned for this release. **One landed. Three are carried, and are named here rather than quietly dropped:**

- **Landed — the write-guide references.** The first-use failure v1.97 disclosed is fixed, and verified on this box by an uncoached reader.
- **Carried — the full three-agent rehearsal.** The retirement-stage verifier defect that failed it *is* fixed in this release, but the complete rehearsal has not been re-run. No first-run qualification is claimed, and the earlier failure stands as history.
- **Carried — the later-calendar return.** Still untested. A same-day return is not a calendar-return test, and calling it one would be exactly the substitution these notes exist to prevent.
- **Carried — the Studio Map's nine subsystem pages with older prose.** The subsystem list is current; some linked pages still describe much earlier releases. For the current account, read Architecture Review v5 in `docs/architecture-review-v5/`.

## Accepted limitations

- **The human instruments were excused for this release by the founder's explicit judgement**, recorded in the release plan. The machine checks ran, each fix carries a negative control that was run and observed to fail when its mechanism was removed, and a stranger read of the changed write instructions ran. The broader stranger walk did not. That is a deliberate, recorded choice for a three-fix release, not a silent omission.
- **The portable candidate has no Studio registry to census.** The registry-row check records an internal skip; this is not a verified registry census. Unchanged from v1.97.

These notes describe v1.98 functionality and the limits carried into it. The final package identity and public status come from the release receipt.

*Kernel-managed release-liaison content. For the installed version, read `.tropo/version.md`.*
