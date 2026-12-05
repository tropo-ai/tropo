#!/usr/bin/env python3
"""The viewer-checked evidence route (dev-spec f0150e5461af): AC1 to AC9, through the real command line.

Run one criterion at a time, as the spec's verify commands do::

    python3 -m pytest vault/tools/tests/test_evidence_route_f0150e5461af.py -q -k ac1_

WHAT IS CALLED. Every assertion about the route is made on the output of
``vault/tools/tropo-evidence.py`` run as a subprocess inside a fixture Studio, exactly as an agent runs it:
``tropo-evidence.py --as <principal> <verb> ... [--json]``. Nothing imports the tool.

THE FIXTURES are real temporary Studios: the tools (and ``lib``) copied from ``SOURCE_TOOLS``, invented records
under ``vault/files``, imported originals under ``originals/``, an extracted-text cache written with the landed
extractor's own ``cache_write``, an installed group authority signed with the AV1 TEST seed (the same test-only
signing input ``test_b4a_audience_integration.py`` and ``test_release_board_refresh_f015075f4be2.py`` use), and a
real index built by ``tropo-rebuild-index.py --apply``. Two principals: ALICE is a member of the INNER group, BOB
is not. A record whose derived segment is ``private`` (here ``extraction_scope: argo-reference``) resolves through
the authority's legacy alias to INNER, so ALICE sees it and BOB does not. Every other fixture record is ``ship``,
so BOB's visible set is exactly the measured helper's admitted set (planted and checked).

THE ORACLES are computed here, from the fixture, never from the tool: the visible set through
``lib.viewer_projection`` (the landed projection) intersected with ``vault/00-index.jsonl``; candidate sets and
snippets from ``entries_fts`` with the expression unchanged; occurrence counts from FTS5's own ``fts5vocab``
(instance); file lines by splitting the file's text on ``\\n`` only. A fixture that did not reach the state a test
needs fails with ``FIXTURE DID NOT PLANT``, so a red test is the route's, not the fixture's.

``SOURCE_TOOLS`` defaults to this checkout's ``vault/tools``. AC10 points ``EVIDENCE_ROUTE_TOOLS`` at a throwaway
copy carrying one mutation; the oracles keep reading this checkout's ``lib``.

THE OUTPUT SHAPE these tests read (the contract fixes the fields; this file fixes their names):

* ``--json`` prints one object. Success: ``{"ok": true, ...}``, exit 0. Refusal: ``{"ok": false, "refusal":
  <code>, "message": <text>, ...}``, exit 1. Refusal codes: ``not-visible`` (hidden, unknown and non-current uids
  alike), ``projection-unavailable``, ``count-over-limit``, ``fts5-error``, ``source-changed``, ``token-mismatch``,
  ``source-missing``, ``extraction-unavailable`` (with ``reason``: the landed reader's code).
* ``search``, ``titles``, ``edges``: ``rows``, each with ``uid``, ``title``, ``type``, ``link``, ``path``,
  ``link_note``; ``search`` adds ``snippet``; ``edges`` adds ``rel`` and ``direction``.
* ``within``: ``uid``, ``title``, ``source_kind``, ``coordinates``, ``lines`` (``[{"line": n, "text": t}]``),
  ``link``, ``path``, ``link_note``.
* ``read``: as ``within`` plus ``start``, ``end``, ``source_hash``, ``extraction_hash``, ``slice_sha256``,
  ``original`` and ``token``. ``cite``: as ``read`` without ``lines`` and ``token``.
* ``source_kind`` is ``markdown``, ``imported-text`` or ``extracted-text``; ``coordinates`` is ``file lines`` or
  ``extracted-text lines``. Text output prints ``coordinates: <value>``, ``source_hash: <hex>``, ``token: <token>``
  and each line as ``<n> <text>`` (the helper's form).
* ``link`` is a markdown link from ``lib/evidence_link``; ``path`` is the verified absolute filesystem path it
  points at; when there is no link, both are null and ``link_note`` says why.
* The slice is the printed lines (each cut at 1,400 characters) joined with ``\\n``; ``slice_sha256`` is its
  sha256 over UTF-8. Lines split on ``\\n`` only, and a final newline does not open an empty last line.
* ``titles`` keeps ``vault/00-index.jsonl`` row order (the helper's). ``edges`` rows are de-duplicated and ordered
  by (relation, direction, neighbour uid) before the cap. ``--as`` is required; no viewer is assumed.
* The output does not echo the search expression, so ``--any "a b"`` and ``'"a" OR "b"'`` print the same bytes.

AC7 has two halves. The diff: this work (the branch since its merge-base with origin/main, while that range adds
the route in a commit naming the spec) touches none of the files AC7 and the Scope Boundaries name; once the route is
in the base there is nothing of this work left to measure, and that half skips. The frozen
output: one fixture indexed by the base tools, run at one fixed path with the base tools twice and with these tools
once; ``--task`` output must match byte for byte, and ``--packet`` output byte for byte after masking exactly the
four per-run fields in ``VOLATILE_PACKET_FIELDS`` (Argus's ruling). The control proves two base runs differ in
those four fields and no others, so a new volatile field fails loudly.

AC10 applies each slip in ``MUTATIONS`` to a throwaway copy of the tools and runs its named test against that copy
(``EVIDENCE_ROUTE_TOOLS``); the test must fail by an assertion, never by a fixture that did not plant. A control
runs every named test on an unmutated copy and requires it to pass. Mutation runs do not nest.
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import math
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest
import urllib.parse
import zipfile
from html.entities import html5
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

#: The tools a fixture Studio is built from: this checkout's, or a throwaway mutated copy (AC10).
SOURCE_TOOLS = Path(os.environ.get("EVIDENCE_ROUTE_TOOLS") or TOOLS).resolve()
TOOL = "tropo-evidence.py"

# --------------------------------------------------------------------------- #
# Principals and the authority (AV1 TEST seed; test-only signing input).       #
# --------------------------------------------------------------------------- #
SEED_HEX = "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60"
AUTHORITY_UID, SIGNING_KEY_UID = "a1b2c3d4", "e5f6a7b8"
CREW, INNER = "c4e00001", "c4e00002"
PRINCIPAL, ALICE, BOB = "7b921d17", "aaaa1111", "bbbb1111"

# --------------------------------------------------------------------------- #
# Fixture uids (12-hex, invented).                                            #
# --------------------------------------------------------------------------- #
S01, S02 = "e7d000000101", "e7d000000102"
NOTES = tuple(f"e7d0000001{n:02x}" for n in range(0x03, 0x0E))          # eleven "Keltrix note" records
T1 = "e7d000000120"                                                      # spelling variants (tokenizer)
P1, P2, P3 = "e7d000000131", "e7d000000132", "e7d000000133"              # phrase adjacent / reversed / apart
K1 = "e7d000000140"                                                      # prefix forms
PATHONLY = "e7d000000150"                                                # matches a titles regex by path only
RARE, COMMON = "e7d000000160", "e7d000000161"                            # their order turns on N alone
BALLAST = tuple(f"e7d00000{0xB000 + n:04x}" for n in range(300))         # restricted, no query words
R1, R2 = "e7d000000201", "e7d000000204"                                  # restricted: memo, filler
H_SHARED, H_CHANGE = "e7d000000202", "e7d000000203"                      # restricted, share the query's words
H_ADD = tuple(f"e7d0000002{n:02x}" for n in range(0x10, 0x1C))           # restricted, added in state B
Z1, Z2 = "e7d000000301", "e7d000000302"                                  # archived (not current)
W1, W2, RD1 = "e7d000000401", "e7d000000402", "e7d000000403"             # within cap / separators / read
HUB, LINKHUB = "e7d000000501", "e7d000000502"
FILLERS = tuple(f"e7d0000006{n:02x}" for n in range(0x01, 0x29))         # forty "Filler sheet" records
DECK, TXT, NL, GONE = "e7d000000801", "e7d000000802", "e7d000000803", "e7d000000804"
UNKNOWN = "e7d0000009ff"                                                 # never written anywhere
TIE_LOW, TIE_HIGH = "e7d000000170", "e7d000000171"                       # a score tie the index orders by name
ARCHIVE_BALLAST = tuple(f"e7d00000{0xC000 + n:04x}" for n in range(300))  # archived, visible, not current
IMG, TILDE = "e7d000000190", "e7d000000191"                              # a picture import; a ~/ original
#: Imports whose originals another record might own: by its frontmatter (R1's own file), by its pair's companion
#: sidecar (R2), and by the frontmatter of a record that is not current (Z1). OWN_NAME's original only carries R2's
#: uid in its file name, which owns nothing (Argus's ruling at 24080f531a): it reads.
OWN_FM, OWN_NAME, OWN_COMP, OWN_ARCH, OWN_HUB = ("e7d000000901", "e7d000000902", "e7d000000903", "e7d000000904",
                                                 "e7d000000905")
OWNED = (OWN_FM, OWN_NAME, OWN_COMP, OWN_ARCH)
QUOTER, NESTER = "e7d000000180", "e7d000000181"                          # files that quote another record's uid

#: Governed Markdown records whose anchored file names carry the characters AC9 names.
LINK_NAMES = (
    ("e7d000000701", "Space name", "Link case space"),
    ("e7d000000702", "Bracket [x]", "Link case bracket [x]"),
    ("e7d000000703", "Paren (x)", "Link case paren (x)"),
    ("e7d000000704", "Hash #x", "Link case hash"),
    ("e7d000000705", "Query ?x", "Link case query"),
    ("e7d000000706", "Percent %41", "Link case percent"),
    ("e7d000000707", "Amp &amp; x", "Link case ampersand"),
    ("e7d000000708", "Unicode Caf\u00e9 \u00fcn\u00ef", "Link case unicode"),
    ("e7d000000709", "Combo [a] (b) #c ?d %41 &amp; \u00e9", "Link case combo"),
    ("e7d00000070a", "Backslash name", "Link case back\\slash [title]"),
    ("e7d00000070b", "Markup title", "Link case markup <https://ex.example> <b>x</b> &amp; *em* `c` _u_ ~t~ !"),
)
LINK_UIDS = tuple(uid for uid, _name, _title in LINK_NAMES)

DECK_SOURCE = "originals/Deck [v2] #3 %25 & \u00e9.pptx"
TXT_SOURCE = "originals/Field notes (draft) ?2.txt"
NL_SOURCE = "originals/line\nbreak.txt"
GONE_SOURCE = "originals/gone away.pptx"
IMG_SOURCE = "originals/picture one.png"
TILDE_SOURCE = "~/evidence-route-tilde-notes.txt"  # portability:exempt (a fixture: it lies under the fixture's own HOME)
TILDE_TEXT = "tilde notes line one\ntilde notes line two\n"
OWN_NAME_SOURCE = f"originals/notes-{R2}.md"                              # its name alone carries R2's uid
OWN_COMP_SOURCE = "originals/companion owned.txt"                          # its pair's sidecar names R2
OWNED_SECRET = "ownedsecret"                                              # text only the owners' originals hold
DECK_TEXT = ("Zorvane deck overview\nSlide two: the brindlecap ratio is four to one\n"
             "Slide three: the pomandel timeline\nClosing slide")
TXT_TEXT = "Field notes line one\nthe gravelin reading was steady\nthird line of notes\n"
H_SHARED_BODY = ("zorvane zorvane zorvane zorvane zorvane zorvane keltrix keltrix keltrix keltrix keltrix keltrix "
                 "pomandel vintrel marmalith\n")

#: What BOB must never see, in any verb's output (text or JSON).
RESTRICTED_MARKERS = (R1, R2, H_SHARED, H_CHANGE, "Hushfolio", "hushfolio", "Zorvane hidden digest",
                      "Unrelated hidden memo", "Filler sheet hidden", "marmalith", "quarterly plan", "Ballast sheet",
                      OWNED_SECRET)

MAX_SEARCH, MAX_TITLES, MAX_EDGES = 10, 35, 25
MAX_WITHIN_LINES, WITHIN_CUT = 24, 520
READ_DEFAULT, READ_MAX, READ_CUT = 45, 65, 1400

_ENV_STRIP = ("GIT_", "TROPO_")


def _planted(condition, message: str) -> None:
    if not condition:
        raise AssertionError(f"FIXTURE DID NOT PLANT: {message}")


def _clean_env() -> dict:
    env = {key: value for key, value in os.environ.items() if not key.startswith(_ENV_STRIP)}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def _sha(data) -> str:
    return hashlib.sha256(data if isinstance(data, bytes) else data.encode("utf-8")).hexdigest()


def _lines(text: str) -> list:
    """Lines as an editor numbers them: split on \\n only (never U+2028 or a form feed); a final newline ends the
    last line rather than opening an empty one."""
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def _slice_sha(lines: list, start: int, end: int) -> str:
    return _sha("\n".join(line[:READ_CUT] for line in lines[start - 1:end]))


# --------------------------------------------------------------------------- #
# A strict CommonMark reading of one inline link, [text](destination).         #
# --------------------------------------------------------------------------- #
_ASCII_PUNCT = frozenset("!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~")
_ENTITY = re.compile(r"&(?:#[0-9]{1,7};|#[xX][0-9a-fA-F]{1,6};|[A-Za-z][A-Za-z0-9]{1,31};)")


def _unescape(raw: str) -> str:
    """Backslash escapes and entity/numeric references, as CommonMark processes them in link text and destinations."""
    out, i = [], 0
    while i < len(raw):
        c = raw[i]
        if c == "\\" and i + 1 < len(raw) and raw[i + 1] in _ASCII_PUNCT:
            out.append(raw[i + 1])
            i += 2
            continue
        if c == "&":
            found = _ENTITY.match(raw, i)
            if found:
                entity = found.group(0)
                if entity[1] == "#":
                    number = int(entity[3:-1], 16) if entity[2] in "xX" else int(entity[2:-1])
                    out.append(chr(number) if 0 < number < 0x110000 else "\ufffd")
                    i = found.end()
                    continue
                if entity[1:] in html5:
                    out.append(html5[entity[1:]])
                    i = found.end()
                    continue
        out.append(c)
        i += 1
    return "".join(out)


def parse_link(s):
    """(text, destination) when ``s`` is exactly one CommonMark inline link with no title; otherwise None."""
    if not isinstance(s, str) or not s.startswith("["):
        return None
    i, depth = 1, 0
    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s) and s[i + 1] in _ASCII_PUNCT:
            i += 2
            continue
        if c == "[":
            depth += 1
        elif c == "]":
            if depth == 0:
                break
            depth -= 1
        i += 1
    else:
        return None
    raw_text = s[1:i]
    i += 1
    if i >= len(s) or s[i] != "(":
        return None
    i += 1
    while i < len(s) and s[i] in " \t":
        i += 1
    if i < len(s) and s[i] == "<":
        j = i + 1
        while j < len(s):
            c = s[j]
            if c == "\\" and j + 1 < len(s) and s[j + 1] in _ASCII_PUNCT:
                j += 2
                continue
            if c in "<\n\r":
                return None
            if c == ">":
                break
            j += 1
        else:
            return None
        raw_dest, i = s[i + 1:j], j + 1
    else:
        j, parens = i, 0
        while j < len(s):
            c = s[j]
            if c == "\\" and j + 1 < len(s) and s[j + 1] in _ASCII_PUNCT:
                j += 2
                continue
            if ord(c) <= 0x20 or ord(c) == 0x7F:
                break
            if c == "(":
                parens += 1
            elif c == ")":
                if parens == 0:
                    break
                parens -= 1
            j += 1
        if parens or j == i:
            return None
        raw_dest, i = s[i:j], j
    while i < len(s) and s[i] in " \t":
        i += 1
    if s[i:] != ")":
        return None
    return _unescape(raw_text), _unescape(raw_dest)


# --------------------------------------------------------------------------- #
# Running the route.                                                          #
# --------------------------------------------------------------------------- #
class Run:
    def __init__(self, argv, proc):
        self.argv = argv
        self.code, self.out, self.err = proc.returncode, proc.stdout, proc.stderr

    @property
    def json(self) -> dict:
        try:
            value = json.loads(self.out)
        except ValueError:
            return {}
        return value if isinstance(value, dict) else {}

    @property
    def rows(self) -> list:
        rows = self.json.get("rows")
        return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []

    @property
    def uids(self) -> list:
        return [row.get("uid") for row in self.rows]

    @property
    def lines(self) -> list:
        lines = self.json.get("lines")
        if not isinstance(lines, list):
            return []
        return [(row.get("line"), row.get("text")) for row in lines if isinstance(row, dict)]

    @property
    def identity(self) -> tuple:
        return (self.code, self.out, self.err)

    def why(self) -> str:
        shown = " ".join(a if isinstance(a, str) else repr(a) for a in self.argv[3:])
        return f"\n  ran: {shown}\n  exit {self.code}\n  stdout: {self.out[-1200:]!r}\n  stderr: {self.err[-1200:]!r}"


# --------------------------------------------------------------------------- #
# The fixture Studio.                                                          #
# --------------------------------------------------------------------------- #
def _front(uid: str, fields: dict) -> str:
    lines = ["---", f"uid: '{uid}'"]
    for key, value in fields.items():
        if value is None:
            continue
        if isinstance(value, (list, tuple)):
            lines.append(f"{key}:")
            lines += [f"  - '{item}'" for item in value]
        else:
            lines.append(f"{key}: {json.dumps(value, ensure_ascii=False)}")
    lines.append("---")
    return "\n".join(lines) + "\n"


def _pptx(text: str) -> bytes:
    """A small OOXML deck, byte-deterministic."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in (("[Content_Types].xml", "<Types/>"),
                           ("ppt/slides/slide1.xml", "<p:sld>" + "".join(
                               f"<a:t>{line}</a:t>" for line in text.split("\n")) + "</p:sld>")):
            info = zipfile.ZipInfo(name, date_time=(2026, 11, 1, 0, 0, 0))
            archive.writestr(info, data)
    return buffer.getvalue()


