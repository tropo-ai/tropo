---
uid: e615bfd4
layer: vault
tier: 2
owner: vault-admin
created_by: concierge
governed_by: e6c3f410
aligned_with: '99341618'
applies_to: all-agents
---

# Studio Boot Extension (Tier 2)

This is this Studio's inline Tier 2 extension, read at Step 0.2 of the activation playbook (`99341618`): it adds Studio-specific steps to the canonical's defaults and does not repeat them.

*Layer 2 of the three-tier boot config ([ADR-032](../vault/files/e6c3f410.md)): Tier 1 at [.tropo/boot-config.md](../.tropo/boot-config.md) (the OS floor), this file for the whole Studio, and Tier 3 for one agent's specifics. Owned by the human who runs this Studio, who may delegate it to an operations agent. It can add Studio-required steps; it cannot remove OS-required ones.*

---

## Group 1 — No Studio-Level Additions (default)

Identity verification is entirely OS-defined. Add your own identity checks here if your Studio has conventions beyond the OS floor.

---

## Group 2 Additions (Context Loading)

**Canonical Taxonomy — required read (Group 2, FIRST in this group):**
- [`.tropo-studio/CAPSULE.md`](CAPSULE.md) §Canonical Taxonomy — Tropo (the method) > Studio (the install) > Vault (the protected governed-content storage). Internalize it before any other Group 2 read.

Add further Studio-specific Group 2 reads below this line, if you have any. The canonical already reads your operating principles, mission brief, Studio memory and standing instructions: do not list them again.

---

## Group 3 Additions (Operational Grounding)

**BEFORE AN AGENT'S FIRST BOOT, REGISTER IT — the event drain refuses an unregistered agent, and Group 3 is a structural gate, so boot stops here.** Add a row for the agent under the top-level `agents:` map in `.tropo-studio/registries/agent-registry.yaml`; that file documents the exact shape at its head, and `vault/skills/tropo-create-executive-agent.md` is the full walkthrough. Verify with `python3 vault/tools/tropo-check-events.py --as <agent>`: a registered agent prints `✓ Inbox clear` on a fresh Studio.

*Why this line exists: a walk of a real shipped box found that the vendor's own agents cleared this drain while a customer's agent could not, registered versus not. The cure existed in the box and was routed from no boot document, so the one person who needed it could not find it.*

Add further Studio-specific Group 3 steps below this line, if you have any (a crew brief, a scheduled fleet).

---

## Groups 4 and 5 — No Studio-Level Additions (default)

Self-diagnostic and the startup signal's format are declared by each agent's own Tier 3 extension. Add Studio-wide steps here if you want every agent to take them.

---

## What this file is NOT

This is not a pointer: it declares no `canonical_substrate_uid`, so its own body is your Studio's Tier 2. Amend it to capture the patterns your crew develops.

**Do not delete this file.** A failed read of it stops activation before context loading (Step 0.2), and birth still stands. If you want no Studio-level additions, leave the groups above as they are.
