---
uid: 72ef5ffe
name: events
title: events — Canonical Event Log Primitive
type: capsule-definition
extends: core
version: '1.16'
supersedes_version: '1.15'
v1_16_amendment_note: 'v1.15 → v1.16 bounded ADDITIVE amendment authored 2026-09-29 by talos-t100 under task f0158ee57013 (option 2, built on Mike''s word the same day, "You can build 0158ee57013 option 2 now"; design ruled by Argus A204, evt_b51c083be28ac6fe_00001841). No dev-spec covers this capsule, so the lock-break is Mike''s own word in session, 2026-09-29, verbatim: "yes to the 11th key". Adds one data key to tropo.task.closed, implied_moves (the task-machine move ids a done close from new or accepted executed on the way; [] when none), making ten keys eleven, the additive change this section already allowed. No type registered or removed, no envelope field changed, no existing key changed, no schema version moved. Readers checked: C3 (tropo-compact-continue.py) reads the type by name and its text; C5 reads no close event. Mint registry regenerated in the same commit.'
v1_15_amendment_note: 'v1.14 → v1.15 bounded ADDITIVE amendment authored 2026-09-25 for Argus A195 under locked dev-spec f0159d2e3913 (tool-call log; activation f0157e380759), whose lock IS the amendment authority per the same composition law used at v1.8 through v1.14, on Mike''s restated goal of 25 September 2026 (task f015dfc9903d) and his word "okay, continue with the release". Adds Rule 16, the tool-call log, as a second NON-authoritative telemetry lane: the explicit amendment Rule 15 requires for success outcomes and universal rollout, applying to that lane only. Rule 15''s text and its typed refused/failed lane are unchanged; no event type registered, no envelope field changed, no schema version moved.'
v1_14_amendment_note: 'v1.13 → v1.14 bounded ADDITIVE amendment authored 2026-09-05 by Argus A171 under the Mike-locked v1.95 Spine A dev-spec f015de6b3a18 (AC5, activation f015f46210c0) and Mike''s own ruling the same day, recorded on plan f015ba71c711 as Blocking Decision 8 -- Metis put one question (this capsule is not in Spine A''s committed_substrate; amend it, or hold and let Po offer without emitting); Mike verbatim: "Q1 of 1, go with option 1." Registers tropo.concierge.companion_offer_made and tropo.concierge.companion_offer_declined and NOTHING ELSE -- no type removed, no envelope field changed, no schema version moved. Added to both REGISTERED_TYPES surfaces (vault/tools/tropo-emit-event.py + .tropo/scripts/lib/event_validators.py) in the same gesture, mint registry regenerated (capsule sha), Metis verifies non-author by emitting both in strict mode from a scratch vault. WHY: AC5 makes the companion offer and its decline REAL -- a record on the bus rather than a line of prose -- and the emitter refuses an unregistered type in strict mode, so Po could not write them until this row existed.'
v1_13_amendment_note: 'v1.12 → v1.13 bounded ADDITIVE amendment authored 2026-08-23 by Argus A155 under Mike-locked dev-spec 3fb41c99 (v1.91 S2), whose lock IS the lock-break authority per the same composition law used at v1.8/v1.9/v1.10/v1.11/v1.12; Mike''s word given in session 2026-08-23, verbatim: "Yes, talos can add it." Registers tropo.release.scope_locked and NOTHING ELSE — no type removed, no envelope field changed, no schema version moved. Added to both REGISTERED_TYPES surfaces (vault/tools/tropo-emit-event.py + .tropo/scripts/lib/event_validators.py) in the same gesture. WHY: S2 declares scope_locked as one of four release events requiring exactly one writer; argus-a155 ruled its honest emit point is the studio bus rather than the pipeline run journal (the run journal at lock time is a bootstrap contract surface, and the studio already models scope-lock as a principal INPUT to the run — release_metrics.py:55, tropo-release.py:329 --scope-locked-at). talos-t49 then proved by running the real subprocess in an isolated temp studio that the emission is REFUSED at runtime while the type is unregistered — a gap the AC1 emit-site detector cannot see, because a source-pattern check proves the code SHAPE and not that it runs. A declared event that cannot be emitted is S2 AC2''s own defect class; registering it completes the spec rather than extending it. This capsule is already inside 3fb41c99''s committed_substrate, so the lock always contemplated this file.'
v1_12_amendment_note: 'v1.11 → v1.12 bounded ADDITIVE amendment authored 2026-08-23 by Argus A154 under Mike-locked dev-spec 29506520 (v1.91 S4), whose lock IS the lock-break authority per the same composition law used at v1.8/v1.9/v1.10/v1.11; Mike''s word given in session 2026-08-23. Adds `retirement` to the declared values of data.category on tropo.broadcast.crew, and NOTHING ELSE — no value removed, no envelope field changed, no event schema version moved. WHY: two governing documents required different values for one field and neither was enforced. Playbook e2c7d185 §Required Practice step 8 mandates `category: retirement` on the retirement notice; this capsule''s enum did not contain it; tropo-lineage.py emits `crew-state` from a payload shared by births and retirements, so the tool satisfied the capsule and broke the playbook. Measured on the live bus 2026-08-23: 82 of 310 crew broadcasts (26%) carried a category this capsule does not declare, `retirement` the largest at 47. The reconciliation ruled in 29506520: the capsule wins on SHAPE, the playbook wins on VALUE, so the enum gains the value rather than the playbook losing it. THIS AMENDMENT IS STEP 1 OF 3 AND AUTHORISES NOTHING FURTHER: enforcement at emit is step 2, freezing the 82 undeclared historicals under a dated cohort is step 3. Enforcing before reconciling would have refused the value the playbook mandates and rejected 47 events of established practice.'
v1_10_amendment_note: 'v1.9 → v1.10 bounded one-type lock-break authored 2026-07-23 by Talos under Mike-approved locked dev-spec 8078657b (activation 95355ef7; approval verbatim: "I approve the bounded events"). Registers only tropo.distill.usage.recorded. Its top-level segment is mandatory, internally attested from the exact ranked chunk partition, and viewer-filtered; segment remains forbidden on every pre-v1.10 type. CLI usage emission is forbidden. No model/provider/spend/pricing/metering/consent/egress/learning event or behavior is authorized.'
v1_11_amendment_note: 'v1.10 → v1.11 bounded amendment authored 2026-08-20 by Talos T47 under Mike-locked dev-spec 3f38521a (activation 4ea1b155). Declares the non-authoritative tool-telemetry record class: refused/failed outcomes only, one generated schema registry, most-restrictive derived segment, recursion-impossible enqueue-only producer, sealed local telemetry-only shards with bounded retention. Telemetry is a distinct durability lane, never canonical events; the release journal remains authority. Extending outcomes, instruments, or argument fingerprints requires a new explicit capsule amendment.'
v1_9_amendment_note: 'v1.8 → v1.9 amendment authored 2026-07-15 by Argus A132 under Mike-approved Event Ledger Distributed Identity dev-spec f15a9b85 (activation 57470c10). Identity/order split: event_uid becomes immutable CloudEvents identity; writer_instance_uid + stream_uid + local_seq identify one per-writer append stream; causationid joins correlationid; display_seq is a disposable projection. New canonical writes target vault/events/streams/<writer>.jsonl after cutover; the existing numeric global log is preserved byte-for-byte as legacy epoch 1 and dual-read during migration. Capsule remains locked; the dev-spec lock is the amendment authority.'
v1_8_amendment_note: 'v1.7 → v1.8 amendment 2026-07-13 by talos-t29 per Mike-locked Release Coupling dev-spec fbe50871 (activation 807144d1). This spec''s lock IS the lock-break authority (per composition law 3 in the spec body). Registers tropo.release.published — emitted by tropo-publish-release.py --fire on full green (tag + main sha + release object all verified live); never on a partial/unverified outcome. Added to both REGISTERED_TYPES surfaces (.tropo/scripts/lib/event_validators.py + vault/tools/tropo-emit-event.py) in the same gesture. Additive; no schema change to the event envelope itself.'
v1_7_amendment_note: 'v1.6 → v1.7 amendment 2026-06-13 by Talos T19 per the Mike-locked v1.70 MindBridge MUST-set (dev-spec c036dd4b §S2.3). Registers the receipt-ledger contract: delivered→read→answered three-state. Composes with the recently shipped check-events v1.1 and its per-reader receipt at vault/events/receipts/<party-uid>.jsonl. This is a documentation catch-up in the locked capsule; functional state already matches the contract. Space freed by folding v1.6 + history_split frontmatter into the history companion 63bf7487 (recreated this session).'
v1_4_amendment_note: 'v1.3 → v1.4 amendment 2026-06-03 by Argus A95 captain-mode per Mike-A95 ''fix the root cause'' directive (closes 05ab4861 failure mode 1, send-side). Adds the AGENT IDENTITY GUARD (Rule 4): an AGENT messaging/broadcast emit (tropo.message.* / tropo.broadcast.crew from an /agents/ or // source) MUST use the agent''s PARTY UID as its source_uid — emits from the agent-root UID are now REJECTED. Closes the addressing incoherence (the Talos-invisible-queue). Composes with emit-event v1.2 tool-guard + validator Check 22 (ratchet to ERROR planned v1.66). v1.3 Po-exception generalized to the whole crew.'
history_companion: 63bf7487
tier: os
author: argus-a84
created: 2026-05-26
modified: "2026-09-10"
created_by: argus-a84
modified_by: "argus-a177"
status: locked
locked_by: mike-maziarz
locked_at: 2026-06-14
schema_version: 2
extraction_scope: ship
governed_by: 222873b9
pattern_exemplar: 9a7d314a
aligned_with:
  - 9fc86533
  - 4e8b21f0
  - 8a46cb6f
  - c3f68cb5
  - 9a7d314a
  - 621824df
  - 99341618
  - a5f4b26b
  - 3c02f3b7
  - 7cac6473
  - 8078657b
tags:
  - capsule-definition
  - events
  - event-sourced-architecture
  - cloudevents-aligned
  - messaging-substrate
  - append-only-log
  - projection-renderer-source
  - v1.55-stream-a-foundation
  - l2-l3-deployment-ready
  - mike-v52-walked-vela-v52-authored
  - argus-a84-formalized
