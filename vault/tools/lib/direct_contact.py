"""What counts as two parties having discussed something: defined once (ERM B2, f01569bcd334, A6).

    direct_contact(interaction, party_a, party_b) -> bool

`interaction` is one interaction record's frontmatter; `party_a` and `party_b` are two party
uids (a person or company record each). For "what did we last discuss", the caller supplies
the principal's own party uid as one of them. A caller that cannot supply both identities
gets an explicit refusal (DirectContactRefused), never a guess.

TRUE when, in one interaction:
  - both parties hold the role `attended` in a meeting, a call or a conversation; or
  - one party is `author` and the other `recipient` of an email or a message, in either
    direction.

FALSE when either party is only `cc`, `bcc`, `invited` or `mentioned` (Mike's ruling of
2026-10-03: a cc is not discussion; it is shown separately as "copied on"); when one party
takes part and the other does not (an Ada-to-Ben email is not the principal's discussion
with Ada); for a scheduled record, which proves nothing happened; for an archived record,
which was recorded in error or is a duplicate; for a record flagged `retracted`, which was
never true; and for an introduction or a mention, which are not a discussion between the
two. A party is matched by uid only: a participant with `party: null` or a group matches
nobody.

The interaction capsule states the same rule and names this file. The people tool (B3)
calls this function and restates nothing; that it does is B3's acceptance criterion. The
function reads only the record it is given and never raises on its content.
"""
from __future__ import annotations

ATTENDED = "attended"
AUTHOR = "author"
#: The roles that receive a written message directly. A cc or bcc is not among them.
RECEIVED_ROLES = frozenset({"recipient"})
#: Kinds where taking part is attending, and kinds where it is writing and receiving.
ATTENDED_KINDS = frozenset({"meeting", "call", "conversation"})
WRITTEN_KINDS = frozenset({"email", "message"})


class DirectContactRefused(ValueError):
    """The caller did not supply two distinct party identities; nothing is guessed."""


def _identity(value, which: str) -> str:
    if isinstance(value, bool) or not isinstance(value, (str, int)) or not str(value).strip():
        raise DirectContactRefused(
            f"direct_contact needs {which} as a party uid; for 'we discussed' the caller supplies "
            f"the principal's own party uid. Nothing is guessed.")
    return str(value).strip()


def _roles_of(participants: list, party: str) -> set:
    roles = set()
    for part in participants:
        if not isinstance(part, dict) or part.get("group"):
            continue
        uid = part.get("party")
        if isinstance(uid, (str, int)) and not isinstance(uid, bool) and str(uid).strip() == party:
            role = part.get("role")
            if isinstance(role, str):
                roles.add(role)
    return roles


def _wrote_to(writer_roles: set, reader_roles: set) -> bool:
    return AUTHOR in writer_roles and bool(reader_roles & RECEIVED_ROLES)


def direct_contact(interaction, party_a, party_b) -> bool:
    """True when party_a and party_b discussed something in this one interaction."""
    a = _identity(party_a, "party_a")
    b = _identity(party_b, "party_b")
    if a == b:
        raise DirectContactRefused("direct_contact needs two distinct parties; both are " + a)
    if not isinstance(interaction, dict):
        return False
    if interaction.get("occurrence") == "scheduled" or interaction.get("status") == "archived":
        return False
    flags = interaction.get("flags")
    if isinstance(flags, list) and "retracted" in [f for f in flags if isinstance(f, str)]:
        return False
    participants = interaction.get("participants")
    if not isinstance(participants, list):
        return False
    a_roles, b_roles = _roles_of(participants, a), _roles_of(participants, b)
    kind = interaction.get("interaction_type")
    if not isinstance(kind, str):
        return False
    if kind in ATTENDED_KINDS:
        return ATTENDED in a_roles and ATTENDED in b_roles
    if kind in WRITTEN_KINDS:
        return _wrote_to(a_roles, b_roles) or _wrote_to(b_roles, a_roles)
    return False
