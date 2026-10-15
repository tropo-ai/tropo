"""The personal-contact rule for records about people: its one home (f015e652f0dc, amendment A).

`person` check 10 (`person-no-personal-contact`) calls `scan`, and so do `company` check 10
(`company-no-contact-details`) and `interaction` check 20 (`interaction-no-personal-contact`)
since ERM B2 (f01569bcd334, amendment A10), and so must every later type about people or
companies (the capsule-of-capsules rule of A12), so the rule is written once.

TWO B2 ADDITIONS (f01569bcd334, A10), neither of which changes what `person` is told:

  - `scan(..., allow_email_work=True)`. The one place an address is allowed,
    identifiers.email_work, is the person type's alone. Its default keeps B1's call
    `scan(fm, body, frontmatter_text)` unchanged; company and interaction pass False,
    because their capsules forbid every email address.
  - A WARN-tier street-address SHAPE: a street number, a street word and a place
    (221B Baker Street, London; 1600 Pennsylvania Avenue NW, Washington; 12 rue de
    Rivoli, 75001 Paris; Hauptstraße 5, 10115 Berlin). It is a shape, never a claim that
    a thing is an address, so it is a WARN with the message to remove it if it is one.

WHAT IS SCANNED. Every string in the record except the typed fields at their declared
paths, plus the body:

  - Exempt by field, at the top level of the frontmatter only: uid, principal,
    principal_uid, merged_into, member_of, refs, created, modified, capsule_version,
    schema_version, created_by_activation_uid.
  - Exempt by field, inside items of facts, affiliations and relationship_owners only:
    source, as_of, since, declared_on.
  - A same-named key anywhere else is scanned like any other text. Nothing is exempted
    by its lexical shape: 12345678 in a uid field is a uid, and in a fact it is a run of
    digits.
  - Identifier values are scanned, and so is the free-form metadata in
    identifier_sources (issuer and any other text).
  - Mapping keys, numbers and dates are scanned as text. YAML comments in the
    frontmatter are scanned as free text too: governance Rule 5 says "anywhere in the
    record", and a comment is in the record.

HOW SCANNED TEXT IS READ, in this order:

  1. Email addresses. An address anywhere except as the value of identifiers.email_work
     is an ERROR (anywhere at all when the caller passes allow_email_work=False).
  2. Phones, recognised before anything is stripped, so a phone-shaped value is never
     mistaken for something else (202.555.0123 is a phone, not a version). An
     unambiguous shape is an ERROR: a leading + and country code, or a national
     grouping with separators (US, UK, DE, IN, JP, and the trunk-0 grouping most
     national plans share).
  3. WARN: a street-address shape (f01569bcd334, A10), read after phones and before
     anything is stripped; its span is blanked so its digits are not read again below.
  4. Stripped, so they cannot reach the WARN tier: ISO dates and timestamps, dotted
     version strings, and year ranges (dddd-dddd, years 1800-2199). Hex is never
     stripped.
  5. WARN: a bare run of 7 to 15 digits (hyphen-joined groups count as one run) that is
     not phone-shaped: a registry number, a ZIP+4, an amount. The message says to remove
     it if it is a contact detail.

Findings print a masked form of what matched, so a validator log never becomes a second
copy of the contact detail it found.
"""
from __future__ import annotations

import datetime as _dt
import re
from typing import Iterator

ERROR = "ERROR"
WARN = "WARN"

#: Typed fields exempt at the TOP LEVEL of the frontmatter, and only there.
TOP_LEVEL_TYPED_FIELDS = frozenset({
    "uid", "principal", "principal_uid", "merged_into", "member_of", "refs",
    "created", "modified", "capsule_version", "schema_version", "created_by_activation_uid",
})
#: The item lists whose items carry typed keys.
ITEM_LISTS = ("facts", "affiliations", "relationship_owners")
#: Typed keys exempt INSIDE those items, and only there.
ITEM_TYPED_FIELDS = frozenset({"source", "as_of", "since", "declared_on"})
#: The one place an email address is allowed.
EMAIL_ALLOWED_PATH = "identifiers.email_work"

