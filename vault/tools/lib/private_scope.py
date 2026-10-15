"""lib/private_scope.py: the private extraction scope's spellings, defined once (f015064996f3).

`private` is the Studio-neutral value and `argo-private` its synonym forever: no stored value
is rewritten (Mike, 2026-10-03, task f015064996f3). The private value used to be the literal
`argo-private`, the name of another Studio, so a customer Studio could not name its own private
records without failing validation. Private means "never ships silently", not "never leaves"
(studio memory f0154869c23e): a path that sends records out of the Studio holds a private
record back by default and names it in a loud warning.

STANDARD LIBRARY ONLY, on purpose. lib/segment.py re-exports this set and defines
`is_private` on it, next to `is_public_scope`; but segment imports lib/audience_context and,
through it, the third-party `cryptography` package. The validator, the release build, the
update manifest and the release-manifest validator import none of that and must not start to
for one set of words, so they read the set here. `.tropo/scripts/test-harness-check.py`
imports nothing from a Studio at all (it runs in a stranger's box on the standard library), so
it keeps a copy, which test_private_scope_f015064996f3 holds equal to this set.
"""
from __future__ import annotations

import re

PRIVATE_EXTRACTION_SCOPES = frozenset({"private", "argo-private"})

#: A private spelling as a whole word inside raw text a reader could not parse to one value: a
#: serialized node (`[ship, private]`), a tagged scalar, a scope line still carrying its
#: comment. Never a spelling inside a longer word (`argo-private-x`, `not-private`,
#: `privately`). Case-sensitive, as the release build's word matcher always was.
PRIVATE_SCOPE_WORD = re.compile(
    r"(?<![\w-])(?:"
    + "|".join(re.escape(s) for s in sorted(PRIVATE_EXTRACTION_SCOPES, key=len, reverse=True))
    + r")(?![\w-])"
)
