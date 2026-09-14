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

> If this agent session was compacted or auto-compacted, or you no longer remember completing boot, do not activate and never run `born`. Run `python3 vault/tools/tropo-compact-continue.py --agent <slug>` before any other work.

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

Do not modify this file. It is maintained by Tropo through the update pipeline.
