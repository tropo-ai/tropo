---
skill: tropo-memory-write
name: tropo-memory-write
type: how-to
purpose: Write a Tropo memory entry (agent/studio/doctrine scope) with correct frontmatter and index registration — friction-equal to a single harness write
when: Any time you want to pin a learning, discipline, observation, or substrate reference that should survive this session and port across harnesses
mode: inline
params:
  - scope
  - content
  - subtype
  - agent_slug
uid: 0b35633f
status: active
owner: talos
created: 2026-07-03
created_by: talos-t24
modified: 2026-09-28
modified_by: talos-t97
governed_by: a5b3c891
capsule_version: '1.5'
extraction_scope: ship
schema_version: 2
trigger_description: 'Reach for this whenever you want to pin a memory. One call with (scope, content) routes to the correct Tropo tier, authors valid memory.capsule frontmatter, appends the episodic log entry, and registers the file. Replaces the impulse to write to .claude/ or any harness-private store. Closes the authoring-friction gap that makes .claude/ the path of least resistance.'
subsystem_hub:
  - 99ed55fd
tags:
  - memory-sovereignty
  - memory-write
  - tropo-memory
  - extreme-portability
  - 8c015275
refs:
  - a5b3c891
  - 0b35633f
---

# tropo-memory-write — Write to Tropo Memory

Use this whenever you want to pin a memory. One call routes to the right Tropo tier with correct frontmatter. This is the structural alternative to writing to `.claude/` or any harness-private store.

**Why this exists:** Tropo's core promise is extreme work portability across agentic harnesses. Harness-private stores (`~/.claude/`, etc.) don't port, don't propagate to the next generation, and break that promise. This skill makes Tropo memory friction-equal to a harness write — so the right path is also the easy path. (OP-14; CLAUDE.md §Memory Writes; dev-spec 8c015275.)

---

## Parameters

| Param | Required | Values | Default |
|-------|----------|--------|---------|
| `scope` | yes | `agent` / `studio` / `doctrine` | — |
| `content` | yes | The memory body (markdown, plain prose) | — |
| `subtype` | no | `semantic` / `episodic` / `procedural` / `reference` / `feedback` | `semantic` |
| `agent_slug` | if scope=agent | e.g. `argus`, `talos`, `vela` | current agent |

---

## Scope → Path Mapping

| Scope | Path | Who reads it |
|-------|------|-------------|
| `agent` | `agents/<agent_slug>/.tropo-capsule/memory/entries/<uid>.md` | **Nothing, at boot — the entry file is durable storage, not a boot read.** Boot reads the curated surface, so step 5b is what makes this reach your successor |
| `studio` | `.tropo-studio/memory/entries/<uid>.md` | **Nothing, at boot — same as `agent`.** The boot read is `.tropo-studio/memory/memory-current.md`; step 5b is what puts the pin there |
| `doctrine` | `vault/files/<uid>.md` (type: `memory`) | Vault-level; any agent via grep |

---

## Steps

1. **Choose scope.** Ask: "Should only I (this agent) know this? → `agent`. Should the whole crew know? → `studio`. Is this a binding OS-level rule? → `doctrine`."

2. **Generate a UID.** Run `python3 vault/tools/tropo-mint-id.py` and paste what it prints: a collision-checked 12-hex composite carrying this Studio's mint prefix (e.g. `5028888a2741`). Never hand-generate one. *(Older entries carry the legacy 8-hex shape; both resolve.)*

3. **Determine the target path.** Create the `entries/` directory if it does not exist yet (genesis seeds it for companions minted at v1.96 or later; an agent minted earlier, or by hand, may not have it).
   - `agent`: `agents/<agent_slug>/.tropo-capsule/memory/entries/<uid>.md`
   - `studio`: `.tropo-studio/memory/entries/<uid>.md`
   - `doctrine`: `vault/files/<uid>.md`

4. **Write the entry file** with this frontmatter template:

   ```yaml
   ---
   uid: <uid>
   type: memory
   subtype: <semantic|episodic|procedural|reference|feedback>
   scope: <agent|studio|doctrine>
   context: "<one-line situating context — what we were doing when this surfaced; ≤120 chars>"
   created: <YYYY-MM-DD>
   state: active
   tags: []
   ---

   <content body — clear, direct, lead with the rule/fact>
   ```

5. **Append to the episodic log** (`agents/<agent_slug>/.tropo-capsule/memory/agent-memories.jsonl` for agent scope; `.tropo-studio/memory/agent-memories.jsonl` for studio scope). Append one JSONL line using the v1.5 envelope:

   ```json
   {"ts": "YYYY-MM-DD", "generation": "<T-or-G-or-V-N>", "kind": "<subtype>", "uid": "<uid>", "note": "<brief statement of the learning; lead with the rule>"}
   ```

   `kind` uses the same five values as `subtype`. The log is append-only forever: do **not** rewrite historical `date/generation/type/content/expires` rows or `event: fold-boundary` rows. Readers normalize those legacy dialects; new writes use only the envelope above.

