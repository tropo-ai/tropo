---
subsystem_hub:
  - 2d083137
uid: f0153dc39b04
name: list
type: capsule-definition
extends: core
version: '1.2'
compatible_capsule_versions:
  - '1.0'
  - '1.1'
v1_2_amendment_note: "1.1 -> 1.2, additive: list_kind facts and its four row types (observation, metric, fact, check), under Argus's design f015e647b443 (the golden source, v1.107; Parts A, B1 and B2 built for Talos T137), asked for at Argus 4380 as a B2 deliverable."
v1_1_amendment_note: "1.0 -> 1.1, additive: list_kind decisions with its four statuses, and the tool-written item_accepted_at and item_superseded_at, under dev-spec f0152774be54 (locked at Mike's word, 7 December 2026), which names this capsule as committed substrate; asked for at Argus A226's gate on 0149939d38."
mint_mode: human
mint_template: vault/capsules/templates/list.template.md
mint_template_version: '1.1'
mint_template_sha256: 1dcd9e56762a7955d9ba90812ed404aa87abfec6c7ebcd798f339ee346279136
mint_output_home: vault/files
tier: os
author: tropo
created: 2026-09-20
created_by: talos-t87
modified: '2026-12-22'
modified_by: talos-t137
status: active
enforced_enums:
  state:
    - active
    - archived
first_build_note: "Session L1 of dev-spec f0152f241971 under argus-a189's GO. Design brief
  f015fd68af36 (Mike-directed 2026-09-18); architecture calls 1-3 by argus-a185. The
  vocabulary below is the brief's §2 and §9 verbatim in NAMES — every optional field name an
  agent may use, so they choose from fixed names and never invent one."
---

# The list — ordered rows with shared field names

A **list** is a governed record (`type: list`) that owns a set of ordered **rows**. A row
either **points at a record** — the row stands for a work item — or **points at nothing**, a
small item in its own words. A plain row can **graduate**: a task is minted and the row now
points at it, without leaving the list.

*Mike, on rows that point at nothing: "It's just a list of to-do's for the agent or for the
project are semi-structured and that we want to persist across agents and across multiple
agent generations."*

## Where a list lives

Two files, per architecture call 1 (argus-a185, brief §8 option 2):

- the **wrapper**, a governed record at `vault/files/<uid>.md`, carrying the `list_` header
  and the ordinary governed fields (`uid`, `title`, `owner`, `state`, `member_of`,
  `extraction_scope`);
- the **data file**, at the wrapper's `data_path` under `vault/lists/`, one JSON object per
  line, one line per row.

The rows are NOT in the wrapper's front matter. A list of any size would make the record
unreadable, and every row edit would rewrite a governed document.

## The three guard rails

These are the rules that keep a list from becoming a second task system.

### 1. A row never stores the record's own facts

The record's title, status, owner and the rest are read **live** when the list is shown.
Copying them is how the Studio gets one fact in two homes.

Four row names shadow a record field ON PURPOSE — `item_owner`, `item_size`,
`item_due_date`, `item_status` — because a list may hold a different judgement than the
record does. **An `item_` field never overrides a record field.** `show` and `render` print
the record's value beside the row's whenever both exist, label which is whose, and mark a
difference.

### 2. `item_status: done` never means the work is done

It means **this row is done on this list**. A review of a spec can be done while the spec is
still a draft.

Two questions, two readers, and they must not be merged:

- *"Is this work open?"* — answered from RECORDS by the one shared reader
  (`lib/open_work.py`), which stays **blind to lists by test**.
- *"What is left on this list?"* — answered from ROWS by the list tool.

### 3. It is not a second task system, and prose stays prose

Something that deserves to be tracked as work is a task. A numbered list in a document stays
a numbered list unless a tool must read or change it, its rows carry state, or its order must
survive a session.

## The vocabulary — three namespaces

A reader must always know whose fact it is.

| Prefix | Whose fact | Where it lives |
|---|---|---|
| `list_` | the list's own | the wrapper's front matter |
| `item_` | this row, on this list | the row |
| none | the record a row points at | the record, never the row; read live |

### Row fields

Every name is optional except `item_id`. The names are **fixed**; a list uses the ones it
needs and invents none.

