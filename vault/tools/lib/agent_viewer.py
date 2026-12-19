"""Who an agent is to the access authority: ONE answer, for every verb that asks (f01516ae26fd).

An agent has a record (`vault/agents/<uid>.md`, uid 9fc001c3 for metis) and, in a Studio that installed an access
authority, a principal record that the agent's `party_uid` names (7c017d1f). The authority knows principals, not agent
records: an id it does not know is given only the always-readable `os` segment, and a project is born into the Studio's
own segment, so an agent that acts as its record uid cannot see what it has just made. Five places used to answer "who
is this agent, for visibility" and three of them answered with the record uid: `tropo-project.actor_identity`,
`project_bring.actor_of`, `pair_move.visible`, the decisions lookup and the boot-view reader. This module is the one
rule; they call it.

The rule, each clause pinned by a test:
* the principal the agent's `party_uid` names, when that principal record is LIVE (status active; not superseded, not
  archived) and is an AGENT principal (`principal_class` is `agent` or starts with `agent-`): never a human, whose
  visibility an agent must not borrow;
* and only in a Studio whose authority is INSTALLED. A standalone Studio grants its resident every segment and keeps
  today's behaviour exactly: the stored owners and event sources there do not change;
* otherwise the agent's own record uid.
"""
from __future__ import annotations

from pathlib import Path


def standalone_studio(root) -> bool:
    """True only when the access authority says this Studio is standalone; anything else, an error included, is not."""
    from lib.viewer_projection import ViewerProjection
    try:
        return ViewerProjection.from_repo_root(Path(root)).authority_revision() == "standalone"
    except Exception:  # noqa: BLE001 - an authority that cannot answer admits no bare name
        return False


def _principals(root):
    from lib.project_inbox import _tool
    return _tool("tropo-roadmap")._principals(Path(root))


def live_agent_principal(root, uid: str, principals=None) -> bool:
    """True when the Studio holds an AGENT principal record with this uid that is still in force."""
    for fm in (principals if principals is not None else _principals(root)):
        if str(fm.get("uid") or "").strip() != uid:
            continue
        cls = str(fm.get("principal_class") or "").strip()
        if (str(fm.get("status") or "active").strip() in ("", "active")
                and not str(fm.get("superseded_by") or "").strip()
                and str(fm.get("state") or "active").strip() in ("", "active")
                and (cls == "agent" or cls.startswith("agent-"))):
            return True
    return False


def viewer_uid(root, row) -> str:
    """The uid an agent acts as for visibility. `row` is the agent record's front matter (uid, party_uid)."""
    record_uid = str(row["uid"])
    party = str(row.get("party_uid") or "").strip()
    if party and party != record_uid and live_agent_principal(root, party) and not standalone_studio(root):
        return party
    return record_uid


def agent_uid_of_activation(path, default: str = "") -> str:
    """The `agent_uid` an activation file declares, read as TEXT (an all-digit uid is not an octal integer), or `default`."""
    from lib import governed_path
    from lib.pruning_contract import parse_markdown_bytes
    try:
        snapshot = parse_markdown_bytes(Path(path).read_bytes())
        row = governed_path.identifiers_as_text(dict(snapshot.frontmatter), snapshot.frontmatter_text)
    except Exception:  # noqa: BLE001 - an unreadable activation file names nobody
        return default
    return str(row.get("agent_uid") or default)


def viewer_uid_of_record(root, uid: str) -> str:
    """The same answer for an agent given by its record uid; any uid that is not an agent record comes back as it was."""
    from lib import governed_path
    from lib.pruning_contract import parse_markdown_bytes
    try:
        path = governed_path.resolve_governed_path(uid, Path(root))
    except Exception:  # noqa: BLE001 - not a record this Studio can resolve: not an agent to map
        return uid
    if path is None or Path(path).parent.name != "agents" or Path(path).parent.parent.name != "vault":
        return uid
    try:
        snapshot = parse_markdown_bytes(Path(path).read_bytes())
        row = governed_path.identifiers_as_text(dict(snapshot.frontmatter), snapshot.frontmatter_text)
    except Exception:  # noqa: BLE001 - an unreadable record names nobody to map
        return uid
    return viewer_uid(root, row) if row.get("uid") else uid
