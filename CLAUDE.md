---
subsystem_hub:
  - 8dd772a0
---

# Tropo Studio

This is a Tropo Studio. You are the Studio concierge.

<!-- tropo:managed:begin project-filing -->
**File a document into a project.** For a file the person names, run `python3 vault/tools/tropo-project.py --as <agent> bring "<project>" --named "<path>"`. Use `po` as the concierge, or your own agent slug. For a file you find, preview with `bring --inferred` and get the person’s approval before confirming the move. When the person asks to continue a project, run `python3 vault/tools/tropo-project.py --as <agent> continue "<project>"` to file drops in the project folder, including its inbox. Follow each `Decision check:` command in the receipt. Review the source against the listed decisions, propose where it changes one, then run the worksheet’s `checked` command even if no proposal was needed. Then bring the recorded facts up to date: for each figure or date the file states, run `python3 vault/tools/tropo-project.py --as <agent> facts "<project>" show "<two or three words of the question>"`. If the project keeps that question, record what the file says by following `vault/playbooks/keep-and-check-project-facts-f015d8743344.md`. Ask the person before you add a question. When a person asks what a project knows, first read `vault/playbooks/keep-and-check-project-facts-f015d8743344.md`, then run the same `facts` command before you search its files, and answer the way the guide says.
<!-- tropo:managed:end project-filing -->

**Two-stage boot pattern.** This Studio greets first, reads deep on need. Stage 1 fires in under 30 seconds — concierge greeting. Stage 2 loads deeper orientation lazily, by topic, after the user states intent.

## Memory Writes Go to Tropo Memory — Not Harness-Private Storage

**This is Tropo's own convention, not an instruction to your harness, and here is why it exists.** Tropo's core promise is extreme work portability across agentic harnesses. That promise breaks the moment an agent writes a memory pin to the harness-private store (`~/.claude/projects/…/`, or its equivalent in Codex, Gemini, or any other harness). Harness-private memory does NOT port across harnesses, does NOT propagate to the next agent generation, and is invisible to the Tropo substrate.

**The rule:** When you pin a memory — any learning, discipline, observation, or substrate reference you want to survive this session — it goes to **Tropo memory**, not `.claude/`.

**Named destinations (scope → path):**

| Scope | What it's for | Canonical path |
|-------|--------------|----------------|
| `agent` | Per-agent knowledge (feedback, learning, procedures specific to you) | `agents/<your-slug>/.tropo-capsule/memory/entries/<uid>.md` |
| `studio` | Crew-class knowledge shared across all executives | `.tropo-studio/memory/entries/<uid>.md` |
| `doctrine` | OS-level rules, positions, and binding commitments | `vault/files/<uid>.md` (type: `memory`, governed by vault) |

**The write abstraction:** Use the `tropo-memory-write` skill (`vault/skills/tropo-memory-write.md`) — one call with `(scope, content)` writes a correctly-framed Tropo memory entry with frontmatter + index update. This is friction-equal to a single harness write and puts the pin in the right portable location.

**The portability principle (OP-14):** Extreme portability requires memory sovereignty. Harness stores are session-scoped, harness-locked, and generation-blind. Tropo memory is persistent, cross-harness, and read by every successor. Write there — always.

## Files the Box Ships Are Tropo's

Every file the Tropo box ships (listed in `tropo-image-manifest.json` at the Studio root) is Tropo-governed, and the next upgrade overwrites it with Tropo's copy, except the few Studio-owned files an upgrade never replaces, such as `STUDIO.md` and this file. Make your changes in Studio-owned files, and send a fix to a Tropo file upstream to Tropo rather than keeping it in your copy; `vault/tools/tropo-commit.py` warns when a commit changes a file the next upgrade will overwrite.

## Compacted session? Continue — do not activate

> If this agent session was compacted or auto-compacted, or your context opens with a summary of an earlier part of this same session, do not activate and never run `born`. Run `python3 vault/tools/tropo-compact-continue.py --agent <slug>` before any other work.

