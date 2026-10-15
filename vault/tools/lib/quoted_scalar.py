"""quoted_scalar: read a double-quoted frontmatter scalar the way the walker wrote it (task f015e63ea47d).

The import walker writes every frontmatter string through ``_yaml_str``: a JSON-style
double-quoted scalar. Before L1 (f015e7123ab1) that meant ``json.dumps`` at its default,
so every non-ASCII character was spelled ``\\uXXXX`` and an astral character as a
surrogate pair; since L1 non-ASCII stays literal, but U+0085, U+2028, U+2029, DEL, the
other C1 controls, U+FFFE and U+FFFF are still spelled ``\\uXXXX``. The hand-written
readers (the walker's ``_parse_scalar``, which ``tropo-folder`` and ``tropo-extract``
reach, and the validator's and the indexer's ``get_scalar``) stripped the quotes and kept
the escape text, so a stored ``../Fiona\\u2019s notes.md`` named a file that does not
exist. This is the one decode they share, so they cannot disagree about one value.

``decode_double_quoted(body)`` takes the text BETWEEN the quotes (each reader keeps its
own rule for where the scalar ends) and returns it with the JSON escapes decoded:
``\\"``, ``\\\\``, ``\\/``, ``\\b``, ``\\f``, ``\\n``, ``\\r``, ``\\t`` and ``\\uXXXX``
(hex in either case), a high surrogate followed by a low one becoming the one astral
character. It reads the old escaped form and the new literal form to the same string.

DECISIONS, each one logged here because a reader may not raise on a stored file:

* No backslash, no change: a value with no escape comes back as the very same string
  every reader returned before this module existed.
* A malformed escape (``\\q``, ``\\u12``, ``\\uZZZZ``, a trailing backslash) and every
  escape YAML has but JSON does not (``\\N``, ``\\L``, ``\\P``, ``\\_``, ``\\0``,
  ``\\x41``, ``\\U0001F680``, ``\\e``, an escaped space) keep their backslash and are
  read as the text they are, exactly as before. The walker writes none of them; PyYAML
  would refuse the first group outright, and decoding the second is not what this task
  asked for.
* A lone surrogate (``\\udcff`` with no partner, or a high one followed by anything but
  a low one) and ``\\u0000`` keep their six characters of escape text. Decoded, neither
  survives the next step: a lone surrogate cannot be written as UTF-8, NUL is refused
  by every path call, and ``tropo-folder`` resolves a ``source_path`` with
  ``Path.resolve()``, which raises on both. A reader that turned a stored file into a
  crash would be worse than one that reads six characters of text, which is what every
  reader did before. (``json.loads`` and PyYAML do decode both; no filename on macOS can
  carry either, and the walker's own sidecar write fails on a lone surrogate before the
  sidecar exists.)

Stdlib only; no state.
"""

from __future__ import annotations

_SIMPLE_ESCAPES = {
    '"': '"',
    '\\': '\\',
    '/': '/',
    'b': '\b',
    'f': '\f',
    'n': '\n',
    'r': '\r',
    't': '\t',
}
_HEX_DIGITS = frozenset('0123456789abcdefABCDEF')


def closing_double_quote(value: str) -> int:
    """Index of the unescaped closing quote after value's opening quote, or -1.

    Scan the stored spelling before decoding: a backslash consumes the next character,
    so a quote after an odd backslash run is content and one after an even run closes.
    The caller retains its existing behavior for an unterminated scalar.
    """
    index = 1
    while index < len(value):
        if value[index] == '\\':
            index += 2
        elif value[index] == '"':
            return index
        else:
            index += 1
    return -1


def _hex4(text: str, start: int):
    """The number four hex digits spell at ``text[start:start + 4]``, or None."""
    chunk = text[start:start + 4]
    if len(chunk) == 4 and all(char in _HEX_DIGITS for char in chunk):
        return int(chunk, 16)
    return None


def decode_double_quoted(body: str) -> str:
    """Decode the JSON escapes in the inside of a double-quoted scalar. Never raises."""
    if '\\' not in body:
        return body
    out = []
    index = 0
    length = len(body)
    while index < length:
        char = body[index]
        if char != '\\':
            out.append(char)
            index += 1
            continue
        follower = body[index + 1] if index + 1 < length else ''
        if follower and follower in _SIMPLE_ESCAPES:
            out.append(_SIMPLE_ESCAPES[follower])
            index += 2
            continue
        if follower == 'u':
            code = _hex4(body, index + 2)
            if code is not None:
                if 0xD800 <= code <= 0xDBFF and body[index + 6:index + 8] == '\\u':
                    low = _hex4(body, index + 8)
                    if low is not None and 0xDC00 <= low <= 0xDFFF:
                        out.append(chr(0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00)))
                        index += 12
                        continue
                if code == 0 or 0xD800 <= code <= 0xDFFF:
                    out.append(body[index:index + 6])  # kept as written: see DECISIONS
                else:
                    out.append(chr(code))
                index += 6
                continue
        # Malformed, or an escape JSON does not have: the backslash is text.
        out.append('\\')
        index += 1
    return ''.join(out)
