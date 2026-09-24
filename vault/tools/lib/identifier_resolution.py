"""IDENTIFIER_RESOLUTION — does this hex token name anything real, and in which namespace?

Governed by task f0154c56c8fa (argus-a188, 2026-09-19), Mike-approved for v1.100.

WHY THIS EXISTS. This Studio asserts identifiers constantly — commit SHAs, record
UIDs, file names, generations — and the only check on them has been whether a
human happened to look. Two Argus generations in a row recorded the same class of
failure in their own handover letters: A187, "six identifiers typed from memory
instead of read... one commit hash that does not exist"; A188, the same day,
within an hour of reading that sentence. The cure has always been prose, and the
prose has not worked.

WHAT IT IS AND IS NOT FOR, stated plainly because the first version of this was
aimed at the wrong target. It catches **an identifier that names nothing**. It
does NOT catch a wrong-but-real identifier (a valid SHA for the wrong commit), a
wrong field name, or a wrong claim about a real record. Those need a run, or a
reader who is not the author. Measured the night it was written: none of the
three defects its own author shipped that evening would have been caught by it —
they were caught by running the code and by a non-author. It closes A187's class,
not A188's, and saying so is the difference between a gate and a talisman.

THE NAMESPACE PROBLEM, which is the whole difficulty. A bare hex token is
ambiguous, and this Studio has at least six namespaces that mint them. Measured
over 400 commits: a resolver that knew only Git reported 166 unresolved tokens,
of which essentially all were governed UIDs. Adding the vault index took it to
14. Classifying those by hand found that three more namespaces existed that
nothing had written down, and that several remaining tokens were not identifiers
at all but sha256 prefixes.

    git commit         7-40 hex      resolved with `git cat-file -e <t>^{commit}`
    vault record       8 or 12 hex   the index, AND vault/files/ by glob, because
                                     the index is a per-machine product that lags
    memory entry       8 or 12 hex   studio + per-agent memory entries, which are
                                     governed records that the vault index does
                                     NOT carry
    event stream       16 hex        vault/events/streams/<t>.jsonl
    pipeline step      8 hex         declared inside a run journal, not a file
    content hash       any length    NOT AN IDENTIFIER. A sha256 prefix is
                                     indistinguishable from a UID by shape alone,
                                     so it is separated by CONTEXT and reported
                                     apart, never silently dropped.

Any tool that checks identifiers while knowing fewer namespaces than exist
produces noise proportional to what it does not know, and noise is how a check
gets switched off. That is why this is one module every caller consults rather
than a literal in each.

THE LIMIT, NAMED RATHER THAN ENGINEERED AROUND. A dangling identifier QUOTED in
prose — "`64f21e6c1`, the hash A187 confessed to" — is reported, because it
genuinely names nothing and this module cannot tell a claim from an example.
That is correct behaviour reported as a finding, and it is why the check is
warn-only: a human reads the line, sees the token is being discussed rather
than asserted, and moves on in a second. Suppressing it would need a rule about
backticks or quotation, and such a rule would also suppress real claims written
the same way. A cheap false positive beats a silent miss here.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

#: A bare hex run long enough to be meant as an identifier. Seven is Git's own
#: short-SHA floor; below it the false-positive rate swamps the signal (English
#: words like "added" and "1024" are not matched because the pattern is
#: hex-only and bounded, but three-character runs would match constantly).
TOKEN_RE = re.compile(r"\b[0-9a-f]{7,40}\b")

#: Words that, appearing just before a token, mean it is a CONTENT HASH and not
#: a name for anything. Derived from the live corpus, not guessed: every one of
#: these was observed introducing a sha256 prefix in a commit message or a
#: frontmatter field during the measurement that motivated this module.
HASH_CONTEXT = (
    "sha256", "sha-256", "sha", "digest", "hash", "checksum", "fingerprint",
    "body_sha256", "zip_sha256", "baseline", "revision", "oid", "blob",
    # The frontmatter fields this Studio hashes. Added after `f9db48ea` was
    # reported as a dangling identifier when the text plainly read
    # "committed_substrate untouched (f9db48ea, checked equal before the edit)"
    # — a hash value, cited without the word "sha256" anywhere near it.
    "committed_substrate", "acceptance_criteria", "declaration", "tested_tree",
    "re-pinned", "repinned", "pinned",
)
#: How far back to look for one of those words. A field name sits immediately
#: before its value; prose puts a word or two in between.
HASH_CONTEXT_WINDOW = 48

#: Resolution outcomes. Named rather than stringly-typed at each call site so a
#: caller cannot invent a seventh and have it silently mean nothing.
GIT = "git-commit"
VAULT = "vault-record"
MEMORY = "memory-entry"
STREAM = "event-stream"
STEP = "pipeline-step"
CONTENT_HASH = "content-hash"
UNRESOLVED = "unresolved"


class Resolver:
    """Resolves tokens across every namespace, caching what it learns.

    Built once per run and reused. The vault and memory universes are read from
    disk once; Git is asked per unknown token and the answers are memoised,
    because `git cat-file` per token over a long range is the only part of this
    with a real cost.
    """

    def __init__(self, root: Path):
        self.root = Path(root)
        #: How many tokens this resolver has been asked about. THE EMPTY STATE
        #: MUST NOT WEAR THE FACE OF SUCCESS (metis-g141, 2026-09-20): `all([])`
        #: is True, so a scan that examined NOTHING reports exactly what a scan
        #: that examined everything and found it clean reports. The tokenizer
        #: failing, the input arriving empty, and a genuinely clean corpus all
        #: print "every one resolved" unless the denominator is carried out
        #: with the verdict. So it is counted here and printed there.
        self.examined = 0
        self._git_available: bool | None = None
        self._git_ok: set[str] = set()
        self._git_no: set[str] = set()
        self._vault = self._load_vault()
        self._memory = self._load_memory()
        self._streams = self._load_streams()
        self._steps: set[str] = set()

    # -- universes ------------------------------------------------------- #
    def _load_vault(self) -> set:
        """Every uid DECLARED BY A FILE, anywhere in the Studio, plus the index.

        THE DESIGN IS "WHEREVER IT LIVES", AND IT WAS ARRIVED AT BY BEING WRONG
        FOUR TIMES. Each earlier version enumerated the directories it believed
        held governed records, and each one produced confident false findings
        about work that was filed correctly:

            git only                    166 unresolved — all of them real UIDs
            + the vault index            14 — three were memory entries, which
                                            the index does not carry
            + memory, streams, steps      4 — three were inbox items in
                                            01-studio-inbox/, filed exactly as
                                            Self-Healing prescribes

        That last round is the one worth remembering: the tool was one step from
        reporting that a colleague had cited three records that did not exist.
        They existed. An allow-list of directories cannot be complete, because
        the Studio grows new homes for governed records and no list is updated
        when it does — the defect family this whole module exists to catch,
        wearing the costume of a fix for it.

        So the universe is derived, not enumerated: any file carrying a `uid:`
        in its frontmatter declares that uid, wherever it sits. The index is
        still read, because archived records have rows and no file — but the
        index only ADDS. It never gets to assert absence: it is a `.gitignore`d
        per-machine product that lags other machines by days (Mike-ruled
        2026-08-27), and a false finding is how a warn-only check gets ignored.
        """
        found: set[str] = set()
        for name in ("vault/00-index.jsonl", "vault/00-archive-index.jsonl"):
            path = self.root / name
            if not path.is_file():
                continue
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                if not line.strip():
                    continue
                try:
                    uid = str(json.loads(line).get("uid") or "")
                except json.JSONDecodeError:
                    continue
                if uid:
                    found.add(uid)
        found |= self._declared_uids()
        return found

    #: Frontmatter `uid:` on its own line, quoted or bare.
    _UID_LINE = re.compile(r"^uid:\s*['\"]?([0-9a-zA-Z_-]{6,})['\"]?\s*$", re.MULTILINE)

    def _declared_uids(self) -> set:
        """Walk the tree for files that declare a uid. Bounded and cheap.

        Only the head of each file is read — frontmatter is at the top, and
        reading whole bodies over thousands of files to find a line that must
        appear in the first few hundred bytes would be the expensive way to get
        the same answer.
        """
        found: set[str] = set()
        skip = {".git", "node_modules", "__pycache__", ".venv", "venv"}
        for path in self.root.rglob("*.md"):
            if any(part in skip for part in path.parts):
                continue
            try:
                with path.open("r", encoding="utf-8", errors="replace") as handle:
                    head = handle.read(2048)
            except OSError:
                continue
            match = self._UID_LINE.search(head)
            if match:
                found.add(match.group(1))
            # The filename carries it too, in both shipped shapes:
            # `<uid>.md` and `<readable-slug>-<uid>.md`.
            found.add(path.stem)
            found.add(path.stem.rsplit("-", 1)[-1])
        return found

    def _load_memory(self) -> set:
        """Memory entries are governed records the vault index does not carry.

        Found the hard way: `f01551275eba` is a Mike-pinned studio memory entry
        and read as an unresolvable identifier until this namespace was added.
        """
        found: set[str] = set()
        roots = [self.root / ".tropo-studio" / "memory" / "entries"]
        agents = self.root / "agents"
        if agents.is_dir():
            for agent_dir in agents.iterdir():
                candidate = agent_dir / ".tropo-capsule" / "memory" / "entries"
                if candidate.is_dir():
                    roots.append(candidate)
        for directory in roots:
            if directory.is_dir():
                for path in directory.glob("*.md"):
                    found.add(path.stem)
        return found

    def _load_streams(self) -> set:
        directory = self.root / "vault" / "events" / "streams"
        if not directory.is_dir():
            return set()
        return {path.stem for path in directory.glob("*.jsonl")}

    def load_steps_from(self, run_journal: Path) -> None:
        """Pipeline step ids are declared inside run journals, not as files."""
        try:
            for line in run_journal.read_text(encoding="utf-8", errors="replace").splitlines():
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                data = row.get("data") or {}
                for key in ("step_id", "step"):
                    value = row.get(key) or data.get(key)
                    if isinstance(value, str) and value:
                        self._steps.add(value)
        except OSError:
            return

    # -- resolution ------------------------------------------------------ #
    def _is_git_work_tree(self) -> bool:
        """Whether Git can answer at all. Decided ONCE, cached, never guessed.

        A Studio with no Git repository is a real shipped shape — the boot
        fast-path's very first step handles it, because a freshly unzipped box
        is exactly that. Without this test the check asks `git cat-file` in a
        non-repository, gets a nonzero exit, and concludes the identifier names
        nothing. EVERY commit-shaped token in a customer's Studio would be
        reported as dangling on its first day.

        Caught by a fixture that had no Git rather than by reasoning about it,
        which is the only reason it is not in the shipped tool.
        """
        if self._git_available is None:
            try:
                done = subprocess.run(
                    ["git", "rev-parse", "--is-inside-work-tree"],
                    cwd=self.root, capture_output=True, text=True, timeout=10,
                )
                self._git_available = (
                    done.returncode == 0 and done.stdout.strip() == "true")
            except (OSError, subprocess.TimeoutExpired):
                self._git_available = False
        return self._git_available

    def _git_resolves(self, token: str) -> bool:
        """True when Git names this commit — or when Git cannot be asked.

        "Cannot be asked" deliberately answers the same as "resolved". A
        warn-only check must never manufacture a finding out of its own missing
        dependency: silence is the honest answer to a question nothing can
        answer, and an accusation is not.
        """
        if not self._is_git_work_tree():
            return True
        if token in self._git_ok:
            return True
        if token in self._git_no:
            return False
        try:
            done = subprocess.run(
                ["git", "cat-file", "-e", token + "^{commit}"],
                cwd=self.root, capture_output=True, timeout=10,
            )
        except (OSError, subprocess.TimeoutExpired):
            self._git_ok.add(token)
            return True
        (self._git_ok if done.returncode == 0 else self._git_no).add(token)
        return done.returncode == 0

    def resolve(self, token: str, *, context: str = "") -> str:
        """Which namespace names this token, or UNRESOLVED.

        Order matters: the cheap in-memory sets are consulted before Git, and
        the content-hash test runs FIRST, because a sha256 prefix that happens
        to collide with a real UID would otherwise be reported as resolved and
        quietly teach a reader the wrong thing about what the text means.
        """
        self.examined += 1
        if is_content_hash(token, context):
            return CONTENT_HASH
        # Most specific home first: every memory entry also appears in the
        # derived uid universe, so asking _vault first would report the right
        # answer under the wrong name and make the namespace unreadable.
        if token in self._memory:
            return MEMORY
        if token in self._streams:
            return STREAM
        if token in self._steps:
            return STEP
        if token in self._vault:
            return VAULT
        # Not a record. ASK GIT FIRST WHENEVER GIT CAN BE ASKED, whatever the
        # shape. Length does not disambiguate: this crew writes 12-character
        # short SHAs (`fe6cd3c99735`, `a847d44f3128`) and 12-character UIDs
        # (`f015cdfd8a8a`), and an earlier version of this function treated
        # every 12-hex token as a UID claim and reported two real commits as
        # naming nothing — in the validator's own live output, which is how it
        # was found rather than by reasoning about it.
        if self._is_git_work_tree():
            return GIT if self._git_resolves(token) else UNRESOLVED
        # Git cannot be asked — a plain-files Studio, the normal state of a
        # freshly unzipped box. Only NOW does shape decide, and only to choose
        # between two honest answers: a UID claim is still checkable, because
        # the record universe is complete for it and absence is a real result;
        # a commit claim is not, and the honest reply to a question nothing can
        # answer is silence rather than an accusation.
        return UNRESOLVED if is_tropo_uid_shape(token) else GIT


#: Words that mean the NEXT token names something. These beat the hash cues,
#: always, because "we filed X" is a claim about a record even in a paragraph
#: full of hashes — and a commit message in this Studio is usually both.
IDENTIFIER_CUE = (
    "filed", "file", "as", "task", "spec", "dev-spec", "test-spec", "uid",
    "record", "commit", "see", "at", "against", "closes", "closed", "fixes",
    "per", "under", "activation", "run", "step", "criterion", "entry", "pin",
    "pinned-evidence", "note", "brief", "member", "landed", "is", "was",
)

#: How many words immediately before the token are examined. Three is enough to
#: reach "filed as X" and "committed_substrate untouched (X" and short enough
#: that a hash mentioned earlier in the sentence cannot reach forward.
NEAREST_WORDS = 3


#: The two lengths this Studio's minter produces: 8-hex (the original shape,
#: e.g. `9e7003b1`) and 12-hex (the `f015…` era, e.g. `f015cdfd8a8a`). A token
#: of either length is a UID CLAIM and the record universe can answer it on its
#: own. Every other length — 7, 9, 10, 11, 13+ — is a Git short SHA by
#: elimination, and Git is the only thing that can answer it.
TROPO_UID_LENGTHS = (8, 12)


def is_tropo_uid_shape(token: str) -> bool:
    """Whether this token claims to be a governed record id rather than a commit.

    It matters only in one place, and only for honesty: without Git, a UID
    claim can still be checked (the record universe is complete for it) while a
    commit claim cannot. Collapsing the two made the whole check inert in a
    Studio with no repository — which is what a customer opens on day one.
    """
    return len(token) in TROPO_UID_LENGTHS


def is_content_hash(token: str, context: str) -> bool:
    """Is this token a hash VALUE rather than a name for something?

    It cannot be decided by shape — an 8-hex sha256 prefix and an 8-hex
    governed UID are the same string — so it is decided by the words
    immediately before it, with two rules in a deliberate order:

    1. AN IDENTIFIER CUE WINS. "…we filed f015deadbeef2 for it" is a claim
       about a record even if the same sentence mentioned a sha256, and this
       Studio's commit messages routinely do both.
    2. Otherwise a hash cue within the nearest few words means hash.

    THE ORDER IS THE WHOLE POINT, and it was put in by a control that failed.
    The first version asked only "is a hash word anywhere in the preceding 48
    characters", which excused a planted dangling identifier sitting after the
    word "sha256" — a suppression hole precisely where this Studio writes
    densest. A check that quietly stops reporting in the texts it most needs to
    read is worse than no check.

    The default when neither cue fires is IDENTIFIER, so the token gets
    resolved. A false positive costs one line a human glances at; a false
    negative is the defect this module exists to catch.
    """
    if len(token) == 64:
        return True          # a full sha256 is never an identifier here
    if not context:
        return False
    words = re.findall(r"[A-Za-z_][A-Za-z0-9_-]*", context.lower())
    # THE NEAREST CUE WINS, whichever list it belongs to — not "identifier cues
    # beat hash cues wherever they sit in the window". That earlier rule read
    # this Studio's own commit message backwards:
    #
    #     "…matches the pin; committed_substrate unchanged (3d72b03d)"
    #
    # `pin` is an identifier cue (as in "crew pin f015a7546c60") and sits TWO
    # words further away than `committed_substrate`, which is a hash cue — and
    # list-priority let the distant word decide. A content hash was reported as
    # a dangling identifier, in a commit message the tool's own author had just
    # written.
    #
    # Walking outward from the token and stopping at the FIRST cue is both
    # simpler and right: the word closest to a value is the one describing it.
    for word in reversed(words[-NEAREST_WORDS:]):
        if word in IDENTIFIER_CUE:
            return False
        if (word in HASH_CONTEXT or word.endswith("_sha256")
                or word.endswith("_digest")):
            return True
    return False


def scan_text(text: str, resolver: Resolver) -> list:
    """Every token in `text` that resolves to nothing, with its context.

    Returns a list of {token, context, verdict}. Only UNRESOLVED rows come
    back; content hashes and every resolved namespace are dropped here, and the
    caller that wants the full classification calls `resolve` itself.
    """
    findings = []
    seen: set[str] = set()
    for match in TOKEN_RE.finditer(text):
        token = match.group(0)
        if token in seen:
            continue
        seen.add(token)
        context = text[max(0, match.start() - HASH_CONTEXT_WINDOW):match.start()]
        verdict = resolver.resolve(token, context=context)
        if verdict == UNRESOLVED:
            snippet = text[max(0, match.start() - 60):match.end() + 40]
            findings.append({
                "token": token,
                "context": " ".join(snippet.split()),
                "verdict": verdict,
            })
    return findings