#: The pack's address pattern, unchanged.
EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")

_SEP = r"[ \t .\-/]"
#: Digits in an international number: E.164 caps a number at 15; a written "(0)" trunk
#: may add one.
_INTL_DIGITS = (8, 16)
#: Digits in a trunk-0 national number (the 0 included). Ten keeps a ZIP+4 (9 digits,
#: 02139-4307) out of the ERROR tier; a nine-digit number needs three groups.
_TRUNK_DIGITS = (9, 12)


def _phone_shapes() -> tuple:
    """(shape, pattern) pairs, each matched against unstripped text. Digit counts are
    enforced after matching, trimming trailing groups (see _accept)."""
    lead = r"(?<![\w.+/\-])"
    tail = r"(?![\w]|[.\-/:]\d)"
    return (
        # +44 7700 900123, +1 (202) 555-0123, +49 (0)30 12345678, +81-3-1234-5678,
        # +91 98765 43210, +447700900123
        # Each group after the first digit run starts at a separator or a bracket, so a long run of
        # digits splits one way only. The shape was `\+\d{1,3}(?:[sep]?(?:\(\d{1,4}\)|\d+)){1,7}`,
        # whose optional separator let one run split in thousands of ways: "+" and 36 digits then a
        # letter took 0.95 s and 48 digits 8.1 s (measured), growing roughly as the 7th power of the
        # run, so about 100 digits would take twenty minutes (extrapolated, not run). Digit counts are enforced
        # after matching (_accept), so this does not count them. Differentially tested against the
        # old shape on 140,000 random strings (51,000 with a finding): no difference.
        ("international", re.compile(
            r"(?<![\d+])\+\d+(?:[ \t .\-/]?\(\d{1,4}\)\d*|[ \t .\-/]\d+){0,7}" + tail)),
        # 202-555-0123, (202) 555-0123, 202.555.0123, 202 555 0123, 1-800-555-0199
        ("US", re.compile(
            lead + r"(?:1[ .\-])?(?:\(\d{3}\)[ \t ]?|\d{3}[ \t .\-])\d{3}[ \t .\-]\d{4}" + tail)),
        # India mobile without the trunk 0: 98765 43210
        ("IN mobile", re.compile(lead + r"[6-9]\d{4}[ \-]\d{5}" + tail)),
        # Trunk-0 national grouping, one separator throughout: UK 020 7946 0958, 07700 900123;
        # DE 030 1234 5678, 089/12345678; IN 011-2345-6789, 098765 43210; JP 03-1234-5678,
        # 090-1234-5678; FR 01 23 45 67 89
        ("national (trunk 0)", re.compile(
            lead + r"0\d{1,5}(?P<sep>[ \t .\-/])\d{2,8}(?:(?P=sep)\d{2,8}){0,3}" + tail)),
        # Trunk-0 with a bracketed or slashed area code, then one separator: (020) 7946 0958,
        # (030) 12345678, 089/1234 5678
        ("national (area code)", re.compile(
            lead + r"(?:\(0\d{1,4}\)[ \t ]?|0\d{1,4}/)\d{2,8}(?:(?P<sep2>[ \t \-])\d{2,8}(?:(?P=sep2)\d{2,8})?)?" + tail)),
    )


PHONE_SHAPES = _phone_shapes()