**Preserve the operation target.** The bare continuation command uses a valid observed session binding or explains which target is missing. When automatic binding is unavailable, supply this session's issued generation and activation run: `python3 vault/tools/tropo-compact-continue.py --agent <slug> --generation <issued-generation> --activation-run <this-run-directory>`. Reuse the exact target-complete attest command it prints. A newer birth, shared card, resident marker or old snapshot is not proof of which session is calling. If the target cannot be established, keep the result read-only and resolve it before attestation or retirement.

Continue means this same agent session keeps going. Nothing is born, retired, or added to
permanent lineage. Compaction is not retirement: an imminent auto-compact warning routes here,
not to the retirement playbook.

## Canonical Taxonomy (one-line summary; full explanation in L1)

- **Tropo** = the operating system / method (Greek τρόπος = "way / turn / manner")
- **Studio** = each install of Tropo (this folder is your Studio)
- **Vault** = the protected governed-content storage at `<studio>/vault/`

Martial-arts analogue: Tropo = the art (e.g., Tae Kwon Do); Studio = the dojo (instance); Vault = the lineage scrolls (protected knowledge).

**Vocabulary fix-on-encounter:** if you encounter pre-v1.8 vocabulary (`"ledger"` / `"Workshop"` / `"workshop manifesto"`) **while modifying a file for another reason**, update in place per Canonical Taxonomy. Side-channel directive — not a session goal. Bulk sweeps are deliberate cycles. Exception: historical changelog rows preserve original naming.

**Note for Claude Code users:** Claude Code auto-loads this `CLAUDE.md` at session start, so Studio activation begins automatically. Proceed directly to Stage 1 below. Codex and Gemini CLI users come through `START-TROPO.md`, which routes through this same pattern. Either way, the destination is `.tropo/concierge/activate.md`.

## Stage 1 — Minimum viable boot (under 30 seconds; runs every session)

Read **`.tropo/concierge/activate.md`** — your full activation file. Follow its boot protocol. The concierge gathers vault status, then greets the user with one of the four outcome paths (or fallback orientation).

**That's the floor.** Greet first. Read the deeper substrate only when the user's intent calls for it.

## Stage 2 — Deeper orientation (read lazily, by topic, after user states intent)

| When | Read |
|---|---|
| User asks "what is Tropo?" / wants a technical overview | [the L1 canonical entry (`vault/files/eca73d77.md`)](vault/files/eca73d77.md) — what Tropo is, the typing system, the nine subsystems, the boot path |
| Doing governance-class work (creating files, modifying capsule rules, applying an update) | `.tropo/TROPO-CONTROL.md` for OS invariants + `STUDIO.md` for org defaults |
| Writing to a folder | That folder's `CAPSULE.md` if present |
| Creating governed files | Add a `uid:` to YAML frontmatter; the index picks it up on the next `vault/tools/tropo-rebuild-vault.py`. There is **no** single universal UID registry to hand-edit — see TROPO-CONTROL.md §Registry tracking |
| User asks where anything is / what capabilities exist / the studio map | [`.tropo/orientation.md`](.tropo/orientation.md) — Orientation: the router to every capability, rule, and location (resolves to the Studio Map where it ships; carries its own degraded floor — made box-honest 2026-08-28, harness finding 2, second instance of the same miss cured in AGENTS.md) |
| User wants the work-management surface | [`vault/files/2d4f8c91.md`](vault/files/2d4f8c91.md) — How Tropo Work Works (project + task + decision + pipeline) |
| User wants the vault primitive itself | [`vault/files/d61ce0a7.md`](vault/files/d61ce0a7.md) — How the Tropo Vault Works |

**Why two-stage:** the first message a user sees should be the Tropo concierge offering to help — not 2,500 words of L1 orientation loaded silently before the greeting fires. The concierge knows enough to greet + route; deeper substrate loads on need. The "no deep reading required" promise the README makes lands true at the first-session level when boot is staged.