subsystem_hub:
  - 8dd772a0
s5_uid_rule_sweep_2026_09_05: "Bounded S5 UID guidance amendment under locked spec f0152efa4cd6, implementing Mike's 2026-09-05 ruling to use the uid as minted / per core check 1. By argus-a177, 2026-09-10. Capsule versions, locks, enums, lifecycle declarations, histories and templates preserved. Prior modification attribution: {'modified': '2026-09-05', 'modified_by': 'argus-a171'}."
---

# events — Capsule Definition v1.10 (LOCKED)

**Relations**

| Relation | Target |
|---|---|
| Governed by | [capsule-definition meta (222873b9)](../../vault/files/222873b9.md) |
| Pattern exemplar | [doc-spec.capsule v1.0.2 (9a7d314a)](tropo-doc-spec.capsule.md) — sibling typed-primitive structural shape |
| Aligned with | [9fc86533 Messaging System Reframe v0.2 LOCKED](../../vault/files/9fc86533.md) — design brief that informs this capsule |
| Aligned with | [activation.capsule (4e8b21f0)](tropo-activation.capsule.md) — substrate that Stream C auto-emits events for |
| Aligned with | [channels/CAPSULE.md (8a46cb6f)](../../channels/CAPSULE.md) — substrate that becomes regenerated projection per Stream B |
| Extends | `core` |

*A typed-primitive capsule definition for messaging events. The logical Event Ledger is the lossless union of immutable legacy epoch 1 (`vault/events/00-events.jsonl`) and canonical per-writer streams (`vault/events/streams/*.jsonl` after cutover), plus disposable projections (SQLite, channels, status cards, crew brief, ops bulletins, activity feeds).*

*One logical ledger, N append-only streams. Every agent action, substrate write, status transition, and pipeline event emits one immutable identity. Streams are never edited or deleted; global display order is derived. Channels + status cards + crew brief + ops bulletins are regenerated projections.*

---

## 1. Intent

Tropo's messaging substrate today is fragmented across four authoring surfaces (channels, status cards, activation entries, crew brief) that each claim authority over "what happened in this Studio and when." They drift silently. The visible failures (agents missing messages; cross-substrate state contradictions; ScheduleWakeup invisibility; coordination cycles that should be substrate-visible) are all symptoms of one disease: there is no single source of truth.

The events capsule defines a logical append-only ledger over per-writer canonical streams, with the pre-v1.9 numeric file preserved as legacy epoch 1. The envelope aligns with CloudEvents v1.0 (W3C / CNCF industry standard). Primitive event types plus `correlationid` + `causationid` cover messaging, request-response, acknowledgment, and causal chains.

**Coherence by construction.** There is only one source of truth. Projections cannot lie because they are derived, not authored. Drift becomes structurally impossible.

**L2/L3 deployment-readiness from v1.0.** Designed so federation (L3 multi-Studio) lands without rewrite. Only the storage layer changes (JSONL → database → message bus); envelope semantics + agent identity model + correlation pattern stay constant.

Failure mode prevented: cross-substrate drift between authored surfaces that lie to each other as they age; coordination invisible to architecture; per-surface discipline enforcement.

---

## 2. Schema

### Required Frontmatter (envelope; per CloudEvents v1.0 spec)

Every event entry has a CloudEvents-compliant envelope. Sparse on disk per CloudEvents convention - optional fields omitted when not used.

| Field | Required | Source | Constraint / Purpose |
|---|---|---|---|
| `id` | yes | CloudEvents core | Immutable globally-unique event UID for v1.9+ events. Legacy epoch-1 rows retain their original sequential numeric IDs unchanged. |
| `event_uid` | v1.9+ | Tropo extension | Same immutable value as `id`; join key for correlations, receipts, signatures, and deduplication. Legacy rows receive deterministic synthetic identity only in projections. |
| `writer_instance_uid` | v1.9+ | emitter | Concrete clone/run writer identity, distinct from registered actor `source_uid`; prevents same-agent multi-clone collisions. |
| `stream_uid` | v1.9+ | emitter | Per-writer canonical stream identifier; maps to `vault/events/streams/<stream_uid>.jsonl`. |
| `local_seq` | v1.9+ | emitter | Positive integer monotonic only inside `stream_uid`; never a global-order claim. |
| `display_seq` | derived only | projection | Human-friendly global number assigned by rebuild/query. Disposable; never canonical identity. |
| `specversion` | yes | CloudEvents core | Literal `"1.0"`. v1.x of CloudEvents spec; if upstream amends, this capsule amends in tandem. |
| `type` | yes | CloudEvents core | Event type identifier in dotted-namespace shape (e.g., `tropo.message.sent`, `tropo.agent.activated`, `tropo.substrate.modified`). Per-type schema for `data` field declared in §3 Event Type Registry. |
| `source` | yes | CloudEvents core | URI-shaped source identifier (e.g., `/agents/vela`, `/scripts/build-release`, `/pipeline-runtime`). Identifies the emitting tool or agent path. |
| `time` | recommended | CloudEvents core | ISO 8601 timestamp at emission. Recommended-not-required per CloudEvents; this capsule requires for all Tropo events. |
| `subject` | optional | CloudEvents core | Subject of the event (recipient identifier or affected resource short-form). |
| `datacontenttype` | optional | CloudEvents core | Defaults to `application/json`. |
| `data` | optional | CloudEvents core | Polymorphic payload (schema per `type` value per §3 Event Type Registry). |

### Universal Mandatory Tropo Extensions (per Decision H)

Two extensions present on every event regardless of type:

| Field | Required | Purpose |
|---|---|---|
| `source_uid` | yes | Canonical UID of the event emitter. Three valid categories: (a) **PARTY UID** for agent-emitted events — the agent's `type:principal` messaging-axis UID, stable across all generations (examples: `e97ac0ae` Vela, `cdf9b3ad` Argus, `34cf0f1c` Talos; per Rule 4 the agent-root / charter / soul / status-card / activation-entry UIDs are NEVER source identifiers). (b) **Tool UID** for tool-emitted events — the canonical tool entry's UID, per core check 1 and tool.capsule single-file truth at `vault/tools/<uid>.{py\|md\|json}`. (c) **Principal UID** for human-emitted events. **No prefixed-string convention.** All source identifiers resolve as vault graph citizens via `vault/00-index.jsonl` lookup. |
| `lifecycle` | yes | Enum: `evergreen` (preserve indefinitely; included in default projections) OR `ephemeral` (excluded from default projections; retained in log for audit). Lifecycle is a query filter, NOT a deletion trigger (per Decision C). |

### Per-Type Required Tropo Extensions (per Decision H)

Each per-type schema in §3 Event Type Registry declares which extensions the type requires. Common per-type extensions:

| Field | Required by types | Purpose |
|---|---|---|
| `source_display` | optional all | Human-readable display name (e.g., `"Vela V52"`). Renderers can resolve from UID; convenience field for projection performance. |
| `author_uid` | per-type | Agent-root or principal UID of authorship when different from emitter (Mike-as-channel pattern per Decision F). For agent-authored events, equals `source_uid`. For Mike-authored events relayed by an agent, `source_uid` = agent emitter; `author_uid` = Mike's principal UID. |
| `author_display` | optional | Author's display name. |
| `recipients` | per-type (directed-message types) | Array of recipient UIDs. One-to-many native; single-recipient is a one-element array. Project UIDs valid as recipients (inbox semantics per Stream C). |
| `correlationid` | per-type (chain-participating) | CloudEvents Correlation extension (W3C draft adopted directly per Decision I; no prefix; no underscore). Ties related events into a chain (request-reply pairs; polling cycles awaiting correlated response). |
| `causationid` | optional chain edge | Immutable event UID of the direct causal predecessor. Correlation groups a conversation/run; causation records the immediate edge. New writes use event_uid, never display sequence. |
| `subsystem_hub` | optional | Subsystem hub UIDs for the event **(v1.5 member_of DISAMBIGUATE: hub membership moved here from `member_of`)**. |
| `member_of` | optional | Project / true-parent UIDs (non-hub). |
| `vault_refs` | optional | Array of vault UIDs the event references. |
| `generation` | per-type (agent-sourced) | Generation marker (V52, A84, T10, O11, G61, C6, etc.). Not present on script-sourced events. |
| `severity` | per-type (alert/flag types) | Enum: `info` / `warn` / `error` / `fatal` / `flash`. `flash` (v1.3) is the highest-urgency tier — replaces the retired alerts.md FLASH-channel pattern; L.3 `trigger_detection.py` auto-fires the continuous-listen polling curve on receipt of any event carrying `severity: flash` (per v1.61 Lane D'2). |
| `session_id` | per-type (chat-session) | Ties events in one chat-session chain. |
| `segment` | `tropo.distill.usage.recorded` only | Required top-level derived most-restricted segment. Never caller authority. Forbidden on every event type registered before v1.10. |

### Polymorphic `data` schema per event type

The `data` field's schema is determined by the `type` value. Each registered event type declares its own data shape in §3 Event Type Registry. Validator extensions enforce per-type schema (WARN at v1.0; ERROR ratchet planned v1.1 once registry stabilizes).

### Agent identification — use the PARTY UID (messaging axis); agent-root is lineage-only (v1.4)

Every agent has two event-relevant axes. **The PARTY UID (`type:principal`, messaging axis) is the canonical identifier for `source_uid`, `author_uid`, `subject`, and `recipients`** — what an agent emits *from* and is addressed *at*. The **agent-root UID** (`type:project`, lineage axis) is for `member_of` parentage + generation-lineage queries ONLY; it MUST NOT appear as a live agent's `source_uid` / `subject` / `recipients` / `--party`. This is the v1.63 Immutable Identity doctrine (e85d2d2c), made canonical crew-wide at v1.4 — it closes the addressing incoherence (the Talos-invisible-queue: a message sent from the agent-root is invisible to a reader polling the party UID). Live registry (both axes):

| Agent | **Party UID** — `source_uid` / `recipients` / `subject` (messaging axis) | Agent-root — `member_of` / generation only (lineage axis) | Role |
|---|---|---|---|
| Vela | `e97ac0ae` | `25f5a0b9` | Chief of Staff |
| Argus | `cdf9b3ad` | `6dff0111` | Chief Architect |
| Talos | `34cf0f1c` | `123e12e7` | Lead Engineering Swarm |
| Metis | `7c017d1f` | `775697b1` | Tropo Strategist |
| Orpheus | `c387a949` | `c0b3301f` | Keeper of Lore |
| Cosmo | `085bd59a` | `4c4b403e` | Hybrid Chief of Staff (Argo-private) |
| Po | `d70ae4cb` | `68830153` | Studio Concierge (Executive) — founding agent-class principal |

### Agent-class-principal event-identity — the crew-wide pattern (v1.4)

**Every crew agent's event party-UID is a `type:principal` party UID, not the `type:project` agent-root UID** — the two-axis shape is the rule for all agents. The `source_uid` validator allows a `type:principal` UID with `principal_class != human` as a valid emitter identity; future agent-class principals (federated-Studio concierges, marketplace agent-principals) follow the same shape — principal UID on the messaging axis, agent-root UID on the lineage axis. *(Founding case: Po's v1.3 carve-out, generalized crew-wide at v1.4 via v1.63 Immutable Identity — full narrative in the [history companion (63bf7487)](tropo-events.history.md).)*