#: f01569bcd334 A10: the street words the address shape knows. English, French, German,
#: Spanish and Italian forms; a word missing here is a WARN the shape does not give, never
#: an ERROR it wrongly gives.
_STREET_WORDS = (
    r"(?:Street|St|Avenue|Ave|Road|Rd|Lane|Ln|Boulevard|Blvd|Drive|Dr|Way|Court|Ct|Place|Pl"
    r"|Square|Sq|Terrace|Close|Crescent|Parkway|Pkwy|Highway|Hwy|Row|Mews|Gardens|Walk)"
)
_ROMANCE_STREET_WORDS = r"(?:rue|avenue|boulevard|chemin|quai|impasse|allée|via|viale|calle|avenida|plaza)"
_GERMAN_STREET_SUFFIX = r"(?:straße|strasse|weg|allee|platz|gasse|ring|damm|ufer)"
_NAME = r"[A-ZÀ-ÖØ-Þ][\w'’.\-]*"
_PLACE = r"(?:\d{4,5}[ \t]+)?" + _NAME

#: (shape, pattern). Each needs a street number, a street word and a place after a comma.
ADDRESS_SHAPES = (
    # 221B Baker Street, London; 1600 Pennsylvania Avenue NW, Washington; 10 Downing St, London
    ("number, street, place", re.compile(
        r"(?<![\w.,\-])\d{1,5}[A-Za-z]?,?[ \t]+(?:" + _NAME + r"[ \t]+){0,4}" + _STREET_WORDS
        + r"\b\.?(?:[ \t]+(?:NW|NE|SW|SE|N|S|E|W)\b)?,[ \t]*" + _PLACE)),
    # 12 rue de Rivoli, 75001 Paris; 5 Via Roma, 00184 Roma
    ("number, street word first, place", re.compile(
        r"(?<![\w.,\-])\d{1,5}(?:[ \t]?(?:bis|ter))?,?[ \t]+(?i:" + _ROMANCE_STREET_WORDS + r")[ \t]+"
        r"(?:[\w'’\-]+[ \t]+){0,4}?" + _NAME + r",[ \t]*" + _PLACE)),
    # Hauptstraße 5, 10115 Berlin; Lindenweg 12a, Köln
    ("street, number, place", re.compile(
        r"(?<![\w.\-])" + r"[A-ZÄÖÜ][\wäöüß\-]*" + _GERMAN_STREET_SUFFIX + r"[ \t]+\d{1,4}[a-z]?,[ \t]*" + _PLACE)),
)

_GROUP = re.compile(r"\d+")

#: Stripped before the WARN tier (after phones are recognised).
_STRIP = (
    # ISO timestamps: 2026-10-03T21:31:52Z, 2026-10-03 21:31, with fractions and offsets
    re.compile(r"(?<!\d)\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:[.,]\d+)?)?(?:Z|[+\-]\d{2}:?\d{2})?(?!\d)"),
    # ISO dates: 2026-10-03
    re.compile(r"(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)"),
    # Dotted version strings: 1.102.0, v4.10, 0.1
    re.compile(r"(?<![\d.])v?\d{1,4}(?:\.\d{1,4}){1,3}(?!\d|\.\d)"),
    # Year ranges: 2019-2024
    re.compile(r"(?<![\d\-])(?:1[89]|2[01])\d{2}-(?:1[89]|2[01])\d{2}(?![\d\-])"),
)

#: A bare run of digits; hyphen-joined groups are one run (12-3456789, 02139-4307). A
#: decimal tail does not hide the run before it (1234567.89 is an amount).
_BARE_RUN = re.compile(r"(?<![\w.\-])\d+(?:-\d+)*(?![\w]|-\d)")
_BARE_DIGITS = (7, 15)


def _digits(text: str) -> int:
    return sum(len(g) for g in _GROUP.findall(text))


def _accept(shape: str, text: str) -> str | None:
    """The longest leading part of a phone-shaped match whose digit count is in range,
    trimming trailing groups, or None. A year or a count written after a number must not
    push the whole number out of range."""
    low, high = _INTL_DIGITS if shape == "international" else (
        _TRUNK_DIGITS if shape.startswith("national") else (10, 11))
    candidate = text.rstrip()
    while candidate:
        n = _digits(candidate)
        if low <= n <= high:
            if shape.startswith("national") and n == 9 and len(_GROUP.findall(candidate)) < 3:
                return None
            return candidate
        if n < low:
            return None
        cut = re.search(r"[ \t .\-/(]*\(?\d+\)?$", candidate)
        if not cut or cut.start() == 0:
            return None
        candidate = candidate[:cut.start()].rstrip()
    return None


