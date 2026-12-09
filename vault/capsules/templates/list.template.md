---
uid: '<<MINT:uid>>'
type: list
title: "<<MINT:title>>"
owner: "<!-- WRITTEN BY THE TOOL from --as; never type a value here -->"
state: active
data_path: "<!-- WRITTEN BY THE TOOL: vault/lists/<uid>.jsonl -->"
member_of:
  - "2d5f9b04" # <!-- OPTIONAL: replace with the real owning project; vault-inbox is the D7 fallback -->
# ─────────────────────────────────────────────────────────────────────────────
# THE LIST HEADER. Every name below is OPTIONAL and every name is FIXED.
# Choose the ones this list needs and delete the rest — but do not invent a name.
# (Mike: "I want all lists to use the same exact optional field names.")
# ─────────────────────────────────────────────────────────────────────────────
list_purpose: "<!-- OPTIONAL, and worth it: one sentence so a cold agent knows whether to use this list -->"
list_fields: []          # the row fields this list uses, in display order; drives the columns
list_order: item_rank    # item_rank | item_due_date | added
# list_kind: working     # an agent's own working to-do; omit for an ordinary list
# list_statuses: []      # the ordered statuses this list uses; mark the finished ones
# list_required_fields: []   # row fields this list requires, checked at add and set
# list_custom_fields: []     # names beyond the shared vocabulary: name, meaning, allowed values
# list_status_source: item   # item (default) | record — which status moves a graduated row
# list_start_date: ''        # a dated slice, for a sprint-shaped list
# list_end_date: ''
# list_source: ''            # for a derived list: the query it refreshes against
# list_groomed_date: ''      # WRITTEN BY THE TOOL at a groomed refresh; never typed
created: '<<MINT:date>>'
created_by: <<MINT:author>>
created_by_activation_uid: <<MINT:activation_uid>>
modified: '<<MINT:date>>'
modified_by: <<MINT:author>>
schema_version: 2
capsule_version: '<<MINT:capsule_version>>'
governed_by: 8dd772a0
---

# <<MINT:title>>

<!--
THE ROWS ARE NOT IN THIS FILE. They live one JSON object per line at `data_path`
under vault/lists/, and they are rewritten IN PLACE in list order — never appended,
so a concurrent edit surfaces as a git conflict a human sees rather than a silent
union merge.

THE ROW VOCABULARY, every name optional except item_id, every name fixed:

  item_id         the row's stable id within this list (REQUIRED)
  item_record     uid of the record this row stands for; absent means a plain row
  item_text       the row's own words
  item_rank       position
  item_group      a section within the list (a theme, a release, a column)
  item_status     this row's state ON THIS LIST — open | waiting | done | dropped
  item_due_date   YYYY-MM-DD
  item_owner      who handles this row
  item_priority   how much it matters here
  item_size       effort, as judged here
  item_verdict    the list's judgement on the item
  item_why        one line of reasoning
  item_note       anything else
  item_evidence   a pointer to proof: a commit, a path, an event id
  item_depends_on what this row waits on
  item_relates_to other records this row touches
  item_answer     the reply, when the row is a question
  item_type       bug | story | task
  item_tags       many labels, where item_group holds one section
  item_parent     a sub-row's parent row
  item_added_date WRITTEN BY THE TOOL — never typed
  item_added_by   WRITTEN BY THE TOOL — never typed
  item_done_date  WRITTEN BY THE TOOL — never typed
  item_basis      WRITTEN BY THE TOOL — never typed (what the row was decided against)
  item_changed_at WRITTEN BY THE TOOL — never typed (when the row last changed)
  item_change_id  WRITTEN BY THE TOOL — never typed (the identity of that change)
  item_change_context WRITTEN BY THE TOOL — never typed (what that change's write knew)
  item_close_reason WRITTEN BY THE TOOL — never typed (why the row finished: done/drop --reason)
  item_handle     what a waiting row waits on: an sa activation record or a boot-run folder
  item_accepted_at WRITTEN BY THE TOOL — never typed (a decisions list: when the decision came into force)
  item_superseded_at WRITTEN BY THE TOOL — never typed (a decisions list: when a replacement ended it)
  item_change_log WRITTEN BY THE TOOL — never typed (a decisions list: each change's pointer-only record)

A row NEVER stores the record's own facts. item_owner, item_size, item_due_date and
item_status deliberately shadow a record field so this list can hold a different
judgement — but they never OVERRIDE it, and show/render print both side by side and
mark a difference.

item_status: done means THIS ROW is done on THIS LIST. It does not mean the work is
done: a review of a spec can be done while the spec is still a draft.
-->

## Purpose

<!-- REQUIRED: what this list is for, and who reads it -->

## How this list is used

<!-- OPTIONAL: which fields matter here, what a row means, when rows are groomed -->
