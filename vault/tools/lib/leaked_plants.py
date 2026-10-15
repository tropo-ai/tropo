"""leaked_plants: is this unindexed source a test's leaked plant? One answer for every reader.

(Not named test_*.py on purpose: suite runners collect that pattern as tests.)

f015c532bd56 item 5, argus-a204's ruling (evt_b51c083be28ac6fe_00001912): an unindexed source
that git says is UNTRACKED and that is tagged test-fixture, or carries a known plant uid, is a
leaked test plant. Its cure is tropo-recycle.py, never an index write. The case: feed0001,
test_capability_chain_smoke's locked dev-spec plant, left in the primary tree by a killed run on
2026-09-29 (f015467d0a8f). It declares `owner: talos`, so the boot packet read it as talos's
unindexed work and prescribed `--only feed0001`, which would have indexed a fixture as a real
locked spec.

Two readers, one rule: the boot packet's unindexed-source diagnostic (lib/orient_boot_current.py)
names a plant and its cure, and the rebuild's missing-source pass (tropo-rebuild-index.py, item 1)
declines to index one. Untracked is said only when git says so: outside a repository, or when git
cannot answer, nothing is a plant and the source is ordinary unindexed work.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

#: Plants a test is known to write into a real vault (f015467d0a8f): a uid on this list that is
#: unindexed and untracked is a leaked plant even if its tags were edited away.
KNOWN_TEST_PLANT_UIDS = frozenset({'feed0001'})


def fixture_tagged(frontmatter: dict) -> bool:
    """True when `tags` names test-fixture, whichever way the reader handed the list back.

    boot_identity's reader keeps an inline YAML list as its text: feed0001's own
    `tags: [test-fixture]` reads as the string '[test-fixture]'. A YAML reader gives a list."""
    tags = frontmatter.get('tags')
    if not isinstance(tags, (list, tuple)):
        tags = [part.strip().strip('\'"') for part in str(tags or '').strip().strip('[]').split(',')]
    return 'test-fixture' in [str(tag).strip() for tag in tags]


def untracked(root, relative) -> bool:
    """True only when git, asked in `root`, lists no such tracked path."""
    try:
        listed = subprocess.run(['git', '-C', str(root), 'ls-files', '-z', '--', str(relative)],
                                capture_output=True, timeout=10, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return False
    return listed.returncode == 0 and not listed.stdout


def is_leaked_plant(root, relative, frontmatter: dict) -> bool:
    """An unindexed source that is UNTRACKED and tagged test-fixture, or a known plant uid."""
    if not (fixture_tagged(frontmatter) or str(frontmatter.get('uid')) in KNOWN_TEST_PLANT_UIDS):
        return False
    return untracked(Path(root), relative)


def recycle_cure(uid) -> str:
    """The one cure for a plant, as both readers print it."""
    return f'python3 vault/tools/tropo-recycle.py {uid} --reason "leaked test plant"'
