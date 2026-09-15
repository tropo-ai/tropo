"""The sealed briefing notes: one declared path, one reader, three callers.

`agents/tropo/briefing-package/current-release-notes.md` ships inside every box
and tells the recipient what this release is. Three places care whether it names
the release being built or fired, and until v1.98 each had its own answer:

  * `tropo-build-release.py` `step_3h_stamp_briefing_notes` — stamps it;
  * `tropo-build-candidate-box.py` — did not look at all, and exact-archive reuse
    goes through that lane, so the v1.97.0 package sealed the whole v1.96.0 notes;
  * `tropo-publish-release.py` `_verify_sealed_briefing_notes` — its own regex,
    reading the copy out of the zip at fire time, after staging had begun.

The v1.97 recovery cost 43m 20s, every verify instrument rebound and a second
founder signoff. Dev-spec f015be3da939 items 1-4: one function here, called by
all three, so the readers cannot drift apart again; the exact-archive lane
REFUSES rather than stamping, because a silent stamp is how this hid for a
release.
"""
from __future__ import annotations

import os
import re

#: The one declared path. Both former constants resolve to this.
BRIEFING_NOTES_REL = "agents/tropo/briefing-package/current-release-notes.md"

#: The command that stamps the briefing without building a release, named by
#: every refusal (spec item 4) and exercised by its own test.
STAMP_COMMAND = "python3 vault/tools/tropo-build-release.py --stamp-briefing {version}"

_RELEASE_VERSION = re.compile(r"^release_version:\s*(\S+)\s*$", re.MULTILINE)


def briefing_text(root) -> str | None:
    """The briefing under `root` (a source tree or an extracted box), or None."""
    path = os.path.join(str(root), BRIEFING_NOTES_REL)
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def briefing_version(text: str | None) -> str:
    """The version label the briefing declares — `v1.97.0` — or "" if it declares none."""
    if not text:
        return ""
    found = _RELEASE_VERSION.search(_frontmatter(text))
    return found.group(1).strip().strip("\"'") if found else ""


def _frontmatter(text: str) -> str:
    if not text.startswith("---\n"):
        return ""
    try:
        return text[4:text.index("\n---", 4)]
    except ValueError:
        return ""


def briefing_stamp_problem(version, *, root=None, text=None) -> str | None:
    """Does the briefing name `version`? Return one message, or None.

    Exactly one of `root` (a tree to read) or `text` (bytes already in hand, as
    the publisher has after reading the zip) is given. The version is compared
    on the mechanical field; `title` and `description` are checked too, because
    the stamp writes the first and refuses on the second — a box whose prose
    still names the previous release is the same defect wearing a different
    field.
    """
    if (root is None) == (text is None):
        raise ValueError("pass exactly one of root= or text=")
    label = f"v{str(version).lstrip('v')}"
    if root is not None:
        text = briefing_text(root)
        if text is None:
            return (f"{BRIEFING_NOTES_REL} is not there — it ships in the box, so a "
                    f"package cannot be assembled without it.")
    if not text.startswith("---\n"):
        return f"{BRIEFING_NOTES_REL} has no frontmatter, so nothing names a version."
    fm = _frontmatter(text)
    if not fm:
        return f"{BRIEFING_NOTES_REL} frontmatter is not closed."
    found = briefing_version(text)
    if not found:
        return (f"{BRIEFING_NOTES_REL} declares no `release_version:`, so the box "
                f"cannot show which release its notes describe.")
    if found != label:
        return (f"{BRIEFING_NOTES_REL} names {found}, but this build is {label}. The box "
                f"would ship the previous release's notes. Stamp it: "
                f"{STAMP_COMMAND.format(version=label.lstrip('v'))}")
    for key in ("title", "description"):
        line = re.search(rf"^{key}:(.*)$", fm, re.MULTILINE)
        if line and label not in line.group(1):
            return (f"{BRIEFING_NOTES_REL} `{key}:` does not name {label}. The stamp is "
                    f"mechanical for title, but description is authored prose and no build "
                    f"invents it — write it for {label}, then "
                    f"{STAMP_COMMAND.format(version=label.lstrip('v'))}")
    return None