| Field | Means |
|---|---|
| `item_id` | the row's stable id within the list (**required**) |
| `item_record` | uid of the record this row stands for; absent means a plain row |
| `item_text` | the row's own words |
| `item_rank` | position |
| `item_group` | a section within the list (a theme, a release, a column) |
| `item_status` | this row's state ON THIS LIST. Suggested: `open`, `waiting`, `done`, `dropped`; `done` and `dropped` are treated as finished; a list may declare others in `list_statuses` |
| `item_due_date` | when, as `YYYY-MM-DD` so tools can sort |
| `item_owner` | who handles this row |
| `item_priority` | how much it matters here |
| `item_size` | effort, as judged here |
| `item_verdict` | the list's judgement on the item |
| `item_why` | one line of reasoning |
| `item_note` | anything else |
| `item_evidence` | a pointer to proof: a commit, a path, an event id |
| `item_depends_on` | what this row waits on: other rows or records |
| `item_relates_to` | other records this row touches |
| `item_answer` | the reply, when the row is a question |
| `item_type` | bug, story, task — the tracker gap from §9 |
| `item_tags` | many labels per row, where `item_group` holds one section |
| `item_parent` | a sub-row's parent row |
| `item_added_date` | **written by the tool from the clock, never typed** |
| `item_added_by` | **written by the tool from the caller, never typed** |
| `item_done_date` | **written by the tool from the clock, never typed** |
| `item_basis` | **written by the tool, never typed** (v1.102, `f015ead18727`): what the row's next action was decided against, as a readable token over the record's status, state, owner and assignee, each dependency's status and state, and the latest ruling or decision in scope. Prefixed `agent:` when the gesture passed `--basis`, else `write-time:`; `none` for a row without a record |
| `item_changed_at` | **written by the tool from the clock, never typed**: when the row last changed, UTC to the microsecond |
| `item_change_id` | **written by the tool, never typed**: the identity of that change, a digest over the list's wrapper uid, row, `item_changed_at`, the changed fields (`item_close_reason` included) and the decision (`f0151830c105`); the row-change event carries it, and a re-send reuses it |
| `item_change_context` | **written by the tool, never typed**: what that change's write knew — `{actor, actor_source, conflict, decision, headline}`, the conflict only when a passed `--basis` differed and the decision only when `--decision` rode the gesture (`f0151830c105`). A re-send of a lost event carries exactly this, never a reconstruction against later state, and only its `actor` may re-send it (Argus A199's route 1585) |
| `item_close_reason` | **written by the tool, never typed** (v1.102, `f0151830c105`): why the row finished, from `done --reason` or `drop --reason`; `item_why` is kept as it was. Absent when no reason was given, never empty |
| `item_handle` | what a `waiting` row waits on: the path of the sa activation record (`agents/sa/sa.<class>/activation-log/*.md`) or the `tropo-boot-run.py` run folder or `run.jsonl`. **Set it on a waiting row:** `tropo-list set <list> <row> --field item_status=waiting --field item_handle=<path>` (`f0151830c105`; recovery reads it) |
| `item_accepted_at` | **written by the tool from the UTC clock, never typed** (`f0152774be54`): on a decisions list, when the decision came into force; written once by `tropo-project.py decisions <project> record` (and, in a later step, by accepting a proposal), kept by every later edit. Absent on a row that never recorded it, and then shown as unknown |
| `item_superseded_at` | **written by the tool from the UTC clock, never typed** (`f0152774be54`): on a decisions list, when a replacement ended the decision, the same instant that starts its successor. Written by a later step; absent means not recorded, shown as unknown |
| `item_change_log` | **written by the tool, never typed** (`f0152774be54` AC21): on a decisions list, one record per change of the row, appended in the same file replacement as the change and never rewritten by a later one: list, row, change id, change time, status, the changed field NAMES and the asserted actor, sent as one `tropo.list.row_changed` event with exactly those pointers. Never the decision's words, reason, owner or evidence. A record whose event is missing is re-sent by `tropo-list.py set <list> <row> --as <its actor>` with no field, under the original identity and time |

### List fields

A list is a governed record, so `uid`, `title`, `owner`, `state`, `member_of` and
`extraction_scope` are not duplicated under a `list_` name.

| Field | Means |
|---|---|
| `list_purpose` | one sentence: what this list is for, so a cold agent knows whether to use it |
| `list_fields` | the row fields this list uses, in display order; drives the rendered columns |
| `list_order` | how rows are shown: by `item_rank`, by `item_due_date`, or as added |
| `list_kind` | `working` for an agent's own working to-do; `decisions` for a project's decision list (`f0152774be54`), named by the project record's `decision_list` field; `facts` for a project's facts list (`f015e647b443`), named by the project record's `facts_list` field, its rows typed as below; absent for an ordinary list |
| `list_statuses` | the ordered statuses this list uses, with the finished ones marked. A `decisions` list has exactly `proposed`, `accepted`, `superseded`, `declined`, and for that kind only `superseded` and `declined` are finished (they leave `show --open`); the shared finished set, `done` and `dropped`, is unchanged for every kind |
| `list_required_fields` | row fields this list requires, checked at `add` and `set` |
| `list_custom_fields` | names beyond the shared vocabulary, declared once with meaning and allowed values, under a reserved prefix so they can never collide |
| `list_status_source` | `item` (default) or `record` — which status moves a graduated row, closing guard rail 2 from the tracker side |
| `list_start_date`, `list_end_date` | a dated slice, for a sprint-shaped list |
| `list_source` | for a derived list: the query it refreshes against |
| `list_groomed_date` | **written by the tool** when a refresh is groomed |
| `data_path` | the row file this wrapper owns, under `vault/lists/` |