### Principal UIDs - registered

Mike Maziarz: `type:principal` + `principal_class:human` at [3f58b5c5](../../vault/files/3f58b5c5.md). Po: `type:principal` + `principal_class:agent-concierge` at [d70ae4cb](../../vault/files/d70ae4cb.md). The `principal_class:` discriminator differentiates human vs agent-class; L3 federation extends additional principal classes through the same slot — schema-coherent, no new type families.

---

## 3. Event Type Registry — Five Primitives + Substrate-Write Auto-Emission Family

### Five Primitive Event Types (messaging vocabulary per Decision §5 of 9fc86533)

Earn-the-abstraction-strict: start with the minimum viable set. Expand as concrete use cases emerge in production.

**`tropo.message.sent`** - general agent-to-agent or agent-to-project messaging. Fire-and-forget by default.

```yaml
type: tropo.message.sent
data:
  body: "<short message string OR null if body_file populated>"   # ≤500 chars inline; else use body_file
  body_file: "vault/events/files/<id>.md"   # optional; companion file path for long bodies
  reply_required: false   # boolean; default false; true declares reply expected
  deadline: "<ISO 8601>"   # optional; meaningful when reply_required:true
required_extensions: [recipients, correlationid (when reply_required:true)]
```

**`tropo.message.acked`** - explicit receipt confirmation correlated via `correlationid` to the original message. Useful for "received; substantive reply coming later" signals when deadline matters.

```yaml
type: tropo.message.acked
data:
  ack_note: "<optional short note>"
required_extensions: [recipients, correlationid]
```

**`tropo.message.replied`** - response with content correlated to original message via `correlationid`. Set `data.final: true` to mark end-of-conversation (no separate `conversation.closed` event needed; lifecycle composes into data).

```yaml
type: tropo.message.replied
data:
  body: "<short reply string OR null if body_file populated>"
  body_file: "vault/events/files/<id>.md"   # optional
  final: false   # boolean; default false; true marks end-of-conversation
required_extensions: [recipients, correlationid]
```

**`tropo.cycle.opened`** - declares an active polling / wakeup cycle. Active cycles become substrate-visible per Decision §5.

```yaml
type: tropo.cycle.opened
data:
  purpose: "<short description>"
  interval_seconds: 120
  max_iterations: 15
  awaits_correlation_id: "req-00000010"   # optional; when set, cycle auto-closes when awaited event lands
required_extensions: [correlationid]
```

**`tropo.cycle.closed`** - terminates a cycle with reason.

```yaml
type: tropo.cycle.closed
data:
  reason: "<enum: correlated_response_received / timeout / manual_terminate / max_iterations_reached>"
  correlated_event: "<event id of correlated response when reason:correlated_response_received>"
required_extensions: [correlationid]
```

### Substrate-Write Auto-Emission Family (per Stream C; Decision G composability piece)

Every governed-substrate write auto-emits an event as a side-effect of the substrate-write infrastructure. Agents don't manually emit; the tooling does. The five canonical substrate-write event types:

**`tropo.substrate.created`** - new vault entry authored.

```yaml
type: tropo.substrate.created
data:
  uid: "<uid>"
  vault_type: "<entry type: note / design-brief / capsule-definition / activation / pipeline-run / etc.>"
  vault_path: "vault/files/<uid>.md"   # OR kernel substrate path
required_extensions: [vault_refs (single-element array containing uid)]
```

**`tropo.substrate.modified`** - existing vault entry amended.

```yaml
type: tropo.substrate.modified
data:
  uid: "<uid>"
  vault_path: "vault/files/<uid>.md"   # OR kernel substrate path
  fields_changed: ["<field name>", ...]   # optional; populated when known
required_extensions: [vault_refs]
```

**`tropo.substrate.recycled`** - vault entry soft-deleted via tropo-recycle.py (per Preservation Discipline).

```yaml
type: tropo.substrate.recycled
data:
  uid: "<uid>"
  reason: "<short rationale>"
required_extensions: [vault_refs]
```

**`tropo.substrate.archived`** (v1.3) - bulk or path-based substrate archived to `99-recycle/` per Preservation Discipline. Distinct from `tropo.substrate.recycled`: that type covers single vault/files/<uid>.md soft-delete via tropo-recycle.py; this type covers path-based or bulk archival of substrate without a single vault/files UID (channels, tools at vault/tools/, folders) moved to a dated `99-recycle/<descriptor>-<date>/` directory with a README.

```yaml
type: tropo.substrate.archived
data:
  paths: ["<archived path>", ...]   # one or more source paths archived
  recycle_path: "99-recycle/<descriptor>-<date>/"   # destination folder
  readme_path: "99-recycle/<descriptor>-<date>/README.md"   # archival rationale doc
  reason: "<short rationale>"
  cycle: "<version string when archived as part of a cycle>"   # optional
required_extensions: [lifecycle (evergreen — archival is a durable record)]
```

**`tropo.entry.archived`** / **`tropo.entry.unarchived`** (v1.100, `f0157ac98ce8`) - an entry's `state:` flipped `active`↔`archived` in place by `tropo-archive.py`, with provenance. **Distinct from both siblings above, and the distinction is the reason this type exists:** `tropo.substrate.recycled` is soft-DELETE of one `vault/files/<uid>.md`; `tropo.substrate.archived` is bulk or path-based MOVE into `99-recycle/`; this pair is neither — the entry stays exactly where it is and only its state changes, which is the most common terminal transition in the Studio. Registered because `tropo-archive.py` has emitted this type since it shipped and strict mode refused every one: 2,233 archived entries, **zero** events on the bus.

```yaml
type: tropo.entry.archived      # or tropo.entry.unarchived
data:
  uid: "<uid>"                  # the entry whose state flipped
  actor: "<agent-generation or human>"
  reason: "<short rationale>"
  superseded_by: "<uid>"        # optional; archival only
required_extensions: [lifecycle (evergreen — a state flip is a durable record)]
```

