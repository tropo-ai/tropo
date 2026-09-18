---
uid: f6a967fd
type: release
agent: tropo
title: Tropo Release Notes — v1.99.0
description: Current Tropo release notes for delivery through the release-liaison role. v1.99.0 makes every release one folder built by one command from one commit, with a proof you can re-check, with the carried limitations stated below.
release_version: v1.99.0
release_date: '2026-09-18'
last_delivered_version: null
audience: Studio user (whoever opened this Studio)
read_first_at: Group 2 boot (release-state awareness check)
delivered_at: Pattern 1 returning user OR Pattern 3 scheduled summary; suppressed if last_delivered_version matches
created: '2026-05-10'
created_by: argus-a55
modified: '2026-09-18'
modified_by: metis-g136
schema_version: 2
extraction_scope: ship
governance_class: kernel-managed
governed_by: 222873b9
member_of:
  - 03ccd072
tags:
  - tropo-release-notes
  - v1.99.0
  - kernel-managed
  - release-liaison-content
  - refreshed-each-release
subsystem_hub:
  - 99ed55fd
---

# Tropo-OS v1.99.0

A release about how Tropo is shipped, and it changes what you can check for yourself: every release is now one folder, built by one command from one commit, that carries its own proof.

- **Same commit, same bytes.** Build the same version twice, on different days, and you get an identical package. The time it was built is recorded in a proof file beside the package, not inside it.
- **The package proves itself.** Each release folder holds the zip, a packing list naming every file and its fingerprint, and `release-proof.json`, the record of every check that passed. `tropo-release-folder.py --verify` re-runs those checks on the zip as it sits on disk.
- **A check that could not run is said out loud.** If a machine lacks something a check needs, the proof records `could-not-run` rather than a pass, and such a proof cannot be published.
- **Your update notice reads the releases themselves,** not the state of one machine's index.

See the included CHANGELOG.md for the full change list.

## Carried limitations

- **The nightly rebuild's scheduled evidence.** The rebuild of the previous release was proven on demand in continuous integration before this release; its first scheduled nightly run happens after publication. The founder ruled this does not hold the release.
- **The rebuild cannot yet compare against a shipped proof.** v1.99.0 is the first release that ships with one. From the next release on, the nightly rebuild compares its fingerprint against it.
- **Carried from v1.98, unchanged:** the full three-agent rehearsal and the later-calendar return have not been re-run; some Studio Map subsystem pages still describe earlier releases (read Architecture Review v5 in `docs/architecture-review-v5/` for the current account).

These notes describe v1.99 functionality and the limits carried into it. The final package identity and public status come from the release receipt.

*Kernel-managed release-liaison content. For the installed version, read `.tropo/version.md`.*