### Facts list rows (`list_kind: facts`)

A facts list's rows quote filed sources whose readers may be narrower than the list's, so they are
read and written **only** with `tropo-project.py facts <project>`: `tropo-list.py` refuses the
kind, the rows index skips it, and the generic row reader opens its file only when asked for facts.
Each row carries `item_id` and `row_type`, one of four, and only the fields of its type, checked
by type on every write (a list born since Part B1 declares them all in `list_custom_fields`). Every row is appended under the list's own lock and never edited:
replaced, checked and changed are derived on read, never stored, and nothing is summed.

| `row_type` | What one row is | Its own fields |
|---|---|---|
| `observation` | one statement or figure from a filed source, in its own words, read by the evidence reader | `obs_id`, `source_uid`, `source_kind`, `source_hash`, `extraction_hash`, `first_line`, `last_line`, `slice_sha256`, `span_text`, `claim`, `source_date`, `source_date_basis`, `observed_at`, `reader`, `request_id`, `metric_id` |
| `metric` | one question on one basis, its unit and when its next value is due (a date, an event, or neither: unknown) | `metric_id`, `question_id`, `question`, `basis`, `unit`, `due_date`, `due_event`, `author`, `recorded_at`, `request_id` |
| `fact` | one revision of a value: its supporting observations, one change sentence, the accepted decision it holds on and the one revision it replaces | `fact_id`, `metric_id`, `period`, `value`, `as_of`, `origin`, `change`, `observations`, `holds_on`, `holds_on_list`, `holds_on_change`, `replaces`, `note`, `support_fingerprint`, `author`, `recorded_at`, `request_id` |
| `check` | another actor's judgment (`yes` or `failed` with a reason) of one exact fact revision and its support | `check_id`, `fact_id`, `checker`, `outcome`, `reason`, `support_fingerprint`, `checked_at`, `request_id` |

## Rules

1. **`item_id` is required on every row.** Everything else is optional.
2. **Tool-written fields are never typed by hand:** `item_added_date`, `item_added_by`,
   `item_done_date`, `item_basis`, `item_changed_at`, `item_change_id`, `item_change_context`,
   `item_close_reason` (written from `done --reason` or `drop --reason`), `item_accepted_at`,
   `item_superseded_at` (a decision's in-force period, from the UTC clock), `list_groomed_date`.
   A hand-typed value is a claim the tool did not make, and `--field` refuses each by name.
3. **The data file is rewritten IN PLACE, in list order** — never appended. Appending is what
   makes two agents' edits merge silently; a rewrite makes a concurrent edit a git conflict a
   human sees. There is deliberately **no `merge=union` rule for `vault/lists/`**.
4. **A row never carries a record's own field.** See guard rail 1.
5. **`owner` is written by the tool from `--as`**, never taken from the template's placeholder.
6. The shared open-work reader stays **blind to lists**: marking a row done changes no
   record's status, and a list wrapper is not open work.
7. **A decision rides a row change** (`f0151830c105`): `--decision "<call>" --reason "<why>"`
   on `add`, `set`, `rank`, `done` or `drop`. It works only on a working list (`list_kind:
   working`), on a row that names a record, with an actor (`--as`, `TROPO_AGENT` or the list's
   owner). Anywhere else the gesture is refused before anything is written. A decision about work
   on a shared list is recorded with `tropo-judgement.py decision` instead.
8. **Exit 3 means no event was recorded.**
   - When the row was written, its change waits on the row (`item_change_context`), and the
     warning prints the command that re-sends it: `tropo-list.py set <list> <row> --as <maker>`.
     Only the agent who made the change can re-send it.
   - When the row's unrecorded change holds a decision, a gesture that would change the row
     writes nothing and exits 3 until that change is re-sent (`f0151830c105`, AC3).

## Changelog

| Version | Date | Change | Author |
|---|---|---|---|
| 1.2 | 2026-12-22 | Additive: `list_kind: facts` and its row types `observation`, `metric`, `fact` and `check` (design `f015e647b443`). Records stamped 1.0 or 1.1 stay valid. | talos-t137 |
| 1.1 | 2026-12-08 | Additive: `list_kind: decisions`, its statuses, and the tool-written `item_accepted_at` and `item_superseded_at` (dev-spec `f0152774be54`). Records stamped 1.0 stay valid. | talos-t128 |