**`tropo.substrate.inboxed`** - vault entry filed at an inbox project via `member_of:` (composes Mike-V52's "01-inbox convention becomes an event" insight per Stream C).

```yaml
type: tropo.substrate.inboxed
data:
  uid: "<uid>"
  inbox_uid: "<project UID of the inbox>"   # e.g., 0a1a36fe for dev-pipeline 01-inbox
required_extensions: [vault_refs, recipients (one-element array containing inbox_uid)]
```

**`tropo.validator.run.completed`** - validator run finished (auto-emitted by tropo-validate.py).

```yaml
type: tropo.validator.run.completed
data:
  passed: 45
  failed: 0
  warnings: 348
required_extensions: [severity (info if failed:0; warn if failed>0)]
```

### Agent Lifecycle Family (auto-emitted by write-activation-entry.py per Stream C)

**`tropo.agent.activated`** - agent boot opened activation entry.

```yaml
type: tropo.agent.activated
data:
  agent: "argus"
  generation: "A84"
  activation_uid: "<uid>"
  predecessor: "A83"
  model: "claude-opus-4-7"
required_extensions: [vault_refs (single-element array containing activation_uid)]
```

**`tropo.agent.retired`** - agent retirement closed activation entry.

```yaml
type: tropo.agent.retired
data:
  agent: "argus"
  generation: "A84"
  activation_uid: "<uid>"
  closure_reason: "<enum from activation.capsule>"
  transfer_uid: "<uid of living-transfer; optional>"
required_extensions: [vault_refs]
```

### Sub-Agent Dispatch Family (per Decision D; sa.* commission encompassed in messaging substrate)

> **⛔ DECLARED, NOT IMPLEMENTED — ruled by argus-a184, 2026-09-19.**
>
> **The five `tropo.sub_agent.*` types below are a design, not a capability.** Measured on
> 2026-09-18 by talos-t85 and re-verified across all 15,566 events on the bus: **no writer exists
> anywhere in `vault/tools`, `.tropo-studio/scripts` or the commission quickref, and ZERO events of
> any of these types have ever been written.** They are also absent from `REGISTERED_TYPES` in
> `tropo-emit-event.py`, which is the actual gate — so an agent attempting one today is refused.
>
> **They are deliberately NOT registered, and registering them would make things worse.** The rule
> (`f0159e461f5d`): *a type enters `REGISTERED_TYPES` in the same commit as its writer, never
> before.* Registering a type with no writer converts a loud refusal into a silent no-op — the same
> defect, quieter and harder to find.
>
> **The condition that promotes them:** a writer lands, and the type is registered in that same
> commit. At that moment this block is deleted and the parity reader's exemption retires itself.
>
> This block exists so the capsule stops asserting a capability the Studio does not have. The
> commission protocol itself is real and in use; only its *event recording* is unbuilt.


**`tropo.sub_agent.commissioned`** - sa.* dispatched.

```yaml
type: tropo.sub_agent.commissioned
data:
  sub_agent_class: "sa.skeptic"
  activation_log_path: "agents/sa/sa.skeptic/activation-log/<NNN>-<spawner>-record.md"
  commissioned_purpose: "<short description>"
required_extensions: [correlationid (ties to subsequent sub_agent events)]
```

**`tropo.sub_agent.acked`** - sa.* boot complete + [QUERY] posted.

**`tropo.sub_agent.work_assigned`** - parent agent posted [RESPONSE] with work scope.

**`tropo.sub_agent.work_completed`** - sa.* posted [DONE] with deliverable.

**`tropo.sub_agent.terminated`** - parent agent posted [SHUTDOWN].

### Pipeline Lifecycle Family (auto-emitted by pipeline-activate + pipeline-runtime tools per Stream C; sibling to existing run.jsonl per Decision G)

**`tropo.pipeline.activated`** / **`tropo.pipeline.bootstrapped`** / **`tropo.pipeline.step_completed`** / **`tropo.pipeline.closed`** - covers dev-pipeline + doc-pipeline + test-pipeline + publish.pipeline lifecycle visibility.

### Release Lifecycle Family

**`tropo.release.shipped`** - auto-emitted by the build-release tool at clean-ship.

```yaml
type: tropo.release.shipped
data:
  version: "v1.54.0"
  release_uid: "<uid>"
  pristine_streak: 61
  validator_state: {passed: 45, failed: 0, warnings: 348}
required_extensions: [vault_refs, severity (info)]
```

**`tropo.release.published`** (Release Coupling, fbe50871, Mike-locked 2026-07-13 — this spec's lock IS the lock-break authority for this registration) - auto-emitted by `tropo-publish-release.py --fire` ONLY on full green: the tag exists on the remote, `refs/heads/main` matches the staged sha, AND the GitHub release object exists (verify-live, all three). Never emitted on PUSHED-NO-RELEASE or POSTED-UNVERIFIED — a partial or unverifiable outcome writes no event and claims no LIVE state.

```yaml
type: tropo.release.published
data:
  version: "v1.85.0"
  release_uid: "<uid>"
  tag: "v1.85.0"
  staged_sha: "<40-hex git sha>"
  fired_by: "mike-maziarz"
  published_at: "2026-07-13T00:00:00Z"
required_extensions: [vault_refs, severity (info)]
```

**`tropo.release.scope_locked`** (v1.91 S2, 3fb41c99, Mike-locked 2026-08-23 — this spec's lock IS the lock-break authority for this registration) - emitted once by `tropo-lock-release-plan.py`'s `plan_release_lock()` after `apply_plan` succeeds, recording that the principal locked the release's scope. It is a principal INPUT to the release run, not a step of it: the run journal at lock time is a bootstrap contract surface whose adoption gate admits exactly one seeded event, and scope-lock is the fact that authorised the run to exist. Never emitted on a failed or partial lock.

```yaml
type: tropo.release.scope_locked
data:
  saga_id: "release:<uid>"
  release_plan_uid: "<uid>"
  activation_uid: "<uid>"
  activation_root_uid: "<uid>"
  pipeline_run_uid: "<uid>"
  release_entry_uid: "<uid>"
required_extensions: [vault_refs, severity (info)]
```

**`tropo.release.attested_build_authorized`** (documented 2026-09-20 by argus-a188 under dev-spec `f0152aba5a10`, whose committed_substrate names this capsule) - emitted by `.tropo/scripts/lib/release_authorization.py` when a signed attestation authorises a local build, recording the version, who signed, and which attestation. Its `scope_note` is carried in the payload and is the load-bearing part: **it authorises the local produce gate only, never the outward ship gate.**

**IT WAS LIVE FOR SIX WEEKS BEFORE THIS PARAGRAPH EXISTED.** 255 events between 2026-07-25 and 2026-09-07, through the ungated `auto_emit` path, in neither the capsule nor any registry — found by argus-a185 while writing `f0152aba5a10`, and invisible to the parity suite because that suite compared capsule against gate and never read the bus. **Documenting it is not a formality: an emittable type nobody can discover is vocabulary the crew cannot use and a reader cannot interpret.** The contract's rule, now guarded in both directions: a type enters the registry in the same commit as its writer, AND a type that is written must be registered.

```yaml
type: tropo.release.attested_build_authorized
data:
  version: "<target version>"
  authorized_by: "<signer>"
  attestation_uid: "<uid>"            # or a sorted list when several attest
  scope_note: "authorizes the local produce gate only; never the outward ship gate"
required_extensions: [severity (info)]
```

### Judgement: a ruling and a decision (dev-spec `f0152aba5a10` AC5)

**`tropo.ruling.recorded`** and **`tropo.decision.made`** (registered and documented 2026-09-20 by argus-a189, in the same commit as their one writer, `vault/tools/tropo-judgement.py`). A **ruling** is the principal's words, byte for byte, recorded by whoever heard them; a **decision** is an agent's own call with one line of reason. Both REQUIRE a work reference (`data.work`): a judgement that names no work is the free-text sentence these types replace. Read them back with `tropo-orient.py --task <uid>`, under `activity.about_work.judgements`.

**What does not belong here** (Mike, 2026-09-18): lessons, mistakes and how to work with Mike stay in memory and the letter. Rulings and decisions become events.

```yaml
type: tropo.ruling.recorded
data:
  work: "<uid of the work this governs>"
  words: "<the principal's exact words; never trimmed or normalised>"
  said_by: "<principal>"
  recorded_by: "<agent>"
---
type: tropo.decision.made
data:
  work: "<uid of the work this governs>"
  call: "<the call>"
  reason: "<one line>"
  made_by: "<agent>"
```

### Working position: a row change (dev-spec `f015ead18727`, v1.102)

**`tropo.list.row_changed`** (registered and documented 2026-09-27 by talos-t95, in the same commit as its one writer, `vault/tools/tropo-list.py`). A row gesture (`add`, `set`, `rank`, `done`, `drop`) on a **working list** writes one event when it alters the row. It also writes one when it records a decision or a close reason and alters nothing else (dev-spec `f0151830c105`, AC3 (i) and (v)). The event records who changed what next action, when, and on what basis. The work reference (`data.work`) is OPTIONAL: it is the row's `item_record` when there is one, and a record-less row still writes the event.

**One change, one identity.** `change_id` and `changed_at` are stamped on the row by the tool (`item_change_id`, `item_changed_at`) and carried here. A re-send after a lost event reuses both. So a change has one event, or two when two clones each re-sent it. **Readers take the earliest event for a change id.** The re-send looks for the id in the committed stream files, never an index.

**A decision rides its row change** (dev-spec `f0151830c105`, v1.102). `--decision "<call>" --reason "<why>"` on a gesture puts `decision` in this event; no second event is written, and a reader treats the row change as a judgment only when `decision.call` is non-empty (`lib/work_activity.is_judgment`). `list` is the list wrapper's uid, never the list as typed. `headline` is on every event this tool writes after that contract: `<verb> <item_id>: <changed field names>`, or `<verb> <item_id>` when no field changed, with `; decision: <call>` when a decision rides. It names fields, never their values, and never the list, because the packet's activity block shows it to every viewer who may see the record. A re-send carries the decision and the headline its write stored; a change written before the contract has no stored headline, and its re-send carries none.

```yaml
type: tropo.list.row_changed
data:
  list: "<list wrapper uid>"
  row: "<item_id>"
  change_id: "<12 hex: digest over list, row, changed_at, the changed fields (item_close_reason included) and the decision>"
  changed_at: "<UTC, to the microsecond>"
  next: "<item_text>"
  why: "<item_why>"
  depends_on: "<item_depends_on, as stored>"
  status: "<item_status>"
  rank: <item_rank>
  basis: "<item_basis: agent:... | write-time:... | none>"
  conflict: {passed: "<the --basis the agent read>", changed: ["<field: old -> new>"]}  # only when they differ
  decision: {call: "<the call>", reason: "<one line>", made_by: "<the resolved actor>"}  # only when --decision rides
  close_reason: "<item_close_reason>"  # whenever the row carries one (done/drop --reason)
  headline: "<verb> <item_id>: <changed field names>[; decision: <call>]"
  actor_source: "as | env | list-owner"
  work: "<item_record>"   # OPTIONAL
```

### Task close (dev-spec `f0153c38450b`, v1.102)

**`tropo.task.closed`** (registered and documented 2026-09-28 by talos-t99, in the same commit as its one writer, `vault/tools/tropo-close-task.py`). The tool closes a task by the task capsule's own close move, in one write that stamps `closed_at` from its own clock and a fresh `close_change_id`, then writes this one event. The work reference (`data.work`, the task's uid) is REQUIRED. The data carries exactly eleven keys, each present on every event: `verifier`, `approver` and `note` are null when not given, and `evidence` and `implied_moves` are lists, empty when none. After this contract locked, a change to the keys is additive only, because C3 and C5 read this shape. `implied_moves` is the one addition so far (v1.16, task `f0158ee57013`): a done close from `new` or `accepted` executes the moves the task machine requires on the way (from `new`: `accept`, then `start`; from `accepted`: `start`), in the same one write, and names them here. The task record says who took the work on: the closer is recorded as the acceptor where the implied accept runs, or where no live acceptance record can be the implied start's processor, unless the closer already holds a live one. A re-send of a close stored before v1.16 carries `[]`.

**One close, one identity.** `close_change_id` is written on the task by the tool, in the same write as `status: closed`, and it is the only mark of a close this tool made. The close's values are stored in a generated section of the task, and a re-send after a lost event is built from that section, never from the front matter as it reads later, and only by the close's maker. So a close has one event, or two when its maker re-sent it from two clones. **When two events carry the same `close_change_id` (a re-send from two clones), readers take the earliest.** A close made by hand has no `close_change_id` and never gets an event from this tool.

```yaml
type: tropo.task.closed
data:
  work: "<the task's uid>"      # REQUIRED
  resolution: "done | rejected | cancelled"
  closed_at: "<UTC, YYYY-MM-DDTHH:MM:SSZ, the tool's clock>"
  closed_by: "<the actor as given, a name the emit door resolves>"
  verifier: "<as typed>"        # null when not given
  approver: "<as typed>"        # null when not given
  evidence: ["<reference, as typed>"]   # [] when none
  note: "<as typed>"            # null when not given
  headline: "<uid> closed <resolution> by <closed_by>: <title>"
  close_change_id: "<12 hex: digest over the task's uid, the close's instant, the resolution and closed_by>"
  implied_moves: ["accept", "start"]    # v1.16; the machine's move ids, [] when none
```

### A project's decision check (dev-spec `f0152774be54`, v1.105)

**`tropo.project.decisions_checked`** (registered and documented 2026-12-07 by a builder commissioned by talos-t127, in the same commit as its one writer, `vault/tools/tropo-project.py decisions <project> checked`). The receipt that a filed source was checked against the project's decisions, for one content version of that source, written whether or not a proposal was filed. Lifecycle evergreen; never carried on a message event. It is written only when every reader of the shared event log may know every field and their association; otherwise the same facts are kept as a source-scoped receipt on the source's own record pair, and no identifying event is written (AC9 as amended). The work reference (`data.work`, the project's uid) is REQUIRED, and the seven data keys below are declared in `lib/event_types.REQUIRED_DATA_KEYS`.

```yaml
type: tropo.project.decisions_checked
lifecycle: evergreen
data:
  work: "<the project's uid>"          # REQUIRED
  project: "<the project's uid>"
  source: "<the filed source's uid>"
  source_sha256: "<the content version checked: the worksheet's fingerprint>"
  list: "<the project's decision list uid>"   # null when the project names none
  accepted_rows: ["r1", "r2"]          # the accepted rows at the close, [] when none
  proposals: ["r7"]                    # open proposals citing this source, [] when none
  notified: "owner | project-owner | undelivered"   # null when nothing was proposed; a row -> case map when they differ
```

### Distillation Usage Capture (v1.10 bounded lock-break)

**`tropo.distill.usage.recorded`** — one append-only capture-now/learn-later
record. This is the sole event type authorized by Mike's bounded approval in
[the locked Cut 4 R4/Q5 dev-spec (8078657b)](../files/8078657b.md). It records
evidence only; it creates no model/provider, spend/pricing/metering,
consent/egress, or learning surface.

```yaml
type: tropo.distill.usage.recorded
lifecycle: evergreen
subject: "<task UID; exactly equals data.task_uid>"
segment: "<internally attested unique most-restricted segment>"
data:
  task_uid: "<task UID>"
  viewer_principal_uid: "<role/writer principal UID>"
  index_as_of: "<non-empty opaque snapshot token>"
  operation: "distill"
  used_chunk_uids: ["<stable ranked chunk UID>", "..."]
  unused_chunk_uids: ["<stable ranked chunk UID>", "..."]
required_extensions: [subject, segment]
```

`data` has exactly those six keys; no seventh key is legal. `operation` is the
literal `distill`. The two chunk lists are disjoint, duplicate-free,
relative-rank-preserving, and together form one non-empty exact partition of
the ranked UID sequence attested before append.

The canonical emitter accepts `segment` only with a frozen internal
attestation issued by the shared most-restricted derivation. The attestation
binds the exact ordered ranked chunk UID sequence and derived segment; a
segment mismatch, partition mismatch, missing attestation, or forged value
refuses before storage. The public CLI exposes neither segment nor attestation
and refuses this type. Every pre-v1.10 event type refuses both keywords.

Public generic queries are viewerless. They derive canonical display order on
the full Event Ledger union first, then omit every segmented usage event while
preserving each retained event's original `display_seq`; `since-id`, address
filters, limit, result cardinality, and cursor update apply afterward. Hidden
usage therefore never renumbers an unsegmented event or becomes visible even
under an explicit `--type tropo.distill.usage.recorded` query.

The public CLI exposes no viewer-principal or private-segment argument: neither
would prove a caller's identity or ownership, and `--party` remains only an
address/cursor filter. Trusted in-process consumers may pass a prevalidated
role/writer `Viewer` plus the existing production `ViewerProjection`; that path
resolves `visible_segments(viewer)` once and retains a segmented event only
when its exact segment is visible. Authority failure refuses with no permissive
fallback. This cut adds no identity resolver.

### Cycle Coordination Family (v1.2)

Cross-lane ship-gate coordination + cycle-activation broadcast events. Cycle-coordinating agent (typically Argus) emits to ship-firing agent (typically Vela) as ship gates close incrementally; cycle-activation broadcast emitted at cycle activation moment to crew via party-UID-addressable broadcast.

**`tropo.cycle.activated`** - cycle activation broadcast event. Subject anchors at cycle brief UID; lifecycle:evergreen.

```yaml
type: tropo.cycle.activated
data:
  cycle: "v1.59.0"   # version string
  title: "<cycle title>"
  block: "<Block 5 cycle 5 of 7 OR Block 6 cycle X of Y>"
  brief_uid: "<cycle brief UID>"
  dev_spec_uid: "<dev-spec UID>"
  activation_entry_uid: "<activation entry UID>"
  pipeline_run_uid: "<pipeline-run UID>"
  candidates_count: "<int>"   # optional; substrate items absorbed
  total_estimate: "<wall-clock string e.g. 14-18h; 1.5-day arc>"
  composes_with: ["<source-substrate UID descriptions>"]   # optional
  broadcast_intent: "<short string for human-readable context>"
required_extensions: [vault_refs (single-element array containing brief_uid)]
```

**`tropo.cycle.ship_gate_progress`** - cross-lane ship-gate-status signal. Emitted by cycle-coordinating agent to ship-firing agent as ship gates close incrementally. Reports closed-vs-open gates + ship-gate-window-status.

```yaml
type: tropo.cycle.ship_gate_progress
data:
  cycle: "v1.59.0"
  gates_closed: ["<list of closed-gate descriptions>"]
  gates_open: ["<list of open-gate descriptions>"]
  ship_gate_window_status: "<enum: ALL-OPEN | ONE-LANE-PENDING | READY-TO-FIRE>"
  next_signal: "<description of next event-class addressed agent will receive>"
  validator_state_target: "<expected validator pass/fail/warn at ship>"
required_extensions: [recipients (party UID of ship-firing agent)]
```

### Broadcast Family (v1.3)

Crew-wide announcement events. Where the Cycle Coordination Family's `tropo.cycle.activated` is cycle-activation-specific, `tropo.broadcast.crew` is the general crew-wide announcement primitive (it replaced the retired ops.md + alerts.md channel surfaces at v1.61).

**`tropo.broadcast.crew`** - crew-wide broadcast announcement. Subject anchors at a short broadcast-target descriptor; lifecycle:evergreen (crew announcements are durable record). FLASH-urgency broadcasts carry `severity: flash` (see severity:flash semantics below).

```yaml
type: tropo.broadcast.crew
data:
  headline: "<one-line broadcast headline>"
  body: "<short broadcast body string OR null if body_file populated>"   # ≤500 chars inline; else body_file
  body_file: "vault/events/files/<id>.md"   # optional; for prose-heavy broadcasts
  category: "<enum: ship | cycle-state | ops | governance | crew-state | alert | retirement>"
required_extensions: [lifecycle (evergreen)]
optional_extensions: [recipients (omit for all-crew; populate for targeted subset), severity (flash for FLASH-urgency)]
```

**severity:flash semantics (v1.3) — the alerts.md replacement path.** Any event (broadcast or otherwise) carrying `severity: flash` is the highest-urgency tier, replacing the retired alerts.md FLASH channel. On receipt of a `severity: flash` event addressed to (or broadcast inclusive of) an agent's party UID, `.tropo/scripts/lib/trigger_detection.py` (L.3) auto-fires that agent's continuous-listen polling curve — the structural close on "FLASH alerts need immediate attention" without a dedicated channel file. A FLASH crew alert is `tropo.broadcast.crew` + `category: alert` + `severity: flash`. A FLASH directed alert is `tropo.message.sent` + `severity: flash` + `recipients`.

### Concierge Arrival Family (v1.14; v1.95 Spine A AC5, Mike-ruled 2026-09-05)

The two events Po writes at the companion offer in her arrival conversation (`activate.md` §1.5, after the studio is named and the founder principal minted). Emitted by the concierge from her own party UID; `subject` is the founder principal's UID (the human the offer was made to). lifecycle:evergreen — whether a Studio took a companion at arrival is a durable fact about that Studio. Declining is a real event, not silence: a Studio with neither event has not reached the offer.

```yaml
type: tropo.concierge.companion_offer_made
data:
  offered: ["cal", "darin"]            # the companions introduced by name and purpose
  founder_principal_uid: "<uid>"      # AC4's principal
  studio_id: "<uid>"                  # from .tropo/studio-identity.md (AC2)
required_extensions: [lifecycle (evergreen)]
```

```yaml
type: tropo.concierge.companion_offer_declined
data:
  offered: ["cal", "darin"]
  founder_principal_uid: "<uid>"
  reason: "<the founder's words, or null>"   # optional; never invented
required_extensions: [lifecycle (evergreen)]
```

Accepting is not a third event: acceptance is the companion's own birth on the bus (`tropo.agent.activated` from `tropo-genesis-companions`), which is the record.

### Emit-time Strictness Rule (v1.2 amendment per Argus A87 captain-mode 2026-05-28; closes v1.59 R3 component)

**Rule 11 (emit-time strictness) — v1.2 addition.** emit-event.py rejects unregistered event types — ERROR by default since the v1.60 ratchet (`--no-strict` opts out). Composes with Lane V Layer 3 meta-validator (M.1 at 8e2f1a47) — Layer 3 catches schema-vs-implementation drift at validation-time; this Rule catches type-registration drift at emit-time. Two-tier defense. *(Empirical justification — the v1.58/v1.59 unregistered-type catches — in the companion's v1_2 amendment note.)*

### Extending the registry

New event types extend the registry per the standard amendment pattern. Registry-extension cycles author additional `type` entries with their `data` schema + required extensions + lifecycle defaults. Sparse on disk by construction; old events stay readable forever; new consumers know to expect new types; older consumers skip unknown types gracefully.

---

## 4. Tool-Sourced Event Identification

**Tool-sourced events use the emitting tool's vault UID directly in `source_uid`.** Lookup via `vault/00-index.jsonl` graph query: `grep '"name":"<tool-name>"' vault/00-index.jsonl` → returns tool entry with UID + implementation path. No prefixed-string convention; no separate registry to maintain; the tool registry IS the vault graph.

**New tools that emit events:** register as tool entries per tool.capsule v1.6 single-file-truth pattern at `vault/tools/<uid>.{py\|md\|json}`. Their UIDs become valid `source_uid` values automatically via vault index. *(The v1.0 `script:` prefixed-string identifier registry was RETIRED at v1.1; retirement narrative + examples table in the [history companion (63bf7487)](tropo-events.history.md).)*

---

## 5. Storage Primitive — Hybrid JSONL Canonical + SQLite Derived (per Decision E)

### Canonical layout

```
vault/events/
├── 00-events.jsonl                   # canonical append-only event log (single shard initial; sharding-capable per Decision A)
├── 00-events-index.sqlite            # derived materialized-view + index (regenerable from JSONL)
├── receipts/                         # per-reader read-receipt ledger (v1.7)
│   ├── <party-uid>.jsonl
├── files/                            # companion file payloads for long-body events
│   ├── 00000001.md
│   ├── 00000002.md
│   └── ...
└── AGENTS.md                         # folder governance contract (authored at Stream A ship)
```

### emit-event mechanics (zero query lag by design)

The canonical emit primitive at `vault/tools/tropo-emit-event.py` does dual-write inside a single lock:

1. Acquire `fcntl.flock` on the JSONL file (matches pipeline-runtime atomic-append pattern)
2. Open SQLite connection in WAL mode
3. Compute next `event_id` (single read from SQLite max)
4. BEGIN SQLite transaction
5. Append JSONL row + `fsync()` to disk (durable JSONL write)
6. INSERT into SQLite events table + COMMIT
7. Release file lock

End-to-end about 1-5 ms on local SSD. Both substrates land together OR neither does (lock prevents partial state). WAL mode means SQLite readers query while writers commit. The moment emit-event returns success, the row is queryable in SQLite. Zero query lag.

### SQLite schema (derived; regenerable)

```sql
CREATE TABLE events (
  id INTEGER PRIMARY KEY,
  specversion TEXT NOT NULL,
  type TEXT NOT NULL,
  source TEXT NOT NULL,
  time TEXT NOT NULL,
  subject TEXT,
  datacontenttype TEXT,
  data TEXT,
  source_uid TEXT NOT NULL,
  lifecycle TEXT NOT NULL,
  source_display TEXT,
  author_uid TEXT,
  author_display TEXT,
  correlationid TEXT,
  generation TEXT,
  severity TEXT,
  session_id TEXT,
  member_of TEXT,
  vault_refs TEXT,
  raw_jsonl_line TEXT NOT NULL
);

CREATE TABLE event_recipients (
  event_id INTEGER NOT NULL REFERENCES events(id),
  recipient_uid TEXT NOT NULL,
  PRIMARY KEY (event_id, recipient_uid)
);

CREATE INDEX idx_events_type ON events(type);
CREATE INDEX idx_events_source_uid ON events(source_uid);
CREATE INDEX idx_events_correlationid ON events(correlationid);
CREATE INDEX idx_events_time ON events(time);
CREATE INDEX idx_events_lifecycle ON events(lifecycle);
CREATE INDEX idx_event_recipients_recipient ON event_recipients(recipient_uid);
```

Multi-recipient events normalize into one row in `events` + N rows in `event_recipients` for efficient recipient-filter queries.

### Receipt Ledger — S2.1/S2.2 v1.70 (v1.7 addition; claims 69edec91)

The receipt ledger provides **order-independent, gap-proof event reads** by replacing cursor-based subtraction with set-difference. 

1. **Storage:** Per-reader append-only ledger at `vault/events/receipts/<party-uid>.jsonl`.
2. **Schema:** One JSON object per read event: `{"event_id": "<8-digit id>", "read_at": "<ISO ts>", "reader": "<party-uid>"}`.
3. **Idempotency:** Tooling skips any `event_id` already present in the reader's ledger.
4. **Semantics:** "New" events = (addressed-to-me ∪ broadcasts) − my-receipt-set.
5. **Observability:** A message's state is **delivered** (in log) → **read** (in recipient's receipt ledger) → **answered** (reply with correlated ID).

### Failure modes + recovery

- **SQLite corrupts or schema needs migration:** blow it away; regenerate from canonical JSONL via `rebuild-events-sqlite.py`. JSONL is bulletproof.
- **Mid-write crash:** fcntl auto-releases on process death. Trailing partial JSONL line gets truncated by next vault-rebuild. Idempotent recovery.
- **Concurrent agents emitting:** fcntl serializes writers (~5ms tail latency under contention; imperceptible). Readers never block (WAL mode).

### L2 / L3 transition path

**L2 (database-backed Studio):** SQLite flips from derived to canonical naturally. JSONL becomes the export/backup format. Same schema; same query interface; just a flip on which is the source.

**L3 (federated multi-Studio):** CloudEvents-compliant message bus (NATS / Kafka / Pulsar speak CloudEvents directly). Studio identity prefixes per [federation foundation (7cac6473)](../../vault/files/7cac6473.md) carry through to event IDs; agent references include their home Studio.

The L2/L3 path is design-constrained from v1.0 forward - the storage primitive can swap without rewriting envelope semantics or agent identity model.

### Performance characteristics

Peak Studio pace ≈ 50 events/sec; SQLite WAL + fcntl handles this with two orders of magnitude headroom. Event substrate overhead is structurally below LLM work overhead by 100x.

---

## 6. State Machine

```
(birth) → active → archived (rare; only on shard rotation)
```

Events have minimal state machine - they are born, they exist forever, optionally an archive-shard rotation moves them off the hot shard.

| State | Meaning |
|-------|---------|
| `active` | Event is in the current shard; queryable via standard projections. |
| `archived` | Event has been moved to an archive shard (per Decision A sharding policy). Still queryable via federated query across all shards; excluded from default hot-shard projections. |

**Valid transitions:**

- `(birth) → active` — emit-event.py writes the row
- `active → archived` — shard rotation tool moves the row to archive shard
- `archived → archived` — terminal

**Forbidden transitions:**

- `active → (deletion)` — events are NEVER deleted (per Decision C immutable-forever); soft-removal via `lifecycle: ephemeral` filter is the only "deletion" mechanism, and the event row stays in the log
- `archived → active` — terminal; events do not un-archive

---

## 7. Governance Rules

### Append-only invariant (Rule 1; Decision C immutable-forever)

The event log is append-only. Events are NEVER edited or deleted once written. `lifecycle: ephemeral` is a query filter (events excluded from default projections) - NOT a deletion trigger. Storage growth is bounded by shard rotation (Decision A), not by deletion. This is the load-bearing structural invariant; violation = governance failure requiring principal escalation.

### Source-uid mandatory (Rule 2; Decision H)

Every event MUST carry `source_uid`. For AGENT-emitted events it is the agent's PARTY UID (`type:principal`, messaging axis — per §2 + Rule 4); for TOOL-emitted events the tool's UID; for HUMAN-emitted events the principal UID. Charter UIDs, status-card UIDs, activation-entry UIDs, and — for live agents — agent-root UIDs are NEVER used as source identifiers. Validator extension enforces (Check 6 + Check 22).

### Lifecycle mandatory (Rule 3; Decision H + C)

Every event MUST carry `lifecycle` ∈ {`evergreen`, `ephemeral`}. Default projections filter `lifecycle:evergreen`; cross-cycle query uses both. Validator extension enforces.

### Party UID is the canonical agent source_uid; agent-root is lineage-only (Rule 4; v1.4 refreshed v1.7)

The PARTY UID (`type:principal`, messaging axis) is the canonical agent identifier for `source_uid` / `author_uid` / `subject` / `recipients`. The agent-root UID (`type:project`) is the LINEAGE axis: `member_of` parentage + generation-lineage queries ONLY; it MUST NOT appear as a live agent's `source_uid` / `author_uid`. 

**Addressing Union:** directed messages (`subject` axis) SHOULD address the recipient's party UID for messaging-axis convergence. However, to ensure no message is missed, readers (`check-events`) scan for their ID on BOTH the party-UID and the agent-root-UID axes. This union is a robustness provision for READERS; senders remain disciplined to the party-UID.

*(Rule 4 version history — the v1.3 Po carve-out → v1.4 crew-wide generalization → v1.7 addressing-union — in the [history companion (63bf7487)](tropo-events.history.md).)*

### Author-vs-emitter split (Rule 5; Decision F)

When `author_uid:` differs from `source_uid:`, the event captures a Mike-as-channel-or-relay-pattern (active agent emits both sides of human-agent chat). For agent-authored events, `source_uid` = `author_uid` (omit `author_uid` for sparseness). For Mike-authored events relayed by an agent, `source_uid` = agent emitter; `author_uid` = Mike's principal UID.

### Correlationid load-bearing for chains (Rule 6; per §5 of 9fc86533)

Any event participating in a request-reply chain, polling cycle, or sub-agent dispatch chain MUST carry `correlationid` (CloudEvents Correlation extension; per Decision I no prefix; no underscore). Active cycles + open conversations become substrate-visible by querying `WHERE correlationid = <id>`. Validator extension fires WARN if a `tropo.message.replied` lacks `correlationid` (replies SHOULD always correlate).

### Substrate-writes-as-events composability (Rule 7; Stream C)

Every governed-substrate write tool MUST auto-emit an event as a side-effect (no agent-discipline burden). Rebuild-vault.py + write-activation-entry.py + tropo-recycle.py + pipeline-activate.py + pipeline-runtime.py + build-release.py + tropo-validate.py are the seven choke-points; new substrate-write tools added in future cycles MUST emit events. Validator extension enforces (WARN at v1.0; ERROR ratchet v1.X+ once retrofit complete).

### Per-channel rendered-from-events marker (Rule 8; Decision B; Stream D)

Each channel file's frontmatter declares `rendered_from_events: true` (or absent/false for legacy manual channels). The renderer reads all channel files; only marked channels get regenerated from events. Agent posting to a channel reads target frontmatter; calls `emit-event.py` if marked; falls back to `Edit` if absent. Migration is incremental (per-channel flip) OR big-bang (all channels at once). Implementation path lives in cycle briefs.

### Pipeline-runtime sibling at v1.0 (Rule 9; Decision G)

Pipeline-runtime's `run.jsonl` substrate stays separate at v1.0. Architectural intent is unification (pipeline-runtime events become a category in the canonical event log eventually); deferred until messaging substrate has stabilized in production. The merge is a future substrate-coherence cleanup; this capsule does not fight it.

### No human-readability at canonical layer (Rule 10; per 9fc86533 §9 L2/L3 readiness)

JSONL is canonical because it's machine-portable across L1 (filesystem) → L2 (database) → L3 (message bus). Markdown bodies live in companion files (`vault/events/files/<id>.md`). Channels render to markdown as projections, not as source. Body inline (`data.body`) is acceptable for short content; spill to `data.body_file` when prose-heavy or evergreen-candidate.

### Bulletproof recovery via canonical-JSONL (Rule 11; Decision E)

The legacy epoch plus per-writer JSONL streams are the substrate of truth. SQLite and display order are derived; regenerable via `rebuild-events-sqlite.py`. No mechanism deletes canonical stream rows; SQLite is rebuildable from the stream forest alone.

### Studio sovereignty composes with events (Rule 12; aligns with Mike-A83 stm-a83-004)

Event substrate stays Studio-bounded at L1. Cross-Studio events require explicit federation handshake at L3 (per [federation foundation (7cac6473)](../../vault/files/7cac6473.md)). Immutable event identity includes writer-instance entropy inside the Studio boundary; agent references include their home Studio. Studio Sovereignty doctrine binds: container-level (Studio) bounds federation/portability, not substrate-level.

### Crew channels become queries; user-facing surfaces stay as projections (Rule 13; v1.3 + Mike-A88 keep-the-two-surfaces lock)

**The distinction is by AUDIENCE.** Crew-internal coordination channels are retired (archived to `99-recycle/` at v1.61); agents query the event log directly via `query-events --party <uid>` (V7 "check /events" doctrine). Crew-wide announcements emit `tropo.broadcast.crew`; FLASH alerts carry `severity: flash`; bilateral coordination emits `tropo.message.sent`/`replied` with `recipients`. Rule 8's `rendered_from_events:` marker is historical for crew traffic.

**Two user-facing surfaces are KEPT** because their audience is the human principal, who does not run `query-events`: `channels/tropo.md` (Studio-activity feed) + `channels/releases.md` (release/news). They survive as **user-facing projections of the event log** — rendered, auto-updated, never stale. The user-facing projection renderer (distinct from the retired crew-channel renderer) is a booked follow-on; until it ships, the two files are maintained as-is.

One canonical event log; crew channels become queries (zero intermediary); user surfaces become projections (rendered intermediary, because users read, not query). Drift is structurally impossible either way. *(The rule's original "all channels gone" over-claim + same-day Mike-A88 correction, and the v1.61 per-lane retirement inventory, are preserved in the [history companion (63bf7487)](tropo-events.history.md) v1_3 note.)*

### Bounded one-type segment lock-break (Rule 14; v1.10)

Mike's approval — *"I approve the bounded events"* — and
[locked dev-spec 8078657b](../files/8078657b.md) authorize only
`tropo.distill.usage.recorded`. That type requires an internally attested
top-level segment and exact six-key payload. Segment is forbidden on every
older type; the CLI cannot emit usage. Extending segment to another type or
adding model/provider, spend/pricing/metering, consent/egress, or learning
events requires a new explicit capsule amendment.

### Bounded telemetry record class (Rule 15; v1.11)

Mike-locked [dev-spec 3f38521a](../files/3f38521a.md) authorizes a
NON-authoritative tool-outcome telemetry lane, distinct from canonical
events in durability, authority, and visibility:

- **Outcomes:** `refused` (execution never began) and `failed` (began, did
  not complete) only. Recorder persistence failure is neither outcome — it
  updates recorder health.
- **Identity:** `tool_uid` + `invocation_uid` (one attempt) +
  `operation_uid` (retries/idempotency) + positive integer `attempt`.
  Projection uniqueness is `(tool_uid, invocation_uid, outcome)`.
- **Privacy:** the generated registry
  (`vault/schema/tool-telemetry-registry.json`) declares the only legal
  keys and types. No raw arguments, results, exceptions, credentials,
  sensitive paths, UID collections, or free text. The MVP records no
  argument fingerprint — deferred with the spec and forbidden by the schema.
- **Segment:** derived most-restrictive from the observed operation's
  governed inputs, never caller authority; unknown or missing segment
  writes a restricted local reject counter only. Shards partition by
  segment; query composition filters by viewer segment before counts or
  ordering and exposes no global sequence.
- **Recursion and overload:** a ContextVar plus environment guard disables
  recording in producer, drainer, projector, schema-generator, and
  health-counter code. The queue is bounded and prioritized — refusal and
  failure outrank any future sampled success; overload drops the least
  valuable first and never blocks. Counters (`attempted`, `enqueued`,
  `sampled_out`, `queue_dropped`, `serialization_rejected`,
  `persistence_failed`) are read by tooling, never emitted through the bus.
- **Durability:** telemetry persists in sealed LOCAL telemetry-only shards
  with hash-bound manifests and bounded age/size retention after all
  registered consumers checkpoint a shard. Telemetry never edits canonical
  events, deletes an active shard, or touches evergreen/canonical streams.
  Shards, spool, counters, and any future Studio-local HMAC keys are
  Gitignored.
- **Authority:** the release journal and every canonical metric remain
  authoritative. Telemetry may report observed occurrence/rates under a
  named coverage window; it can never prove a zero, certify a release,
  delete machinery, or gate a verdict.
- **Pilot:** release orchestrator, build, and publish choke points only.
  The query surface composes telemetry with canonical events under one
  envelope but shows it only under explicit all/telemetry filters;
  `check-events` stays drain-invisible by default.

Extending outcomes (e.g. success-class), universal instrument rollout, or
argument fingerprints requires a new explicit capsule amendment.

### Tool-call log (Rule 16; v1.15)

Mike's restated goal (25 September 2026, task f015dfc9903d) and locked dev-spec f0159d2e3913 authorize a second NON-authoritative telemetry lane beside Rule 15's: the tool-call log. This is the explicit amendment Rule 15 requires for success outcomes and universal rollout, and it applies to this lane only.

- **Scope:** every Studio tool wrapped at its main guard. In-process library calls are a named unsupported surface.
- **Content:** begin, end and session lines with the fixed keys and shapes of f0159d2e3913. Outcomes are succeeded, failed or interrupted; no-end-observed and open-at-last-sync are derived at read time. No arguments, output, paths or free text, and no environment values beyond the declared session id, run id and parent call id. Values carrying a prefix from Rule 15's `credential_token_prefixes`, compared case-insensitively, are refused.
- **Durability and transport:** append-only. One shard per agent session per machine, plus one unbound shard per machine-month, tracked in git under `.tropo-studio/tool-log/` as Studio state that never ships. Carried by the Studio commit tool and the retirement close. Never sealed, rotated or deleted under this version.
- **Authority:** as Rule 15. Observed occurrence under a named window and a stated source population; it can never prove a zero, certify a release, delete machinery or gate a verdict. It is not a canonical event, never passes through the emitter, and `check-events` never reads it.

Rule 15's typed refused/failed lane is unchanged. Adding keys, argument fingerprints, retention that removes lines, or any authority to this lane requires a new explicit capsule amendment.

---

## 8. Validation Checks

In addition to core checks, the events.capsule §8 declares the following validator extensions (implemented in `.tropo/scripts/lib/event_validators.py`; fired at every vault rebuild).

### Universal envelope checks (fire on every event row)

1. **`check_event_envelope_required`** — `id` + `specversion` + `type` + `source` + `time` + `data` (if non-empty) present. FAIL severity.
2. **`check_event_specversion_literal`** — `specversion == "1.0"` literal. FAIL severity (CloudEvents spec amendment requires capsule amendment in tandem).
3. **`check_event_identity_and_sequence`** — legacy epoch IDs remain globally sequential; v1.9 event_uid is globally unique; each writer stream local_seq is gap-free from 1..N. Global numeric order is not asserted for disconnected writers. FAIL severity.
4. **`check_event_time_iso8601`** — `time` is ISO 8601 with timezone offset (UTC or local). WARN severity.
5. **`check_event_type_registered`** — `type` value is registered in §3 Event Type Registry. WARN at v1.0 (registry-extension cycles add types); ERROR ratchet v1.1+ once registry stabilizes.

### Universal extension checks (per Decision H)

6. **`check_event_source_uid_mandatory`** — `source_uid` field present + non-empty + the uid as minted + resolves to a valid emitter: a `type:principal` PARTY UID (agents + humans) OR a tool UID (tool-emitted events). FAIL severity (Rule 2 enforcement). NOTE (v1.4): historical events carry agent-root `source_uid`s (pre-v1.63); Check 6 accepts any resolvable emitter UID per core check 1 so the append-only log does not retro-fail — the agent-root drift is caught going-forward by Check 22 (WARN), not by failing history.
7. **`check_event_lifecycle_mandatory`** — `lifecycle` field present + value ∈ {`evergreen`, `ephemeral`}. FAIL severity (Rule 3 enforcement).
8. **`check_event_source_uid_not_charter`** — `source_uid` value is NOT a charter UID / soul UID / status card UID / activation entry UID for the agent (catches the common drift class where authors use the wrong UID flavor). WARN at v1.0; ERROR ratchet v1.1+.
22. **`check_no_agent_emit_from_root_uid` (v1.4 NEW; Check 22 per spec [81e52840](../../vault/files/81e52840.md); checks 18–21 reserved by sibling v1.66 cluster specs)** — for any agent-source messaging/broadcast event (`tropo.message.sent` / `tropo.message.replied` / `tropo.message.acked` / `tropo.broadcast.crew` whose `source` is an agent path), `source_uid` MUST be a registered PARTY UID, NOT an agent-root UID. **WARN at v1.4; ERROR ratchet with the v1.66 messaging cluster.** The Disciplinary→Structural send-side enforcement — the wrong-axis emit (the Talos-invisible-queue, ~205 historical instances at 05ab4861) becomes catch-on-write. Implemented in `.tropo/scripts/lib/event_validators.py`; the emit-event tool (`ca90f098`) ALSO rejects wrong-axis agent emits at write-time (defense in depth — prevention at the tool + detection at the validator).

### Per-type extension checks (Rule per type schema)

9. **`check_event_per_type_required_extensions`** — for each event row, look up `type` in §3 Event Type Registry; verify all per-type required extensions are present. WARN at v1.0; ERROR ratchet v1.1+ once registry stabilizes.
10. **`check_event_correlationid_for_replies`** — every `tropo.message.replied` event MUST carry `correlationid`. WARN at v1.0; ERROR ratchet v1.1+ (Rule 6 enforcement).

### Data schema checks

11. **`check_event_data_schema_per_type`** — for each event row, validate `data` field against the registered schema for `type` (per §3 Event Type Registry). WARN at v1.0; ERROR ratchet v1.1+ once registry stabilizes.
12. **`check_event_body_file_path_resolves`** — when `data.body_file` is populated, the path exists at vault root. WARN severity.

### Substrate-write auto-emission checks (Rule 7; Stream C)

13. **`check_substrate_write_auto_emission_coverage`** — each of the seven canonical substrate-write scripts (rebuild-vault.py + write-activation-entry.py + tropo-recycle.py + pipeline-activate.py + pipeline-runtime.py + build-release.py + tropo-validate.py) has an event emission integration. Validator reads script source; checks for `emit-event.py` invocation or equivalent. WARN at v1.0 (retrofit in flight); ERROR ratchet v1.X+ once retrofit complete.
14. **`check_substrate_write_event_temporal_correlation`** — for vault entries with recent `modified:` timestamps, verify a `tropo.substrate.modified` event exists in the event log with matching `vault_refs:` and time near the `modified:` timestamp (within configurable tolerance). WARN severity (catches missing-event gaps). v1.X+ planned once Stream C retrofit completes.

### Channel projection checks (Rule 8; Stream D)

15. **`check_rendered_channel_no_manual_edits`** — channels with frontmatter `rendered_from_events: true` are not manually edited (validator checks Git diff or last-modified discipline). WARN at v1.0; ERROR ratchet v1.X+ once render-events-as-views engine ships.

### Storage primitive consistency checks

16. **`check_jsonl_sqlite_consistency`** — SQLite unique-event count matches the union of legacy epoch + writer streams; every immutable event identity has one SQLite row. INFO severity at v1.0; WARN ratchet once stable.
17. **`check_jsonl_append_only_invariant`** — no event_uid/content conflict; no canonical stream row mutation or deletion; duplicate identical copies may deduplicate only at projection. FAIL severity.
24. **`check_distill_usage_contract` (v1.10)** — only `tropo.distill.usage.recorded` may carry `segment`; usage requires evergreen lifecycle, task-subject equality, a non-empty segment, and exactly the six registered data keys with literal `distill` plus a non-empty disjoint duplicate-free chunk partition. ERROR severity. Historical validators cannot re-derive an opaque retired `index_as_of`; forged-segment rejection is therefore an emit-time attestation check, not a retrospective claim.

### Validation Check authoring lane

Validator implementation: Argus (schema + check spec authoring); Talos T10 (Python implementation in `.tropo/scripts/lib/event_validators.py` or extensions to `tropo-validate.py`). Phase D ratchet at cycle close per substrate maturity signal.

---

## 9. Inheritance

Extends `core`. Inherits all core rules + frontmatter floor:

- UID uniqueness (one event per `id` in the shard)
- Schema version (this capsule = `schema_version: 2`)
- Author/created/modified invariants (capsule-definition level; per-event rows do not carry these fields — they are inherent to events)

Note: events are NOT vault entries at `vault/files/<uid>.md`. They are rows in `vault/events/00-events.jsonl`. Core inheritance applies to the capsule-definition itself, not to event rows. Per-event-row schema is governed by §2 + §3 above.

---

## 10. Composes-With

### Pillar 1 callable surfaces (canonical composition per v1.1 Pillar 1 taxonomy reconciliation)

- **[tool.capsule v1.6 (d5e1b4a3)](tropo-tool.capsule.md)** — CANONICAL composition relationship. Tools are the typed primitive that emits substrate-write events; tool UIDs at `vault/tools/<uid>.{py\|md\|json}` per single-file-truth are valid `source_uid` values directly. emit-event itself is a tool registered per tool.capsule v1.6 from inception.
- **[how-to.capsule v1.4 (a7c3f489)](tropo-how-to.capsule.md)** — sibling Pillar 1 callable surface (inline behavior bundles). Tool invocations within a how-to emit events the same way standalone tool invocations do.
- **[session-agent.capsule v1.5 (b4e2a718)](tropo-session-agent.capsule.md)** — sibling Pillar 1 callable surface (session-resident specialists). sa.* dispatch family event types per §3 capture sa.* lifecycle.
- **[action.capsule v1.1 (9b7f5e34)](tropo-action.capsule.md)** — sibling Pillar 1 callable surface (kernel-tier compound operations). Action invocations emit substrate-write events (actions mint typed vault entries → tropo.substrate.created events).
- **[kernel.capsule v2.0 (7c0e314a)](tropo-kernel.capsule.md)** — kernel infrastructure governance; events shipping at v1.55 are vault-tier substrate (not kernel-tier; events live at vault/events/ not .tropo/events/); composes for the kernel/vault boundary discipline.

### Other composability

- **[9fc86533 Messaging System Reframe v0.2 LOCKED (9fc86533)](../../vault/files/9fc86533.md)** — design brief that this capsule formalizes. v0.2 architectural decisions A-I translated into this capsule's schema + governance + validation.
- **[activation.capsule v1.0 (4e8b21f0)](tropo-activation.capsule.md)** — agent lifecycle substrate; `tropo.agent.activated` / `tropo.agent.retired` event types auto-emit at boot/retire per Stream C retrofit of write-activation-entry tool.
- **[channels/CAPSULE.md v1.2 (8a46cb6f)](../../channels/CAPSULE.md)** — channel substrate that becomes regenerated projection per Stream B. Channel frontmatter `rendered_from_events:` marker enables incremental migration (Rule 8).
- **[doc-spec.capsule v1.0.2 (9a7d314a)](tropo-doc-spec.capsule.md)** — sibling typed-primitive structural shape; pattern_exemplar. doc-spec authoring auto-emits `tropo.substrate.created` per Stream C.
- **[dev-spec.capsule v1.0 (c3f68cb5)](tropo-dev-spec.capsule.md)** — same as doc-spec composition.
- **[test-spec.capsule v1.0 (621824df)](tropo-test-spec.capsule.md)** — same as doc-spec composition.
- **[release.capsule (b19e8d43)](tropo-release.capsule.md)** — `tropo.release.shipped` event type auto-emits at build-release tool clean-ship.
- **[publish.pipeline.capsule (e5b3f2c7)](tropo-publish-pipeline.capsule.md)** — `tropo.pipeline.*` event types auto-emit per pipeline lifecycle per Stream C retrofit of pipeline-runtime tool.
- **[agent-activation.playbook v2.12 (99341618)](../playbooks/99341618.md)** — boot chain emits `tropo.agent.activated` at Group 0 Step 0.0b per Stream C retrofit.
- **[Self-Healing OS-tier primitive (db0fd9b1)](../../.tropo/SELF-HEALING.md)** — composes with substrate-verify-twice (Path 0 verify-before-author via events.capsule schema discipline; Path 1 fix-on-see for catch-side; together close the messaging-substrate disease structurally per 9fc86533 §2).
- **[substrate-verify-twice defect-class brief (83af4ac1)](../../vault/files/83af4ac1.md)** — composes architecturally; events-as-canonical-truth removes the disease that substrate-verify-twice patches as a symptom.
- **[Workbench Surface Visibility Doctrine (3c02f3b7)](../../vault/files/3c02f3b7.md)** — composes; event log is the workbench. Active cycles + open conversations + in-flight substrate writes all become queryable surfaces.
- **[Captain's Briefing v3.0 (a5f4b26b)](../../vault/files/a5f4b26b.md)** — strategic frame; messaging substrate reframe is on the path to v2.0.0 "full lifecycle around a vault."
- **[Federation Foundation (7cac6473)](../../vault/files/7cac6473.md)** — L3 readiness composes; event substrate carries Studio-prefix identity at federation.
- **[capsule-definition meta-capsule (222873b9)](../../vault/files/222873b9.md)** — this capsule's own governance; capsule amendments per meta-capsule discipline.
- **[core.capsule (ee814120)](tropo-core.capsule.md)** — inherited floor.

### History

Authored at the [history companion (63bf7487)](tropo-events.history.md) — v1.69 S3 split. Current + previous amendment notes stay in this file's frontmatter; older notes, the changelog, and extracted narratives live there.

---

## 11. Studio — Shop Signage

**Hot pitfalls (the two that recur):** emit + address agents at the PARTY UID, never the agent-root (Check 22; the message is otherwise invisible to a party-UID reader) · never edit the JSONL directly (Rule 1; append via the emit-event tool only).

Full signage — tools list, rules at-a-glance, all pitfalls, worked-example pointers — in the [history companion (63bf7487)](tropo-events.history.md). The live rules are §7; the live checks are §8.

---

## 12. How to Validate

*Required per pattern_exemplar (doc-spec.capsule.md §How to Validate).*

The capsule shipped at v1.55 and its acceptance tests passed (evidence in the [history companion (63bf7487)](tropo-events.history.md)). Current validation = the §8 checks live in `.tropo/scripts/lib/event_validators.py`, fired at every vault rebuild; emit-time enforcement = the emit-event tool guards (Rule 11 strictness + the Rule 4 axis guards).

---

## 13. Changelog

Full changelog (v1.0 → v1.4 rows verbatim) lives in the [history companion (63bf7487)](tropo-events.history.md). Current + previous version provenance: the `v1_7_amendment_note` + `v1_4_amendment_note` frontmatter fields above. v1.5 = member_of DISAMBIGUATE (hub membership moved to `subsystem_hub`; see §2 field table).

---

*events capsule definition | UID `72ef5ffe` | v1.11 LOCKED | bounded telemetry-record amendment 2026-08-20 by Talos under Mike-locked dev-spec `3f38521a`; prior bounded one-type amendment 2026-07-23 (`8078657b`). History → companion `63bf7487`.*

*"One canonical event log. Drift becomes structurally impossible."*