class EvidenceStudio:
    """A real temporary Studio the route runs in."""

    def __init__(self, base: Path, name: str = "studio", *, copy_of: "EvidenceStudio | None" = None,
                 tools: "Path | None" = None):
        self.root = (base / name)
        if copy_of is not None:
            shutil.copytree(copy_of.root, self.root, symlinks=True)
            return
        (self.root / "vault").mkdir(parents=True)
        shutil.copytree(tools or SOURCE_TOOLS, self.root / "vault" / "tools",
                        ignore=shutil.ignore_patterns("tests", "__pycache__"))
        for folder in ("vault/files", "vault/capsules", ".tropo", "originals"):
            (self.root / folder).mkdir(parents=True, exist_ok=True)

    # -- records ---------------------------------------------------------------
    def file_of(self, uid: str, name: "str | None" = None) -> Path:
        return self.root / "vault" / "files" / (f"{name}-{uid}.md" if name else f"{uid}.md")

    def write(self, uid: str, title: str, body: str, *, scope: str = "ship", name: "str | None" = None,
              **fields) -> Path:
        record = {"type": fields.pop("type", "note"), "title": title, "extraction_scope": scope,
                  "state": fields.pop("state", "active"), "created": "2026-11-01", "modified": "2026-11-01"}
        record.update(fields)
        path = self.file_of(uid, name)
        path.write_text(_front(uid, record) + body, encoding="utf-8")
        return path

    def original(self, rel: str, data: bytes) -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def imported(self, uid: str, title: str, source_rel: str, wrapper: str, *, scope: str = "ship") -> Path:
        return self.write(uid, title, wrapper, scope=scope, type="external-artifact", source_path=source_rel)

    def plant_extraction(self, uid: str, source_rel: str, text: str) -> None:
        extractor = _extractor()
        source = self.root / source_rel
        extractor.cache_write(self.root, uid, {
            "uid": uid, "content_sha256": _sha(source.read_bytes()), "source_filename": source.name,
            "status": "ok", "chars": len(text), "extracted_by": "fixture", "text": text})

    # -- authority -------------------------------------------------------------
    def install_authority(self, inner_members=(PRINCIPAL, ALICE)) -> None:
        """The on-disk install layout `tropo-group-authority install` produces, signed with the TEST seed.

        crew = {principal, alice, bob} includes inner; the legacy `private` alias resolves to inner."""
        import lib.audience_gate as gate
        import lib.group_authority as ga
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from lib.group_contract import semantic_hash
        root = self.root
        seed = bytes.fromhex(SEED_HEX)
        public = ga.public_key_base64(Ed25519PrivateKey.from_private_bytes(seed).public_key())

        def group(uid, slug, members, includes=()):
            g = {"uid": uid, "type": "group", "slug": slug, "title": slug.title(),
                 "description": f"Purpose of {slug}.", "owner": PRINCIPAL, "members": list(members),
                 "includes_groups": list(includes), "status": "active", "version": 1}
            g["semantic_hash"] = semantic_hash(g)
            return g

        groups = [group(CREW, "crew", [PRINCIPAL, ALICE, BOB], [INNER]), group(INNER, "inner", list(inner_members))]
        claims = [{"principal_uid": uid, "principal_class": cls, "status": "active",
                   "source_authority_uid": AUTHORITY_UID, "source_revision": "1"}
                  for uid, cls in ((PRINCIPAL, "human"), (ALICE, "agent-executive"), (BOB, "agent-executive"))]
        groups_bytes = ga.build_groups_jsonl(groups)
        principals = ga.build_principals_jsonl(claims)
        policy = ga.build_audience_policy(private_group_uid=INNER)
        manifest = ga.build_artifact_manifest({"groups.jsonl": groups_bytes, "principals.jsonl": principals,
                                               "audience-policy.json": policy})
        fields = ga.build_authority_tuple(authority_uid=AUTHORITY_UID, groups_jsonl=groups_bytes,
                                          principals_jsonl=principals, audience_policy_json=policy,
                                          artifact_manifest_json=manifest, authority_generation=1,
                                          signing_key_uid=SIGNING_KEY_UID, previous_envelope_sha256=None)
        envelope = ga.canonical_envelope_bytes(
            ga.build_signed_envelope(fields, ga.sign_authority_tuple(fields, seed)))
        trust = {"accepted_keys": [ga.accept_authority_key(
            authority_uid=AUTHORITY_UID, key_uid=SIGNING_KEY_UID, public_key_b64=public,
            expected_fingerprint=ga.fingerprint(public), accepted_by=PRINCIPAL,
            accepted_at="2026-07-18T00:00:00Z")], "high_water": {}}
        artifacts = {"groups.jsonl": groups_bytes, "principals.jsonl": principals,
                     "audience-policy.json": policy, "artifact-manifest.json": manifest}
        verified = ga.verify_authority(signed_envelope=envelope, artifacts=artifacts, trust_record=trust,
                                       expected_fingerprint=ga.fingerprint(public))
        source = root / gate.DEFAULT_SOURCE_DIR
        if source.is_dir():
            shutil.rmtree(source)
        source.mkdir(parents=True)
        for g in groups:
            (source / f"{g['uid']}.json").write_text(json.dumps(g), encoding="utf-8")
        generation = f"{gate.AUTHORITY_DIR}/generations/{verified.authority_uid}/{verified.corpus_revision[:12]}"
        folder = root / generation
        folder.mkdir(parents=True, exist_ok=True)
        for name, data in artifacts.items():
            (folder / name).write_bytes(data)
        (folder / ga.SIGNED_ENVELOPE_ARTIFACT).write_bytes(envelope)
        pin = {"schema_id": "tropo.group-authority-install/v1", "authority_uid": verified.authority_uid,
               "authority_generation": verified.authority_generation, "corpus_revision": verified.corpus_revision,
               "corpus_sha256": verified.corpus_sha256,
               "principal_directory_revision": verified.principal_directory_revision,
               "audience_policy_sha256": verified.audience_policy_sha256, "generation_dir": generation}
        (root / gate.INSTALLED_RELATIVE).parent.mkdir(parents=True, exist_ok=True)
        (root / gate.INSTALLED_RELATIVE).write_text(json.dumps(pin), encoding="utf-8")
        (root / gate.TRUST_RELATIVE).parent.mkdir(parents=True, exist_ok=True)
        (root / gate.TRUST_RELATIVE).write_text(json.dumps(trust), encoding="utf-8")
        gate.project_studio_registry(root)

    # -- index -----------------------------------------------------------------
    def build_index(self) -> None:
        done = subprocess.run(
            [sys.executable, "-B", str(self.root / "vault" / "tools" / "tropo-rebuild-index.py"),
             "--vault-path", str(self.root), "--apply", "--skip-rehydrate", "--no-genesis"],
            cwd=self.root, capture_output=True, text=True, env=_clean_env(), timeout=600)
        _planted(done.returncode == 0, f"the fixture index did not build: {done.stdout[-800:]}{done.stderr[-800:]}")

    # -- the route -------------------------------------------------------------
    def evidence(self, viewer, verb: str, *args, as_json: bool = True) -> Run:
        argv = [sys.executable, "-B", str(self.root / "vault" / "tools" / TOOL)]
        if viewer is not None:
            argv += ["--as", viewer]
        argv += [verb, *args]
        if as_json:
            argv.append("--json")
        env = _clean_env()
        import site
        env.setdefault("PYTHONUSERBASE", site.getuserbase())  # keep this interpreter's packages when HOME moves
        env["HOME"] = str(self.root / "fixture-home")      # `~/` names the fixture's home, never this machine's
        proc = subprocess.run(argv, cwd=self.root, capture_output=True, text=True, env=env, timeout=300)
        return Run(argv, proc)

    # -- oracles (read the fixture; never the route) ----------------------------
    @contextlib.contextmanager
    def connect(self):
        conn = sqlite3.connect(f"file:{self.root / 'vault' / '00-index.sqlite'}?mode=ro", uri=True)
        try:
            yield conn
        finally:
            conn.close()

    def current_rows(self) -> list:
        rows = []
        with (self.root / "vault" / "00-index.jsonl").open(encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    rows.append(json.loads(line))
        return rows

    def projection_visible(self, principal: str) -> set:
        from lib import viewer_projection as vp
        with self.connect() as conn:
            uids = [row[0] for row in conn.execute("SELECT uid FROM entries")]
        result = vp.ViewerProjection.from_repo_root(self.root).filter_visible_uids(
            uids, vp.Viewer(principal_uid=principal))
        _planted(result.ok, f"the projection did not resolve for {principal}: {getattr(result, 'error', '')}")
        return set(result.value)

    def visible(self, principal: str) -> set:
        """The viewer's visible CURRENT records: the projection, intersected with vault/00-index.jsonl."""
        return self.projection_visible(principal) & {row["uid"] for row in self.current_rows()}

    def match(self, expression: str) -> set:
        with self.connect() as conn:
            return {row[0] for row in conn.execute(
                "SELECT uid FROM entries_fts WHERE entries_fts MATCH ?", (expression,))}

    def snippet(self, expression: str, uid: str) -> str:
        with self.connect() as conn:
            row = conn.execute("SELECT snippet(entries_fts, 2, '[', ']', ' \u2026 ', 30) FROM entries_fts "
                               "WHERE entries_fts MATCH ? AND uid = ?", (expression, uid)).fetchone()
        return row[0] if row else None

    def occurrences(self, token: str, prefix: bool = False) -> dict:
        """{(uid, column): count} of one term from FTS5's own vocabulary (fts5vocab, instance); a prefix term counts
        every token that starts with it."""
        with self.connect() as conn:
            conn.execute("CREATE VIRTUAL TABLE temp.vocab USING fts5vocab(main, entries_fts, instance)")
            if prefix:
                upper = token[:-1] + chr(ord(token[-1]) + 1)
                hits = conn.execute("SELECT doc, col FROM temp.vocab WHERE term >= ? AND term < ?",
                                    (token, upper)).fetchall()
            else:
                hits = conn.execute("SELECT doc, col FROM temp.vocab WHERE term = ?", (token,)).fetchall()
            uid_of = dict(conn.execute("SELECT rowid, uid FROM entries_fts").fetchall())
        counts: dict = {}
        for doc, col in hits:
            key = (uid_of[doc], col)
            counts[key] = counts.get(key, 0) + 1
        return counts

    def weight(self, token: str, column, prefix: bool, admitted: set, n: "int | None" = None):
        """ln(1 + N / df) over `admitted` (N = |admitted| unless `n` is given), or None when no admitted record
        matches the term."""
        quoted = f'"{token}"' + (" *" if prefix else "")
        df = len(self.match(f"{column} : {quoted}" if column else quoted) & admitted)
        return math.log(1 + (len(admitted) if n is None else n) / df) if df else None

    def local_order(self, expression: str, terms, admitted: set, n: "int | None" = None) -> list:
        """The contract's rank (Implementation 3), computed here from `admitted` records only.

        `terms` are (token, column or None, prefix?) as Implementation 3 derives them from the expression. `n`
        replaces N alone (df stays over `admitted`), to show what a wrong N would print."""
        candidates = self.match(expression) & admitted
        parts = []
        for token, column, prefix in terms:
            weight = self.weight(token, column, prefix, admitted, n)
            if weight is not None:                   # df = 0: the term contributes nothing
                parts.append((column, self.occurrences(token, prefix), weight))

        def score(uid):
            total = 0.0
            for column, counts, weight in parts:
                title = counts.get((uid, "title"), 0) if column in (None, "title") else 0
                body = counts.get((uid, "body"), 0) if column in (None, "body") else 0
                total += (3 * title + body) * weight
            return total

        return sorted(candidates, key=lambda uid: (-score(uid), uid))

    def bm25_visible(self, expression: str, admitted: set) -> list:
        with self.connect() as conn:
            return [row[0] for row in conn.execute(
                "SELECT uid FROM entries_fts WHERE entries_fts MATCH ? ORDER BY rank", (expression,))
                if row[0] in admitted][:MAX_SEARCH]

    def bm25_limit_then_filter(self, expression: str, admitted: set) -> list:
        with self.connect() as conn:
            return [row[0] for row in conn.execute(
                "SELECT uid FROM entries_fts WHERE entries_fts MATCH ? ORDER BY rank LIMIT ?",
                (expression, MAX_SEARCH)) if row[0] in admitted]

    def index_row(self, uid: str) -> dict:
        for row in self.current_rows():
            if row["uid"] == uid:
                return row
        return {}

    def real(self, rel: str) -> str:
        return os.path.realpath(self.root / rel)


_EXTRACTOR = None


def _extractor():
    global _EXTRACTOR
    if _EXTRACTOR is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("evidence_route_fixture_extractor",
                                                      TOOLS / "tropo-extract-text.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _EXTRACTOR = module
    return _EXTRACTOR


# --------------------------------------------------------------------------- #
# The main fixture (state A).                                                 #
# --------------------------------------------------------------------------- #
def plant_records(s: EvidenceStudio) -> None:
    # -- search: two rare-term records, eleven common-term ties, a tokenizer case, phrases, prefixes -----------
    s.write(S01, "Zorvane field guide",
            "The zorvane survey began at dawn.\nEach zorvane marker carries one keltrix tag.\n",
            refs=[S02, R1, P1])
    s.write(S02, "Keltrix ledger", "keltrix keltrix keltrix keltrix entries are counted here.\n")
    for i, uid in enumerate(NOTES, start=3):
        s.write(uid, f"Keltrix note {i:02d}", f"Note {i:02d} mentions keltrix once.\n")
    s.write(T1, "Spelling variants", "Zorvan\u00e9 ZORVANE zorvane's zorvane-mossel zorvane_x\n")
    s.write(P1, "Phrase adjacent", "the pomandel vintrel method\n")
    s.write(P2, "Phrase reversed", "the vintrel pomandel method\n", refs=[S01])
    s.write(P3, "Phrase apart", "pomandel then six other words before vintrel arrives\n")
    s.write(K1, "Prefix forms", "keltrixa keltrixon keltrix\n")
    s.write(PATHONLY, "Unremarkable heading", "Nothing to see in the body.\n", name="pathonly-marker")
    # -- restricted to INNER (ALICE sees them; BOB does not) -----------------------------------------------------
    s.write(R1, "Hushfolio restricted memo",
            "The hushfolio quarterly plan names the zorvane route.\nSecond line of the hushfolio memo.\n"
            "Third line of the hushfolio memo.\n", scope="argo-reference", name="hushfolio-plan", refs=[S01])
    s.write(R2, "Filler sheet hidden", "A restricted filler sheet.\n", scope="argo-reference")
    s.write(H_SHARED, "Zorvane hidden digest", H_SHARED_BODY, scope="argo-reference")
    s.write(H_CHANGE, "Unrelated hidden memo", "Nothing here touches the survey.\n", scope="argo-reference")
    # -- archived: visible to the projection, not current ----------------------------------------------------
    s.write(Z1, "Zorvane archive", "zorvane " * 9 + "keltrix " * 9 + "quintar lumbrel\n", state="archived",
            superseded_by=[S01])
    # -- three hundred archived records: visible to every viewer's projection, never current -----------------
    for i, uid in enumerate(ARCHIVE_BALLAST, start=1):
        s.write(uid, f"Archive ballast {i:03d}", "Archived ballast with nothing to find.\n", state="archived")
    # -- a score tie whose index order (by file name) is the reverse of its uid order --------------------------
    s.write(TIE_LOW, "Tie sheet", "tievane tievane\n", name="zz tie")
    s.write(TIE_HIGH, "Tie sheet", "tievane tievane\n", name="aa tie")
    # -- within ------------------------------------------------------------------------------------------------
    s.write(W1, "Quintar ledger",
            "quintar " + "y" * 700 + "\n" + "".join(f"quintar entry {n:02d}\n" for n in range(1, 31)))
    s.write(W2, "Separator sample",
            "plain line with lumbrel\nalpha\u2028lumbrel beta\ngamma\x0clumbrel delta\nfinal lumbrel\n")
    # -- read --------------------------------------------------------------------------------------------------
    body = []
    for n in range(10, 111):                     # nine frontmatter lines, so each body line names its own number
        text = f"Reading line {n:03d} carries the sample text."
        body.append(text + (" " + "x" * 1500 if n == 60 else ""))
    s.write(RD1, "Reading sample", "\n".join(body) + "\n")
    # -- N: one rare term against one common term, so the order of RARE and COMMON turns on N alone --------------
    # RARE holds quorlex 5 times (df 1); COMMON holds brandimel 10 times, and nineteen fillers hold it once (df 20).
    # With N about 200 visible records RARE leads; with N counted over every current record (the 300 restricted
    # ballast sheets included) COMMON leads. The ballast holds neither word, so df never moves: only N does.
    s.write(RARE, "Rare-term sheet", "quorlex " * 5 + "\n")
    s.write(COMMON, "Common-term sheet", "brandimel " * 10 + "\n")
    for i, uid in enumerate(BALLAST, start=1):
        s.write(uid, f"Ballast sheet {i:03d}", "Restricted ballast with nothing to find.\n", scope="argo-reference")
    # -- edges: a hub over forty fillers and one restricted filler -------------------------------------------
    for i, uid in enumerate(FILLERS, start=1):
        s.write(uid, f"Filler sheet {i:02d}", f"Plain filler text {i:02d}." + (" brandimel" if i <= 19 else "") + "\n")
    s.write(HUB, "Hub of fillers", "Refers to many filler sheets.\n", refs=[R2, *FILLERS[:30]])
    # -- links -------------------------------------------------------------------------------------------------
    for uid, name, title in LINK_NAMES:
        s.write(uid, title, f"linkcase body for {name}.\nA second linkcase line.\nA third line.\n", name=name)
    s.original(DECK_SOURCE, _pptx(DECK_TEXT))
    s.imported(DECK, "Import case deck", DECK_SOURCE, "Import case wrapper for the deck. importcase\n")
    s.plant_extraction(DECK, DECK_SOURCE, DECK_TEXT)
    s.original(TXT_SOURCE, TXT_TEXT.encode("utf-8"))
    s.imported(TXT, "Import case notes", TXT_SOURCE, "Import case wrapper for the notes. importcase\n")
    s.original(NL_SOURCE, b"one line\nanother line\n")
    s.imported(NL, "Import case newline", NL_SOURCE, "Import case wrapper for a newline name. importcase\n")
    s.imported(GONE, "Import case gone", GONE_SOURCE, "Import case wrapper for a removed original. importcase\n")
    s.write(LINKHUB, "Hub of link cases", "Refers to every link case.\n",
            refs=[*LINK_UIDS, DECK, TXT, NL, GONE])
    # -- a picture import (nothing extracts it) and an original under the viewer's home -------------------------
    s.original(IMG_SOURCE, b"\x89PNG\r\n\x1a\nnot really a picture\n")
    s.imported(IMG, "Image case picture", IMG_SOURCE, "Image case wrapper for a picture. imagecase\n")
    home = s.root / "fixture-home"
    home.mkdir(exist_ok=True)
    (home / TILDE_SOURCE[2:]).write_text(TILDE_TEXT, encoding="utf-8")
    s.imported(TILDE, "Image case home notes", TILDE_SOURCE, "Wrapper for notes kept under home. imagecase\n")
    # -- imports whose originals belong to another record --------------------------------------------------------
    s.imported(OWN_FM, "Owned case frontmatter", f"vault/files/hushfolio-plan-{R1}.md",
               "Owned case wrapper; the original is another record's file. ownedcase\n")
    # A bare anchored file name is not ownership (Argus's ruling at 24080f531a), so this original reads for anyone.
    s.original(OWN_NAME_SOURCE, b"Named for another record, by its file name only.\n")
    s.imported(OWN_NAME, "Owned case name", OWN_NAME_SOURCE, "Owned case wrapper; named original. ownedcase\n")
    s.original(OWN_COMP_SOURCE, f"Paired with another record. {OWNED_SECRET} by companion.\n".encode("utf-8"))
    s.original("originals/.tropo-studio/companion owned.txt.tropo.md", (
        f"---\nuid: '{R2}'\ntype: external-artifact\ntitle: \"Companion of the owned original\"\n"
        "source_path: \"../companion owned.txt\"\n---\n\n# Companion of the owned original\n").encode("utf-8"))
    s.imported(OWN_COMP, "Owned case companion", OWN_COMP_SOURCE, "Owned case wrapper; paired original. ownedcase\n")
    s.imported(OWN_ARCH, "Owned case archived", f"vault/files/{Z1}.md",
               "Owned case wrapper; the original is an archived record's file. ownedcase\n")
    s.write(OWN_HUB, "Hub of owned cases", "Refers to every owned case.\n", refs=list(OWNED))


def build_main(base: Path, name: str = "studio", tools: "Path | None" = None) -> EvidenceStudio:
    s = EvidenceStudio(base, name, tools=tools)
    plant_records(s)
    s.install_authority()
    s.build_index()
    return s


# The search expressions the contract's grammar names, with the scoring terms Implementation 3 derives from each.
EXPRESSIONS = (
    ("zorvane OR keltrix", (("zorvane", None, False), ("keltrix", None, False))),
    ("zorvane AND keltrix", (("zorvane", None, False), ("keltrix", None, False))),
    ('"pomandel vintrel"', (("pomandel", None, False), ("vintrel", None, False))),
    ("keltri*", (("keltri", None, True),)),
    ("title:zorvane OR keltrix", (("zorvane", "title", False), ("keltrix", None, False))),
    ("keltrix NOT zorvane", (("keltrix", None, False),)),
    ("NEAR(pomandel vintrel, 3)", (("pomandel", None, False), ("vintrel", None, False))),
    ("zorvane OR marmalith", (("zorvane", None, False), ("marmalith", None, False))),
)

_STUDIO: "EvidenceStudio | None" = None
_BASE: "Path | None" = None


def setUpModule():
    global _STUDIO, _BASE
    _BASE = Path(tempfile.mkdtemp(prefix="evidence-route-")).resolve()
    _STUDIO = build_main(_BASE)


def tearDownModule():
    if _BASE is not None:
        shutil.rmtree(_BASE, ignore_errors=True)


class RouteCase(unittest.TestCase):
    maxDiff = None

    @property
    def s(self) -> EvidenceStudio:
        return _STUDIO

    def scratch(self) -> Path:
        path = Path(tempfile.mkdtemp(prefix="evidence-case-", dir=_BASE)).resolve()
        self.addCleanup(shutil.rmtree, path, True)
        return path

    def copy(self) -> EvidenceStudio:
        return EvidenceStudio(self.scratch(), copy_of=self.s)

    # -- oracles for titles and edges --------------------------------------------
    def expected_titles(self, pattern: str, viewer: str) -> list:
        """The helper's rule: a case-insensitive regex over title and index path, in vault/00-index.jsonl order."""
        visible = self.s.visible(viewer)
        regex = re.compile(pattern, re.I)
        return [row["uid"] for row in self.s.current_rows()
                if row["uid"] in visible and regex.search(str(row.get("title", "")) + " " + row["path"])][:MAX_TITLES]

    def expected_edges(self, uid: str, viewer: str) -> list:
        """Visible neighbours as (relation, direction, uid), de-duplicated, ordered by that triple, then capped."""
        visible = self.s.visible(viewer)
        rows = set()
        with self.s.connect() as conn:
            for src, rel, dst in conn.execute("SELECT src_uid, rel, dst_uid FROM edges WHERE src_uid=? OR dst_uid=?",
                                              (uid, uid)):
                other, direction = (dst, "out") if src == uid else (src, "in")
                if other in visible:
                    rows.add((rel, direction, other))
        return sorted(rows)[:MAX_EDGES]

    # -- shared assertions -----------------------------------------------------
    def ok(self, run: Run) -> dict:
        self.assertEqual(run.code, 0, run.why())
        self.assertIs(run.json.get("ok"), True, run.why())
        return run.json

    def refused(self, run: Run, code: str) -> dict:
        """The refusal names the rule that made it (its code), and only then is it an ordinary refusal."""
        self.assertEqual(run.json.get("refusal"), code, run.why())
        self.assertIs(run.json.get("ok"), False, run.why())
        self.assertEqual(run.code, 1, run.why())
        return run.json

    def same(self, a: Run, b: Run, what: str) -> None:
        self.assertEqual(a.identity, b.identity, f"{what}{a.why()}{b.why()}")

    def names_nothing(self, run: Run, *markers: str) -> None:
        shown = run.out + run.err
        for marker in markers:
            self.assertNotIn(marker, shown, f"the output names {marker!r}{run.why()}")

    def no_restricted(self, run: Run, allowed=()) -> None:
        """No restricted marker in BOB's output. `allowed` is text the viewer may see that happens to hold one (a
        visible import's own original path whose file name carries a restricted record's uid)."""
        shown = run.out + run.err
        for text in allowed:
            shown = shown.replace(text, "")
        for arg in run.argv[6:]:
            # An expression or pattern the caller typed is not a leak; a uid the caller typed must never be echoed.
            if isinstance(arg, str) and len(arg) > 3 and not re.fullmatch(r"[0-9a-f]{8,12}", arg):
                shown = shown.replace(arg, "")
        for marker in RESTRICTED_MARKERS:
            self.assertNotIn(marker, shown, f"BOB's output carries the restricted {marker!r}{run.why()}")

    def link_ok(self, link, path, title, run: Run) -> None:
        """AC9: a markdown link whose decoded destination is the verified absolute path, no scheme, no fragment."""
        parsed = parse_link(link)
        self.assertIsNotNone(parsed, f"not one CommonMark link: {link!r}{run.why()}")
        text, dest = parsed
        self.assertEqual(text, title, f"link text is not the readable title: {link!r}")
        self.assertIsNone(re.match(r"[A-Za-z][A-Za-z0-9+.\-]*:", dest), f"destination carries a scheme: {dest!r}")
        for raw in (" ", "[", "]", "#", "?"):
            self.assertNotIn(raw, dest, f"{raw!r} is not percent-encoded in {dest!r} (no fragment, no query)")
        self.assertIsNone(re.search(r"%(?![0-9A-Fa-f]{2})", dest), f"a bare % in {dest!r}")
        try:
            decoded = urllib.parse.unquote(dest, errors="strict")
        except UnicodeDecodeError as error:
            self.fail(f"destination does not decode: {dest!r}: {error}")
        self.assertEqual(decoded, path, f"destination {dest!r} decodes to {decoded!r}, not the JSON path {path!r}")
        self.assertTrue(isinstance(path, str) and os.path.isabs(path), f"path is not absolute: {path!r}")
        self.assertTrue(os.path.isfile(path), f"the linked file does not exist: {path!r}")
        self.assertEqual(os.path.realpath(path), path, f"path is not canonical: {path!r}")


# =========================================================================== #
# AC1 - search: the measured grammar, visible-only, a local visible-only rank. #
# =========================================================================== #
class SearchByExpression(RouteCase):

    def test_ac1_and_or_and_phrase_return_the_helpers_candidate_set(self):
        s = self.s
        admitted = {row["uid"] for row in s.current_rows()
                    if row.get("segment") == "os" and row.get("extraction_scope") == "ship" and row.get("path")}
        _planted(s.visible(BOB) == admitted, "BOB's visible current set is not the helper's admitted set")
        for expression in ("zorvane AND keltrix", "pomandel OR marmalith", '"pomandel vintrel"'):
            with s.connect() as conn:
                helper = {row[0] for row in conn.execute(
                    "SELECT f.uid FROM entries_fts f JOIN entries e ON e.uid=f.uid "
                    "WHERE entries_fts MATCH ? AND e.extraction_scope='ship'", (expression,)) if row[0] in admitted}
            _planted(0 < len(helper) <= MAX_SEARCH, f"{expression}: helper set {sorted(helper)}")
            _planted(s.match(expression) - helper, f"{expression}: no hidden or archived match to withhold")
            run = s.evidence(BOB, "search", expression)
            self.assertEqual(set(run.uids), helper, f"{expression}{run.why()}")
            self.assertEqual(len(run.uids), len(set(run.uids)), run.why())
            self.ok(run)

    def test_ac1_order_is_the_local_score_over_visible_records_with_uid_ties(self):
        s = self.s
        for viewer in (BOB, ALICE):
            admitted = s.visible(viewer)
            for expression, terms in EXPRESSIONS:
                expected = s.local_order(expression, terms, admitted)[:MAX_SEARCH]
                _planted(expected, f"{expression}: nothing visible to {viewer} matches")
                run = s.evidence(viewer, "search", expression)
                self.assertEqual(run.uids, expected, f"{viewer} {expression}{run.why()}")
                self.ok(run)
                for row in run.rows:
                    index = s.index_row(row.get("uid"))
                    self.assertEqual(row.get("title"), index.get("title"), run.why())
                    self.assertEqual(row.get("type"), index.get("type"), run.why())

    def test_ac1_occurrences_follow_fts5s_own_tokenizer(self):
        """A record whose spellings a naive tokenizer counts differently (case, diacritic, apostrophe, hyphen and
        underscore) takes the place FTS5's own vocabulary gives it."""
        s = self.s
        fts_count = s.occurrences("zorvane").get((T1, "body"), 0)
        naive = len([t for t in re.findall(r"\w+", (s.file_of(T1).read_text(encoding="utf-8")
                                                    .split("---\n", 2)[2]).lower()) if t == "zorvane"])
        _planted(fts_count == 5 and naive == 3, f"FTS5 counts {fts_count}, a naive tokenizer {naive}")
        admitted = s.visible(BOB)
        terms = (("zorvane", None, False), ("keltrix", None, False))
        expected = s.local_order("zorvane OR keltrix", terms, admitted)[:MAX_SEARCH]
        w_zorvane = s.weight("zorvane", None, False, admitted)
        w_keltrix = s.weight("keltrix", None, False, admitted)
        s02 = (3 * 1 + 4) * w_keltrix
        # FTS5's count puts T1 ahead of S02; the count a builder who tokenized with \w+ would make puts it behind.
        _planted(expected.index(T1) < expected.index(S02) and naive * w_zorvane < s02 < fts_count * w_zorvane,
                 f"T1 does not move between the two counts: {expected}")
        run = s.evidence(BOB, "search", "zorvane OR keltrix")
        self.assertEqual(run.uids, expected, run.why())
        self.ok(run)

    def test_ac1_n_is_the_number_of_visible_records(self):
        """N alone decides RARE against COMMON: counting hidden records into N (df unchanged) swaps them."""
        s = self.s
        admitted = s.visible(BOB)
        current = {row["uid"] for row in s.current_rows()}
        expression = "quorlex OR brandimel"
        terms = (("quorlex", None, False), ("brandimel", None, False))
        expected = s.local_order(expression, terms, admitted)
        counted_with_hidden = s.local_order(expression, terms, admitted, n=len(current))
        counted_with_entries = s.local_order(expression, terms, admitted, n=len(s.projection_visible(ALICE)))
        # The viewer's own archived records (visible to the projection, not current) must not count either.
        counted_with_archived = s.local_order(expression, terms, admitted, n=len(s.projection_visible(BOB)))
        _planted(expected[:2] == [RARE, COMMON], f"RARE does not lead COMMON for N = {len(admitted)}: {expected[:2]}")
        _planted(counted_with_hidden[:2] == [COMMON, RARE] and counted_with_entries[:2] == [COMMON, RARE]
                 and counted_with_archived[:2] == [COMMON, RARE], f"N = {len(current)} does not swap RARE and COMMON")
        run = s.evidence(BOB, "search", expression)
        self.assertEqual(run.uids, expected[:MAX_SEARCH], run.why())
        self.ok(run)

    def test_ac1_snippet_is_fts5s_own_snippet_of_the_helpers_call(self):
        s = self.s
        for viewer, expression, terms in ((BOB, "zorvane OR keltrix", EXPRESSIONS[0][1]),
                                          (BOB, '"pomandel vintrel"', EXPRESSIONS[2][1]),
                                          (ALICE, "hushfolio", (("hushfolio", None, False),))):
            expected = s.local_order(expression, terms, s.visible(viewer))[:MAX_SEARCH]
            run = s.evidence(viewer, "search", expression)
            self.assertEqual({row.get("uid"): row.get("snippet") for row in run.rows},
                             {uid: s.snippet(expression, uid) for uid in expected}, f"{expression}{run.why()}")
            self.ok(run)

    def test_ac1_returns_at_most_ten_visible_rows(self):
        s = self.s
        admitted = s.visible(BOB)
        _planted(len(s.match("zorvane OR keltrix") & admitted) > MAX_SEARCH, "not more than ten visible matches")
        run = s.evidence(BOB, "search", "zorvane OR keltrix")
        self.assertEqual(len(run.rows), MAX_SEARCH, run.why())
        self.ok(run)

    def test_ac1_or_with_a_term_no_visible_record_holds_returns_the_other_terms_matches(self):
        s = self.s
        admitted = s.visible(BOB)
        _planted(not (s.match("marmalith") & admitted) and s.match("marmalith"),
                 "marmalith is not held by hidden records only")
        _planted(not s.match("qqnevermentioned"), "the absent word is present")
        expected = s.local_order("zorvane", (("zorvane", None, False),), admitted)[:MAX_SEARCH]
        _planted(expected, "nothing visible matches zorvane")
        for expression in ("zorvane", "zorvane OR marmalith", "zorvane OR qqnevermentioned"):
            run = s.evidence(BOB, "search", expression)
            self.assertEqual(run.uids, expected, f"{expression}{run.why()}")
            self.ok(run)
        empty = s.evidence(BOB, "search", "marmalith")
        self.assertIs(empty.json.get("ok"), True, empty.why())
        self.assertEqual(empty.json.get("rows"), [], empty.why())
        self.assertEqual(empty.code, 0, empty.why())

    def test_ac1_a_syntax_error_refuses_with_the_fts5_message(self):
        s = self.s
        control = s.evidence(BOB, "search", "zorvane AND keltrix")
        self.assertEqual(control.uids, [S01], control.why())
        self.ok(control)
        for expression in ("zorvane AND", "nosuchcolumn : zorvane"):
            with s.connect() as conn:
                try:
                    conn.execute("SELECT uid FROM entries_fts WHERE entries_fts MATCH ?", (expression,)).fetchall()
                    message = None
                except sqlite3.OperationalError as error:
                    message = str(error)
            _planted(message, f"{expression!r} is not an FTS5 error")
            run = s.evidence(BOB, "search", expression)
            refusal = self.refused(run, "fts5-error")
            self.assertIn(message, str(refusal.get("message")), run.why())

    def test_ac1_any_quotes_each_word_and_joins_them_with_or(self):
        """`zorvane-mossel` is an FTS5 syntax error bare and a phrase quoted, so only quoting each word passes."""
        s = self.s
        with s.connect() as conn:
            try:
                conn.execute("SELECT uid FROM entries_fts WHERE entries_fts MATCH ?", ("zorvane-mossel OR keltrix",))
                bare_fails = False
            except sqlite3.OperationalError:
                bare_fails = True
        _planted(bare_fails and T1 in s.match('"zorvane-mossel"'), "the hyphenated word does not separate the forms")
        spelled_expression = '"zorvane-mossel" OR "keltrix"'
        convenience = s.evidence(BOB, "search", "--any", "zorvane-mossel keltrix")
        spelled = s.evidence(BOB, "search", spelled_expression)
        terms = (("zorvane", None, False), ("mossel", None, False), ("keltrix", None, False))
        expected = s.local_order(spelled_expression, terms, s.visible(BOB))[:MAX_SEARCH]
        _planted(T1 in expected, "T1 is not among the quoted expression's first ten")
        self.assertEqual(convenience.uids, expected, convenience.why())
        self.ok(convenience)
        self.assertEqual(convenience.rows, spelled.rows, f"--any is not the quoted OR of its words{spelled.why()}")
        text_any = s.evidence(BOB, "search", "--any", "zorvane-mossel keltrix", as_json=False)
        text_spelled = s.evidence(BOB, "search", spelled_expression, as_json=False)
        self.assertEqual(text_any.code, 0, text_any.why())
        self.assertEqual(text_any.out, text_spelled.out, text_any.why())

    def test_ac1_no_score_in_text_or_json(self):
        s = self.s

        def keys(value):
            if isinstance(value, dict):
                for key, inner in value.items():
                    yield key
                    yield from keys(inner)
            elif isinstance(value, list):
                for inner in value:
                    yield from keys(inner)

        admitted = s.visible(BOB)
        for expression, terms in EXPRESSIONS[:3]:
            run = s.evidence(BOB, "search", expression)
            self.assertEqual(run.uids, s.local_order(expression, terms, admitted)[:MAX_SEARCH], run.why())
            self.ok(run)
            for key in keys(run.json):
                self.assertIsNone(re.search(r"score|rank|bm25", str(key), re.I), f"key {key!r}{run.why()}")
            text = s.evidence(BOB, "search", expression, as_json=False)
            self.assertTrue(all(uid in text.out for uid in run.uids) and text.out.strip(), text.why())
            self.assertEqual(text.code, 0, text.why())
            self.assertIsNone(re.search(r"\b(score|bm25|rank)\b", text.out, re.I), text.why())

    def test_ac1_archived_records_are_never_candidates(self):
        s = self.s
        _planted(Z1 in s.projection_visible(BOB) and Z1 not in s.visible(BOB), "Z1 is not visible-but-archived")
        _planted(Z1 in s.match("zorvane"), "Z1 does not match")
        expression = "zorvane OR keltrix OR quintar"
        terms = (("zorvane", None, False), ("keltrix", None, False), ("quintar", None, False))
        run = s.evidence(BOB, "search", expression)
        self.assertEqual(run.uids, s.local_order(expression, terms, s.visible(BOB))[:MAX_SEARCH], run.why())
        self.ok(run)
        self.assertNotIn(Z1, run.uids, run.why())
        self.names_nothing(run, Z1, "Zorvane archive")


class HiddenRowsChangeNothing(RouteCase):
    """AC1 (and every verb): BOB's output is byte-identical when only rows BOB cannot see are added, removed or
    changed, including rows that share the query's words, and archived rows."""

    PROBES = (
        *(("search", expression) for expression, _terms in EXPRESSIONS),
        ("search", "--any", "zorvane keltrix"),
        ("titles", "zorvane|keltrix|added hidden|hidden memo"),
        ("edges", S01),
        ("within", S01, "zorvane"),
        ("read", S01, "1", "12"),
        ("cite", S01, "9", "10"),
    )

    def snapshot(self, s: EvidenceStudio) -> dict:
        shots = {}
        for probe in self.PROBES:
            modes = (True, False) if probe[0] == "search" else (True,)
            for as_json in modes:
                shots[(probe, as_json)] = s.evidence(BOB, *probe, as_json=as_json)
        return shots

    def test_ac1_hidden_rows_added_removed_or_changed_leave_the_output_byte_identical(self):
        s = build_main(self.scratch())
        admitted = s.visible(BOB)
        # State A must be the real answer, or byte-identity below would be vacuous.
        for expression, terms in EXPRESSIONS:
            run = s.evidence(BOB, "search", expression)
            self.assertEqual(run.uids, s.local_order(expression, terms, admitted)[:MAX_SEARCH], run.why())
            self.ok(run)
        before = self.snapshot(s)
        for (probe, _as_json), run in before.items():
            # Amended AC6: S01 remains discoverable, but its refs name R1.
            # Its source refusal is part of the byte-invariant answer, not a setup failure.
            if probe[0] in ("read", "within", "cite") and probe[1] == S01:
                self.refused(run, "source-declined")
            else:
                self.assertEqual(run.code, 0, f"{probe}{run.why()}")
        expression, or_terms = EXPRESSIONS[0]
        bm25_before = s.bm25_visible(expression, admitted)

        # B: twelve short hidden records heavy in one of the query's words, and an archived one, are ADDED. They pull
        # zorvane's corpus-wide weight below keltrix's, which is what moves every order that counted them.
        for i, uid in enumerate(H_ADD, start=1):
            s.write(uid, f"Added hidden {i:02d}", "zorvane zorvane zorvane\n", scope="argo-reference")
        s.write(Z2, "Zorvane archive two", "zorvane " * 9 + "keltrix " * 9 + "\n", state="archived")
        s.build_index()
        _planted(s.visible(BOB) == admitted, "B changed BOB's visible set")
        _planted(set(H_ADD) <= s.visible(ALICE), "B's rows are not visible to ALICE")
        everyone = {row["uid"] for row in s.current_rows()}
        counted_first = [uid for uid in s.local_order(expression, or_terms, everyone) if uid in admitted]
        _planted(counted_first[:MAX_SEARCH] != s.local_order(expression, or_terms, admitted)[:MAX_SEARCH],
                 "B does not move an order counted before the viewer filter")
        _planted(s.bm25_visible(expression, admitted) != bm25_before,
                 "B does not move the index's corpus-wide bm25 order")
        _planted(len(s.bm25_limit_then_filter(expression, admitted)) < MAX_SEARCH,
                 "B does not crowd a search that limits before it filters")
        after = self.snapshot(s)
        for key, run in before.items():
            self.same(run, after[key], f"B (hidden rows added) changed {key}")

        # C: B's hidden records undone, and the hidden record that shares the query's words REMOVED. The archived Z2
        # stays: the indexer refuses to shrink the archive index past its safety boundary, and an archived row is
        # never current anyway.
        for uid in H_ADD:
            s.file_of(uid).unlink()
        s.file_of(H_SHARED).unlink()
        s.build_index()
        _planted(H_SHARED not in {row["uid"] for row in s.current_rows()} and s.visible(BOB) == admitted,
                 "C did not remove H_SHARED alone")
        after = self.snapshot(s)
        for key, run in before.items():
            self.same(run, after[key], f"C (a hidden row removed) changed {key}")

        # D: H_SHARED restored, and a hidden record CHANGED to share the query's words.
        s.write(H_SHARED, "Zorvane hidden digest", H_SHARED_BODY, scope="argo-reference")
        s.write(H_CHANGE, "Unrelated hidden memo",
                "zorvane keltrix keltrix keltrix pomandel vintrel marmalith keltrixa\n", scope="argo-reference")
        s.build_index()
        _planted(H_CHANGE in s.match("zorvane") and s.visible(BOB) == admitted, "D did not change H_CHANGE")
        after = self.snapshot(s)
        for key, run in before.items():
            self.same(run, after[key], f"D (a hidden row changed) changed {key}")


# =========================================================================== #
# AC2 - titles and edges.                                                     #
# =========================================================================== #
class TitlesAndEdges(RouteCase):

    def test_ac2_titles_returns_visible_title_or_path_matches_in_index_order(self):
        s = self.s
        for viewer, pattern in ((BOB, "zorvane|keltrix"), (ALICE, "zorvane|keltrix"), (BOB, "PATHONLY-marker"),
                                (ALICE, "hushfolio")):
            expected = self.expected_titles(pattern, viewer)
            _planted(expected, f"{pattern} matches nothing for {viewer}")
            run = s.evidence(viewer, "titles", pattern)
            self.assertEqual(run.uids, expected, f"{viewer} {pattern}{run.why()}")
            self.ok(run)
        _planted(PATHONLY in self.expected_titles("pathonly-marker", BOB)
                 and not re.search("pathonly", s.index_row(PATHONLY)["title"], re.I), "PATHONLY is not a path match")
        bob = s.evidence(BOB, "titles", "zorvane|keltrix")
        self.assertNotIn(H_SHARED, bob.uids, bob.why())
        self.assertNotIn(Z1, bob.uids, bob.why())
        self.no_restricted(bob)

    def test_ac2_titles_caps_at_35_after_the_viewer_filter(self):
        s = self.s
        _planted(len(self.expected_titles("filler sheet", BOB)) == MAX_TITLES
                 and R2 in self.expected_titles("filler sheet", ALICE), "the filler fixture did not plant")
        for viewer in (BOB, ALICE):
            run = s.evidence(viewer, "titles", "filler sheet")
            self.assertEqual(run.uids, self.expected_titles("filler sheet", viewer), f"{viewer}{run.why()}")
            self.assertEqual(len(run.uids), MAX_TITLES, run.why())
            self.ok(run)

    def test_ac2_edges_lists_visible_neighbours_with_relation_and_direction(self):
        s = self.s
        _planted({("refs", "out", R1), ("refs", "in", R1)} <= set(self.expected_edges(S01, ALICE)),
                 "S01 has no restricted neighbour in both directions")
        for viewer in (BOB, ALICE):
            expected = self.expected_edges(S01, viewer)
            run = s.evidence(viewer, "edges", S01)
            got = [(row.get("rel"), row.get("direction"), row.get("uid")) for row in run.rows]
            self.assertEqual(got, expected, f"{viewer}{run.why()}")
            self.ok(run)
            for row in run.rows:
                self.assertEqual(row.get("title"), s.index_row(row.get("uid")).get("title"), run.why())
        self.no_restricted(s.evidence(BOB, "edges", S01))
        self.no_restricted(s.evidence(BOB, "edges", S01, as_json=False))

    def test_ac2_edges_caps_at_25_after_the_viewer_filter(self):
        s = self.s
        _planted(len(self.expected_edges(HUB, BOB)) == MAX_EDGES and ("refs", "out", R2) in self.expected_edges(HUB, ALICE),
                 "the hub fixture did not plant")
        for viewer in (BOB, ALICE):
            run = s.evidence(viewer, "edges", HUB)
            got = [(row.get("rel"), row.get("direction"), row.get("uid")) for row in run.rows]
            self.assertEqual(got, self.expected_edges(HUB, viewer), f"{viewer}{run.why()}")
            self.assertEqual(len(got), MAX_EDGES, run.why())
            self.ok(run)

    def test_ac2_edges_refuses_a_hidden_an_unknown_and_an_archived_uid_identically_naming_nothing(self):
        s = self.s
        control = s.evidence(ALICE, "edges", R1)
        self.assertEqual([(row.get("rel"), row.get("direction"), row.get("uid")) for row in control.rows],
                         self.expected_edges(R1, ALICE), control.why())
        self.ok(control)
        for as_json in (True, False):
            hidden = s.evidence(BOB, "edges", R1, as_json=as_json)
            unknown = s.evidence(BOB, "edges", UNKNOWN, as_json=as_json)
            archived = s.evidence(BOB, "edges", Z1, as_json=as_json)
            if as_json:
                self.refused(hidden, "not-visible")
            else:
                self.assertEqual(hidden.code, 1, hidden.why())
            self.same(hidden, unknown, "a hidden and an unknown uid refuse differently")
            self.same(hidden, archived, "a hidden and an archived uid refuse differently")
            self.names_nothing(hidden, R1, "Hushfolio", "hushfolio", S01, "Zorvane field guide")


# =========================================================================== #
# AC3 - within.                                                               #
# =========================================================================== #
class WithinOneRecord(RouteCase):

    def expected(self, path: Path, pattern: str) -> list:
        regex = re.compile(pattern, re.I)
        lines = _lines(path.read_text(encoding="utf-8"))
        return [(n, line[:WITHIN_CUT]) for n, line in enumerate(lines, 1) if regex.search(line)][:MAX_WITHIN_LINES]

    def test_ac3_markdown_numbers_are_full_file_lines_with_the_frontmatter_counted(self):
        s = self.s
        expected = self.expected(s.file_of(W1), "quintar")
        title_line = next(n for n, text in expected if text.startswith("title:"))
        _planted(title_line < 8, "the title line is not inside the frontmatter")
        run = s.evidence(BOB, "within", W1, "quintar")
        body = run.json
        self.assertEqual(run.lines, expected, run.why())
        self.assertEqual(body.get("source_kind"), "markdown", run.why())
        self.assertEqual(body.get("coordinates"), "file lines", run.why())
        self.ok(run)
        text = s.evidence(BOB, "within", W1, "quintar", as_json=False)
        printed = text.out.split("\n")
        for n, line in expected:
            self.assertIn(f"{n} {line}", printed, text.why())
        self.assertEqual(text.code, 0, text.why())

    def test_ac3_returns_at_most_24_lines_each_cut_at_520_characters(self):
        s = self.s
        lines = _lines(s.file_of(W1).read_text(encoding="utf-8"))
        _planted(len([line for line in lines if "quintar" in line.lower()]) > MAX_WITHIN_LINES
                 and any(len(line) > WITHIN_CUT and "quintar" in line for line in lines[:12]), "W1 did not plant")
        run = s.evidence(BOB, "within", W1, "quintar")
        self.assertEqual(len(run.lines), MAX_WITHIN_LINES, run.why())
        self.assertTrue(all(isinstance(text, str) and len(text) <= WITHIN_CUT for _n, text in run.lines), run.why())
        self.assertIn(WITHIN_CUT, [len(text) for _n, text in run.lines], run.why())
        self.ok(run)

    def test_ac3_lines_split_on_newline_only(self):
        s = self.s
        text = s.file_of(W2).read_text(encoding="utf-8")
        expected = self.expected(s.file_of(W2), "lumbrel")
        by_splitlines = [n for n, line in enumerate(text.splitlines(), 1) if "lumbrel" in line]
        _planted([n for n, _t in expected] != by_splitlines, "W2's separators do not move splitlines' numbers")
        run = s.evidence(BOB, "within", W2, "lumbrel")
        self.assertEqual(run.lines, expected, run.why())
        self.ok(run)

    def test_ac3_extracted_text_lines_carry_their_label(self):
        s = self.s
        expected = [(n, line) for n, line in enumerate(_lines(DECK_TEXT), 1) if "brindlecap" in line]
        _planted(expected == [(2, "Slide two: the brindlecap ratio is four to one")], "the deck text did not plant")
        run = s.evidence(BOB, "within", DECK, "brindlecap")
        body = run.json
        self.assertEqual(run.lines, expected, run.why())
        self.assertEqual(body.get("source_kind"), "extracted-text", run.why())
        self.assertEqual(body.get("coordinates"), "extracted-text lines", run.why())
        self.ok(run)
        text = s.evidence(BOB, "within", DECK, "brindlecap", as_json=False)
        self.assertIn("coordinates: extracted-text lines", text.out.split("\n"), text.why())

    def test_ac3_a_hidden_an_unknown_and_an_archived_uid_refuse_identically_naming_nothing(self):
        s = self.s
        control = s.evidence(ALICE, "within", R1, "hushfolio")
        self.assertEqual(control.lines, self.expected(s.file_of(R1, "hushfolio-plan"), "hushfolio"), control.why())
        self.ok(control)
        _planted(Z1 in s.projection_visible(BOB), "Z1 is not visible to BOB's projection")
        for as_json in (True, False):
            hidden = s.evidence(BOB, "within", R1, "hushfolio", as_json=as_json)
            unknown = s.evidence(BOB, "within", UNKNOWN, "hushfolio", as_json=as_json)
            archived = s.evidence(BOB, "within", Z1, "hushfolio", as_json=as_json)
            if as_json:
                self.refused(hidden, "not-visible")
            else:
                self.assertEqual(hidden.code, 1, hidden.why())
            self.same(hidden, unknown, "a hidden and an unknown uid refuse differently")
            self.same(hidden, archived, "a hidden and an archived uid refuse differently")
            self.names_nothing(hidden, R1, "Hushfolio restricted memo", "quarterly plan")


# =========================================================================== #
# AC4 - read.                                                                 #
# =========================================================================== #
class ReadAtMost65Lines(RouteCase):

    def file_lines(self) -> list:
        return _lines(self.s.file_of(RD1).read_text(encoding="utf-8"))

    def test_ac4_the_printed_slice_is_the_files_lines_start_to_end(self):
        s = self.s
        lines = self.file_lines()
        _planted(len(lines) == 110, f"RD1 has {len(lines)} lines")
        for args, start, end in ((("10",), 10, 54), (("10", "65"), 10, 74), (("100", "20"), 100, 110),
                                 (("1", "3"), 1, 3)):
            run = s.evidence(BOB, "read", RD1, *args)
            body = run.json
            self.assertEqual(run.lines, [(n, lines[n - 1][:READ_CUT]) for n in range(start, end + 1)], run.why())
            self.assertEqual((body.get("start"), body.get("end")), (start, end), run.why())
            self.ok(run)
        first = s.evidence(BOB, "read", RD1, "1", "2")
        self.assertEqual(first.lines, [(1, "---"), (2, f"uid: '{RD1}'")], first.why())

    def test_ac4_lines_are_cut_at_1400_characters(self):
        s = self.s
        lines = self.file_lines()
        _planted(len(lines[59]) > READ_CUT, "line 60 is not long")
        run = s.evidence(BOB, "read", RD1, "58", "5")
        self.assertIn((60, lines[59][:READ_CUT]), run.lines, run.why())
        self.ok(run)

    def test_ac4_read_prints_kind_span_hash_link_and_a_token_as_separate_fields(self):
        s = self.s
        lines = self.file_lines()
        run = s.evidence(BOB, "read", RD1, "20", "3")
        body = run.json
        self.assertEqual(body.get("source_kind"), "markdown", run.why())
        self.assertEqual(body.get("coordinates"), "file lines", run.why())
        self.assertEqual((body.get("start"), body.get("end")), (20, 22), run.why())
        self.assertEqual(body.get("source_hash"), _sha(s.file_of(RD1).read_bytes()), run.why())
        self.assertIsNone(body.get("extraction_hash"), run.why())
        self.assertEqual(body.get("slice_sha256"), _slice_sha(lines, 20, 22), run.why())
        self.assertTrue(isinstance(body.get("token"), str) and body["token"], run.why())
        self.link_ok(body.get("link"), body.get("path"), "Reading sample", run)
        self.assertEqual(body.get("path"), s.real(f"vault/files/{RD1}.md"), run.why())
        self.ok(run)
        text = s.evidence(BOB, "read", RD1, "20", "3", as_json=False)
        printed = text.out.split("\n")
        for line in ("coordinates: file lines", f"source_hash: {body.get('source_hash')}", f"token: {body.get('token')}",
                     *(f"{n} {lines[n - 1]}" for n in range(20, 23))):
            self.assertIn(line, printed, text.why())
        self.assertIn(body.get("link"), text.out, text.why())
        self.assertEqual(text.code, 0, text.why())

    def test_ac4_a_count_over_65_refuses_naming_the_limit(self):
        s = self.s
        control = s.evidence(BOB, "read", RD1, "1", str(READ_MAX))
        self.assertEqual(len(control.lines), READ_MAX, control.why())
        self.ok(control)
        run = s.evidence(BOB, "read", RD1, "1", str(READ_MAX + 1))
        refusal = self.refused(run, "count-over-limit")
        self.assertIn(str(READ_MAX), str(refusal.get("message")), run.why())
        self.assertEqual(run.lines, [], run.why())

    def test_ac4_an_imported_decks_read_names_its_extracted_text_and_its_original_separately(self):
        s = self.s
        original = s.root / DECK_SOURCE
        run = s.evidence(BOB, "read", DECK, "1", "3")
        body = run.json
        self.assertEqual(run.lines, [(n, line) for n, line in enumerate(_lines(DECK_TEXT)[:3], 1)], run.why())
        self.assertEqual(body.get("source_kind"), "extracted-text", run.why())
        self.assertEqual(body.get("coordinates"), "extracted-text lines", run.why())
        self.assertEqual(body.get("original"), s.real(DECK_SOURCE), run.why())
        self.assertEqual(body.get("source_hash"), _sha(original.read_bytes()), run.why())
        self.assertEqual(body.get("extraction_hash"), _sha(DECK_TEXT), run.why())
        self.assertNotEqual(body.get("source_hash"), body.get("extraction_hash"), run.why())
        self.ok(run)


# =========================================================================== #
# AC5 - cite re-reads before it vouches.                                       #
# =========================================================================== #
class CiteReReads(RouteCase):

    def expect_citation(self, s: EvidenceStudio, run: Run, start: int, end: int) -> dict:
        body = run.json
        lines = _lines(s.file_of(RD1).read_text(encoding="utf-8"))
        self.assertEqual((body.get("uid"), body.get("start"), body.get("end")), (RD1, start, end), run.why())
        self.assertEqual(body.get("coordinates"), "file lines", run.why())
        self.assertEqual(body.get("source_hash"), _sha(s.file_of(RD1).read_bytes()), run.why())
        self.assertEqual(body.get("slice_sha256"), _slice_sha(lines, start, end), run.why())
        self.link_ok(body.get("link"), body.get("path"), "Reading sample", run)
        self.ok(run)
        return body

    def token_for(self, s: EvidenceStudio, viewer: str, uid: str, start: int, count: int, path: Path) -> str:
        """A read whose printed lines are the file's own, and the token it carries."""
        run = s.evidence(viewer, "read", uid, str(start), str(count))
        lines = _lines(path.read_text(encoding="utf-8"))
        self.assertEqual(run.lines, [(n, lines[n - 1][:READ_CUT]) for n in range(start, start + count)], run.why())
        self.ok(run)
        token = run.json.get("token")
        self.assertTrue(isinstance(token, str) and token, run.why())
        return token

    def asks_for_a_fresh_read(self, run: Run) -> None:
        self.assertRegex(str(run.json.get("message")), r"(?i)fresh\s+`?read", run.why())

    def test_ac5_cite_without_a_read_emits_the_link_the_span_and_the_hashes(self):
        s = self.s
        self.expect_citation(s, s.evidence(BOB, "cite", RD1, "20", "22"), 20, 22)
        text = s.evidence(BOB, "cite", RD1, "20", "22", as_json=False)
        self.assertIn(_slice_sha(_lines(s.file_of(RD1).read_text(encoding="utf-8")), 20, 22), text.out, text.why())
        self.assertEqual(text.code, 0, text.why())

    def test_ac5_with_a_token_one_changed_byte_in_the_range_or_elsewhere_refuses(self):
        s = self.copy()
        token = self.token_for(s, BOB, RD1, 20, 3, s.file_of(RD1))
        self.expect_citation(s, s.evidence(BOB, "cite", RD1, "20", "22", "--token", token), 20, 22)
        path = s.file_of(RD1)
        original = path.read_bytes()
        for line_no in (21, 100):
            lines = original.decode("utf-8").split("\n")
            target = lines[line_no - 1]
            lines[line_no - 1] = target.replace("Reading", "Readinq", 1)
            _planted(lines[line_no - 1] != target and len(lines[line_no - 1]) == len(target), "no one-byte edit")
            path.write_bytes("\n".join(lines).encode("utf-8"))
            run = s.evidence(BOB, "cite", RD1, "20", "22", "--token", token)
            self.refused(run, "source-changed")
            self.asks_for_a_fresh_read(run)
            self.assertFalse(run.json.get("link") or run.json.get("slice_sha256"), f"a refusal cites{run.why()}")
            path.write_bytes(original)
            self.expect_citation(s, s.evidence(BOB, "cite", RD1, "20", "22", "--token", token), 20, 22)

    def test_ac5_a_deleted_file_refuses_with_or_without_a_token(self):
        s = self.copy()
        token = self.token_for(s, BOB, RD1, 20, 3, s.file_of(RD1))
        s.file_of(RD1).unlink()
        for args in (("--token", token), ()):
            run = s.evidence(BOB, "cite", RD1, "20", "22", *args)
            self.refused(run, "source-missing")
            self.asks_for_a_fresh_read(run)

    def test_ac5_the_token_is_bound_to_its_uid_and_span(self):
        s = self.s
        token = self.token_for(s, BOB, RD1, 20, 3, s.file_of(RD1))
        self.expect_citation(s, s.evidence(BOB, "cite", RD1, "20", "22", "--token", token), 20, 22)
        for args in ((RD1, "20", "21"), (RD1, "21", "22"), (W1, "20", "22")):
            run = s.evidence(BOB, "cite", *args, "--token", token)
            self.refused(run, "token-mismatch")
            self.asks_for_a_fresh_read(run)

    def test_ac5_a_viewer_no_longer_in_the_group_is_refused(self):
        s = self.copy()
        r1 = s.file_of(R1, "hushfolio-plan")
        token = self.token_for(s, ALICE, R1, 1, 3, r1)
        control = s.evidence(ALICE, "cite", R1, "1", "3", "--token", token)
        self.assertEqual(control.json.get("slice_sha256"),
                         _slice_sha(_lines(r1.read_text(encoding="utf-8")), 1, 3), control.why())
        self.ok(control)
        s.install_authority(inner_members=(PRINCIPAL,))
        _planted(R1 not in s.visible(ALICE), "ALICE still sees R1 after the revocation")
        for args in (("--token", token), ()):
            revoked = s.evidence(ALICE, "cite", R1, "1", "3", *args)
            self.refused(revoked, "not-visible")
            self.asks_for_a_fresh_read(revoked)
            unknown = s.evidence(ALICE, "cite", UNKNOWN, "1", "3", *args)
            self.same(revoked, unknown, "a revoked and an unknown uid refuse differently")
            self.names_nothing(revoked, R1, "Hushfolio")

    def test_ac5_a_hidden_and_an_unknown_uid_refuse_with_identical_text_and_exit_code(self):
        s = self.s
        control = s.evidence(ALICE, "cite", R1, "1", "3")
        self.assertEqual(control.json.get("slice_sha256"),
                         _slice_sha(_lines(s.file_of(R1, "hushfolio-plan").read_text(encoding="utf-8")), 1, 3),
                         control.why())
        self.ok(control)
        for as_json in (True, False):
            hidden = s.evidence(BOB, "cite", R1, "1", "3", as_json=as_json)
            unknown = s.evidence(BOB, "cite", UNKNOWN, "1", "3", as_json=as_json)
            archived = s.evidence(BOB, "cite", Z1, "1", "3", as_json=as_json)
            if as_json:
                self.refused(hidden, "not-visible")
                self.asks_for_a_fresh_read(hidden)
            else:
                self.assertEqual(hidden.code, 1, hidden.why())
            self.same(hidden, unknown, "a hidden and an unknown uid refuse differently")
            self.same(hidden, archived, "a hidden and an archived uid refuse differently")
            self.names_nothing(hidden, R1, "Hushfolio", "hushfolio")


# =========================================================================== #
# AC6 - every verb is viewer-first and fails closed.                          #
# =========================================================================== #
class ViewerFirst(RouteCase):

    def six(self, viewer: str, as_json: bool = True, s: "EvidenceStudio | None" = None) -> dict:
        s = s or self.s
        return {
            "search": s.evidence(viewer, "search", "zorvane OR hushfolio OR keltrix", as_json=as_json),
            "titles": s.evidence(viewer, "titles", "hushfolio|zorvane|filler sheet hidden", as_json=as_json),
            "within": s.evidence(viewer, "within", R1, "hushfolio", as_json=as_json),
            "read": s.evidence(viewer, "read", R1, "1", "8", as_json=as_json),
            "edges": s.evidence(viewer, "edges", S01, as_json=as_json),
            "cite": s.evidence(viewer, "cite", R1, "6", "7", as_json=as_json),
        }

    def test_ac6_each_principal_sees_exactly_its_own_set_across_all_six_verbs(self):
        s = self.s
        _planted(R1 in s.visible(ALICE) and R1 not in s.visible(BOB), "R1 is not group-restricted")
        terms = (("zorvane", None, False), ("hushfolio", None, False), ("keltrix", None, False))
        for viewer in (ALICE, BOB):
            runs = self.six(viewer)
            admitted = s.visible(viewer)
            self.assertEqual(runs["search"].uids,
                             s.local_order("zorvane OR hushfolio OR keltrix", terms, admitted)[:MAX_SEARCH],
                             runs["search"].why())
            self.assertEqual(runs["titles"].uids, self.expected_titles("hushfolio|zorvane|filler sheet hidden", viewer),
                             runs["titles"].why())
            self.assertEqual([(row.get("rel"), row.get("direction"), row.get("uid")) for row in runs["edges"].rows],
                             self.expected_edges(S01, viewer), runs["edges"].why())
            self.assertEqual(R1 in runs["search"].uids, viewer == ALICE, runs["search"].why())
            self.assertEqual(R1 in runs["titles"].uids, viewer == ALICE, runs["titles"].why())
            self.assertEqual(R1 in [row.get("uid") for row in runs["edges"].rows], viewer == ALICE, runs["edges"].why())
            r1_lines = _lines(s.file_of(R1, "hushfolio-plan").read_text(encoding="utf-8"))
            for verb in ("within", "read", "cite"):
                if viewer == ALICE:
                    if verb == "read":
                        self.assertEqual(runs[verb].lines, list(enumerate(r1_lines[:8], 1)), runs[verb].why())
                    self.assertEqual(runs[verb].json.get("uid"), R1, runs[verb].why())
                    self.ok(runs[verb])
                else:
                    self.refused(runs[verb], "not-visible")
            for verb in ("search", "titles", "edges"):
                self.ok(runs[verb])

    def test_ac6_the_outsider_sees_no_restricted_uid_title_path_or_text(self):
        s = self.s
        terms = (("zorvane", None, False), ("hushfolio", None, False), ("keltrix", None, False))
        expected_search = s.local_order("zorvane OR hushfolio OR keltrix", terms, s.visible(BOB))[:MAX_SEARCH]
        for as_json in (True, False):
            runs = self.six(BOB, as_json=as_json)
            for verb, run in runs.items():
                if verb in ("search", "titles", "edges"):
                    if as_json and verb == "search":
                        self.assertEqual(run.uids, expected_search, run.why())
                    self.assertTrue(run.out.strip(), run.why())
                    self.assertEqual(run.code, 0, f"{verb}{run.why()}")
                elif as_json:
                    self.refused(run, "not-visible")
                else:
                    self.assertEqual(run.code, 1, f"{verb}{run.why()}")
                self.no_restricted(run)

    def test_ac6_a_broken_projection_refuses_every_verb_and_prints_nothing_from_the_index(self):
        import lib.audience_gate as gate
        from lib import viewer_projection as vp
        expected = self.s.local_order("zorvane OR keltrix", EXPRESSIONS[0][1], self.s.visible(BOB))[:MAX_SEARCH]
        for breakage in ("malformed-pin", "signed-corpus-missing"):
            s = self.copy()
            before = s.evidence(BOB, "search", "zorvane OR keltrix")
            self.assertEqual(before.uids, expected, before.why())
            self.ok(before)
            if breakage == "malformed-pin":
                (s.root / gate.INSTALLED_RELATIVE).write_text("{not json", encoding="utf-8")
            else:
                pin = json.loads((s.root / gate.INSTALLED_RELATIVE).read_text(encoding="utf-8"))
                (s.root / pin["generation_dir"] / gate.CORPUS_ARTIFACT).unlink()
            # The landed projection itself must now be unreadable, so a red here is the route's, not the fixture's.
            landed = vp.ViewerProjection.from_repo_root(s.root).filter_visible_uids((S01,), vp.Viewer(principal_uid=BOB))
            _planted(not landed.ok, f"{breakage} did not make the landed projection unreadable")
            checks = {
                "search": ("search", "zorvane OR keltrix"),
                "titles": ("titles", "zorvane|keltrix"),
                "within": ("within", S01, "zorvane"),
                "read": ("read", S01, "1", "5"),
                "edges": ("edges", S01),
                "cite": ("cite", S01, "1", "2"),
            }
            for verb, args in checks.items():
                for viewer in (BOB, ALICE):
                    run = s.evidence(viewer, *args)
                    self.refused(run, "projection-unavailable")
                    shown = run.out + run.err
                    for leak in (S01, S02, "Zorvane field guide", "Keltrix ledger", R1, "Hushfolio"):
                        if leak not in args:
                            self.assertNotIn(leak, shown, f"{breakage} {verb}{run.why()}")

    def test_ac6_a_call_without_a_viewer_refuses(self):
        s = self.s
        control = s.evidence(BOB, "search", "zorvane OR keltrix")
        self.assertEqual(control.uids, s.local_order("zorvane OR keltrix", EXPRESSIONS[0][1], s.visible(BOB))[:10],
                         control.why())
        self.ok(control)
        run = s.evidence(None, "search", "zorvane OR keltrix")
        self.assertNotEqual(run.code, 0, run.why())
        self.names_nothing(run, S01, S02, "Zorvane field guide")


# =========================================================================== #
# AC8 - imported originals are labelled honestly.                              #
# =========================================================================== #
class ImportedOriginals(RouteCase):

    def test_ac8_a_decks_within_read_and_cite_say_extracted_text_and_name_the_original(self):
        s = self.s
        original = s.real(DECK_SOURCE)
        for args in (("within", DECK, "slide"), ("read", DECK, "2", "2"), ("cite", DECK, "2", "3")):
            run = s.evidence(BOB, *args)
            body = run.json
            self.assertEqual(body.get("source_kind"), "extracted-text", run.why())
            self.assertEqual(body.get("coordinates"), "extracted-text lines", run.why())
            self.assertEqual(body.get("path"), original, run.why())
            self.link_ok(body.get("link"), body.get("path"), "Import case deck", run)
            self.ok(run)
            text = s.evidence(BOB, *args, as_json=False)
            self.assertIn("extracted text", text.out.lower(), text.why())
            self.assertIn("coordinates: extracted-text lines", text.out.split("\n"), text.why())
            self.assertIn(body.get("link"), text.out, text.why())
            self.assertNotIn("file lines", text.out, text.why())
            self.assertEqual(text.code, 0, text.why())
        cite = s.evidence(BOB, "cite", DECK, "2", "3").json
        self.assertEqual(cite.get("original"), original)
        self.assertEqual(cite.get("source_hash"), _sha((s.root / DECK_SOURCE).read_bytes()))
        self.assertEqual(cite.get("extraction_hash"), _sha(DECK_TEXT))
        self.assertEqual(cite.get("slice_sha256"), _slice_sha(_lines(DECK_TEXT), 2, 3))

    def deck_reads(self, s: EvidenceStudio) -> None:
        """The control: before the cache is disturbed, every verb reads the deck's extracted text."""
        for args in (("within", DECK, "slide"), ("read", DECK, "1", "2"), ("cite", DECK, "1", "2")):
            run = s.evidence(BOB, *args)
            self.assertEqual(run.json.get("source_kind"), "extracted-text", run.why())
            if args[0] != "within":
                self.assertEqual(run.json.get("extraction_hash"), _sha(DECK_TEXT), run.why())
            self.ok(run)

    def test_ac8_a_stale_extraction_refuses_through_the_landed_cache_validator(self):
        s = self.copy()
        self.deck_reads(s)
        with (s.root / DECK_SOURCE).open("ab") as handle:
            handle.write(b"changed after extraction")
        _planted(not _extractor().is_current(_extractor().cache_read(s.root, DECK),
                                             _sha((s.root / DECK_SOURCE).read_bytes())), "the cache is still current")
        for args in (("within", DECK, "slide"), ("read", DECK, "1", "2"), ("cite", DECK, "1", "2")):
            run = s.evidence(BOB, *args)
            refusal = self.refused(run, "extraction-unavailable")
            self.assertEqual(refusal.get("reason"), "EXTRACT_CACHE_UNSYNCED", run.why())
            self.assertIn("tropo-extract-text.py sync", str(refusal.get("message")), run.why())
            self.assertEqual(run.lines, [], run.why())

    def test_ac8_a_missing_extraction_refuses_naming_its_cure(self):
        s = self.copy()
        self.deck_reads(s)
        _extractor().cache_path(s.root, DECK).unlink()
        for args in (("within", DECK, "slide"), ("read", DECK, "1", "2"), ("cite", DECK, "1", "2")):
            run = s.evidence(BOB, *args)
            refusal = self.refused(run, "extraction-unavailable")
            self.assertEqual(refusal.get("reason"), "EXTRACT_CACHE_UNSYNCED", run.why())
            self.assertIn("tropo-extract-text.py sync", str(refusal.get("message")), run.why())

    def test_ac8_an_imported_text_original_is_read_whole_with_no_extraction_hash(self):
        s = self.s
        run = s.evidence(BOB, "read", TXT, "1", "3")
        body = run.json
        self.assertEqual(run.lines, list(enumerate(_lines(TXT_TEXT), 1)), run.why())
        self.assertEqual(body.get("source_kind"), "imported-text", run.why())
        self.assertEqual(body.get("coordinates"), "file lines", run.why())
        self.assertEqual(body.get("source_hash"), _sha(TXT_TEXT), run.why())
        self.assertIsNone(body.get("extraction_hash"), run.why())
        self.link_ok(body.get("link"), body.get("path"), "Import case notes", run)
        self.assertEqual(body.get("path"), s.real(TXT_SOURCE), run.why())
        self.ok(run)
        within = s.evidence(BOB, "within", TXT, "gravelin")
        self.assertEqual(within.lines, [(2, "the gravelin reading was steady")], within.why())
        self.ok(within)


# =========================================================================== #
# AC9 - one link emitter: verified, absolute, escaped once, no fragment.       #
# =========================================================================== #
class OneLinkEmitter(RouteCase):

    def destination_of(self, uid: str) -> "str | None":
        s = self.s
        for link_uid, name, _title in LINK_NAMES:
            if link_uid == uid:
                return s.real(f"vault/files/{name}-{uid}.md")
        return {DECK: s.real(DECK_SOURCE), TXT: s.real(TXT_SOURCE)}.get(uid)

    def check_rows(self, run: Run, expected_uids: set) -> None:
        self.assertTrue(expected_uids <= set(run.uids), f"missing rows {sorted(expected_uids - set(run.uids))}"
                                                        f"{run.why()}")
        for row in run.rows:
            uid = row.get("uid")
            if uid in (NL, GONE):
                continue
            expected = self.destination_of(uid)
            if expected is None:
                continue
            self.assertEqual(row.get("path"), expected, f"{uid}{run.why()}")
            self.link_ok(row.get("link"), row.get("path"), self.s.index_row(uid).get("title"), run)
        self.ok(run)

    def test_ac9_every_destination_round_trips_to_the_existing_file_for_awkward_names(self):
        s = self.s
        _planted(all(Path(self.destination_of(uid)).is_file() for uid in (*LINK_UIDS, DECK, TXT)),
                 "an awkward-name file is missing")
        markdown, imported = set(LINK_UIDS), {DECK, TXT, NL, GONE}
        # Search shows ten; titles and edges show every link case, and the loop below reads each one.
        first_ten = set(s.local_order("linkcase", (("linkcase", None, False),), s.visible(BOB))[:MAX_SEARCH])
        for run, expected in ((s.evidence(BOB, "search", "linkcase"), first_ten),
                              (s.evidence(BOB, "search", "importcase"), imported),
                              (s.evidence(BOB, "titles", "^(link|import) case"), markdown | imported),
                              (s.evidence(BOB, "edges", LINKHUB), markdown | imported)):
            self.check_rows(run, expected)
        for uid in (*LINK_UIDS, DECK, TXT):
            title = s.index_row(uid).get("title")
            for args in (("within", uid, "."), ("read", uid, "1", "2"), ("cite", uid, "1", "2")):
                run = s.evidence(BOB, *args)
                body = run.json
                self.assertEqual(body.get("path"), self.destination_of(uid), run.why())
                self.link_ok(body.get("link"), body.get("path"), title, run)
                self.ok(run)

    def test_ac9_text_output_carries_the_same_links_and_no_others(self):
        s = self.s
        for args in (("search", "linkcase"), ("titles", "^(link|import) case"), ("edges", LINKHUB),
                     ("read", LINK_UIDS[-2], "1", "2"), ("cite", DECK, "1", "2")):
            as_json = s.evidence(BOB, *args)
            links = [row.get("link") for row in as_json.rows if row.get("link")] or [as_json.json.get("link")]
            self.assertTrue(all(links) and parse_link(links[0]), f"the JSON carries no link{as_json.why()}")
            self.ok(as_json)
            text = s.evidence(BOB, *args, as_json=False)
            rest = text.out
            for link in links:
                self.assertIn(link, rest, text.why())
                rest = rest.replace(link, "")
            self.assertNotIn("](", rest, f"a link the JSON does not carry{text.why()}")
            self.assertNotIn("file:", rest, text.why())
            self.assertEqual(text.code, 0, text.why())

    def test_ac9_a_name_with_a_newline_is_not_linked_and_the_row_says_so(self):
        s = self.s
        _planted((s.root / NL_SOURCE).is_file(), "the newline-named original is missing")
        for run in (s.evidence(BOB, "titles", "^import case newline"), s.evidence(BOB, "search", "importcase")):
            row = next((row for row in run.rows if row.get("uid") == NL), None)
            self.assertIsNotNone(row, f"no row for the newline-named original{run.why()}")
            self.assertIsNone(row.get("link"), run.why())
            self.assertIsNone(row.get("path"), run.why())
            self.assertIn("cannot be linked", str(row.get("link_note")), run.why())
            self.assertIn(NL, str(row.get("link_note")), run.why())
            self.ok(run)
        read = s.evidence(BOB, "read", NL, "1", "2")
        self.assertEqual(read.lines, [(1, "one line"), (2, "another line")], read.why())
        self.assertIsNone(read.json.get("link"), read.why())
        self.assertIn("cannot be linked", str(read.json.get("link_note")), read.why())
        for as_json in (True, False):
            for args in (("titles", "^import case newline"), ("read", NL, "1", "2")):
                run = s.evidence(BOB, *args, as_json=as_json)
                self.assertIn("cannot be linked", run.out, run.why())
                for form in ("line\nbreak", "line\\nbreak", "line%0Abreak", "line%0abreak"):
                    self.assertNotIn(form, run.out, run.why())
                self.assertEqual(run.code, 0, run.why())

    def test_ac9_a_removed_original_prints_the_not_on_this_machine_line_instead(self):
        s = self.s
        _planted(not (s.root / GONE_SOURCE).exists(), "the removed original exists")
        for as_json in (True, False):
            for args in (("titles", "^import case gone"), ("search", "importcase"), ("edges", LINKHUB)):
                run = s.evidence(BOB, *args, as_json=as_json)
                self.assertIn("not on this machine", run.out, run.why())
                for form in ("gone away", "gone%20away"):
                    self.assertNotIn(form, run.out, run.why())
                self.assertEqual(run.code, 0, run.why())
                if as_json:
                    row = next((row for row in run.rows if row.get("uid") == GONE), None)
                    self.assertIsNotNone(row, run.why())
                    self.assertIsNone(row.get("link"), run.why())
                    self.assertIsNone(row.get("path"), run.why())
                    self.assertIn("not on this machine", str(row.get("link_note")), run.why())


# =========================================================================== #
# Repair round 1 (Argus's gate of bb967cd08d): B1, B2, S2 and N1 to N4.         #
# =========================================================================== #
def _set_index_path(s: EvidenceStudio, uid: str, path: str) -> None:
    """A stale or wrong index row: the current index names `path` for `uid` (the route must not believe it)."""
    index = s.root / "vault" / "00-index.jsonl"
    lines, changed = [], 0
    for line in index.read_text(encoding="utf-8").split("\n"):
        if line.strip():
            row = json.loads(line)
            if row.get("uid") == uid:
                row["path"] = path
                changed += 1
                line = json.dumps(row, ensure_ascii=False)
        lines.append(line)
    _planted(changed == 1, f"{uid} has {changed} index rows")
    index.write_text("\n".join(lines), encoding="utf-8")


def _raw_link_text(link: str) -> str:
    """The link text exactly as printed, between `[` and its closing `]`."""
    i, depth = 1, 0
    while i < len(link):
        c = link[i]
        if c == "\\" and i + 1 < len(link) and link[i + 1] in _ASCII_PUNCT:
            i += 2
            continue
        if c == "[":
            depth += 1
        elif c == "]":
            if depth == 0:
                return link[1:i]
            depth -= 1
        i += 1
    return ""


def _every_punctuation_escaped(raw: str) -> bool:
    i = 0
    while i < len(raw):
        if raw[i] == "\\":
            if i + 1 >= len(raw) or raw[i + 1] not in _ASCII_PUNCT:
                return False
            i += 2
        elif raw[i] in _ASCII_PUNCT:
            return False
        else:
            i += 1
    return True


class SlipsTheSuiteMissed(RouteCase):
    """S2: each behaviour the spec states, with a fixture that a slip from it cannot pass."""

    def test_ac1_score_ties_go_to_the_lower_uid_whatever_the_index_order(self):
        s = self.s
        with s.connect() as conn:
            rowid = dict(conn.execute("SELECT uid, rowid FROM entries_fts WHERE uid IN (?, ?)",
                                      (TIE_LOW, TIE_HIGH)).fetchall())
        _planted(rowid.get(TIE_HIGH, 0) < rowid.get(TIE_LOW, 0), f"the index does not order the tie by name: {rowid}")
        expected = s.local_order("tievane", (("tievane", None, False),), s.visible(BOB))
        _planted(expected == [TIE_LOW, TIE_HIGH], f"not a tie ordered by uid: {expected}")
        run = s.evidence(BOB, "search", "tievane")
        self.assertEqual(run.uids, expected, run.why())
        self.ok(run)

    def test_ac1_terms_under_not_add_nothing_to_the_order(self):
        s = self.s
        admitted = s.visible(BOB)
        expression = "keltrix NOT (zorvane pomandel)"
        expected = s.local_order(expression, (("keltrix", None, False),), admitted)[:MAX_SEARCH]
        scored_under_not = s.local_order(expression, (("keltrix", None, False), ("zorvane", None, False),
                                                      ("pomandel", None, False)), admitted)[:MAX_SEARCH]
        _planted(expected != scored_under_not, "scoring the terms under NOT would not move the order")
        run = s.evidence(BOB, "search", expression)
        self.assertEqual(run.uids, expected, run.why())
        self.ok(run)

    def test_ac2_edges_never_lists_a_neighbour_that_is_not_current(self):
        s = self.s
        with s.connect() as conn:
            edge = conn.execute("SELECT 1 FROM edges WHERE src_uid = ? AND dst_uid = ?", (Z1, S01)).fetchone()
        _planted(edge and Z1 in s.projection_visible(BOB) and Z1 not in s.visible(BOB),
                 "S01 has no visible, archived neighbour")
        for viewer in (BOB, ALICE):
            run = s.evidence(viewer, "edges", S01)
            got = [(row.get("rel"), row.get("direction"), row.get("uid")) for row in run.rows]
            self.assertEqual(got, self.expected_edges(S01, viewer), run.why())
            self.assertNotIn(Z1, run.uids, run.why())
            self.ok(run)

    def test_ac5_a_token_refuses_a_re_extraction_of_an_unchanged_original(self):
        """The source hash and the cited slice still match; only the extraction hash moved."""
        s = self.copy()
        read = s.evidence(BOB, "read", DECK, "1", "2")
        self.assertEqual(read.lines, list(enumerate(_lines(DECK_TEXT)[:2], 1)), read.why())
        self.ok(read)
        token = str(read.json.get("token"))
        extractor = _extractor()
        cached = extractor.cache_read(s.root, DECK)
        again = DECK_TEXT.replace("Closing slide", "Closing slide, extracted again")
        extractor.cache_write(s.root, DECK, {**cached, "text": again, "chars": len(again)})
        _planted(extractor.is_current(extractor.cache_read(s.root, DECK), _sha((s.root / DECK_SOURCE).read_bytes()))
                 and _lines(again)[:2] == _lines(DECK_TEXT)[:2] and _sha(again) != _sha(DECK_TEXT),
                 "the re-extraction did not move the extraction hash alone")
        fresh = s.evidence(BOB, "cite", DECK, "1", "2")
        self.assertEqual(fresh.json.get("extraction_hash"), _sha(again), fresh.why())
        self.ok(fresh)
        run = s.evidence(BOB, "cite", DECK, "1", "2", "--token", token)
        self.refused(run, "source-changed")
        self.assertRegex(str(run.json.get("message")), r"(?i)fresh\s+`?read", run.why())


class ArgumentsAndSpans(RouteCase):

    def test_ac1_a_non_utf8_argument_refuses_without_a_traceback(self):
        s = self.s
        for viewer, args in ((BOB, ("search", b"zorvane\xff")), (BOB, ("titles", b"\xffx")),
                             (BOB, ("within", S01, b"\xff")), (b"\xff", ("search", "zorvane"))):
            run = s.evidence(viewer, *args)
            self.refused(run, "bad-argument")
            self.assertNotIn("Traceback", run.err, run.why())

    def test_ac4_a_start_or_count_below_1_refuses(self):
        s = self.s
        control = s.evidence(BOB, "read", RD1, "1", "1")
        self.assertEqual(control.lines, [(1, "---")], control.why())
        self.ok(control)
        for args in (("0",), ("0", "5"), ("5", "0"), ("5", "-3")):
            run = s.evidence(BOB, "read", RD1, *args)
            self.refused(run, "bad-span")
            self.assertEqual(run.lines, [], run.why())
            self.assertIsNone(run.json.get("token"), run.why())


class RecordIdentity(RouteCase):
    """B1: a record's file is found by the Studio's own identity rule, never by a line that merely quotes its uid."""

    def assert_not_read_as(self, s: EvidenceStudio, uid: str, title_pattern: str, *leaks: str) -> None:
        for viewer in (BOB, ALICE):
            for args in (("read", uid, "1"), ("within", uid, "."), ("cite", uid, "1", "2")):
                run = s.evidence(viewer, *args)
                self.refused(run, "source-missing")
                self.names_nothing(run, *leaks)
            for args in (("titles", title_pattern), ("search", "keltrix")):
                run = s.evidence(viewer, *args)
                row = next((row for row in run.rows if row.get("uid") == uid), None)
                self.assertIsNotNone(row, run.why())
                self.assertIsNone(row.get("link"), run.why())
                self.assertIn("not on this machine", str(row.get("link_note")), run.why())
                self.names_nothing(run, *leaks)
                self.ok(run)

    def test_ac6_an_index_path_to_another_records_file_is_never_read_as_this_record(self):
        from lib import governed_path
        s = self.copy()
        quoter = s.write(QUOTER, "Quoter restricted memo",
                         f"An opening line.\nuid: '{S02}'\nquillonsecret text that is not the ledger.\n",
                         scope="argo-reference")
        s.file_of(S02).unlink()
        _set_index_path(s, S02, f"vault/files/{quoter.name}")
        _planted(governed_path.resolve_governed_path(S02, s.root, literal=f"vault/files/{quoter.name}") is None,
                 "the landed resolver accepts the other record's file")
        self.assert_not_read_as(s, S02, "keltrix ledger", QUOTER, "Quoter", "quillonsecret")

    def test_ac6_a_nested_uid_key_does_not_make_a_file_this_record(self):
        s = self.copy()
        nested = s.root / "docs" / "nested-holder.md"
        nested.parent.mkdir(parents=True, exist_ok=True)
        nested.write_text(f"---\nuid: '{NESTER}'\ntitle: \"Nested holder\"\nrelated:\n  uid: '{S02}'\n---\n\n"
                          "nestedsecret body of another record.\n", encoding="utf-8")
        s.file_of(S02).unlink()
        _set_index_path(s, S02, "docs/nested-holder.md")
        self.assert_not_read_as(s, S02, "keltrix ledger", NESTER, "Nested holder", "nestedsecret")

    def test_ac6_a_file_that_names_no_record_is_not_this_record(self):
        s = self.copy()
        nameless = s.root / "docs" / "nameless-holder.md"
        nameless.parent.mkdir(parents=True, exist_ok=True)
        nameless.write_text("# Nameless\n\nnamelesssecret body that claims no uid.\n", encoding="utf-8")
        s.file_of(S02).unlink()
        _set_index_path(s, S02, "docs/nameless-holder.md")
        self.assert_not_read_as(s, S02, "keltrix ledger", "namelesssecret")

    def test_ac6_a_file_whose_identity_is_unknown_is_not_taken_by_its_name(self):
        """An empty uid key is an unknown identity: the record's uid in the file's name does not stand in for it."""
        s = self.copy()
        named = s.root / "docs" / f"holder-{S02}.md"
        named.parent.mkdir(parents=True, exist_ok=True)
        # The empty key comes last: the indexer's get_scalar reads the next line as the value of an empty key.
        named.write_text("---\ntitle: \"Unknown holder\"\nuid:\n---\n\nunknownidsecret body.\n", encoding="utf-8")
        s.file_of(S02).unlink()
        _set_index_path(s, S02, f"docs/{named.name}")
        self.assert_not_read_as(s, S02, "keltrix ledger", "unknownidsecret")

    def test_ac6_a_uid_the_governed_resolver_refuses_is_never_read_another_way(self):
        """governed_path refuses `odd_uid` as unsafe; the route treats that as the file not being here."""
        from lib import governed_path
        s = self.copy()
        odd = "odd_uid"
        doc = s.root / "docs" / "odd.md"
        doc.parent.mkdir(parents=True, exist_ok=True)
        doc.write_text(f"---\nuid: {odd}\ntitle: \"Odd uid record\"\n---\n\noddsecret line.\n", encoding="utf-8")
        with sqlite3.connect(s.root / "vault" / "00-index.sqlite") as conn:
            conn.execute("INSERT INTO entries (uid, type, title, extraction_scope, state, fm_json) "
                         "VALUES (?, 'note', 'Odd uid record', 'ship', 'active', '{}')", (odd,))
        with (s.root / "vault" / "00-index.jsonl").open("a", encoding="utf-8") as handle:
            handle.write("\n" + json.dumps({"uid": odd, "path": "docs/odd.md", "title": "Odd uid record",
                                            "type": "note", "extraction_scope": "ship", "segment": "os"}) + "\n")
        _planted(odd in s.visible(BOB), "the odd row is not a visible current record")
        try:
            governed_path.resolve_governed_path(odd, s.root, literal="docs/odd.md")
            refused = False
        except governed_path.UnsafeGovernedPath:
            refused = True
        _planted(refused, "governed_path does not refuse the odd uid")
        for viewer in (BOB, ALICE):
            run = s.evidence(viewer, "read", odd, "1")
            self.refused(run, "source-missing")
            self.names_nothing(run, "oddsecret")

    def test_ac6_a_symlink_out_of_its_governed_home_is_not_followed(self):
        from lib import governed_path
        s = self.copy()
        elsewhere = s.root / "elsewhere" / f"{S02}.md"
        elsewhere.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(s.file_of(S02)), str(elsewhere))
        s.file_of(S02).symlink_to(elsewhere)
        _planted(governed_path.resolve_governed_path(S02, s.root, literal=f"vault/files/{S02}.md") is None,
                 "the landed resolver follows a symlink out of its home")
        self.assert_not_read_as(s, S02, "keltrix ledger", "elsewhere")


class OriginalOwnership(RouteCase):
    """B2: an original that is another record's (by its frontmatter or its pair's companion; never by its file
    name alone) is read, linked or counted only for a viewer who may see that record, and only while it is
    current."""

    def owned_original(self, uid: str) -> str:
        return {OWN_FM: self.s.real(f"vault/files/hushfolio-plan-{R1}.md"), OWN_NAME: self.s.real(OWN_NAME_SOURCE),
                OWN_COMP: self.s.real(OWN_COMP_SOURCE)}[uid]

    def test_ac6_an_original_that_belongs_to_another_record_shows_only_to_that_records_viewers(self):
        s = self.s
        _planted({R1, R2} <= s.visible(ALICE) and not ({R1, R2} & s.visible(BOB)) and Z1 not in s.visible(ALICE),
                 "the owners are not restricted and archived as planned")
        _planted(set(OWNED) <= s.visible(BOB) and set(OWNED) <= s.visible(ALICE), "the imports are not visible")
        _planted(s.index_row(R2).get("path") == f"vault/files/{R2}.md", "R2's own record moved")
        # OWN_NAME's original declares nothing and has no companion: its file name alone owns nothing, so it reads.
        shown = {BOB: {OWN_NAME}, ALICE: {OWN_FM, OWN_NAME, OWN_COMP}}
        # Its own path is the visible import's to show, though the file name spells R2's uid (the ruling's price).
        named = self.owned_original(OWN_NAME)
        allowed = (named, urllib.parse.quote(named, safe="/"))
        leaks = (Z1, "Zorvane archive")
        for viewer in (BOB, ALICE):
            for as_json in (True, False):
                for args in (("search", "ownedcase"), ("titles", "^owned case"), ("edges", OWN_HUB)):
                    run = s.evidence(viewer, *args, as_json=as_json)
                    if as_json:
                        rows = {row.get("uid"): row for row in run.rows}
                        self.assertEqual(set(rows) & set(OWNED), set(OWNED), run.why())
                        for uid in OWNED:
                            if uid in shown[viewer]:
                                self.assertEqual(rows[uid].get("path"), self.owned_original(uid), run.why())
                            else:
                                self.assertIsNone(rows[uid].get("link"), run.why())
                                self.assertIsNone(rows[uid].get("path"), run.why())
                                self.assertIn("cannot be shown", str(rows[uid].get("link_note")), run.why())
                    self.assertEqual(run.code, 0, run.why())
                    self.names_nothing(run, *leaks)
                    if viewer == BOB:
                        self.no_restricted(run, allowed)
                for uid in OWNED:
                    for args in (("within", uid, "."), ("read", uid, "1"), ("cite", uid, "1", "1")):
                        run = s.evidence(viewer, *args, as_json=as_json)
                        if uid in shown[viewer]:
                            if as_json:
                                self.assertEqual(run.json.get("path"), self.owned_original(uid), run.why())
                            self.assertEqual(run.code, 0, run.why())
                        elif as_json:
                            self.refused(run, "original-withheld")
                        else:
                            self.assertEqual(run.code, 1, run.why())
                        self.names_nothing(run, *leaks)
                        if viewer == BOB:
                            self.no_restricted(run, allowed)

    def assert_withheld(self, s: EvidenceStudio, viewer: str, uid: str, *leaks: str) -> None:
        for args in (("read", uid, "1"), ("within", uid, "."), ("cite", uid, "1", "1")):
            run = s.evidence(viewer, *args)
            self.refused(run, "original-withheld")
            self.names_nothing(run, *leaks)

    def test_ac6_two_owners_of_one_original_both_have_to_be_visible(self):
        """The file names a record this viewer may see; its companion names one they may not."""
        s = self.copy()
        s.original("originals/two-owners.md", f"---\nuid: '{S02}'\n---\n\ntwoownersecret line.\n".encode("utf-8"))
        s.original("originals/.tropo-studio/two-owners.md.tropo.md",
                   f"---\nuid: '{R2}'\ntype: external-artifact\n---\n".encode("utf-8"))
        s.imported("e7d000000f01", "Case with two owners", "originals/two-owners.md", "Wrapper only.\n")
        s.build_index()
        _planted({"e7d000000f01", S02} <= s.visible(BOB) and R2 not in s.visible(BOB), "the two owners are not as planned")
        self.assert_withheld(s, BOB, "e7d000000f01", "twoownersecret", R2)

    def test_ac6_an_original_whose_owner_cannot_be_read_is_withheld(self):
        """A frontmatter too long to read is an unknown owner, never no owner."""
        from lib import governed_path
        s = self.copy()
        endless = s.original("originals/endless.md",
                             b"---\nnote: " + b"x" * (governed_path.FRONTMATTER_CEILING + 1) + b"\nunreadablesecret\n")
        s.imported("e7d000000f02", "Case with an unreadable owner", "originals/endless.md", "Wrapper only.\n")
        s.build_index()
        try:
            governed_path._frontmatter_uid(endless)
            unreadable = False
        except governed_path.FrontmatterTooLong:
            unreadable = True
        _planted(unreadable and "e7d000000f02" in s.visible(BOB), "the owner is readable, or the import is hidden")
        for viewer in (BOB, ALICE):
            self.assert_withheld(s, viewer, "e7d000000f02", "unreadablesecret")

    def test_ac6_a_link_from_outside_into_a_records_file_is_judged_by_its_target(self):
        s = self.copy()
        borrowed = self.scratch() / "borrowed.md"
        borrowed.symlink_to(s.root / "vault" / "files" / f"hushfolio-plan-{R1}.md")
        s.imported("e7d000000f03", "Case behind a link", str(borrowed), "Wrapper only.\n")
        s.build_index()
        _planted("e7d000000f03" in s.visible(BOB) and R1 not in s.visible(BOB) and borrowed.is_file()
                 and s.root.resolve() not in borrowed.parents, "the link is not outside the Studio into a hidden file")
        self.assert_withheld(s, BOB, "e7d000000f03", R1, "Third line of the hushfolio memo")


class OneDestinationPerImport(RouteCase):
    """N4: read, within and cite link the bytes they verified and name the original; `~/` resolves one way."""

    def test_ac8_a_picture_imports_read_links_the_bytes_it_read_and_names_its_original(self):
        s = self.s
        wrapper, picture = s.real(f"vault/files/{IMG}.md"), s.real(IMG_SOURCE)
        for args in (("read", IMG, "1", "3"), ("within", IMG, "imagecase"), ("cite", IMG, "1", "2")):
            run = s.evidence(BOB, *args)
            body = run.json
            self.assertEqual(body.get("original"), picture, run.why())
            self.assertEqual(body.get("source_kind"), "markdown", run.why())
            self.assertEqual(body.get("path"), wrapper, run.why())
            self.link_ok(body.get("link"), body.get("path"), "Image case picture", run)
            self.ok(run)
            text = s.evidence(BOB, *args, as_json=False)
            self.assertIn(f"original: {picture}", text.out.split("\n"), text.why())
        titles = s.evidence(BOB, "titles", "^image case picture")
        self.assertEqual([row.get("path") for row in titles.rows], [picture], titles.why())

    def test_ac9_a_home_relative_original_resolves_one_way_in_every_verb(self):
        s = self.s
        expected = os.path.realpath(s.root / "fixture-home" / TILDE_SOURCE[2:])
        _planted(os.path.isfile(expected), "the home-relative original is missing")
        titles = s.evidence(BOB, "titles", "^image case home")
        self.assertEqual([row.get("path") for row in titles.rows], [expected], titles.why())
        self.link_ok(titles.rows[0].get("link"), expected, "Image case home notes", titles)
        read = s.evidence(BOB, "read", TILDE, "1", "2")
        self.assertEqual(read.json.get("path"), expected, read.why())
        self.assertEqual(read.lines, list(enumerate(_lines(TILDE_TEXT), 1)), read.why())
        self.ok(read)


class LinkTextReadsAsWritten(RouteCase):

    def test_ac9_link_text_escapes_every_ascii_punctuation_character(self):
        s = self.s
        run = s.evidence(BOB, "titles", "^link case")
        self.assertEqual(set(run.uids), set(LINK_UIDS), run.why())
        for row in run.rows:
            raw = _raw_link_text(str(row.get("link")))
            self.assertTrue(_every_punctuation_escaped(raw), f"{raw!r}{run.why()}")
            self.assertEqual(parse_link(row.get("link"))[0], row.get("title"), run.why())
        self.ok(run)


# =========================================================================== #
# Repair round 2 (Argus's re-gate of e43d46454f): E1 to E4.                    #
# An original's owners are judged wherever it lives, never by how its path is  #
# spelled: its declared identity, its companion, every current record whose    #
# own file is the same file, and every current import of it (round 3 removed   #
# the anchored name and the archived rows).                                    #
# =========================================================================== #
#: Records the round-2 shapes add: restricted, named only by its anchored file name (no frontmatter uid); restricted,
#: its uid line ending in an inline comment; restricted, its closing fence carrying a trailing space; and visible,
#: its uid line ending in an inline comment (s11).
ANCHOR_ONLY, COMMENTED, FENCED, COMMENTED_OK = "e7d000000a01", "e7d000000a02", "e7d000000a03", "e7d000000a04"
#: Two imports of one file (a restricted one and a visible one), and two visible imports of another file.
RI, V4, VA, VB = "e7d000000a11", "e7d000000a12", "e7d000000a13", "e7d000000a14"
#: Visible imports, one per shape of original (see OwnersWhereverTheOriginalLives.plant).
I_CASE, I_DATA, I_HELD, I_HELD_ANCHOR, I_HELD_COMP = ("e7d000000d01", "e7d000000d02", "e7d000000d03", "e7d000000d04",
                                                      "e7d000000d05")
I_COPY_DECL, I_COPY_PLAIN, I_COPY_VISIBLE = "e7d000000d06", "e7d000000d07", "e7d000000d08"
I_COMMENTED, I_COMMENTED_COPY, I_FENCED, I_FENCED_COPY = "e7d000000d09", "e7d000000d0a", "e7d000000d0b", "e7d000000d0c"
I_EMPTY_UID, I_BAD_YAML = "e7d000000d0d", "e7d000000d0e"
#: Text only a restricted or unknown owner's file holds: BOB never sees any of it, and nobody sees an unknown one's.
OWNER_SECRETS = ("anchoronlysecret", "commentedsecret", "fencedsecret", "rsecretline", "badyamlsecret",
                 "emptyuidsecret")
PLAIN_TEXT = "A plain copy that names no record.\nplaincopy line two.\n"
SHARED_TEXT = "shared plain original line one\nshared plain original line two\n"
#: E4: one wording for a withheld original, true for every viewer and the same whoever keeps it back.
WITHHELD_NOTE = "the original belongs to another record and cannot be shown here"
DATA_VOLUME = "/System/Volumes/Data"


def _raw_record(path: Path, lines: list, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n" + body, encoding="utf-8")
    return path


def _jsonl(path: Path) -> list:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").split("\n") if line.strip()]


def _studio_path_for_test(root: Path, value: str) -> Path:
    """A recorded path as the landed reader resolves it (`~` expanded, relative under the Studio): the oracle's own."""
    path = Path(value).expanduser()
    return path if path.is_absolute() else root / path


class OwnersWhereverTheOriginalLives(RouteCase):
    """E1 to E4: whose file an original is does not depend on where it lives or how its path is spelled."""

    owners: "EvidenceStudio | None" = None
    outside: "Path | None" = None
    shapes: dict = {}

    @classmethod
    def setUpClass(cls):
        base = Path(tempfile.mkdtemp(prefix="evidence-owners-", dir=_BASE)).resolve()
        cls.owners = EvidenceStudio(base, copy_of=_STUDIO)
        cls.outside = base / "outside"                           # beside the Studio, never inside it
        cls.outside.mkdir()
        cls.shapes = cls.plant(cls.owners, cls.outside)
        cls.owners.build_index()

    @staticmethod
    def plant(s: EvidenceStudio, outside: Path) -> dict:
        """Every round-2 shape in one fixture Studio. Returns {import uid: the original's path as recorded}."""
        files = s.root / "vault" / "files"
        dated = ["created: '2026-11-01'", "modified: '2026-11-01'", "state: active"]
        _raw_record(files / f"anchoronly-{ANCHOR_ONLY}.md",
                    ["---", "type: note", 'title: "Anchor only restricted"', "extraction_scope: argo-reference",
                     *dated, "---"], "anchoronlysecret line one.\n")
        _raw_record(files / "commented-restricted.md",
                    ["---", f"uid: '{COMMENTED}'  # the record's uid, with a note", "type: note",
                     'title: "Commented restricted memo"', "extraction_scope: argo-reference", *dated, "---"],
                    "commentedsecret line one.\n")
        _raw_record(files / "fenced-restricted.md",
                    ["---", f"uid: '{FENCED}'", "type: note", 'title: "Fenced restricted memo"',
                     "extraction_scope: argo-reference", *dated, "--- "], "fencedsecret line one.\n")
        _raw_record(files / "commented-visible.md",
                    ["---", f"uid: '{COMMENTED_OK}'  # the record's uid, with a note", "type: note",
                     'title: "Commented visible note"', "extraction_scope: ship", *dated, "---"],
                    "commented visible line one.\ncommented visible line two.\n")
        # -- two imports of one file, and two visible imports of another -----------------------------------------
        s.original("originals/rsecret.txt", b"rsecretline restricted original text\n")
        s.imported(RI, "Pair case restricted import", "originals/rsecret.txt", "Wrapper only.\n",
                   scope="argo-reference")
        s.imported(V4, "Owner case second import", "originals/rsecret.txt", "Wrapper only. ownercase\n")
        s.original("originals/shared plain.txt", SHARED_TEXT.encode("utf-8"))
        s.imported(VA, "Owner case shared first", "originals/shared plain.txt", "Wrapper only. ownercase\n")
        s.imported(VB, "Owner case shared second", "originals/shared plain.txt", "Wrapper only. ownercase\n")
        # -- originals outside the Studio, and paths that spell the Studio another way ---------------------------
        r1_file = s.root / "vault" / "files" / f"hushfolio-plan-{R1}.md"
        real_r1 = os.path.realpath(r1_file)
        shapes = {I_CASE: real_r1.replace(f"{os.sep}{s.root.name}{os.sep}", f"{os.sep}{s.root.name.upper()}{os.sep}"),
                  I_DATA: DATA_VOLUME + real_r1}
        for uid, name, target in ((I_HELD, "held.md", r1_file),
                                  (I_HELD_ANCHOR, "held-anchor.md", files / f"anchoronly-{ANCHOR_ONLY}.md"),
                                  (I_HELD_COMP, "held-companion.txt", s.root / OWN_COMP_SOURCE)):
            try:
                os.link(target, outside / name)
                shapes[uid] = str(outside / name)
            except OSError:
                pass  # this filesystem cannot make the shape; its test skips by name
        for uid, name, source in ((I_COPY_DECL, "copy-declares.md", r1_file),
                                  (I_COPY_VISIBLE, "copy-visible.md", s.file_of(S01)),
                                  (I_COMMENTED_COPY, "copy-commented.md", files / "commented-restricted.md"),
                                  (I_FENCED_COPY, "copy-fenced.md", files / "fenced-restricted.md")):
            shutil.copyfile(source, outside / name)
            shapes[uid] = str(outside / name)
        (outside / "copy-plain.md").write_text(PLAIN_TEXT, encoding="utf-8")
        shapes[I_COPY_PLAIN] = str(outside / "copy-plain.md")
        (outside / "empty-uid.md").write_text('---\nuid: ""\ntitle: "No uid at all"\n---\nemptyuidsecret line.\n',
                                             encoding="utf-8")
        shapes[I_EMPTY_UID] = str(outside / "empty-uid.md")
        (outside / "bad-yaml.md").write_text(f"---\nuid: '{R1}'\ntitle: Hushfolio: a title the strict reader cannot "
                                            "read\n---\nbadyamlsecret line.\n", encoding="utf-8")
        shapes[I_BAD_YAML] = str(outside / "bad-yaml.md")
        shapes[I_COMMENTED] = "vault/files/commented-restricted.md"
        shapes[I_FENCED] = "vault/files/fenced-restricted.md"
        for uid, source in shapes.items():
            s.imported(uid, f"Owner case {uid[-2:]}", source, "Owner case wrapper. ownercase\n")
        return shapes

    @property
    def o(self) -> EvidenceStudio:
        return type(self).owners

    def planted_import(self, uid: str) -> str:
        source = self.shapes.get(uid)
        if source is None:
            self.skipTest(f"this filesystem cannot make the shape for {uid}")
        _planted(uid in self.o.visible(BOB) and uid in self.o.visible(ALICE), f"the import {uid} is not visible")
        return source

    def title_row(self, viewer: str, uid: str, *leaks: str) -> dict:
        for as_json in (True, False):
            run = self.o.evidence(viewer, "titles", "^owner case", as_json=as_json)
            self.assertEqual(run.code, 0, run.why())
            self.names_nothing(run, *leaks)
            if viewer == BOB:
                self.no_restricted(run)
        run = self.o.evidence(viewer, "titles", "^owner case")
        row = next((row for row in run.rows if row.get("uid") == uid), None)
        self.assertIsNotNone(row, run.why())
        return row

    def withheld(self, viewer: str, uid: str, *leaks: str) -> None:
        """read, within and cite refuse; the list row has no link and says why; nothing restricted is named."""
        leaks = (*leaks, *OWNER_SECRETS) if viewer == BOB else leaks
        for args in (("read", uid, "1"), ("within", uid, "."), ("cite", uid, "1", "1")):
            run = self.o.evidence(viewer, *args)
            self.refused(run, "original-withheld")
            self.names_nothing(run, *leaks)
            if viewer == BOB:
                self.no_restricted(run)
        row = self.title_row(viewer, uid, *leaks)
        self.assertIsNone(row.get("link"), str(row))
        self.assertIsNone(row.get("path"), str(row))
        self.assertIn("cannot be shown", str(row.get("link_note")), str(row))

    def reads(self, viewer: str, uid: str, text: str) -> None:
        """read prints the original's lines; the list row links it."""
        run = self.o.evidence(viewer, "read", uid, "1")
        self.assertEqual([line for _n, line in run.lines], _lines(text), run.why())
        self.ok(run)
        self.assertIsNotNone(self.title_row(viewer, uid).get("path"))

    def same_file(self, a: str, b) -> bool:
        try:
            return os.path.samefile(a, b)
        except OSError:
            return False

    # -- E1: the spelling of a path is not a way around its owner ----------------------------------------------
    def test_ac6_an_original_spelled_in_another_letter_case_is_its_files(self):
        """s1: R1's own file, with the Studio's folder in upper case (APFS folds case; realpath does not)."""
        source = self.planted_import(I_CASE)
        r1_file = self.o.root / "vault" / "files" / f"hushfolio-plan-{R1}.md"
        if not self.same_file(source, r1_file):
            self.skipTest("this filesystem does not fold letter case")
        _planted(source != os.path.realpath(r1_file), "the case variant spells the Studio as it is")
        self.withheld(BOB, I_CASE, "Third line of the hushfolio memo")
        self.reads(ALICE, I_CASE, r1_file.read_text(encoding="utf-8"))

    def test_ac6_an_original_reached_through_the_data_volume_is_its_files(self):
        """s2: R1's own file through the /System/Volumes/Data firmlink, which realpath does not resolve."""
        source = self.planted_import(I_DATA)
        r1_file = self.o.root / "vault" / "files" / f"hushfolio-plan-{R1}.md"
        if not self.same_file(source, r1_file):
            self.skipTest("this machine has no /System/Volumes/Data firmlink over the fixture")
        self.withheld(BOB, I_DATA, "Third line of the hushfolio memo")
        self.reads(ALICE, I_DATA, r1_file.read_text(encoding="utf-8"))

    def test_ac6_a_hard_link_outside_the_studio_is_the_records_own_file(self):
        """s3: a hard link outside the Studio to R1's file (one inode, two names)."""
        source = self.planted_import(I_HELD)
        r1_file = self.o.root / "vault" / "files" / f"hushfolio-plan-{R1}.md"
        _planted(self.same_file(source, r1_file) and self.o.root not in Path(source).parents,
                 "the hard link is not R1's file outside the Studio")
        self.withheld(BOB, I_HELD, "Third line of the hushfolio memo")
        self.reads(ALICE, I_HELD, r1_file.read_text(encoding="utf-8"))

    def test_ac6_a_hard_link_to_a_record_named_only_by_its_file_name_is_that_records(self):
        """The record's file declares no uid (the indexer names it by its anchored file name); the link outside
        carries neither: only the index row of the same file says whose it is."""
        source = self.planted_import(I_HELD_ANCHOR)
        own = self.o.root / "vault" / "files" / f"anchoronly-{ANCHOR_ONLY}.md"
        _planted(self.o.index_row(ANCHOR_ONLY).get("path") == f"vault/files/{own.name}"
                 and ANCHOR_ONLY in self.o.visible(ALICE) and ANCHOR_ONLY not in self.o.visible(BOB)
                 and self.same_file(source, own) and "uid:" not in own.read_text(encoding="utf-8"),
                 "the anchored-only record is not indexed, restricted and linked as planned")
        self.withheld(BOB, I_HELD_ANCHOR, ANCHOR_ONLY, "Anchor only restricted")
        self.reads(ALICE, I_HELD_ANCHOR, own.read_text(encoding="utf-8"))

    def test_ac6_a_copy_outside_reads_unless_it_still_declares_a_record_the_viewer_may_not_see(self):
        """A copy is not the record's file, so a copy that names no record reads for anyone, and a copy that names a
        visible record still obeys AC6's protected-metadata rule. A copy that declares a restricted owner remains
        that owner's text; this ownership assertion also keeps the e1-declared mutation discriminating."""
        declares = self.planted_import(I_COPY_DECL)
        r1_file = self.o.root / "vault" / "files" / f"hushfolio-plan-{R1}.md"
        _planted(not self.same_file(declares, r1_file), "the copy is a link, not a copy")
        self.withheld(BOB, I_COPY_DECL, "Third line of the hushfolio memo")
        self.reads(ALICE, I_COPY_DECL, r1_file.read_text(encoding="utf-8"))
        for viewer in (BOB, ALICE):
            self.reads(viewer, I_COPY_PLAIN, PLAIN_TEXT)
        self.reads(ALICE, I_COPY_VISIBLE, self.o.file_of(S01).read_text(encoding="utf-8"))
        # I_COPY_VISIBLE owns a copy of readable S01, but S01's refs name restricted R1.
        for args in (("read", I_COPY_VISIBLE, "1"), ("within", I_COPY_VISIBLE, "."),
                     ("cite", I_COPY_VISIBLE, "1", "1")):
            run = self.o.evidence(BOB, *args)
            self.refused(run, "source-declined")
            self.no_restricted(run)
        row = self.title_row(BOB, I_COPY_VISIBLE)
        self.assertIsNone(row.get("link"), str(row))
        self.assertIsNone(row.get("path"), str(row))
        self.assertEqual(row.get("link_note"), "cannot be opened for this viewer", str(row))

    # -- E2: every import of one file owns it ------------------------------------------------------------------
    def test_ac6_two_imports_of_one_file_each_own_it(self):
        """s4: a restricted import and a visible one name one original that has no companion."""
        _planted(V4 in self.o.visible(BOB) and RI not in self.o.visible(BOB) and RI in self.o.visible(ALICE)
                 and not (self.o.root / "originals" / ".tropo-studio" / "rsecret.txt.tropo.md").exists(),
                 "the two imports are not as planned")
        self.withheld(BOB, V4, RI, "Pair case restricted")
        self.reads(ALICE, V4, "rsecretline restricted original text\n")
        for uid in (VA, VB):                                # two imports a viewer may both see: no over-refusal
            self.reads(BOB, uid, SHARED_TEXT)

    def test_ac6_a_hard_link_to_an_original_carries_that_originals_companion(self):
        """A link outside to OWN_COMP's original: the file is OWN_COMP's (visible) and, through the companion that
        file has under its other name, R2's (restricted)."""
        source = self.planted_import(I_HELD_COMP)
        _planted(self.same_file(source, self.o.root / OWN_COMP_SOURCE)
                 and not Path(source).with_name(".tropo-studio").exists(), "the link is not as planned")
        self.withheld(BOB, I_HELD_COMP, R2)
        self.reads(ALICE, I_HELD_COMP, (self.o.root / OWN_COMP_SOURCE).read_text(encoding="utf-8"))

    # -- E3: identity as the indexer reads it -----------------------------------------------------------------
    def assert_indexed_as(self, uid: str, rel: str) -> None:
        _planted(self.o.index_row(uid).get("path") == rel, f"the indexer did not index {rel} as {uid}")

    def test_ac6_a_uid_line_with_an_inline_comment_names_its_owner(self):
        """s5: a restricted record whose uid line ends in an inline comment, imported as its own file and as a copy
        outside the Studio."""
        self.assert_indexed_as(COMMENTED, "vault/files/commented-restricted.md")
        _planted(COMMENTED in self.o.visible(ALICE) and COMMENTED not in self.o.visible(BOB), "not restricted")
        self.planted_import(I_COMMENTED_COPY)
        text = (self.o.root / "vault" / "files" / "commented-restricted.md").read_text(encoding="utf-8")
        for uid in (I_COMMENTED, I_COMMENTED_COPY):
            self.withheld(BOB, uid, COMMENTED, "Commented restricted")
            self.reads(ALICE, uid, text)

    def test_ac6_a_closing_fence_with_a_trailing_space_still_closes_the_owners_frontmatter(self):
        """s6: the indexer reads a closing `--- ` as a fence, so the file is the record's."""
        self.assert_indexed_as(FENCED, "vault/files/fenced-restricted.md")
        _planted(FENCED in self.o.visible(ALICE) and FENCED not in self.o.visible(BOB), "not restricted")
        self.planted_import(I_FENCED_COPY)
        text = (self.o.root / "vault" / "files" / "fenced-restricted.md").read_text(encoding="utf-8")
        for uid in (I_FENCED, I_FENCED_COPY):
            self.withheld(BOB, uid, FENCED, "Fenced restricted")
            self.reads(ALICE, uid, text)

    def test_ac6_a_record_whose_uid_line_carries_a_comment_reads_as_itself(self):
        """s11: the indexer gave this visible record its row; its own file is its own, so it reads."""
        self.assert_indexed_as(COMMENTED_OK, "vault/files/commented-visible.md")
        own = self.o.root / "vault" / "files" / "commented-visible.md"
        for viewer in (BOB, ALICE):
            run = self.o.evidence(viewer, "read", COMMENTED_OK, "1")
            self.assertEqual([line for _n, line in run.lines], _lines(own.read_text(encoding="utf-8")), run.why())
            self.assertEqual(run.json.get("path"), os.path.realpath(own), run.why())
            self.ok(run)

    def test_ac6_a_uid_key_no_reader_can_parse_is_withheld_from_everyone(self):
        """An empty uid key names no one; a frontmatter the strict reader cannot parse leaves its owner unknown,
        even when the tolerant reader reads a uid ALICE may see."""
        self.planted_import(I_EMPTY_UID)
        self.planted_import(I_BAD_YAML)
        for viewer in (BOB, ALICE):
            self.withheld(viewer, I_EMPTY_UID, "emptyuidsecret", "No uid at all")
            self.withheld(viewer, I_BAD_YAML, "badyamlsecret")

    def test_ac6_a_uid_yaml_reads_as_a_number_is_still_that_records_uid(self):
        """`uid: 12641852` unquoted is a number to YAML. The uid is the text (f01540e9c045): that record owns the
        original, which reads for whoever may see it and is withheld from whoever may not, never from everyone."""
        s = self.copy()
        dated = ["created: '2026-11-01'", "modified: '2026-11-01'", "state: active"]
        for uid, scope, text in (("12641852", "ship", "numbered open line\n"),
                                 ("31415926", "argo-reference", "numbered closed line\n")):
            _raw_record(s.root / "vault" / "files" / f"{uid}.md",
                        ["---", f"uid: {uid}", "type: note", f'title: "Numbered {uid}"', f"extraction_scope: {scope}",
                         *dated, "---"], text)
        s.imported("e7d000000f11", "Numbered open import", "vault/files/12641852.md", "Wrapper only.\n")
        s.imported("e7d000000f12", "Numbered closed import", "vault/files/31415926.md", "Wrapper only.\n")
        s.build_index()
        _planted({"12641852", "e7d000000f11", "e7d000000f12"} <= s.visible(BOB) and "31415926" not in s.visible(BOB)
                 and "31415926" in s.visible(ALICE), "the numbered records are not as planned")
        for viewer, uid in ((BOB, "e7d000000f11"), (ALICE, "e7d000000f11"), (ALICE, "e7d000000f12")):
            self.ok(s.evidence(viewer, "read", uid, "1"))
        run = s.evidence(BOB, "read", "e7d000000f12", "1")
        self.refused(run, "original-withheld")
        self.names_nothing(run, "numbered closed line", "31415926")

    def refused_for_all(self, s: EvidenceStudio, uid: str, *leaks: str) -> None:
        _planted({uid} <= s.visible(BOB) and {uid} <= s.visible(ALICE), f"the import {uid} is not visible")
        for viewer in (BOB, ALICE):
            run = s.evidence(viewer, "read", uid, "1")
            self.refused(run, "original-withheld")
            self.names_nothing(run, *leaks)

    def test_ac6_a_link_to_a_paired_file_carries_the_companion_beside_its_target(self):
        s = self.copy()
        target = s.original("originals/paired target.txt", b"pairedtargetsecret line\n")
        s.original("originals/.tropo-studio/paired target.txt.tropo.md",
                   f"---\nuid: '{R2}'\ntype: external-artifact\n---\n".encode("utf-8"))
        link = s.root / "originals" / "linked" / "alias.txt"
        link.parent.mkdir()
        link.symlink_to(target)
        s.imported("e7d000000f21", "Case through a link to a pair", "originals/linked/alias.txt", "Wrapper only.\n")
        s.build_index()
        _planted("e7d000000f21" in s.visible(BOB) and R2 not in s.visible(BOB), "the pair's owner is not hidden")
        run = s.evidence(BOB, "read", "e7d000000f21", "1")
        self.refused(run, "original-withheld")
        self.names_nothing(run, "pairedtargetsecret", R2)

    def test_ac6_a_companion_whose_uid_cannot_be_read_is_withheld(self):
        s = self.copy()
        s.original("originals/odd pair.txt", b"oddpairsecret line\n")
        s.original("originals/.tropo-studio/odd pair.txt.tropo.md", b"---\ntype: external-artifact\nuid:\n---\n")
        s.imported("e7d000000f23", "Case with an unreadable companion", "originals/odd pair.txt", "Wrapper only.\n")
        s.build_index()
        self.refused_for_all(s, "e7d000000f23", "oddpairsecret")

    def test_ac6_an_archived_import_of_the_same_file_owns_nothing(self):
        """G2 (Argus's ruling at 24080f531a): only current rows own. A re-import whose earlier import is archived
        reads for its viewers; the current record is the person's present decision about that file's audience."""
        s = self.copy()
        s.original("originals/reimported.txt", b"reimport line\n")
        s.write("e7d000000f24", "Case earlier import", "Wrapper only.\n", type="external-artifact",
                source_path="originals/reimported.txt", state="archived", scope="argo-reference")
        s.imported("e7d000000f25", "Case later import", "originals/reimported.txt", "Wrapper only.\n")
        s.build_index()
        _planted("e7d000000f24" not in s.visible(ALICE) and "e7d000000f25" in s.visible(BOB)
                 and any(row.get("uid") == "e7d000000f24" for row in _jsonl(s.root / "vault" / "00-archive-index.jsonl")),
                 "the earlier import is still current, or not archived")
        for viewer in (BOB, ALICE, PRINCIPAL):
            run = s.evidence(viewer, "read", "e7d000000f25", "1")
            self.assertEqual(run.lines, [(1, "reimport line")], run.why())
            self.ok(run)

    def test_ac6_with_no_readable_index_every_owner_is_unknown(self):
        """`original_owners` is meant to be lifted by the shared reader: with no index to ask, it says unknown."""
        import importlib.util
        bare = self.scratch() / "bare"
        (bare / "vault").mkdir(parents=True)
        original = bare / "notes.txt"
        original.write_text("an original beside no index\n", encoding="utf-8")
        spec = importlib.util.spec_from_file_location("evidence_owner_probe", SOURCE_TOOLS / "tropo-evidence.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules["evidence_owner_probe"] = module
        self.addCleanup(sys.modules.pop, "evidence_owner_probe", None)
        spec.loader.exec_module(module)
        found = module.original_owners(bare, "e7d000000f22", original)
        self.assertTrue(found.unknown, f"an unreadable index was read as nobody: {found}")

    # -- E4: one wording, whoever keeps the original back ------------------------------------------------------
    def test_ac6_a_withheld_original_reads_the_same_whoever_keeps_it_back(self):
        """A hidden owner (OWN_FM's R1), an owner that is not current (OWN_ARCH's Z1) and an unknown one
        (I_EMPTY_UID) give one refusal, byte for byte, worded true for every viewer."""
        self.planted_import(I_EMPTY_UID)
        for viewer, uids in ((BOB, (OWN_FM, OWN_ARCH, I_EMPTY_UID)), (ALICE, (OWN_ARCH, I_EMPTY_UID))):
            for as_json in (True, False):
                for verb in (("read", "1"), ("within", "."), ("cite", "1", "1")):
                    runs = [self.o.evidence(viewer, verb[0], uid, *verb[1:], as_json=as_json) for uid in uids]
                    for run in runs[1:]:
                        self.same(runs[0], run, "a withheld original's refusal differs by owner")
                    if as_json:
                        self.refused(runs[0], "original-withheld")
                        self.assertIn(WITHHELD_NOTE, runs[0].json.get("message", "").lower(), runs[0].why())
                    else:
                        self.assertIn(WITHHELD_NOTE, runs[0].err.lower(), runs[0].why())
            run = self.o.evidence(viewer, "titles", "^owned case|^owner case")
            notes = {row.get("uid"): row.get("link_note") for row in run.rows}
            for uid in uids:
                self.assertEqual(notes.get(uid), WITHHELD_NOTE, run.why())


# =========================================================================== #
# Repair round 3 (Argus's re-gate of 24080f531a): G1 to G3 and the ruling.     #
# =========================================================================== #
#: The genesis identity a Studio needs before the import walker will mint (the importer's own tests' manifest).
STUDIO_IDENTITY = ("---\nstudio_id: aaaa0000\nmint_prefix: aaaa\ncreated: '2026-07-26'\nminted_by: fixture\n"
                   "hq_registered: false\nschema_version: 1\nentity_name: fixture-studio\n---\n")
#: Restricted imports whose index rows spell their original as the walker's sidecar does (`../<name>`, with the
#: sidecar named), name only their sidecar, or spell it so with the sidecar gone; and the visible imports of other
#: names for those originals.
R_SPELLED, R_SIDECARRED, R_ORPHANED = "e7d000000e11", "e7d000000e12", "e7d000000e13"
#: A user-settable flag that stands in for SF_DATALESS in a fixture's copy of the guards (G3).
PLACEHOLDER_FLAG = getattr(stat, "UF_NODUMP", 0x1)
#: Each dataless guard on the read path, as the fixture's copy of the tools spells it, and its stand-in.
DATALESS_GUARDS = (
    ("lib/original_access.py", 'SF_DATALESS = getattr(stat, "SF_DATALESS", 0x40000000)',
     f"SF_DATALESS = {PLACEHOLDER_FLAG:#x}"),
    ("lib/orient_stage_c.py", 'getattr(before, "st_flags", 0) & 0x40000000:',
     f'getattr(before, "st_flags", 0) & {PLACEHOLDER_FLAG:#x}:'),
    ("tropo-extract-text.py", "SF_DATALESS = 0x40000000", f"SF_DATALESS = {PLACEHOLDER_FLAG:#x}"),
)


def _sidecar_text(uid: str, folder_rel: str, name: str) -> str:
    """A sidecar's identity and location fields exactly as lib/import_pair.render_sidecar writes them."""
    return (f'---\nuid: "{uid}"\ntype: external-artifact\nstatus: active\ntitle: "{name}"\n'
            f'source_filename: "{name}"\nsource_path: "../{name}"\noriginal_path: "{folder_rel}/{name}"\n---\n\n'
            f"# {name} — Tropo Sidecar\n")


class OwnersOfWhatTheIndexKnows(RouteCase):
    """G1: every name the index knows an import's original by, and its companion, so another name for that file
    (a hard link) takes the import's owners. G2: only current rows own. The ruling: a bare anchored file name owns
    nothing. G3: a cloud placeholder refuses as the landed reader always has, and is never opened."""

    def reads(self, s: EvidenceStudio, viewer: str, uid: str, text: str) -> Run:
        run = s.evidence(viewer, "read", uid, "1")
        self.assertEqual([line for _n, line in run.lines], _lines(text), run.why())
        self.ok(run)
        return run

    def withheld(self, s: EvidenceStudio, viewer: str, uid: str, *leaks: str) -> None:
        for args in (("read", uid, "1"), ("within", uid, "."), ("cite", uid, "1", "1")):
            run = s.evidence(viewer, *args)
            self.refused(run, "original-withheld")
            self.names_nothing(run, *leaks)

    def walker_pair(self, s: EvidenceStudio, source: Path) -> str:
        """A restricted import made by the import walker itself (create-sidecar; its default scope is private)."""
        identity = s.root / ".tropo" / "studio-identity.md"
        if not identity.exists():
            identity.write_text(STUDIO_IDENTITY, encoding="utf-8")
        env = _clean_env()
        env["TROPO_TELEMETRY_ROOT"] = str(self.scratch())
        done = subprocess.run([sys.executable, "-B", str(s.root / "vault" / "tools" / "tropo-import-walker.py"),
                               "create-sidecar", "--source", str(source), "--owner", "talos"],
                              cwd=s.root, capture_output=True, text=True, env=env, timeout=600)
        _planted(done.returncode == 0, f"the walker did not import {source.name}: {done.stdout[-600:]}{done.stderr[-600:]}")
        sidecar = source.parent / ".tropo-studio" / f"{source.name}.tropo.md"
        found = re.search(r'^uid: "([0-9a-f]+)"$', sidecar.read_text(encoding="utf-8"), re.M)
        _planted(found, "the walker wrote no sidecar uid")
        return found.group(1)

    def other_names(self, s: EvidenceStudio, source: Path, outside: Path, tag: str) -> tuple:
        """A hard link beside the original and one outside the Studio, each the original of a visible import."""
        beside, away = source.with_name("hl-" + source.name), outside / f"{tag}-{source.name}"
        try:
            os.link(source, beside)
            os.link(source, away)
        except OSError:
            self.skipTest("this filesystem cannot make a hard link")
        uids = (f"e7d000000e{tag}1", f"e7d000000e{tag}2")
        s.imported(uids[0], f"Other name case {tag} beside", str(beside.relative_to(s.root)), "Wrapper only.\n")
        s.imported(uids[1], f"Other name case {tag} outside", str(away), "Wrapper only.\n")
        return uids

    # -- G1: another name for an import's original is that import's ---------------------------------------------
    def test_ac6_another_name_for_a_paired_original_is_that_imports_beside_it_and_outside(self):
        """V37's shape: a restricted import's original, its companion naming it, and a hard link to it (beside it,
        and outside the Studio) that a visible import names. Three restricted imports: one the walker made (its row
        spells the original Studio-relative), one whose row spells it as the walker's sidecar does (`../<name>`
        beside `source_sidecar`), and one whose row names only its sidecar."""
        s = self.copy()
        outside = self.scratch()
        walked = s.original("originals/walked/paired.txt", b"walkedsecret line\n")
        r_walked = self.walker_pair(s, walked)
        cases = [(r_walked, walked, "a")]
        for uid, folder, tag, fields in ((R_SPELLED, "originals/spelled", "b", {"source_path": "../paired.txt"}),
                                         (R_SIDECARRED, "originals/sidecarred", "c", {})):
            source = s.original(f"{folder}/paired.txt", f"{folder.split('/')[1]}secret line\n".encode("utf-8"))
            s.original(f"{folder}/.tropo-studio/paired.txt.tropo.md",
                       _sidecar_text(uid, folder, "paired.txt").encode("utf-8"))
            s.write(uid, f"Restricted pair {tag}", "Wrapper only.\n", scope="argo-reference", type="external-artifact",
                    source_sidecar=f"{folder}/.tropo-studio/paired.txt.tropo.md", **fields)
            cases.append((uid, source, tag))
        names = {tag: self.other_names(s, source, outside, tag) for _uid, source, tag in cases}
        s.build_index()
        walked_row = s.index_row(r_walked)
        _planted(walked_row.get("source_path") == "originals/walked/paired.txt"
                 and walked_row.get("source_sidecar") == "originals/walked/.tropo-studio/paired.txt.tropo.md",
                 f"the walker's row is not as its code records it: {walked_row}")
        for uid, source, tag in cases:
            _planted(uid in s.visible(ALICE) and uid not in s.visible(BOB), f"{uid} is not restricted")
            secret = source.read_text(encoding="utf-8")
            for visible in names[tag]:
                self.withheld(s, BOB, visible, secret.strip(), uid)
                self.reads(s, ALICE, visible, secret)

    def test_ac6_a_row_spelled_relative_to_its_sidecar_names_its_original_when_the_sidecar_is_gone(self):
        """The row's own spelling (`../<name>` against its `source_sidecar`'s folder) is a name the index knows,
        even with no sidecar there to read."""
        s = self.copy()
        source = s.original("originals/orphaned/paired.txt", b"orphanedsecret line\n")
        s.write(R_ORPHANED, "Restricted pair d", "Wrapper only.\n", scope="argo-reference", type="external-artifact",
                source_path="../paired.txt", source_sidecar="originals/orphaned/.tropo-studio/paired.txt.tropo.md")
        names = self.other_names(s, source, self.scratch(), "d")
        s.build_index()
        _planted(R_ORPHANED in s.visible(ALICE) and R_ORPHANED not in s.visible(BOB)
                 and not (source.parent / ".tropo-studio").exists(), "the orphaned row is not as planned")
        for visible in names:
            self.withheld(s, BOB, visible, "orphanedsecret", R_ORPHANED)
            self.reads(s, ALICE, visible, "orphanedsecret line\n")

    def test_ac6_the_original_path_a_sidecar_records_names_its_original_when_nothing_else_does(self):
        """A restricted row that names only its sidecar, kept away from the file, so the sidecar's `../<name>`
        resolves to nothing: the sidecar's `original_path` is the one name the index has for that original."""
        s = self.copy()
        source = s.original("originals/pathonly/notes.txt", b"pathonlysecret line\n")
        s.original("originals/farside/.tropo-studio/notes.txt.tropo.md",
                   _sidecar_text("e7d000000e41", "originals/pathonly", "notes.txt").encode("utf-8"))
        s.write("e7d000000e41", "Restricted pair e", "Wrapper only.\n", scope="argo-reference",
                type="external-artifact", source_sidecar="originals/farside/.tropo-studio/notes.txt.tropo.md")
        names = self.other_names(s, source, self.scratch(), "e")
        s.build_index()
        _planted("e7d000000e41" in s.visible(ALICE) and "e7d000000e41" not in s.visible(BOB)
                 and not (s.root / "originals" / "farside" / "notes.txt").exists(), "the far sidecar is not as planned")
        for visible in names:
            self.withheld(s, BOB, visible, "pathonlysecret", "e7d000000e41")
            self.reads(s, ALICE, visible, "pathonlysecret line\n")

    def test_ac6_the_sidecar_a_row_names_owns_its_original_wherever_it_sits(self):
        """A row's `source_sidecar` is the pair's authority even away from the default companion place: the uid it
        declares owns the original, and a sidecar that is a cloud placeholder leaves the owner unknown."""
        s = self.copy()
        self.placeholders(s)
        s.original("originals/moved/notes.txt", b"movednotes line\n")
        s.original("originals/elsewhere/.tropo-studio/notes.txt.tropo.md",
                   _sidecar_text(R2, "originals/moved", "notes.txt").encode("utf-8"))
        s.write("e7d000000e21", "Named sidecar case", "Wrapper only.\n", type="external-artifact",
                source_path="originals/moved/notes.txt",
                source_sidecar="originals/elsewhere/.tropo-studio/notes.txt.tropo.md")
        s.original("originals/fogged/notes.txt", b"foggednotes line\n")
        fogged = s.original("originals/away/.tropo-studio/notes.txt.tropo.md",
                            _sidecar_text(S02, "originals/fogged", "notes.txt").encode("utf-8"))
        s.write("e7d000000e22", "Named placeholder sidecar case", "Wrapper only.\n", type="external-artifact",
                source_path="originals/fogged/notes.txt",
                source_sidecar="originals/away/.tropo-studio/notes.txt.tropo.md")
        s.build_index()
        self.make_placeholder(fogged, unopenable=False)
        _planted({"e7d000000e21", "e7d000000e22", S02} <= s.visible(BOB) and R2 not in s.visible(BOB)
                 and not (s.root / "originals" / "moved" / ".tropo-studio").exists()
                 and not (s.root / "originals" / "fogged" / ".tropo-studio").exists(),
                 "the named sidecars are not away from their originals as planned")
        self.withheld(s, BOB, "e7d000000e21", "movednotes", R2)
        self.reads(s, ALICE, "e7d000000e21", "movednotes line\n")
        for viewer in (BOB, ALICE):
            self.withheld(s, viewer, "e7d000000e22", "foggednotes")

    # -- G2: an archived record owns nothing; what a file declares still does ---------------------------------
    def test_ac6_an_archived_records_file_under_another_name_is_owned_only_by_what_it_declares(self):
        s = self.copy()
        old = _raw_record(s.root / "vault" / "files" / "oldnote-e7d000000e31.md",
                          ["---", "type: note", 'title: "Old anchored note"', "extraction_scope: ship",
                           "created: '2026-11-01'", "modified: '2026-11-01'", "state: archived", "---"],
                          "old anchored line\n")
        outside = self.scratch()
        try:
            os.link(old, outside / "old.md")
            os.link(s.file_of(Z1), outside / "z1.md")
        except OSError:
            self.skipTest("this filesystem cannot make a hard link")
        s.imported("e7d000000e32", "Archived case named", str(outside / "old.md"), "Wrapper only.\n")
        s.imported("e7d000000e33", "Archived case declared", str(outside / "z1.md"), "Wrapper only.\n")
        s.build_index()
        _planted(any(row.get("uid") == "e7d000000e31" for row in _jsonl(s.root / "vault" / "00-archive-index.jsonl"))
                 and "e7d000000e31" not in s.visible(ALICE), "the anchored note is not archived")
        for viewer in (BOB, ALICE):
            self.reads(s, viewer, "e7d000000e32", old.read_text(encoding="utf-8"))
            self.withheld(s, viewer, "e7d000000e33", "Zorvane archive", Z1)

    # -- The ruling: a bare anchored file name is not ownership -----------------------------------------------
    def test_ac6_a_bare_anchored_file_name_owns_nothing(self):
        """`memo-<R1>.md` and `standup-20261201.md` declare nothing and have no companion: they read for anyone.
        A record's own file is still found by its anchored name (the B1 fallback), so such a record reads as
        itself."""
        s = self.copy()
        s.original(f"originals/memo-{R1}.md", b"memo line one\nmemo line two\n")
        s.original("originals/standup-20261201.md", b"standup line one\n")
        s.imported("e7d000000e41", "Named case memo", f"originals/memo-{R1}.md", "Wrapper only.\n")
        s.imported("e7d000000e42", "Named case standup", "originals/standup-20261201.md", "Wrapper only.\n")
        plain = _raw_record(s.root / "vault" / "files" / "plainnote-e7d000000e43.md",
                            ["---", "type: note", 'title: "Plain anchored note"', "extraction_scope: ship",
                             "created: '2026-11-01'", "modified: '2026-11-01'", "state: active", "---"],
                            "plain anchored line\n")
        s.build_index()
        _planted(s.index_row("e7d000000e43").get("path") == f"vault/files/{plain.name}", "the anchored note is not indexed")
        for viewer in (BOB, ALICE):
            self.reads(s, viewer, "e7d000000e41", "memo line one\nmemo line two\n")
            self.reads(s, viewer, "e7d000000e42", "standup line one\n")
            run = self.reads(s, viewer, "e7d000000e43", plain.read_text(encoding="utf-8"))
            self.assertEqual(run.json.get("path"), os.path.realpath(plain), run.why())

    # -- G3: a cloud placeholder refuses as before, and is never opened ----------------------------------------
    def placeholders(self, s: EvidenceStudio) -> None:
        """The fixture's copy of every dataless guard on the read path, made to read PLACEHOLDER_FLAG instead of
        SF_DATALESS (which only the cloud-file provider can set), so a test can make a placeholder."""
        if not hasattr(os, "chflags"):
            self.skipTest("this platform has no file flags")
        for rel, guard, stand_in in DATALESS_GUARDS:
            path = s.root / "vault" / "tools" / rel
            text = path.read_text(encoding="utf-8")
            _planted(text.count(guard) == 1, f"the dataless guard in {rel} is not where it was: {guard!r}")
            path.write_text(text.replace(guard, stand_in), encoding="utf-8")

    def make_placeholder(self, path: Path, *, unopenable: bool) -> None:
        os.chflags(path, PLACEHOLDER_FLAG)
        _planted(os.stat(path).st_flags & PLACEHOLDER_FLAG, f"{path.name} did not take the flag")
        if unopenable:  # a placeholder the route opened would fail differently: the proof nothing opens it
            os.chmod(path, 0)
            self.addCleanup(os.chmod, path, 0o644)
            _planted(not os.access(path, os.R_OK), f"{path.name} is still readable (run as root?)")

    def test_ac6_a_cloud_placeholder_original_refuses_as_the_landed_reader_does(self):
        """G3: a placeholder `.md` refuses `source-missing` with the landed reason MOUNTED_SOURCE_DATALESS, and a
        placeholder picture's import shows its wrapper and names its original, as before. Neither is opened."""
        s = self.copy()
        self.placeholders(s)
        text = s.original("originals/cloud notes.md", f"---\nuid: '{R1}'\n---\ncloud notes line\n".encode("utf-8"))
        picture = s.original("originals/cloud picture.png", b"\x89PNG\r\n\x1a\nnot really a picture\n")
        s.imported("e7d000000e51", "Cloud case notes", "originals/cloud notes.md", "Wrapper only.\n")
        wrapper = s.imported("e7d000000e52", "Cloud case picture", "originals/cloud picture.png",
                             "Cloud case wrapper for a picture.\n")
        s.build_index()
        for path in (text, picture):
            self.make_placeholder(path, unopenable=True)
        for viewer in (BOB, ALICE):
            for args in (("read", "e7d000000e51", "1"), ("within", "e7d000000e51", "."),
                         ("cite", "e7d000000e51", "1", "1")):
                run = s.evidence(viewer, *args)
                self.refused(run, "source-missing")
                self.assertEqual(run.json.get("reason"), "MOUNTED_SOURCE_DATALESS", run.why())
                self.names_nothing(run, "cloud notes line")
            run = self.reads(s, viewer, "e7d000000e52", wrapper.read_text(encoding="utf-8"))
            self.assertEqual((run.json.get("source_kind"), run.json.get("path"), run.json.get("original")),
                             ("markdown", os.path.realpath(wrapper), os.path.realpath(picture)), run.why())
            titles = s.evidence(viewer, "titles", "^cloud case")
            self.assertEqual({row.get("uid"): row.get("path") for row in titles.rows},
                             {"e7d000000e51": os.path.realpath(text), "e7d000000e52": os.path.realpath(picture)},
                             titles.why())

    def test_ac6_a_placeholder_companion_leaves_its_original_unknown(self):
        """Pinned (round 2's guard, untested until now): a companion that is a placeholder is never read for its
        uid, so the original's owner is unknown and it is withheld, even from a viewer who may see the uid it
        holds."""
        s = self.copy()
        self.placeholders(s)
        s.original("originals/clouded pair.txt", b"cloudedpair line\n")
        companion = s.original("originals/.tropo-studio/clouded pair.txt.tropo.md",
                               _sidecar_text(R2, "originals", "clouded pair.txt").encode("utf-8"))
        s.imported("e7d000000e53", "Cloud case pair", "originals/clouded pair.txt", "Wrapper only.\n")
        s.build_index()
        self.make_placeholder(companion, unopenable=False)
        _planted(R2 in s.visible(ALICE), "ALICE may not see the companion's uid")
        for viewer in (BOB, ALICE):
            self.withheld(s, viewer, "e7d000000e53", "cloudedpair line")

    # -- round 4: every link of a file with more than one must be one the index knows ---------------------------
    def test_ac6_two_spellings_of_one_link_do_not_count_as_two(self):
        """Two files, each with two links, one of which no row names. Rows give the other link two spellings: a
        letter-case variant for the first file, a symlink to it for the second. Two names for two links, so counting
        names instead of links would read each file; counted as one link each, both are unavailable to everyone."""
        s = self.copy()
        cased = s.original("originals/spell-cased/one.txt", b"spellcased line\n")
        linked = s.original("originals/spell-linked/one.txt", b"spelllinked line\n")
        for original in (cased, linked):
            os.link(original, original.with_name("two.txt"))  # the link no row names
        linked.with_name("alias.txt").symlink_to(linked)
        try:
            folds = os.path.samefile(cased.with_name("ONE.txt"), cased)
        except OSError:
            folds = False
        if not folds:
            self.skipTest("this filesystem does not fold letter case")
        spellings = (("e7d000000e81", "originals/spell-cased/one.txt"),
                     ("e7d000000e82", "originals/spell-cased/ONE.txt"),
                     ("e7d000000e83", "originals/spell-linked/one.txt"),
                     ("e7d000000e84", "originals/spell-linked/alias.txt"))
        for uid, rel in spellings:
            s.imported(uid, f"Spelling case {uid[-2:]}", rel, "Wrapper only.\n")
        s.build_index()
        _planted(os.stat(cased).st_nlink == 2 and os.stat(linked).st_nlink == 2
                 and {"e7d000000e81", "e7d000000e82", "e7d000000e83", "e7d000000e84"} <= s.visible(BOB),
                 "the spellings are not as planned")
        for viewer in (BOB, ALICE):
            self.withheld(s, viewer, "e7d000000e81", "spellcased")
            self.withheld(s, viewer, "e7d000000e83", "spelllinked")

    def test_ac6_a_symlink_name_carries_the_companion_beside_the_file_it_points_at(self):
        """A link is accounted for by a symlink a row gives, which counting follows to the real name. The companion
        beside that real name is then evidence too: it names a hidden record, so the outsider is refused."""
        s = self.copy()
        source = s.original("originals/symkeeper/paired.txt", b"symkeepersecret line\n")
        s.original("originals/symkeeper/.tropo-studio/paired.txt.tropo.md",
                   _sidecar_text(R2, "originals/symkeeper", "paired.txt").encode("utf-8"))
        os.link(source, source.with_name("hl-paired.txt"))
        alias = s.root / "originals" / "symaway" / "alias.txt"
        alias.parent.mkdir(parents=True)
        alias.symlink_to(source)
        s.imported("e7d000000ea1", "Symlink keeper case", "originals/symaway/alias.txt", "Wrapper only.\n")
        s.imported("e7d000000ea2", "Symlink sibling case", "originals/symkeeper/hl-paired.txt", "Wrapper only.\n")
        s.build_index()
        _planted(os.stat(source).st_nlink == 2 and R2 not in s.visible(BOB) and R2 in s.visible(ALICE)
                 and {"e7d000000ea1", "e7d000000ea2"} <= s.visible(BOB), "the symlink case is not as planned")
        for uid in ("e7d000000ea1", "e7d000000ea2"):
            self.withheld(s, BOB, uid, "symkeepersecret", R2)
        # ALICE reads through the link; the symlink import itself is refused to everyone by the landed reader
        # (a symlink is not a regular source).
        self.reads(s, ALICE, "e7d000000ea2", "symkeepersecret line\n")

    def test_ac6_a_link_only_an_archived_row_knows_is_accounted_for(self):
        """The file's second name is known only to an archived import: it is a registered name (an archived row owns
        nothing, G2, but it says where the file's other link is), so the file reads."""
        s = self.copy()
        one = s.original("originals/archlink/one.txt", b"archlink line\n")
        os.link(one, one.with_name("two.txt"))
        s.write("e7d000000e91", "Archived link case", "Wrapper only.\n", type="external-artifact",
                source_path="originals/archlink/two.txt", state="archived", scope="argo-reference")
        s.imported("e7d000000e92", "Current link case", "originals/archlink/one.txt", "Wrapper only.\n")
        s.build_index()
        _planted(any(row.get("uid") == "e7d000000e91" for row in _jsonl(s.root / "vault" / "00-archive-index.jsonl"))
                 and "e7d000000e91" not in {row["uid"] for row in s.current_rows()}, "the earlier import is current")
        for viewer in (BOB, ALICE):
            self.reads(s, viewer, "e7d000000e92", "archlink line\n")

    def test_ac6_the_companion_beside_a_link_only_an_archived_row_knows_is_consulted(self):
        """An archived row's name is a registered name, so its companion is existing evidence: a companion beside
        that link naming a hidden record withholds the file from the outsider; the insider reads it."""
        s = self.copy()
        one = s.original("originals/archpair/one.txt", b"archpair line\n")
        os.link(one, one.with_name("two.txt"))
        s.original("originals/archpair/.tropo-studio/two.txt.tropo.md",
                   _sidecar_text(R2, "originals/archpair", "two.txt").encode("utf-8"))
        s.write("e7d000000e96", "Archived pair case", "Wrapper only.\n", type="external-artifact",
                source_path="originals/archpair/two.txt", state="archived")
        s.imported("e7d000000e97", "Current pair case", "originals/archpair/one.txt", "Wrapper only.\n")
        s.build_index()
        _planted("e7d000000e96" not in {row["uid"] for row in s.current_rows()} and R2 not in s.visible(BOB)
                 and R2 in s.visible(ALICE), "the archived pair is not as planned")
        self.withheld(s, BOB, "e7d000000e97", "archpair line", R2)
        self.reads(s, ALICE, "e7d000000e97", "archpair line\n")

    def test_ac6_a_single_name_original_takes_no_new_step(self):
        """With the archive index unreadable, an original with one name still reads (the link count is never
        taken for it), while a file with two names, both of them registered, is unavailable: its archived names
        cannot be read, so not every link can be accounted for."""
        s = self.copy()
        one = s.original("originals/twin/one.txt", b"twin line\n")
        os.link(one, one.with_name("two.txt"))
        s.imported("e7d000000e94", "Twin case one", "originals/twin/one.txt", "Wrapper only.\n")
        s.imported("e7d000000e95", "Twin case two", "originals/twin/two.txt", "Wrapper only.\n")
        s.build_index()
        archive = s.root / "vault" / "00-archive-index.jsonl"
        _planted(archive.is_file() and os.stat(s.root / TXT_SOURCE).st_nlink == 1, "the archive or TXT is not as planned")
        os.chmod(archive, 0)
        self.addCleanup(os.chmod, archive, 0o644)
        _planted(not os.access(archive, os.R_OK), "the archive index is still readable (run as root?)")
        for viewer in (BOB, ALICE):
            self.reads(s, viewer, TXT, TXT_TEXT)
            self.withheld(s, viewer, "e7d000000e94", "twin line")

    def test_ac6_one_unknown_owner_of_a_file_stays_unknown_whatever_the_index_order(self):
        """Two rows name one file: one's sidecar declares an empty uid (unknown), the other's owner is knowable. The
        file stays unknown whichever row the index holds first."""
        s = self.copy()
        cases = (("e7d000000e61", "e7d000000e62", "first"), ("e7d000000e64", "e7d000000e63", "second"))
        for unknown_uid, known_uid, place in cases:
            source = f"originals/order-{place}/x.txt"
            s.original(source, f"order {place} line\n".encode("utf-8"))
            sidecar = f"originals/order-{place}-side/.tropo-studio/x.txt.tropo.md"
            s.original(sidecar, b'---\nuid: ""\ntype: external-artifact\n---\n')
            s.write(unknown_uid, f"Order case unknown {place}", "Wrapper only.\n", type="external-artifact",
                    source_path=source, source_sidecar=sidecar)
            s.imported(known_uid, f"Order case known {place}", source, "Wrapper only.\n")
        s.build_index()
        order = [row["uid"] for row in s.current_rows()]
        _planted(order.index("e7d000000e61") < order.index("e7d000000e62")
                 and order.index("e7d000000e64") > order.index("e7d000000e63"),
                 "the index does not hold the unknown row first in one case and last in the other")
        for viewer in (BOB, ALICE):
            for _unknown_uid, known_uid, place in cases:
                self.withheld(s, viewer, known_uid, f"order {place} line")

    def test_ac6_a_rows_original_path_spelled_against_its_sidecar_names_its_original(self):
        """A restricted row with `source_sidecar` and `original_path: ../<name>` (no `source_path`, no sidecar on
        disk): that spelling is the one name the index has for the file, so a visible import of a hard link to it
        is withheld from the outsider and reads for the insider."""
        s = self.copy()
        source = s.original("originals/opath/notes.txt", b"opathsecret line\n")
        s.write("e7d000000e71", "Restricted pair f", "Wrapper only.\n", scope="argo-reference",
                type="external-artifact", original_path="../notes.txt",
                source_sidecar="originals/opath/.tropo-studio/notes.txt.tropo.md")
        names = self.other_names(s, source, self.scratch(), "f")
        s.build_index()
        _planted("e7d000000e71" in s.visible(ALICE) and "e7d000000e71" not in s.visible(BOB)
                 and not (source.parent / ".tropo-studio").exists()
                 and s.index_row("e7d000000e71").get("original_path") == "../notes.txt",
                 "the row is not as planned")
        for visible in names:
            self.withheld(s, BOB, visible, "opathsecret", "e7d000000e71")
            self.reads(s, ALICE, visible, "opathsecret line\n")


# =========================================================================== #
# The owner resolver's allow/deny matrix (Argus's next gate, asked 3 December):  #
# every owner kind crossed with the owner's standing, each cell through the    #
# real CLI for both principals. An allow cell must actually read.              #
# =========================================================================== #
READS, WITHHELD = "reads", "withheld"
MATRIX_KINDS = {1: "declared uid", 2: "companion", 3: "same file as a record's own file",
                4: "same file as an import's original"}
#: 1 visible to both principals; 2 hidden from BOB (restricted to INNER), visible to ALICE; 3 not current (archived,
#: and ship, so the projection alone would admit it); 4 unresolved (an owner that cannot be read).
MATRIX_STATES = {1: "visible", 2: "hidden", 3: "not current", 4: "unresolved"}
#: (kind, standing): (what BOB gets, what ALICE gets). An archived row owns nothing (G2), so a not-current owner
#: withholds only where the file itself names it (its frontmatter, or its companion's). For the two same-file kinds
#: the owner is a row of the current index; it is unresolved only when that index cannot be read, and then the call
#: refuses before anything is shown (`test_ac6_matrix_an_unreadable_index_shows_nothing`).
MATRIX = {
    (1, 1): (READS, READS), (1, 2): (WITHHELD, READS), (1, 3): (WITHHELD, WITHHELD), (1, 4): (WITHHELD, WITHHELD),
    (2, 1): (READS, READS), (2, 2): (WITHHELD, READS), (2, 3): (WITHHELD, WITHHELD), (2, 4): (WITHHELD, WITHHELD),
    (3, 1): (READS, READS), (3, 2): (WITHHELD, READS), (3, 3): (READS, READS),
    (4, 1): (READS, READS), (4, 2): (WITHHELD, READS), (4, 3): (READS, READS),
}


def _matrix_owner(kind: int, standing: int) -> str:
    return f"e7d000000b{kind}{standing}"


def _matrix_import(kind: int, standing: int) -> str:
    return f"e7d000000c{kind}{standing}"


#: Round 4 (Argus and Metis, evt_3de66338db051fc4_00000639, evt_18a966e2925916eb_00002342): a file with more than one
#: link reads only when the index's registered names account for every link and no owner they name is hidden from
#: the viewer; otherwise it is unavailable for everyone. One hidden owner, and visible imports of hard-linked files:
#: {import uid: (shape, what BOB gets, what ALICE gets)}.
MATRIX_HIDDEN = _matrix_owner(5, 2)
MATRIX_LINKS = {
    _matrix_import(5, 1): ("an unregistered link whose companion names a hidden record", WITHHELD, WITHHELD),
    _matrix_import(5, 3): ("a hard-linked file, both names registered, unowned (first name)", READS, READS),
    _matrix_import(5, 4): ("a hard-linked file, both names registered, unowned (second name)", READS, READS),
    _matrix_import(5, 5): ("a hard-linked file whose second name is unregistered", WITHHELD, WITHHELD),
    _matrix_import(5, 6): ("registered links whose companion names a hidden record (first name)", WITHHELD, READS),
    _matrix_import(5, 7): ("registered links whose companion names a hidden record (second name)", WITHHELD, READS),
}


class OwnerMatrix(RouteCase):
    """The allow/deny matrix of `original_owners`: one fixture holds every cell's owner and a visible import of a
    file that owner (and only that owner) holds."""

    m: "EvidenceStudio | None" = None
    originals: dict = {}

    @classmethod
    def setUpClass(cls):
        base = Path(tempfile.mkdtemp(prefix="evidence-matrix-", dir=_BASE)).resolve()
        cls.m = EvidenceStudio(base, copy_of=_STUDIO)
        cls.originals = cls.plant(cls.m, base / "outside")
        cls.m.build_index()

    @staticmethod
    def plant(s: EvidenceStudio, outside: Path) -> dict:
        """{import uid: its original's real path}, for every cell."""
        outside.mkdir()
        scope = {1: "ship", 2: "argo-reference", 3: "ship"}
        state = {1: "active", 2: "active", 3: "archived"}
        folder = "originals/matrix"
        found = {}
        for standing in (1, 2, 3, 4):
            # 1. declared uid: the original's own frontmatter names the owner (or an empty uid key, unresolved).
            owner = _matrix_owner(1, standing)
            if standing < 4:
                s.write(owner, f"Matrix owner 1{standing}", "Matrix owner body.\n", scope=scope[standing],
                        state=state[standing])
            declared = owner if standing < 4 else ""
            source = s.original(f"{folder}/declared-{standing}.md",
                                f"---\nuid: '{declared}'\n---\nmatrixdeclared {standing} line\n".encode("utf-8"))
            found[_matrix_import(1, standing)] = source
            # 2. companion: the original's companion sidecar names the owner (or an empty uid key, unresolved).
            owner = _matrix_owner(2, standing)
            if standing < 4:
                s.write(owner, f"Matrix owner 2{standing}", "Matrix owner body.\n", scope=scope[standing],
                        state=state[standing])
            source = s.original(f"{folder}/companion-{standing}.txt", f"matrixcompanion {standing} line\n".encode())
            sidecar = (_sidecar_text(owner, folder, source.name) if standing < 4
                       else '---\nuid: ""\ntype: external-artifact\n---\n')
            s.original(f"{folder}/.tropo-studio/{source.name}.tropo.md", sidecar.encode("utf-8"))
            found[_matrix_import(2, standing)] = source
            if standing == 4:
                continue
            # 3. same file as a record's own file: the owner is named only by its anchored file name (its file declares
            #    no uid), and the original is a hard link to that file outside the Studio.
            owner = _matrix_owner(3, standing)
            own = _raw_record(s.root / "vault" / "files" / f"matrixown-{owner}.md",
                              ["---", "type: note", f'title: "Matrix owner 3{standing}"',
                               f"extraction_scope: {scope[standing]}", "created: '2026-11-01'",
                               "modified: '2026-11-01'", f"state: {state[standing]}", "---"],
                              f"matrixown {standing} line\n")
            source = outside / f"own-{standing}.md"
            os.link(own, source)
            found[_matrix_import(3, standing)] = source
            # 4. same file as an import's original: the owner is an import of a plain file with no companion, and the
            #    original is a hard link to it beside it.
            owner = _matrix_owner(4, standing)
            theirs = s.original(f"{folder}/imported-{standing}.txt", f"matriximported {standing} line\n".encode())
            s.write(owner, f"Matrix owner 4{standing}", "Wrapper only.\n", type="external-artifact",
                    source_path=f"{folder}/imported-{standing}.txt", scope=scope[standing], state=state[standing])
            source = theirs.with_name(f"hl-imported-{standing}.txt")
            os.link(theirs, source)
            found[_matrix_import(4, standing)] = source
        # Round 4: hard-linked files, each name either one a row gives (an import of it) or one no row gives.
        s.write(MATRIX_HIDDEN, "Matrix owner 52", "Matrix owner body.\n", scope="argo-reference")

        def linked(first: str, second: str, companion_owner: "str | None" = None) -> tuple:
            one = s.original(f"{folder}/{first}", f"matrix {first} line\n".encode("utf-8"))
            two = one.with_name(second)
            os.link(one, two)
            if companion_owner:
                s.original(f"{folder}/.tropo-studio/{first}.tropo.md",
                           _sidecar_text(companion_owner, folder, first).encode("utf-8"))
            return one, two

        _sibling, found[_matrix_import(5, 1)] = linked("sibling.txt", "hl-sibling.txt", MATRIX_HIDDEN)
        found[_matrix_import(5, 3)], found[_matrix_import(5, 4)] = linked("pair-one.txt", "pair-two.txt")
        found[_matrix_import(5, 5)], _lone = linked("lone-one.txt", "lone-two.txt")
        found[_matrix_import(5, 6)], found[_matrix_import(5, 7)] = linked("held-one.txt", "held-two.txt",
                                                                          MATRIX_HIDDEN)
        for uid, source in found.items():
            recorded = str(source.relative_to(s.root)) if s.root in source.parents else str(source)
            s.imported(uid, f"Matrix case {uid[-2:]}", recorded, "Matrix case wrapper.\n")
        return {uid: os.path.realpath(source) for uid, source in found.items()}

    def planted_cells(self, kind: int) -> list:
        s = self.m
        current = {row["uid"] for row in s.current_rows()}
        for standing in (1, 2, 3):
            owner = _matrix_owner(kind, standing)
            expected = {1: (True, True, True), 2: (True, False, True), 3: (False, False, False)}[standing]
            _planted((owner in current, owner in s.visible(BOB), owner in s.visible(ALICE)) == expected
                     and (standing != 3 or owner in s.projection_visible(BOB)),
                     f"the owner of cell {kind}{standing} does not stand as planned")
        cells = [(standing, _matrix_import(kind, standing)) for standing in (1, 2, 3, 4) if (kind, standing) in MATRIX]
        for _standing, uid in cells:
            _planted(uid in s.visible(BOB) and uid in s.visible(ALICE), f"the import {uid} is not visible")
        return cells

    def assert_cell(self, kind: int, standing: int, uid: str) -> None:
        self.assert_outcome(uid, MATRIX[(kind, standing)], f"cell ({MATRIX_KINDS[kind]}, {MATRIX_STATES[standing]})",
                            _matrix_owner(kind, standing))

    def assert_outcome(self, uid: str, outcomes: tuple, where: str, owner: str) -> None:
        """What BOB and ALICE get for one import: an allow reads its original's lines and links it; a deny refuses
        read, within and cite in E4's words, names nothing, and its list row has no link."""
        s, original = self.m, self.originals[uid]
        text = Path(original).read_text(encoding="utf-8")
        for viewer, expected in zip((BOB, ALICE), outcomes):
            row = next((row for row in s.evidence(viewer, "titles", "^matrix case").rows if row.get("uid") == uid), {})
            if expected == READS:
                run = s.evidence(viewer, "read", uid, "1")
                self.assertEqual([line for _n, line in run.lines], _lines(text), f"{where} for {viewer}{run.why()}")
                self.assertEqual(run.json.get("path"), original, f"{where} for {viewer}{run.why()}")
                self.ok(run)
                self.assertEqual(row.get("path"), original, f"{where} for {viewer}: {row}")
                continue
            for args in (("read", uid, "1"), ("within", uid, "."), ("cite", uid, "1", "1")):
                run = s.evidence(viewer, *args)
                self.refused(run, "original-withheld")
                self.assertIn(WITHHELD_NOTE, str(run.json.get("message")).lower(), f"{where} for {viewer}{run.why()}")
                self.names_nothing(run, text.strip().split("\n")[-1], owner)
            self.assertEqual((row.get("link"), row.get("path"), row.get("link_note")), (None, None, WITHHELD_NOTE),
                             f"{where} for {viewer}: {row}")

    def matrix_row(self, kind: int) -> None:
        for standing, uid in self.planted_cells(kind):
            self.assert_cell(kind, standing, uid)

    def test_ac6_matrix_declared_uid(self):
        self.matrix_row(1)

    def test_ac6_matrix_companion(self):
        self.matrix_row(2)

    def test_ac6_matrix_same_file_as_a_records_own_file(self):
        self.matrix_row(3)

    def test_ac6_matrix_same_file_as_an_imports_original(self):
        self.matrix_row(4)

    # -- round 4: a file with more than one link -----------------------------------------------------------------
    def link_cells(self, *uids: str) -> None:
        s = self.m
        _planted(MATRIX_HIDDEN in s.visible(ALICE) and MATRIX_HIDDEN not in s.visible(BOB), "the owner is not hidden")
        known = {os.path.realpath(_studio_path_for_test(s.root, row.get(key))) for row in s.current_rows()
                 for key in ("path", "source_path", "original_path") if row.get(key)}
        folder = s.root / "originals" / "matrix"
        for unregistered in ("sibling.txt", "lone-two.txt"):
            _planted(os.path.realpath(folder / unregistered) not in known, f"a row names {unregistered}")
        for uid in uids:
            _planted(os.stat(self.originals[uid]).st_nlink == 2 and uid in s.visible(BOB) and uid in s.visible(ALICE),
                     f"the import {uid} is not a visible import of a file with two links")
            shape, *outcomes = MATRIX_LINKS[uid]
            self.assert_outcome(uid, tuple(outcomes), f"links ({shape})", MATRIX_HIDDEN)

    def test_ac6_matrix_an_unregistered_link_whose_companion_names_a_hidden_record_is_unavailable(self):
        """The round-3 leak: a companion names the hidden record beside a file no row names; a visible import names
        another link to it. Nothing the index knows leads to that companion, so the file is unavailable to all."""
        self.link_cells(_matrix_import(5, 1))

    def test_ac6_matrix_a_hard_linked_file_whose_names_are_all_registered_reads(self):
        self.link_cells(_matrix_import(5, 3), _matrix_import(5, 4))

    def test_ac6_matrix_a_hard_linked_file_with_an_unregistered_name_is_unavailable(self):
        self.link_cells(_matrix_import(5, 5))

    def test_ac6_matrix_registered_links_whose_companion_names_a_hidden_record(self):
        self.link_cells(_matrix_import(5, 6), _matrix_import(5, 7))

    def test_ac6_matrix_an_unreadable_index_shows_nothing(self):
        """The unresolved cell of the two same-file kinds: their owners are rows of the current index, and with that
        index unreadable every owner is unknown, so the call refuses and nothing of the file is shown."""
        s = EvidenceStudio(self.scratch(), copy_of=self.m)
        index = s.root / "vault" / "00-index.jsonl"
        os.chmod(index, 0)
        self.addCleanup(os.chmod, index, 0o644)
        _planted(not os.access(index, os.R_OK), "the index is still readable (run as root?)")
        for viewer in (BOB, ALICE):
            for kind in (3, 4):
                uid = _matrix_import(kind, 1)
                for args in (("read", uid, "1"), ("titles", "^matrix case")):
                    run = s.evidence(viewer, *args)
                    self.refused(run, "index-unavailable")
                    self.names_nothing(run, "matrixown 1 line", "matriximported 1 line", uid)

# =========================================================================== #
# AC7 - first-pass search and the formal gate are unchanged.                   #
# =========================================================================== #
REPO = TOOLS.parents[1]
TEST_FILE = Path(__file__).resolve()

#: This work's spec: the commit that adds the route names it, which tells a checkout of this work from any other.
SPEC = "f0150e5461af"
#: This work's own files (the dev-spec's committed_substrate, all NEW).
ROUTE_FILES =("vault/tools/tropo-evidence.py", "vault/tools/lib/evidence_link.py",
               "vault/tools/tests/test_evidence_route_f0150e5461af.py")
#: What AC7 and the Scope Boundaries name as unchanged: Orient and its packet path, tropo-find, the sealed forms,
#: the scoring rules and the release search criterion (the evaluation boards apart from the two public-reader
#: protocol files, and the governed records), tropo-vault-search, the viewer projection, the index and the
#: extracted-text cache.
NAMED_UNCHANGED = (
    r"^vault/tools/tropo-orient\.py$",
    r"^vault/tools/lib/orient_context\.py$",
    r"^vault/tools/lib/orient_",             # Orient's packet path (S1): every orient_* module, and below,
    r"^vault/tools/lib/original_mark\.py$",  # each module that path loads, measured (ORIENT_PACKET_PATH)
    r"tropo[-_]find",
    r"(^|/)lib/find[_.]",
    r"(^|/)sealed(/|$)",
    r"^boards/metis/evals/(?!v1104-search-and-inbox/g159-(public-reader\.md$|dev-reader/))",
    r"^vault/files/",
    r"^vault/tools/tropo-vault-search\.py$",
    r"^vault/tools/lib/viewer_projection\.py$",
    r"^vault/00-index\.",
    r"^\.tropo-studio/extract-cache/",
    r"^vault/tools/tropo-extract-text\.py$",
)
#: Orient's packet path as measured on 2026-12-03 (repair round 1, S1): the union of the modules `--task` and
#: `--packet` load in a synthetic fixture (traced from sys.modules) and the static `lib/` closure of
#: tropo-orient.py by the landed census rule (`lib.python_tool_frontmatter.helper_imports`), plus the extractor
#: Stage C loads by path. `_orient_closure()` recomputes the static half live, so a module Orient adds later is named.
ORIENT_PACKET_PATH = tuple("vault/tools/" + rel for rel in (
    "tropo-orient.py", "tropo-extract-text.py", "tropo-mint-id.py",
    "lib/audience_context.py", "lib/audience_gate.py", "lib/boot_identity.py", "lib/boot_reads.py", "lib/boot_view.py",
    "lib/candidate_agent_adapter.py", "lib/capture_segment.py", "lib/clone_instance.py",
    "lib/cross_vault_member_of.py", "lib/daily_spend.py", "lib/decay_gate.py", "lib/distiller.py",
    "lib/distiller_capture.py", "lib/distiller_content.py", "lib/distiller_edge.py", "lib/distiller_model_policy.py",
    "lib/distiller_query.py", "lib/distiller_ranker.py", "lib/event_identity.py", "lib/event_types.py",
    "lib/event_visibility.py", "lib/fast_yaml.py", "lib/folder_sidecar.py", "lib/frontmatter_verdict.py",
    "lib/gardener.py", "lib/governed_body.py", "lib/governed_path.py", "lib/group_authority.py",
    "lib/group_contract.py", "lib/group_registry.py", "lib/index_board_columns.py", "lib/index_surfaces.py",
    "lib/leaked_plants.py", "lib/lifecycle_pairing.py", "lib/lifecycle_target.py", "lib/list_rows.py", "lib/llm.py",
    "lib/loop_metering.py", "lib/memory_surfaces.py", "lib/metered_model.py", "lib/mint_fill.py",
    "lib/mint_registry_rows.py", "lib/normalized_body_hash.py", "lib/open_work.py", "lib/ops_log.py",
    "lib/orient_boot_current.py", "lib/orient_context.py", "lib/orient_reach.py", "lib/orient_session.py",
    "lib/orient_stage_c.py", "lib/orient_usage.py", "lib/origin_ids.py", "lib/original_mark.py",
    "lib/private_scope.py", "lib/pruning_contract.py", "lib/relation_registry.py", "lib/roadmap.py", "lib/segment.py",
    "lib/span_guard.py", "lib/task_circle.py", "lib/template_leg.py", "lib/tool_log.py", "lib/tool_run.py",
    "lib/viewer_projection.py", "lib/work_activity.py", "lib/work_graph.py", "lib/work_item_types.py",
))


def _orient_closure(tools: Path = SOURCE_TOOLS) -> set:
    """tropo-orient.py and every `lib/` module it reaches, by the landed census rule (helper_imports)."""
    from lib.python_tool_frontmatter import helper_imports
    lib_dir = tools / "lib"
    seen, frontier = {tools / "tropo-orient.py"}, [tools / "tropo-orient.py"]
    while frontier:
        current = frontier.pop()
        for helper in helper_imports(current.read_text(encoding="utf-8", errors="replace"), lib_dir):
            if helper not in seen:
                seen.add(helper)
                frontier.append(helper)
    return {"vault/tools/" + p.relative_to(tools).as_posix() for p in seen}


NAMED_UNCHANGED = NAMED_UNCHANGED + tuple("^" + re.escape(path) + "$" for path in ORIENT_PACKET_PATH)


def _names_unchanged(path: str) -> bool:
    return any(re.search(pattern, path) for pattern in NAMED_UNCHANGED)


#: The per-run fields of `tropo-orient.py --packet` output, masked before comparing and nothing else
#: (Argus's ruling, 2026-12-03 04:51Z). The control below proves these are exactly the fields that vary.
VOLATILE_PACKET_FIELDS = frozenset({
    ("observations", "request_id"),
    ("observations", "invoked_at"),
    ("observations", "duration_seconds"),
    ("observations", "usage_feedback", "request_id"),
})
RANKING_TIME = "2026-12-01T00:00:00+00:00"


def _git(*args: str, repo: Path = REPO) -> subprocess.CompletedProcess:
    """A git call on this checkout (read-only there), with no inherited GIT_* environment."""
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=_clean_env(),
                          timeout=120)


def _git_history(repo: Path = REPO) -> bool:
    try:
        return _git("rev-parse", "--is-inside-work-tree", repo=repo).stdout.strip() == "true"
    except (OSError, subprocess.SubprocessError):
        return False


def _this_work(repo: Path = REPO) -> tuple:
    """(base commit, the paths this work changed, how they were found), or (None, set(), why there is nothing here).

    This work is the range from the merge-base with origin/main to HEAD, and only while that range ADDS the route in
    a commit naming the spec. The whole range counts then, so an edit committed apart from the route's own files is
    still this work's. Once the route is in the base (landed, or any later branch) the diff half has nothing to
    measure: reading later commits as this work would turn red on every later change to Orient or to a record."""
    if not _git_history(repo):
        return None, set(), "no git history"
    fork = _git("merge-base", "HEAD", "origin/main", repo=repo)
    if fork.returncode != 0 or not fork.stdout.strip():
        return None, set(), "no origin/main to measure this work from"
    base = fork.stdout.strip()
    added = _git("log", "--no-merges", "--diff-filter=A", "--format=%s", f"{base}..HEAD", "--", ROUTE_FILES[0],
                 repo=repo).stdout
    if SPEC not in added:
        return None, set(), "this checkout is not adding the route"
    paths = {p for p in _git("diff", "--name-only", base, "HEAD", repo=repo).stdout.split("\n") if p}
    return base, paths, f"the branch since its merge-base {base[:10]} with origin/main"


def _diff_paths(a, b, path=()) -> set:
    """Every JSON path at which two parsed documents differ."""
    if isinstance(a, dict) and isinstance(b, dict):
        out = set()
        for key in set(a) | set(b):
            if key not in a or key not in b:
                out.add(path + (key,))
            else:
                out |= _diff_paths(a[key], b[key], path + (key,))
        return out
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return {path}
        out = set()
        for i, (x, y) in enumerate(zip(a, b)):
            out |= _diff_paths(x, y, path + (i,))
        return out
    return set() if (type(a) is type(b) and a == b) else {path}


def _masked(raw: str) -> str:
    """`--packet` output with exactly the four per-run fields replaced, re-serialized the way Orient prints it."""
    value = json.loads(raw)
    _planted(json.dumps(value, indent=1) + "\n" == raw, "re-serializing the packet does not reproduce Orient's bytes")
    for path in VOLATILE_PACKET_FIELDS:
        node = value
        for key in path[:-1]:
            node = node[key]
        _planted(path[-1] in node, f"the packet has no {'.'.join(path)}")
        node[path[-1]] = "<varies per run>"
    return json.dumps(value, indent=1) + "\n"


class OrientUnchanged(RouteCase):

    def test_ac7_the_named_files_include_orients_packet_path(self):
        """S1: an edit to any module Orient's packet path loads is an edit AC7 names, not only tropo-orient.py."""
        closure = _orient_closure()
        _planted("vault/tools/lib/orient_stage_c.py" in closure and "vault/tools/lib/original_mark.py" in closure,
                 "the measured closure misses Stage C or original_mark")
        missing = sorted(p for p in ORIENT_PACKET_PATH if not _names_unchanged(p))
        self.assertEqual(missing, [], "modules of Orient's packet path AC7's diff half would not name")

    def test_ac7_this_works_diff_touches_none_of_the_named_files(self):
        base, paths, how = _this_work()
        if base is None:
            self.skipTest(f"{how}: the diff half of AC7 is proved on the candidate")
        _planted(ROUTE_FILES[0] in paths, f"{how} does not include the route")
        closure = _orient_closure()      # a module Orient's packet path reaches today, named or not yet pinned
        self.assertEqual(sorted(p for p in paths if _names_unchanged(p) or p in closure), [],
                         f"{how} touches files AC7 names as unchanged")

    def test_ac7_the_diff_half_reads_only_the_work_that_adds_the_route(self):
        """While the route is being added the whole range is this work, a stray record edit included. After it
        lands, someone else's later record edit is not; nor is a commit that installs the route without the spec."""
        repo = self.scratch() / "history"
        repo.mkdir()

        def run(*args):
            proc = _git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false",
                        "-c", "core.hooksPath=/dev/null", *args, repo=repo)
            _planted(proc.returncode == 0, f"git {args}: {proc.stderr}")
            return proc.stdout.strip()

        def commit(subject, rel):
            (repo / rel).parent.mkdir(parents=True, exist_ok=True)
            (repo / rel).write_text(subject + "\n", encoding="utf-8")
            run("add", "--", rel)
            run("commit", "-q", "-m", subject)
            return run("rev-parse", "HEAD")

        run("init", "-q")
        start = commit("start", "vault/tools/tropo-orient.py")
        run("update-ref", "refs/remotes/origin/main", start)
        commit(f"Evidence route {SPEC}: add it", ROUTE_FILES[0])
        landed = commit("a stray edit", "vault/files/a-record.md")
        self.assertEqual(_this_work(repo)[:2], (start, {ROUTE_FILES[0], "vault/files/a-record.md"}))
        run("update-ref", "refs/remotes/origin/main", landed)
        commit(f"a later record naming {SPEC}", "vault/files/later.md")
        self.assertEqual(_this_work(repo)[:2], (None, set()), "a later change was read as this work")
        commit(f"a later follow-up of {SPEC} to the route", ROUTE_FILES[0])
        self.assertEqual(_this_work(repo)[:2], (None, set()), "a change to the landed route was read as adding it")
        run("update-ref", "refs/remotes/origin/main", start)
        run("checkout", "-q", "--detach", start)
        commit("update to a new version", ROUTE_FILES[0])
        self.assertEqual(_this_work(repo)[:2], (None, set()), "an install that names no spec was read as this work")

    def base_tools(self, into: Path) -> Path:
        """The tools as they were before this work: this checkout's, with every tools file this work changed put
        back as it was at the base (and this work's new files removed)."""
        shutil.copytree(SOURCE_TOOLS, into, ignore=shutil.ignore_patterns("tests", "__pycache__"))
        base, changed, _how = _this_work()
        paths = set(ROUTE_FILES) | changed
        for rel in sorted(paths):
            if not rel.startswith("vault/tools/") or rel.startswith("vault/tools/tests/"):
                continue
            target = into / rel[len("vault/tools/"):]
            shown = _git("show", f"{base}:{rel}") if base else None
            if shown is not None and shown.returncode == 0:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(shown.stdout, encoding="utf-8")
            elif target.exists():
                target.unlink()
        _planted(not (into / "tropo-evidence.py").exists() and not (into / "lib" / "evidence_link.py").exists(),
                 "the base tools still carry the route")
        return into

    def orient(self, template: Path, stage: Path, tools: Path, task: str) -> tuple:
        """`--task` and `--packet` output of the given tools, run on a fresh copy of the frozen Studio at one fixed
        path (so absolute paths in the output agree between runs)."""
        if stage.exists():
            shutil.rmtree(stage)
        shutil.copytree(template, stage, symlinks=True, ignore=lambda folder, names: (
            ["tools"] if Path(folder) == template / "vault" else []))
        shutil.copytree(tools, stage / "vault" / "tools", ignore=shutil.ignore_patterns("tests", "__pycache__"))
        orient = [sys.executable, "-B", str(stage / "vault" / "tools" / "tropo-orient.py"), "--as", BOB, "--task", task]
        text = subprocess.run(orient, cwd=stage, capture_output=True, text=True, env=_clean_env(), timeout=600)
        packet = subprocess.run(orient + ["--packet", "--ranking-time", RANKING_TIME], cwd=stage,
                                capture_output=True, text=True, env=_clean_env(), timeout=600)
        return text, packet

    def test_ac7_orient_task_and_packet_are_byte_identical_before_and_after(self):
        scratch = self.scratch()
        before = self.base_tools(scratch / "base-tools")
        frozen = build_main(scratch / "frozen", tools=before)       # the frozen fixture, indexed by the base tools
        stage = scratch / "stage" / "studio"
        for task in (S01, HUB):
            base_1 = self.orient(frozen.root, stage, before, task)
            base_2 = self.orient(frozen.root, stage, before, task)
            after = self.orient(frozen.root, stage, SOURCE_TOOLS, task)
            for label, (text, packet) in (("base", base_1), ("base again", base_2), ("after", after)):
                _planted(text.returncode == 0 and packet.returncode == 0 and text.stdout and packet.stdout,
                         f"{label} Orient did not run on {task}: {text.stderr[-600:]}{packet.stderr[-600:]}")
            # The control: two runs of the unchanged base differ in exactly the four masked fields, and the
            # --task output not at all. A new volatile field fails here, loudly.
            self.assertEqual(base_1[0].stdout, base_2[0].stdout, f"--task output varies run to run on {task}")
            self.assertEqual(_diff_paths(json.loads(base_1[1].stdout), json.loads(base_2[1].stdout)),
                             set(VOLATILE_PACKET_FIELDS), f"--packet varies run to run outside the four fields on {task}")
            # Before and after.
            self.assertEqual(after[0].stdout, base_1[0].stdout, f"--task output changed on {task}")
            self.assertEqual(after[0].stderr, base_1[0].stderr, f"--task stderr changed on {task}")
            self.assertEqual(_masked(after[1].stdout), _masked(base_1[1].stdout), f"--packet output changed on {task}")
            self.assertEqual(after[1].stderr, base_1[1].stderr, f"--packet stderr changed on {task}")


# =========================================================================== #
# AC10 - each part is load-bearing: a person's slip turns its test red.         #
# =========================================================================== #
EVIDENCE, LINKS = "tropo-evidence.py", "lib/evidence_link.py"
HIDDEN_ROWS = ("HiddenRowsChangeNothing", "test_ac1_hidden_rows_added_removed_or_changed_leave_the_output_byte_identical")
OWNERS = "OwnersWhereverTheOriginalLives"
ROUND3 = "OwnersOfWhatTheIndexKnows"
ROUND_TRIP = ("OneLinkEmitter", "test_ac9_every_destination_round_trips_to_the_existing_file_for_awkward_names")

#: (letter, the slip, file, [(exact text, replacement)], the named test). Each text must occur exactly once.
MUTATIONS = (
    ("a", "the viewer filter is applied after ranking (df and the candidates counted over every current record)",
     EVIDENCE, [("for uid in sorted(visible)))", "for uid in sorted(rows)))")], HIDDEN_ROWS),
    ("b", "search rewrites the FTS5 expression (every expression treated as plain words joined with OR)",
     EVIDENCE, [("expression = any_expression(args.any) if args.any is not None else args.expression",
                 "expression = any_expression(args.any if args.any is not None else args.expression)")],
     ("SearchByExpression", "test_ac1_and_or_and_phrase_return_the_helpers_candidate_set")),
    ("c", "cite trusts the token without re-checking the source",
     EVIDENCE, [("if bound[1:4] != (source.kind, source.source_hash, source.extraction_hash) or bound[6] != slice_hash:",
                 "if bound is None:  # the token was checked when it was read")],
     ("CiteReReads", "test_ac5_with_a_token_one_changed_byte_in_the_range_or_elsewhere_refuses")),
    ("d-relative", "a relative path is printed",
     LINKS, [('return Link(f"[{text}]({destination(real)})", real, None)',
              'return Link(f"[{text}]({destination(os.path.relpath(real))})", real, None)')], ROUND_TRIP),
    ("d-unchecked", "an original's path is printed without checking it exists",
     EVIDENCE, [("            mark = original_mark(row, ROOT)\n"
                 "            if mark:\n"
                 "                return evidence_link.Link(None, None, f\"original {mark}\")\n"
                 "            return evidence_link.link(_original_path(row), title, uid=uid, original=True)\n",
                 "            return evidence_link.Link(f\"[{title}]({_original_path(row)})\", _original_path(row), None)\n")],
     ("OneLinkEmitter", "test_ac9_a_removed_original_prints_the_not_on_this_machine_line_instead")),
    ("d-fragment", "a line fragment is added to the path",
     LINKS, [('return Link(f"[{text}]({destination(real)})", real, None)',
              'return Link(f"[{text}]({destination(real)}#L1)", real, None)')], ROUND_TRIP),
    ("e", "read allows more than 65 lines",
     EVIDENCE, [("if count > READ_MAX:", "if count > READ_MAX + 35:")],
     ("ReadAtMost65Lines", "test_ac4_a_count_over_65_refuses_naming_the_limit")),
    ("f", "extracted-text lines are labelled as the original's lines",
     EVIDENCE, [("return EXTRACTED_LINES if self.kind == EXTRACTED_TEXT else FILE_LINES", "return FILE_LINES")],
     ("WithinOneRecord", "test_ac3_extracted_text_lines_carry_their_label")),
    ("g", "edges names a hidden neighbour",
     EVIDENCE, [("if other in visible and other in rows:", "if other in rows:")],
     ("TitlesAndEdges", "test_ac2_edges_lists_visible_neighbours_with_relation_and_direction")),
    ("h", "search orders by the index's corpus-wide rank",
     EVIDENCE, [("{SNIPPET} FROM entries_fts WHERE entries_fts MATCH ? AND {restricted}\"",
                 "{SNIPPET} FROM entries_fts WHERE entries_fts MATCH ? AND {restricted} ORDER BY rank\""),
                ("ordered = sorted(candidates, key=lambda uid: (-scores[uid], uid))[:MAX_SEARCH]",
                 "ordered = list(candidates)[:MAX_SEARCH]")], HIDDEN_ROWS),
    ("i", "Markdown line numbers are counted from the body, not the whole file",
     EVIDENCE, [("return Source(MARKDOWN, split_lines(_decode(raw)), _sha(raw), None, link, None)",
                 "return Source(MARKDOWN, split_lines(_decode(raw).split(\"\\n---\\n\", 1)[-1]), _sha(raw), None, "
                 "link, None)")],
     ("WithinOneRecord", "test_ac3_markdown_numbers_are_full_file_lines_with_the_frontmatter_counted")),
    ("j", "a destination with a space, bracket, # or % is printed without percent-encoding",
     LINKS, [("return urllib.parse.quote(path, safe=_SAFE)", 'return "<" + path + ">"')], ROUND_TRIP),
    ("n", "N counts every current record, hidden ones included",
     EVIDENCE, [("n_visible = len(visible)", "n_visible = len(rows)")],
     ("SearchByExpression", "test_ac1_n_is_the_number_of_visible_records")),
    # -- repair round 1: each cure removed, as a person's slip ----------------------------------------------------
    ("b1-any-line", "a file that merely mentions the uid is taken as the record's",
     EVIDENCE, [("    return real if declared == uid else None",
                 '    return real if uid in real.read_text(encoding="utf-8", errors="replace") else None')],
     ("RecordIdentity", "test_ac6_a_nested_uid_key_does_not_make_a_file_this_record")),
    ("b1-symlink", "the fallback follows a symlink out of a governed home",
     EVIDENCE, [("        if candidate.is_symlink():\n            return None", "        if False:\n            return None")],
     ("RecordIdentity", "test_ac6_a_symlink_out_of_its_governed_home_is_not_followed")),
    ("b1-unsafe", "a uid governed_path refuses as unsafe falls through to the index path",
     EVIDENCE, [("            return None  # never guess", "            found = None  # try the index path instead")],
     ("RecordIdentity", "test_ac6_a_uid_the_governed_resolver_refuses_is_never_read_another_way")),
    ("b1-no-identity", "the index path is trusted with no identity check (r8)",
     EVIDENCE, [("        return _verified_index_path(uid, literal)",
                 "        return ROOT / literal if isinstance(literal, str) and (ROOT / literal).is_file() else None")],
     ("RecordIdentity", "test_ac6_an_index_path_to_another_records_file_is_never_read_as_this_record")),
    ("b2-owner", "an original that is another record's is read for anyone who may see the import",
     "lib/original_access.py", [("        return current != owners or not owners <= self.visible(current)", "        return False")],
     ("OriginalOwnership", "test_ac6_an_original_that_belongs_to_another_record_shows_only_to_that_records_viewers")),
    ("b2-companion", "the pair's companion sidecar is not consulted",
     "lib/original_access.py", [("        paired = file_identity(root, pair_move.sidecar(name))", "        paired = NOBODY")],
     ("OriginalOwnership", "test_ac6_an_original_that_belongs_to_another_record_shows_only_to_that_records_viewers")),
    ("b2-current", "an owner the projection admits counts even when it is not a current record",
     "lib/original_access.py", [("        return current != owners or not owners <= self.visible(current)",
                 "        return not owners <= self.visible(owners)")],
     ("OriginalOwnership", "test_ac6_an_original_that_belongs_to_another_record_shows_only_to_that_records_viewers")),
    ("r7", "cite compares the source and slice hashes but not the extraction hash",
     EVIDENCE, [("if bound[1:4] != (source.kind, source.source_hash, source.extraction_hash) or bound[6] != slice_hash:",
                 "if bound[1:3] != (source.kind, source.source_hash) or bound[6] != slice_hash:")],
     ("SlipsTheSuiteMissed", "test_ac5_a_token_refuses_a_re_extraction_of_an_unchanged_original")),
    ("r9", "N counts the viewer's archived records",
     EVIDENCE, [("n_visible = len(visible)",
                 'n_visible = len(route.visible(r[0] for r in conn.execute("SELECT uid FROM entries")))')],
     ("SearchByExpression", "test_ac1_n_is_the_number_of_visible_records")),
    ("r11", "edges lists neighbours that are not current",
     EVIDENCE, [("visible = route.visible(uid for uid in neighbours if uid in rows)",
                 "visible = route.visible(neighbours)"),
                ("if other in visible and other in rows:", "if other in visible:"),
                ("_row(route, other, rows[other], rel=rel, direction=direction)",
                 "_row(route, other, rows.get(other, {}), rel=rel, direction=direction)")],
     ("SlipsTheSuiteMissed", "test_ac2_edges_never_lists_a_neighbour_that_is_not_current")),
    ("m17", "score ties are broken by index rowid instead of uid",
     EVIDENCE, [("ordered = sorted(candidates, key=lambda uid: (-scores[uid], uid))[:MAX_SEARCH]",
                 "ordered = sorted(candidates, key=lambda uid: (-scores[uid], candidates[uid][0]))[:MAX_SEARCH]")],
     ("SlipsTheSuiteMissed", "test_ac1_score_ties_go_to_the_lower_uid_whatever_the_index_order")),
    ("r10", "terms under NOT are scored",
     EVIDENCE, [("            self.primary(columns, True)", "            self.primary(columns, excluded)")],
     ("SlipsTheSuiteMissed", "test_ac1_terms_under_not_add_nothing_to_the_order")),
    ("n1", "only the backslash and the brackets are escaped in link text",
     LINKS, [('return "".join("\\\\" + ch if ch in ASCII_PUNCTUATION else ch for ch in text)',
              'return text.replace("\\\\", "\\\\\\\\").replace("[", "\\\\[").replace("]", "\\\\]")')],
     ("LinkTextReadsAsWritten", "test_ac9_link_text_escapes_every_ascii_punctuation_character")),
    ("n2", "an argument is used without checking it is UTF-8",
     EVIDENCE, [("if not all(_utf8(arg) for arg in given):", "if False:")],
     ("ArgumentsAndSpans", "test_ac1_a_non_utf8_argument_refuses_without_a_traceback")),
    ("n3", "read quietly rewrites a start or count below 1 to 1",
     EVIDENCE, [("    if start < 1 or count < 1:\n", "    start, count = max(1, start), max(1, count)\n    if False:\n")],
     ("ArgumentsAndSpans", "test_ac4_a_start_or_count_below_1_refuses")),
    ("n4-original", "read of a picture import does not name the original it stands for",
     EVIDENCE, [("link, named.path,", "link, None,")],
     ("OneDestinationPerImport", "test_ac8_a_picture_imports_read_links_the_bytes_it_read_and_names_its_original")),
    ("n4-resolver", "a list row checks the original without the reader's resolver",
     EVIDENCE, [("            row = _with_resolved_original(row)  # one resolver: the row checks the file read would read\n",
                 "")],
     ("OneDestinationPerImport", "test_ac9_a_home_relative_original_resolves_one_way_in_every_verb")),
    # -- repair round 2: each source of ownership, and each cure, removed ----------------------------------------
    ("e1-root-gate", "the ownership check stops at a path that does not spell the Studio root (the held head's gate)",
     "lib/original_access.py", [("        found = self.owners(uid, original)\n",
                 "        if Path(os.path.realpath(self.root)) not in Path(os.path.realpath(original)).parents:\n"
                 "            return False\n"
                 "        found = self.owners(uid, original)\n")],
     (OWNERS, "test_ac6_a_hard_link_outside_the_studio_is_the_records_own_file")),
    ("e1-declared", "source 1: the original's own declared identity is not read",
     "lib/original_access.py", [("    content = file_identity(root, path, status)", "    content = NOBODY")],
     (OWNERS, "test_ac6_a_copy_outside_reads_unless_it_still_declares_a_record_the_viewer_may_not_see")),
    ("e1-name", "a bare anchored file name is taken as ownership (round 2's source 2, ruled out at 24080f531a)",
     "lib/original_access.py", [("    for name in sorted(names | {Path(os.path.realpath(name)) for name in names}):\n        paired = file_identity(root, pair_move.sidecar(name))\n",
                 "    for name in sorted(names | {Path(os.path.realpath(name)) for name in names}):\n        anchored = governed_path.parse_anchored_uid(name.name)\n"
                 "        if anchored:\n            uids.add(anchored[1])\n"
                 "        paired = file_identity(root, pair_move.sidecar(name))\n")],
     (ROUND3, "test_ac6_a_bare_anchored_file_name_owns_nothing")),
    ("e1-same-record", "source 4: an indexed record whose own file is the same file is not an owner",
     "lib/original_access.py", [('        add(row.get("path"), uid, "records")\n', "")],
     (OWNERS, "test_ac6_a_hard_link_to_a_record_named_only_by_its_file_name_is_that_records")),
    ("e2-same-import", "source 5: another import of the same file is not an owner",
     "lib/original_access.py", [('    uids |= known.get("imports", set())\n', "")],
     (OWNERS, "test_ac6_two_imports_of_one_file_each_own_it")),
    ("e2-every-name", "the companion and name are read only under the path as given, not every name the file has",
     "lib/original_access.py", [('    names = {path, Path(os.path.realpath(path)), *known.get("names", ())}',
                 "    names = {path, Path(os.path.realpath(path))}")],
     (OWNERS, "test_ac6_a_hard_link_to_an_original_carries_that_originals_companion")),
    ("e3-parser", "identity is read by lib/governed_path's reader alone, not the indexer's",
     "lib/original_access.py", [("    claims, unknown = _indexer_claims(indexer, path, raw)", "    claims, unknown = set(), False")],
     (OWNERS, "test_ac6_a_uid_line_with_an_inline_comment_names_its_owner")),
    ("e3-strict", "a uid key the strict reader cannot parse does not make the owner unknown",
     "lib/original_access.py", [("                unknown = True  # a uid key the strict reader cannot parse: its owner is unknown",
                 "                pass")],
     (OWNERS, "test_ac6_a_uid_key_no_reader_can_parse_is_withheld_from_everyone")),
    ("e4-wording", "a withheld original is worded as if for this viewer alone",
     EVIDENCE, [('ORIGINAL_WITHHELD = "the original belongs to another record and cannot be shown here"',
                 'ORIGINAL_WITHHELD = "original cannot be shown to this viewer"')],
     (OWNERS, "test_ac6_a_withheld_original_reads_the_same_whoever_keeps_it_back")),
    # -- repair round 3: each guard added or moved, removed ------------------------------------------------------
    ("g1-sidecar-folder", "a row's own names for its original are not resolved against its sidecar's folder",
     "lib/original_access.py", [("            names += [_sidecar_relative(sidecar, row.get(key)) for key in ORIGINAL_KEYS]\n", "")],
     (ROUND3, "test_ac6_a_row_spelled_relative_to_its_sidecar_names_its_original_when_the_sidecar_is_gone")),
    ("g1-sidecar-read", "a row's sidecar is not read for the names it gives the original",
     "lib/original_access.py", [("            fields = _frontmatter_scalars(root, sidecar, ORIGINAL_KEYS)", "            fields = {}")],
     (ROUND3, "test_ac6_another_name_for_a_paired_original_is_that_imports_beside_it_and_outside")),
    ("g1-sidecar-uid", "the uid a row's sidecar declares does not own the original",
     "lib/original_access.py", [("            owners |= paired.uids\n", "")],
     (ROUND3, "test_ac6_the_sidecar_a_row_names_owns_its_original_wherever_it_sits")),
    ("g1-sidecar-unknown", "a row's sidecar that is a placeholder does not leave the owner unknown",
     "lib/original_access.py", [('content.unknown or known.get("unknown", False)', "content.unknown")],
     (ROUND3, "test_ac6_the_sidecar_a_row_names_owns_its_original_wherever_it_sits")),
    ("g2-archived", "archived rows own (records and imports alike)",
     "lib/original_access.py", [('    return _jsonl_rows(Path(studio_root) / "vault" / "00-index.jsonl")',
                 '    vault = Path(studio_root) / "vault"\n'
                 '    return [*_jsonl_rows(vault / "00-index.jsonl"),\n'
                 '            *_jsonl_rows(vault / "00-archive-index.jsonl", missing_ok=True)]')],
     (OWNERS, "test_ac6_an_archived_import_of_the_same_file_owns_nothing")),
    ("g3-placeholder-first", "the ownership check runs before the placeholder check",
     "lib/original_access.py", [("        if is_placeholder(original):\n            return False  # the placeholder guard runs first: the "
                 "landed reader refuses it, a picture shows its wrapper\n", "")],
     (ROUND3, "test_ac6_a_cloud_placeholder_original_refuses_as_the_landed_reader_does")),
    ("g3-no-guard", "a placeholder is opened to learn whose it is",
     "lib/original_access.py", [('    if getattr(status, "st_flags", 0) & SF_DATALESS:\n        return UNKNOWN\n', "")],
     (ROUND3, "test_ac6_a_placeholder_companion_leaves_its_original_unknown")),
    # -- repair round 4: every link of a file with more than one ----------------------------------------------
    ("r4-links", "a file with more than one link is read without accounting for its links",
     "lib/original_access.py", [("    if status.st_nlink > 1:\n", "    if False:\n")],
     ("OwnerMatrix", "test_ac6_matrix_an_unregistered_link_whose_companion_names_a_hidden_record_is_unavailable")),
    ("r4-single", "the link step runs for a file with one name too",
     "lib/original_access.py", [("    if status.st_nlink > 1:\n", "    if status.st_nlink >= 1:\n")],
     (ROUND3, "test_ac6_a_single_name_original_takes_no_new_step")),
    ("r4-dedup", "names are counted, not links, so a second spelling hides an unknown link",
     "lib/original_access.py", [('        keys.add((folder.st_dev, folder.st_ino, unicodedata.normalize("NFC", real.name).casefold()))',
                 "        keys.add(str(name))")],
     (ROUND3, "test_ac6_two_spellings_of_one_link_do_not_count_as_two")),
    ("r4-archive-names", "the names archived rows give a file are not registered",
     "lib/original_access.py", [("            names |= _archived_names(root, status, archived)\n", "            names |= set()\n")],
     (ROUND3, "test_ac6_a_link_only_an_archived_row_knows_is_accounted_for")),
    ("r4-archive-unreadable", "an archive index that cannot be read is taken as having no names",
     "lib/original_access.py", [("            names |= _archived_names(root, status, archived)\n        except (OSError, ValueError):\n"
                 "            unknown = True\n",
                 "            names |= _archived_names(root, status, archived)\n        except (OSError, ValueError):\n"
                 "            pass\n")],
     (ROUND3, "test_ac6_a_single_name_original_takes_no_new_step")),
    ("r4-archive-companions", "archived names are counted as links but their companions are not consulted",
     "lib/original_access.py", [("            names |= _archived_names(root, status, archived)\n",
                 "            elsewhere = _archived_names(root, status, archived)\n"),
                ("        if not _every_link_known(names, status.st_nlink):",
                 "        if not _every_link_known(names | locals().get('elsewhere', set()), status.st_nlink):")],
     (ROUND3, "test_ac6_the_companion_beside_a_link_only_an_archived_row_knows_is_consulted")),
    ("r4-unknown-or", "a later row's knowable owner clears an earlier row's unknown for the same file",
     "lib/original_access.py", [('                entry["unknown"] = entry["unknown"] or unknown', '                entry["unknown"] = unknown')],
     (ROUND3, "test_ac6_one_unknown_owner_of_a_file_stays_unknown_whatever_the_index_order")),
    ("r4-row-original-path", "a row's original_path is not read against its sidecar's folder",
     "lib/original_access.py", [("            names += [_sidecar_relative(sidecar, row.get(key)) for key in ORIGINAL_KEYS]\n",
                 '            names += [_sidecar_relative(sidecar, row.get(key)) for key in ("source_path",)]\n')],
     (ROUND3, "test_ac6_a_rows_original_path_spelled_against_its_sidecar_names_its_original")),
    ("r4-sidecar-original-path", "the sidecar's own original_path is not a name of the original",
     "lib/original_access.py", [('                      _studio_path(root, fields.get("original_path"))]', "                      None]")],
     (ROUND3, "test_ac6_the_original_path_a_sidecar_records_names_its_original_when_nothing_else_does")),
)


class MutationsAreCaught(RouteCase):
    """Each slip is applied to a throwaway copy of the tools; its named test, run against that copy through
    EVIDENCE_ROUTE_TOOLS, must fail by an assertion about the route (never by a fixture that did not plant)."""

    def setUp(self):
        if os.environ.get("EVIDENCE_ROUTE_TOOLS"):
            self.skipTest("this run is itself a mutation run; mutation runs do not nest")

    def tools_copy(self) -> Path:
        copy = self.scratch() / "tools"
        shutil.copytree(TOOLS, copy, ignore=shutil.ignore_patterns("tests", "__pycache__"))
        return copy

    def run_named(self, tools: Path, named) -> dict:
        """{test name: (outcome, message)} for the named tests run against `tools`."""
        report = tools.parent / "report.xml"
        env = dict(os.environ, EVIDENCE_ROUTE_TOOLS=str(tools))
        nodes = [f"{TEST_FILE}::{cls}::{name}" for cls, name in named]
        proc = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                               f"--junitxml={report}", *nodes], cwd=REPO, capture_output=True, text=True,
                              env=env, timeout=3600)
        _planted(report.is_file(), f"the inner run wrote no report: {proc.stdout[-800:]}{proc.stderr[-800:]}")
        import xml.etree.ElementTree as ElementTree
        results = {}
        for case in ElementTree.parse(report).getroot().iter("testcase"):
            outcome, message = "passed", ""
            for kind in ("failure", "error", "skipped"):
                found = case.find(kind)
                if found is not None:
                    outcome, message = kind, (found.get("message") or "") + "\n" + (found.text or "")
                    break
            results[case.get("name")] = (outcome, message)
        return results

    def mutate(self, letter: str) -> tuple:
        _letter, slip, rel, edits, named = next(m for m in MUTATIONS if m[0] == letter)
        tools = self.tools_copy()
        target = tools / rel
        text = target.read_text(encoding="utf-8")
        for old, new in edits:
            _planted(text.count(old) == 1, f"mutation ({letter}) no longer applies: {old!r} occurs {text.count(old)} times")
            text = text.replace(old, new)
        target.write_text(text, encoding="utf-8")
        return slip, tools, named

    def caught(self, letter: str) -> None:
        slip, tools, (cls, name) = self.mutate(letter)
        outcome, message = self.run_named(tools, [(cls, name)]).get(name, ("missing", ""))
        self.assertEqual(outcome, "failure", f"mutation ({letter}) {slip}: {cls}.{name} {outcome}\n{message[-1500:]}")
        self.assertTrue(message.startswith("AssertionError"), f"mutation ({letter}): not an assertion\n{message[-1500:]}")
        self.assertNotIn("FIXTURE DID NOT PLANT", message, f"mutation ({letter}) broke the fixture, not the route")

    def test_ac10_control_every_named_test_passes_on_an_unmutated_copy(self):
        named = sorted({m[4] for m in MUTATIONS})
        results = self.run_named(self.tools_copy(), named)
        self.assertEqual({name: outcome for name, (outcome, _m) in results.items()},
                         {name: "passed" for _cls, name in named},
                         "\n".join(m[-1500:] for _o, m in results.values() if m))

    def test_ac10_a_viewer_filter_after_ranking(self):
        self.caught("a")

    def test_ac10_b_search_rewrites_the_expression(self):
        self.caught("b")

    def test_ac10_c_cite_trusts_the_token(self):
        self.caught("c")

    def test_ac10_d_relative_path(self):
        self.caught("d-relative")

    def test_ac10_d_unchecked_path(self):
        self.caught("d-unchecked")

    def test_ac10_d_fragment_on_the_path(self):
        self.caught("d-fragment")

    def test_ac10_e_read_allows_more_than_65_lines(self):
        self.caught("e")

    def test_ac10_f_extracted_lines_labelled_as_the_originals(self):
        self.caught("f")

    def test_ac10_g_edges_names_a_hidden_neighbour(self):
        self.caught("g")

    def test_ac10_h_search_orders_by_corpus_wide_rank(self):
        self.caught("h")

    def test_ac10_i_markdown_lines_counted_from_the_body(self):
        self.caught("i")

    def test_ac10_j_destination_not_percent_encoded(self):
        self.caught("j")

    def test_ac10_n_counts_hidden_records(self):
        self.caught("n")

    # -- repair round 1: each cure, removed, is caught --------------------------------------------------------
    def test_ac10_b1_a_mentioned_uid_is_not_an_identity(self):
        self.caught("b1-any-line")

    def test_ac10_b1_no_symlink_is_followed(self):
        self.caught("b1-symlink")

    def test_ac10_b1_an_unsafe_uid_never_falls_through(self):
        self.caught("b1-unsafe")

    def test_ac10_b1_the_index_path_is_never_trusted_alone(self):
        self.caught("b1-no-identity")

    def test_ac10_b2_an_owned_original_is_withheld(self):
        self.caught("b2-owner")

    def test_ac10_b2_the_companion_names_an_owner(self):
        self.caught("b2-companion")

    def test_ac10_b2_an_owner_must_be_current(self):
        self.caught("b2-current")

    def test_ac10_s2_cite_checks_the_extraction_hash(self):
        self.caught("r7")

    def test_ac10_s2_n_leaves_out_archived_records(self):
        self.caught("r9")

    def test_ac10_s2_edges_leaves_out_records_that_are_not_current(self):
        self.caught("r11")

    def test_ac10_s2_ties_go_to_the_lower_uid(self):
        self.caught("m17")

    def test_ac10_s2_terms_under_not_are_not_scored(self):
        self.caught("r10")

    def test_ac10_n1_link_text_escapes_all_punctuation(self):
        self.caught("n1")

    def test_ac10_n2_a_non_utf8_argument_refuses(self):
        self.caught("n2")

    def test_ac10_n3_read_refuses_a_start_or_count_below_1(self):
        self.caught("n3")

    def test_ac10_n4_read_names_a_pictures_original(self):
        self.caught("n4-original")

    def test_ac10_n4_one_resolver_for_originals(self):
        self.caught("n4-resolver")

    # -- repair round 2: each source of ownership, and each cure, removed, is caught ----------------------------
    def test_ac10_e1_no_root_gate(self):
        self.caught("e1-root-gate")

    def test_ac10_e1_source_1_declared_identity(self):
        self.caught("e1-declared")

    def test_ac10_ruling_a_bare_anchored_name_is_not_ownership(self):
        self.caught("e1-name")

    def test_ac10_e1_source_4_same_file_record(self):
        self.caught("e1-same-record")

    def test_ac10_e2_source_5_same_file_import(self):
        self.caught("e2-same-import")

    def test_ac10_e2_every_name_the_file_has(self):
        self.caught("e2-every-name")

    def test_ac10_e3_the_indexers_own_reader(self):
        self.caught("e3-parser")

    def test_ac10_e3_a_uid_key_the_strict_reader_cannot_parse_is_unknown(self):
        self.caught("e3-strict")

    def test_ac10_e4_one_wording_for_every_viewer(self):
        self.caught("e4-wording")

    # -- repair round 3: each guard added or moved, removed, is caught ----------------------------------------
    def test_ac10_g1_names_relative_to_the_sidecar(self):
        self.caught("g1-sidecar-folder")

    def test_ac10_g1_the_rows_sidecar_is_read(self):
        self.caught("g1-sidecar-read")

    def test_ac10_g1_the_rows_sidecar_uid_owns(self):
        self.caught("g1-sidecar-uid")

    def test_ac10_g1_a_placeholder_sidecar_is_unknown(self):
        self.caught("g1-sidecar-unknown")

    def test_ac10_g2_only_current_rows_own(self):
        self.caught("g2-archived")

    def test_ac10_g3_the_placeholder_check_runs_first(self):
        self.caught("g3-placeholder-first")

    def test_ac10_g3_no_placeholder_is_opened(self):
        self.caught("g3-no-guard")

    # -- repair round 4: each guard added, removed, is caught -------------------------------------------------
    def test_ac10_r4_every_link_is_accounted_for(self):
        self.caught("r4-links")

    def test_ac10_r4_a_single_name_takes_no_step(self):
        self.caught("r4-single")

    def test_ac10_r4_one_link_is_counted_once(self):
        self.caught("r4-dedup")

    def test_ac10_r4_archived_rows_name_links(self):
        self.caught("r4-archive-names")

    def test_ac10_r4_an_unreadable_archive_is_unknown(self):
        self.caught("r4-archive-unreadable")

    def test_ac10_r4_archived_names_carry_their_companions(self):
        self.caught("r4-archive-companions")

    def test_ac10_r4_an_unknown_stays_unknown(self):
        self.caught("r4-unknown-or")

    def test_ac10_r4_a_rows_original_path_against_its_sidecar(self):
        self.caught("r4-row-original-path")

    def test_ac10_r4_the_sidecars_original_path(self):
        self.caught("r4-sidecar-original-path")


if __name__ == "__main__":
    unittest.main()
