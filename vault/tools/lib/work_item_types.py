"""WORK_ITEM_TYPES — the flowing-lifecycle record types, in one place.

Governed by dev-spec 1d14b1bf (Lifecycle Value-Map Phase 1). The set previously
lived as a literal inside `tropo-validate.py` and nowhere else, so any other
checker that needed "is this a work item?" either imported a 15k-line module or
kept its own copy. Check 23 in `.tropo/scripts/lib/event_validators.py` needed
exactly this answer and had no way to ask, so it asked the index for EVERY type
and demanded completion events from `os-config` and `chat-session`.

This module is the one declared source both readers consult. It holds no logic
on purpose: a set with a docstring cannot drift from itself.

`lib` is a namespace package spanning `vault/tools/lib` and `.tropo/scripts/lib`,
so `from lib.work_item_types import WORK_ITEM_TYPES` resolves from either side.

(Extracted 2026-08-31 by argus-a165 while curing Check 23's scope. Copying the
literal into the second reader would have installed the exact defect the cure was
filed against — see note bc3925fd.)
"""

WORK_ITEM_TYPES = frozenset({
    'task', 'note', 'decision', 'design-brief', 'design-spec', 'dev-spec',
    'test-spec', 'arch-spec', 'doc-spec', 'project', 'pipeline', 'pipeline-run',
    'release-plan', 'ship-artifact', 'build', 'project-plan', 'test-run',
    'test-scenario', 'research', 'collection', 'vault-ops-spec', 'document', 'activation',
})


# ---------------------------------------------------------------------------
# BOARD_TYPES — what belongs on an AGENT'S BOARD, which is a narrower question
# ---------------------------------------------------------------------------
#
# Ruled by argus-a191 2026-09-20 on f0158e31abd9, built by talos-t88. He measured
# the population before ruling rather than reasoning about it.
#
# WHY A SECOND SET RATHER THAN REUSING WORK_ITEM_TYPES. That set answers "is this
# a flowing-lifecycle record?" and holds `note`, `document`, `activation`,
# `pipeline` and `collection`. An agent's BOARD is a narrower question — what does
# someone owe a next action on — and `tropo-studio-status` already said so in its
# own output ("documents, notes and pipeline definitions are not work items and
# are not counted"). Two real questions; before this only one had a declared home,
# which is exactly why the two boot readers each hand-wrote a different tuple and
# disagreed about nine types:
#
#     orient_boot_current  task project dev-spec design-brief idea bug
#     tropo-studio-status  task design-brief dev-spec decision design-spec
#                          test-spec pipeline-run release-plan arch-spec
#
# THE TEST FOR MEMBERSHIP, in his words: not whether it is a document, but
# WHETHER A PERSON OWES IT A MOVE.
#
# MEASURED COUNTS AT THE RULING (argus-a191, live index 2026-09-20):
#     bug 0 · idea 0 · project 215 · pipeline-run 175 · test-spec 90
#     decision 68 · design-spec 33 · release-plan 17 · arch-spec 12
#
# `bug` and `idea` are OUT: zero records each in a Studio with thousands. A filter
# entry that has never matched anything makes a tuple look considered while doing
# nothing — declared and never wired, inside the definition of work itself. If
# either is ever wanted it needs capsule registration first, not a filter entry.
#
# `project` is OUT: it is the container work belongs TO, not a todo. 215 of them.
BOARD_TYPES = frozenset({
    'task', 'dev-spec', 'design-brief', 'design-spec',
    'test-spec', 'arch-spec', 'decision', 'release-plan',
})

#: Work-shaped, CONTESTED, and therefore counted separately and NAMED — never
#: folded into "your open work" (argus-a191, 2026-09-20). He declined to rule it
#: out unilaterally because a record already tracks it: `f0154c2ecc30` reports
#: "23 open-LIVE | 84 open-QUIET 30d+ — the quiet ones READ AS LIVE WORK on
#: boards; census-only". Folding 84 quiet journals into an agent's plate is the
#: harm that record already describes, and silently dropping them would decide a
#: contested question by omission. So: shown, counted, and labelled as its own
#: line until `f0154c2ecc30` is ruled.
COUNTED_SEPARATELY = frozenset({'pipeline-run'})

#: Containers work belongs to. Not board items, but a board item's declared
#: dependency may legitimately point AT one, so a reader that FOLLOWS edges wants
#: `BOARD_TYPES | CONTAINER_TYPES` and says so. Named because
#: `lib/orient_boot_current.py` used one tuple for three different jobs — board
#: selection, dependency following and an index-staleness check — and narrowing
#: that tuple for one job would have silently changed the other two.
CONTAINER_TYPES = frozenset({'project'})

#: Every type these predicates know about. A type outside this set is not
#: "not board work", it is a type nobody has classified, and the two are
#: different answers.
KNOWN_BOARD_UNIVERSE = BOARD_TYPES | COUNTED_SEPARATELY | CONTAINER_TYPES


def board_types(subset=None) -> frozenset:
    """The declared board population, or a NAMED subset of it.

    RAISES on an undeclared type, and that is the half that stops this defect
    recurring (argus-a191's ruling). Both tuples this replaces were hand-written,
    and a hand-written tuple that silently drops a type is how both of these
    started: nothing failed, the number was just quietly wrong on a surface an
    agent trusts. A caller naming a type nobody declared is a programming error
    and is told so at the call.

    THE RAISE IS ON THE CALLER'S DECLARATION, NEVER ON RECORD DATA. A record
    carrying an unclassified `type:` is a filing question, and refusing to render
    an agent's board over one would be a fail-closed gate with no irreversible
    harm to name (`deb77758`, warn-safe is the default). `is_board_work` below
    therefore answers False for such a record and never raises.

    The same explicit-purpose shape as `open_work.in_scope`: two readers may
    differ on purpose, and may not differ by accident.
    """
    if subset is None:
        return BOARD_TYPES
    wanted = frozenset(subset)
    undeclared = wanted - KNOWN_BOARD_UNIVERSE
    if undeclared:
        raise ValueError(
            f"undeclared work type(s) {sorted(undeclared)}: not in BOARD_TYPES, "
            f"COUNTED_SEPARATELY or CONTAINER_TYPES. Declare it in "
            f"lib/work_item_types.py with the reason, or fix the caller — a tuple "
            f"that silently drops a type is the defect f0158e31abd9 was filed for.")
    return wanted


def is_board_work(frontmatter: dict, types=None) -> bool:
    """Does this record belong on an agent's work board?

    Never raises on data: an unclassified type answers False. See `board_types`.
    """
    return str(frontmatter.get('type') or '').strip() in board_types(types)