def _mask(value: str) -> str:
    """Enough to find it in the record, not enough to dial or mail it."""
    if "@" in value:
        local, _, domain = value.partition("@")
        return f"{local[:1]}…@{domain}"
    digits = re.sub(r"\D", "", value)
    head = value.strip()[:3]
    return f"{head}…{digits[-2:]}"


def _blank(text: str, start: int, end: int) -> str:
    return text[:start] + " " * (end - start) + text[end:]


def find_phones(text: str) -> list[tuple[str, int, int, str]]:
    """[(shape, start, end, matched)] for every phone-shaped span, non-overlapping, first
    shape wins."""
    found: list[tuple[str, int, int, str]] = []
    work = text
    for shape, pattern in PHONE_SHAPES:
        for match in pattern.finditer(work):
            accepted = _accept(shape, match.group(0))
            if accepted is None:
                continue
            start, end = match.start(), match.start() + len(accepted)
            found.append((shape, start, end, accepted))
        for _shape, start, end, _m in found:
            work = _blank(work, start, end)
    return sorted(found, key=lambda f: f[1])


def find_addresses(text: str) -> list[tuple[str, int, int, str]]:
    """[(shape, start, end, matched)] for every street-address-shaped span, non-overlapping,
    first shape wins (f01569bcd334, A10)."""
    found: list[tuple[str, int, int, str]] = []
    work = text
    for shape, pattern in ADDRESS_SHAPES:
        for match in pattern.finditer(work):
            found.append((shape, match.start(), match.end(), match.group(0)))
        for _shape, start, end, _m in found:
            work = _blank(work, start, end)
    return sorted(found, key=lambda f: f[1])


#: What an email finding says, by whether the record's type allows identifiers.email_work.
_EMAIL_RULE_PERSON = f"only {EMAIL_ALLOWED_PATH} may hold an address"
_EMAIL_RULE_NONE = "this type allows no email address anywhere"


def scan_text(text: str, path: str, *, email_allowed: bool = False,
              email_rule: str = _EMAIL_RULE_PERSON) -> list[tuple[str, str, str]]:
    """The two tiers over one piece of scanned text: [(grade, path, message)]."""
    findings: list[tuple[str, str, str]] = []
    work = text
    for match in EMAIL.finditer(text):
        if not email_allowed:
            findings.append((ERROR, path, f"email address {_mask(match.group(0))} at {path}: "
                                          f"{email_rule}"))
        work = _blank(work, match.start(), match.end())
    for shape, start, end, matched in find_phones(work):
        findings.append((ERROR, path, f"phone number {_mask(matched)} ({shape} shape) at {path}"))
        work = _blank(work, start, end)
    for shape, start, end, matched in find_addresses(work):
        findings.append((WARN, path, f"a street-address shape ({matched.strip()[:3]}…, {shape}) at {path}: "
                                     f"a number, a street word and a place; remove it if it is a postal address"))
        work = _blank(work, start, end)
    for pattern in _STRIP:
        work = pattern.sub(lambda m: " " * len(m.group(0)), work)
    low, high = _BARE_DIGITS
    for match in _BARE_RUN.finditer(work):
        n = _digits(match.group(0))
        if low <= n <= high:
            findings.append((WARN, path, f"a run of {n} digits ({_mask(match.group(0))}) at {path} is not "
                                         f"phone-shaped (a registry number, a ZIP+4, an amount?); "
                                         f"remove it if it is a contact detail"))
    return findings


def _as_text(value) -> str | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (str, int, float)):
        return str(value)
    if isinstance(value, (_dt.date, _dt.datetime)):
        return value.isoformat()
    return None


