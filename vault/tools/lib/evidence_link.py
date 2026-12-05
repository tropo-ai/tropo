"""lib/evidence_link.py: the one link emitter for the evidence route (dev-spec f0150e5461af, Implementation 6).

Every destination ``tropo-evidence.py`` prints comes from :func:`link`. What it promises:

* **Verified.** A destination is printed only when the file exists, as a regular file, at the moment of printing.
  The path is made canonical first (``os.path.realpath``), so the printed destination and the JSON ``path`` name the
  same file a person's click opens.
* **Absolute, no scheme.** The destination is the absolute filesystem path, written as a local Markdown destination,
  never a ``file://`` URL.
* **Escaped once.** Every byte outside ``A-Z a-z 0-9 _ . - ~ /`` is percent-encoded, exactly once
  (``urllib.parse.quote``). Space, ``[``, ``]``, ``(``, ``)``, ``#``, ``?``, ``%``, ``&``, ``<``, ``>``, ``\\`` and
  non-ASCII letters therefore never appear raw, so the destination needs no angle brackets, carries no fragment or
  query, and decodes back to the exact path.
* **No fragment, ever.** Span coordinates are separate fields everywhere; this module has no way to add one.
* **Link text is the readable title, exactly as written**: every ASCII punctuation character is backslash-escaped,
  which CommonMark allows, so a title holding ``<https://...>``, ``<b>``, ``&amp;`` or ``*`` renders as those
  characters and never as a link, HTML, an entity or emphasis. Control characters become spaces, so a link stays
  on one line.
* **Not linked, said plainly.** A path holding a newline or another control character is never printed: the note
  says it cannot be linked and names the uid. A missing original reads B5's words, ``not on this machine``
  (:data:`lib.original_mark.ORIGINAL_NOT_HERE`); a missing record file says the same of the file.

Nothing here reads a file's contents, opens a network connection, or writes anything.
"""
from __future__ import annotations

import os
import urllib.parse
from dataclasses import dataclass
from typing import Optional

from lib.original_mark import ORIGINAL_NOT_HERE

#: Characters left unescaped in a destination: RFC 3986 unreserved characters and the path separator.
_SAFE = "/"


@dataclass(frozen=True)
class Link:
    """One destination, or the reason there is none.

    ``link`` is the markdown link and ``path`` the verified absolute filesystem path it points at; both are None
    when there is no link, and ``note`` then says why."""

    link: Optional[str]
    path: Optional[str]
    note: Optional[str]


def has_control(text: str) -> bool:
    """True when `text` holds a newline or any other C0/C1 control character."""
    return any(ord(ch) < 0x20 or 0x7F <= ord(ch) < 0xA0 for ch in text)


#: CommonMark's ASCII punctuation: any of these may be backslash-escaped, and then reads as itself.
ASCII_PUNCTUATION = frozenset("!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~")


def link_text(title: str) -> str:
    """The readable title as CommonMark link text that reads exactly as written: every ASCII punctuation character
    backslash-escaped (so no `<...>` autolink, inline HTML, entity, emphasis or code span forms), control
    characters as spaces."""
    text = "".join(" " if (ord(ch) < 0x20 or 0x7F <= ord(ch) < 0xA0) else ch for ch in str(title))
    return "".join("\\" + ch if ch in ASCII_PUNCTUATION else ch for ch in text)


def destination(path: str) -> str:
    """An absolute filesystem path as a local Markdown destination, percent-encoded once."""
    return urllib.parse.quote(path, safe=_SAFE)


def not_linked(*, original: bool) -> Link:
    """The row for a destination that does not exist here, in B5's words."""
    what = "original" if original else "file"
    return Link(None, None, f"{what} {ORIGINAL_NOT_HERE}")


def source_declined() -> Link:
    """An otherwise discoverable source whose structured metadata cannot be opened by this viewer."""
    return Link(None, None, "cannot be opened for this viewer")


def link(path, title: str, *, uid: str = "", original: bool = False) -> Link:
    """The verified local destination for `path`, as a markdown link whose text is `title`.

    `uid` names the record in a cannot-be-linked note; `original` says the file is an imported original, which
    only changes the wording of a not-here note."""
    if path is None:
        return not_linked(original=original)
    raw = os.fspath(path)
    if has_control(raw):
        return Link(None, None, f"cannot be linked: {uid} (its path holds a control character)")
    if not os.path.isabs(raw):
        return Link(None, None, f"cannot be linked: {uid} (its path is not absolute)")
    real = os.path.realpath(raw)
    if has_control(real):
        return Link(None, None, f"cannot be linked: {uid} (its path holds a control character)")
    if not os.path.isfile(real):
        return not_linked(original=original)
    text = link_text(title) or uid
    return Link(f"[{text}]({destination(real)})", real, None)


__all__ = ["Link", "destination", "has_control", "link", "link_text", "not_linked", "source_declined"]