5b. **Put one line where boot actually looks — this is the step that makes the pin survive the night.** Steps 4 and 5 write durable storage. **Neither is read at boot.** Append a single line to the carry-forward section of your boot-read memory surface — `agents/<agent_slug>/.tropo-capsule/memory/agent-memory.md` (`memory.md` once the Phase-2 rename lands; resolve via `vault/tools/lib/memory_surfaces.py`, never hardcode):

   ```
   - <YYYY-MM-DD> · [<uid>](entries/<uid>.md) · <subtype> · "<the rule, in one line>"
   ```

   **A pin is born as one line of at most 280 characters:** the rule, stated as an instruction, with at most one clause of why. The story, the quotes and the evidence live in the entry file the pin links to (the fold rule's concision rule 1, `f01543be8238` §3; C7 `f0151ea6799c`). A pin that needs a second line is two lessons or a story. Split it, or move the story into the entry.

   The date is not decoration. A companion's own surface tells it to "append a short **dated** line", and a successor reading an undated list cannot tell last night's learning from one a year old without opening every entry file — which is the digging this step exists to remove. Measured 2026-09-08: an undated line sent a day-2 reader into the entry file to answer "when", and it reported the memory as not-carried on those grounds.

   **The surface depends on the scope you chose in step 1:**

   | Scope | Boot-read surface to append to | Section heading in it |
   |-------|-------------------------------|----------------------|
   | `agent` | `agents/<agent_slug>/.tropo-capsule/memory/agent-memory.md` | `§Top-of-Mind` (executive) or `## What I have learned working here` (companion) |
   | `studio` | `.tropo-studio/memory/memory-current.md`, through `tropo-memory-tier.py add <uid>` (below), never a hand-appended line | `## Top-of-Mind (tier=current)` |
   | `doctrine` | none — governed entries are found by index and grep, not by a boot surface | — |

   Match whichever heading your file actually has; do not invent a third.

   **Studio scope: write the rule, then add the row; never append by hand** (Agent Lifecycle v4 slice 1b, `f015dcf61b39`). Studio memory's current tier is rendered by one renderer from each entry's `rule:` field. In step 4's entry, write `rule:` as one line of at most 280 characters in the shape `**<the situation that triggers it>** → <what to do>.`, or as a list of up to three such lines when the pin holds rules for different moments. Write each line as a YAML double-quoted string, `rule: "**…** → …"` (a `"` inside it is `\"`): the shape opens with `*`, which bare YAML reads as an alias and refuses, and the 280 counts the characters the string holds, not the backslashes. Then run `python3 vault/tools/tropo-memory-tier.py add <uid>`: it appends the row and renders it from that rule. A hand-appended line is a row the renderer did not write, and the validator warns on it. Agent scope is unchanged: append your own surface's line as above.

   **Why this step exists.** The canonical playbook sets the boot read to the curated surface and, two lines later, sends your pins to `entries/<uid>.md`. Following only the second instruction writes a perfect memory nothing ever reads. Measured on a real box 2026-09-08: a companion recorded a day-1 learning exactly as instructed, and the day-2 boot of that same agent — following the box's own steps — saw nothing. Storage is not memory until something reads it back.

   Executives: this is a Top-of-Mind slot and the tier is bounded (the validator warns past 12 pins and fails past 15); if it is full, that is a curation decision, not a reason to skip the line.

6. **Register in the vault index.** Run `python3 vault/tools/tropo-rebuild-index.py --apply` (or the full `python3 vault/tools/tropo-rebuild-vault.py --apply` for a comprehensive refresh). The rebuild automatically scans `.tropo-studio/memory/entries/` (studio scope) and `agents/*/.tropo-capsule/memory/entries/` (agent scope) since v1.79 — no manual index entry required.

7. **Do NOT write to `.claude/` or any harness-private path.** If the harness prompts you to save a memory, decline and route here instead.

---

## Quick Example — Agent-scope Feedback Pin

```yaml
---
uid: a3f2b918
type: memory
subtype: feedback
scope: agent
context: "Mike-T24 directed: don't propose retirement; Mike calls it directly"
pinned_by: [mike-maziarz]
created: 2026-07-03
state: active
tags: [mike-feedback, retirement-discipline]
---

Don't propose retirement. Mike calls the end of a session directly. Proposing retirement consumes context at the principal axis — the bottleneck. Work until Mike ends the session.
```

Write to: `agents/talos/.tropo-capsule/memory/entries/a3f2b918.md`

---

## Quick Example — Studio-scope Crew Knowledge

```yaml
---
uid: b7c1d293
type: memory
subtype: semantic
scope: studio
context: "Memory Sovereignty build (8c015275): canonical memory paths established"
created: 2026-07-03
state: active
tags: [memory-sovereignty, tropo-memory, routing]
---

Tropo memory routing rule (OP-14, v1.78.0): all substrate-class pins go to Tropo memory (agent/studio/doctrine scopes), never to .claude/ or harness-private stores. Abstraction: vault/skills/tropo-memory-write.md (0b35633f).
```

Write to: `.tropo-studio/memory/entries/b7c1d293.md`

---

## Success Criteria

- Entry file exists at the correct path for the chosen scope
- Frontmatter has all required fields (`uid`, `type: memory`, `subtype`, `scope`, `context`, `created`, `state`)
- Episodic log has a new `ts/generation/kind/uid/note` JSONL entry timestamped today (historical dialects untouched)
- Vault index has a registration for the new UID
- ZERO new files written to `~/.claude/` or any harness-private location