def _path_part(key) -> str:
    """A mapping key as it appears in a finding's path. A key that is itself a contact detail is
    masked there too: the message masks what matched, and the path must not print the same
    detail whole (a validator log would become the second copy this module promises it never is)."""
    text = _as_text(key)
    if text is not None and scan_text(text, ""):
        return "<" + _mask(text) + ">"
    return str(key)


def _walk(value, path: str) -> Iterator[tuple[str, str]]:
    """Every scalar under `value` as (path, text), mapping keys included."""
    if isinstance(value, dict):
        for key, child in value.items():
            key_text = _as_text(key)
            child_path = f"{path}.{_path_part(key)}" if path else _path_part(key)
            if key_text is not None:
                yield f"{child_path} (key)", key_text
            yield from _walk(child, child_path)
    elif isinstance(value, list):
        for i, child in enumerate(value):
            yield from _walk(child, f"{path}[{i}]")
    else:
        text = _as_text(value)
        if text is not None:
            yield path, text


def scanned_strings(record: dict) -> Iterator[tuple[str, str]]:
    """The scan surface of a record's frontmatter: (path, text), typed fields excluded at
    their declared paths and nowhere else."""
    if not isinstance(record, dict):
        yield from _walk(record, "frontmatter")
        return
    for key, value in record.items():
        if key in TOP_LEVEL_TYPED_FIELDS:
            continue
        # The key is text too ("Mapping keys ... are scanned as text"): a nested key always was,
        # a top-level one never was, so a contact detail used as a frontmatter key passed unseen.
        key_text = _as_text(key)
        if key_text is not None:
            yield f"{_path_part(key)} (key)", key_text
        if key in ITEM_LISTS and isinstance(value, list):
            for i, item in enumerate(value):
                item_path = f"{key}[{i}]"
                if isinstance(item, dict):
                    for item_key, item_value in item.items():
                        if item_key in ITEM_TYPED_FIELDS:
                            continue
                        key_text = _as_text(item_key)
                        if key_text is not None:
                            yield f"{item_path}.{_path_part(item_key)} (key)", key_text
                        yield from _walk(item_value, f"{item_path}.{_path_part(item_key)}")
                else:
                    yield from _walk(item, item_path)
            continue
        yield from _walk(value, _path_part(key))


def frontmatter_comments(frontmatter_text: str) -> Iterator[tuple[str, str]]:
    """(path, text) for each YAML comment: a '#' at the start of a line or after
    whitespace, outside quotes."""
    for lineno, line in enumerate(frontmatter_text.splitlines(), start=1):
        quote = None
        prev = " "
        for i, ch in enumerate(line):
            if quote:
                if ch == quote:
                    quote = None
            elif ch in ("'", '"') and prev in " \t:[{,-":
                quote = ch
            elif ch == "#" and prev in " \t":
                yield f"frontmatter comment, line {lineno}", line[i + 1:]
                break
            prev = ch


def scan(record: dict, body: str, frontmatter_text: str | None = None, *,
         allow_email_work: bool = True) -> list[tuple[str, str, str]]:
    """[(grade, path, message)] for one record: its frontmatter strings (typed fields
    excepted), its body, and, when given, the comments in its raw frontmatter.

    allow_email_work (f01569bcd334, A10): True, the default, keeps the person type's one
    exception (an address as the value of identifiers.email_work), so B1's call is
    unchanged. A type that forbids every address (company, interaction) passes False."""
    rule = _EMAIL_RULE_PERSON if allow_email_work else _EMAIL_RULE_NONE
    findings: list[tuple[str, str, str]] = []
    for path, text in scanned_strings(record):
        findings.extend(scan_text(text, path, email_rule=rule,
                                  email_allowed=allow_email_work and path == EMAIL_ALLOWED_PATH))
    if body:
        findings.extend(scan_text(body, "body", email_rule=rule))
    if frontmatter_text:
        for path, text in frontmatter_comments(frontmatter_text):
            findings.extend(scan_text(text, path, email_rule=rule))
    return findings
