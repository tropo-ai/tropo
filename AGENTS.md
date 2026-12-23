---
spec_version: 2
tier: os
maintained_by: tropo
# tropo_version field removed v1.43.0 Stream G per V47 walk P1 finding:
# folder-tier AGENTS.md governance is not bound to a specific OS version
# (it inherits OS version from runtime context). Hardcoded version field
# was a recurring drift class. Removed for substrate-honesty.
---
## Compacted session? Continue — do not activate

> If this agent session was compacted or auto-compacted, or your context opens with a summary of an earlier part of this same session, do not activate and never run `born`. Run `python3 vault/tools/tropo-compact-continue.py --agent <slug>` before any other work.

**Preserve the operation target.** The bare continuation command uses a valid observed session binding or explains which target is missing. When automatic binding is unavailable, supply this session's issued generation and activation run: `python3 vault/tools/tropo-compact-continue.py --agent <slug> --generation <issued-generation> --activation-run <this-run-directory>`. Reuse the exact target-complete attest command it prints. A newer birth, shared card, resident marker or old snapshot is not proof of which session is calling. If the target cannot be established, keep the result read-only and resolve it before attestation or retirement.

Continue means this same agent session keeps going. Nothing is born, retired, or added to
permanent lineage. Compaction is not retirement: an imminent auto-compact warning routes here,
not to the retirement playbook.


# Tropo-OS Governed Folder

This folder is part of a Tropo Studio. Before operating, read these files in order:

0. **`.tropo/orientation.md`** -- Orientation: the router to every capability, rule, and location *(resolves to the Studio Map where it ships; carries its own degraded floor otherwise -- pointer made box-honest 2026-08-28 after the harness caught the dead docs/ reference, Mike-ruled fix-and-rebuild)*
1. **`.tropo/TROPO-CONTROL.md`** -- OS rules, identity checkpoint, invariants
2. **`STUDIO.md`** (vault root) -- Organization defaults and constraints
3. **`CAPSULE.md`** (this folder) -- Folder purpose and operating logic

CAPSULE.md may override STUDIO.md defaults. It may not override STUDIO.md
constraints or TROPO-CONTROL.md invariants.

**New to this vault?** If no specific agent file was provided to you, read `.tropo/concierge/activate.md` — it is your guide for the first session.

<!-- tropo:managed:begin project-filing -->
**File a document into a project.** For a file the person names, run `python3 vault/tools/tropo-project.py --as <agent> bring "<project>" --named "<path>"`. Use `po` as the concierge, or your own agent slug. For a file you find, preview with `bring --inferred` and get the person’s approval before confirming the move. When the person asks to continue a project, run `python3 vault/tools/tropo-project.py --as <agent> continue "<project>"` to file drops in the project folder, including its inbox. Follow each `Decision check:` command in the receipt. Review the source against the listed decisions, propose where it changes one, then run the worksheet’s `checked` command even if no proposal was needed. Then bring the recorded facts up to date: for each figure or date the file states, run `python3 vault/tools/tropo-project.py --as <agent> facts "<project>" show "<two or three words of the question>"`. If the project keeps that question, record what the file says by following `vault/playbooks/keep-and-check-project-facts-f015d8743344.md`. Ask the person before you add a question. When a person asks what a project knows, first read `vault/playbooks/keep-and-check-project-facts-f015d8743344.md`, then run the same `facts` command before you search its files, and answer the way the guide says.
<!-- tropo:managed:end project-filing -->

Do not modify this file. It is maintained by Tropo through the update pipeline.
