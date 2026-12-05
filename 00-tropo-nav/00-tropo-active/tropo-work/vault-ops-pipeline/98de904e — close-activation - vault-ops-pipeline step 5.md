---
uid: 98de904e
title: close-activation - vault-ops-pipeline step 5
type: pipeline
subtype: workflow-node
name: close-activation
version: '1.0'
author: vela-v54
owner: vela
status: draft
state: active
role: step
created: 2026-05-27
created_by: vela-v54
modified: 2026-06-07
modified_by: vela-v60
vela_v60_yaml_fix_2026_06_07: 'Gate-6 harness dogfood (v1.66 S1) surfaced this verification_command as unparseable YAML (unescaped inner double-quotes around the python3 -c argument); pipeline-runtime read_vault_entry returned None. Escaped the inner quotes; command byte-identical post-parse (Path-1 syntax hygiene). Vela-owned step. Sibling fixes: 343dd5d8 (doc-close) + 8654900a (produce-release-folder). Validator-gap (unparseable verification_command passed full validator + Check-20) surfaced to Argus A102 + Talos.'
schema_version: 2
extraction_scope: ship
governed_by: e4c8a6b2
children: []
step_owner_role: vela
step_verifier_role: same-as-executor
verification_class: true
verification_command: python3 -c "import sys,yaml; text=open('vault/files/{activation}.md').read(); fm=yaml.safe_load(text.split('---')[1]); sys.exit(0 if fm.get('status') in ('retired','closed') else 1)"
depends_on_steps:
  - 8cc1b5ea
exit_criteria:
  - DISPATCH or COMPLETE bulletin emitted as a crew broadcast (tropo.broadcast.crew, category ops; the channel files were retired at v1.61; mandatory visibility per fleet-ops.playbook Step 5 + Mike-V54 owner-doesn't-get-to-hide pin)
  - vault-ops-spec.closed_at populated with ISO 8601 timestamp
  - 'vault-ops-spec.acceptance_evidence populated with: sa.* activation-log UIDs (scheduled) OR substrate_touch evidence UIDs (on-demand) + run.jsonl event UIDs + post-condition substrate state UIDs'
  - 'vault-ops-spec stage flipped: draft -> active was at activation lock; active -> done at this step'
  - 'pipeline-run activation entry retired (status:retired, closure_reason: cycle-complete, retired_at, retired_by: vela-vN)'
trust_level: auto
next_steps: []
relationships:
  - rel: member_of
    uid: 9dab87a0
member_of:
  - 9dab87a0
tags:
  - pipeline
  - workflow-node
  - vault-ops-pipeline
  - step
  - close
  - observability-mandatory
---

# close-activation - vault-ops-pipeline step 5

<!-- nav-block:start -->
**📍 Vault Path:** [tropo-work](b8e5f3a2.md) → [vault-ops-pipeline](9dab87a0.md) → **close-activation - vault-ops-pipeline step 5**
<!-- nav-block:end -->

*Terminal step. Writes back to vault-ops-spec, emits the observability bulletin as a crew broadcast, retires pipeline-run activation.*

**What it does:**
1. Composes DISPATCH bulletin (for scheduled run_type) or COMPLETE bulletin (for on-demand run_type) summarizing:
   - Run type + spec UID + activation UID
   - For scheduled: agents dispatched, agents skipped, alerts count, headline findings
   - For on-demand: substrate touches applied, evidence captured, headline findings
   - Emits the bulletin as a `tropo.broadcast.crew` event, category `ops` (the channel files `channels/ops.md` and `channels/alerts.md` were retired at v1.61)
2. Writes back to vault-ops-spec entry:
   - `closed_at`: ISO 8601 timestamp
   - `acceptance_evidence`: list of UIDs (sa.* activation-log records + run.jsonl event UIDs + post-condition substrate state)
   - Stage: `active` -> `done`
3. Retires pipeline-run activation entry:
   - `status:retired`
   - `closure_reason: cycle-complete` (or `closure_reason: cycle-partial-with-gaps` if step 4 forced skips with documented rationale)
   - `retired_at`, `retired_by: vela-v<N>`
4. If this activation was triggered by upstream (future composition - e.g., dev-pipeline triggers vault-ops-pipeline at some point): signals back upstream per coupling contract

**Observability is mandatory:** No silent close. Per the V48 dormancy lesson + Mike-V54 owner-doesn't-get-to-hide directive: every vault-ops-pipeline activation leaves at least one crew broadcast (category ops). Silent success is failure of the doctrine.

**Failure modes:**
- the broadcast emit fails (filesystem error) - step retries; on second failure raises a flash-severity event + manual surface to executive
- vault-ops-spec write-back fails - retry; on failure logs to run.jsonl with explicit close_failed event for manual cleanup
- pipeline-run activation entry write-back fails - same shape

**Pipeline-run terminal state.** When this step exits clean, the pipeline-run activation is retired; the vault-ops-spec is closed; the bulletin is on the bus as a crew broadcast. Next activation starts fresh with a new vault-ops-spec.
