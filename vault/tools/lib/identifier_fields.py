"""identifier_fields — the frontmatter fields whose values are identifiers, never references.

A reference walker reads every string in a record's frontmatter and asks "does this UID-shaped value name a
record?". Some fields hold a value that LOOKS like a uid (8 or 12 lowercase hex) and is not one: a typed
identifier for something that lives outside the vault's record graph. Walking them reports a broken
reference that is not broken. This module is the ONE list of those fields; both walkers import it, and
neither may keep a copy:

  * tropo-validate.py  check_uid_cross_references (the health surface, `--customer` in a shipped box)
  * tropo-build-release.py  _vendor_manifest_walk_for_uids (which builds the box's vendor-ref manifest; its
    docstring says it mirrors the validator, and two copies of one set drift: this file exists because they did)

  tropo_agent_id    per-citizen id minted at agent registration; not a vault record.
  registry_uid      a subsystem-registry event id (release-registry entries in
                    .tropo-studio/registries/subsystem-registry.jsonl); an event, not a vault record.
  close_change_id   the close operation's identifier: the first 12 hex characters of a SHA-256 over the close
                    inputs, written by tropo-close-task.py on a closed task (spec f0153c38450b). An operation
                    id, not a minted record uid. It first read as five broken references in the v1.102
                    candidate's packaged self-test.

Never list a VALUE here: a hash is data, and a field is the contract. A genuinely dangling reference in an
ordinary field (relationships, refs, member_of, and every field not named below) is still a defect, at
every nesting depth of every walker that imports this set.
"""
from __future__ import annotations

IDENTIFIER_FIELDS = frozenset({"tropo_agent_id", "registry_uid", "close_change_id"})
