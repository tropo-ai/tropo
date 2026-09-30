"""F1 §3 — the orchestration layer between the vault and the pure selector.

Argus's implementation ruling 5 (f015f679b22e) draws the line this module
exists to hold:

    "Keep the selector pure; compose evidence resolution/checking in a separate
    orchestration layer so a policy/table import does not dispatch agents or
    create a circular policy→checker→policy runtime dependency."

`lib/release_verify.py` has no I/O by construction: it cannot open the vault, so
it cannot answer "which instrument contracts have earned first-run
qualification" on its own. It takes that answer as an ARGUMENT
(`qualified=`), and the argument has to be computed by somebody. This is that
somebody, and it is deliberately the whole of it:

  · it READS the canonical release journals and the evidence records they cite,
  · it hands `release_verify.qualification_report` the real production
    resolvers,
  · it returns the union of what qualified plus the per-run reports,

and it does nothing else. NO DISPATCH — it never starts an agent, a harness or
a subprocess; the harness CHECKER is loaded and called as a reader, which is
what ruling 5 and §5 both say it must stay ("The harness checker validates the
actual stage artifacts against that mapping and stays a verifier"). NO WRITES —
every path here opens files for reading only. `test_the_orchestration_layer_
neither_writes_nor_dispatches` in the S3 cases pins both.

WHY THE RESOLVERS ARE THE PRODUCTION ONES AND NOT LOCAL RE-READS. The ledger's
own module header says it plainly: "EXISTENCE and PROVENANCE of the evidence
record are the RESOLVER's word… The resolver is therefore the trust boundary,
and every call site that supplies one must be reviewed as such — pass the
production reader (tropo-check-harness-receipt.py:resolve_evidence and its
siblings), never a lambda that builds a record." This module is that call site.
The harness resolver IS `tropo-check-harness-receipt.py:resolve_evidence`,
loaded by path because the tool's filename is hyphenated; the external test's
evidence is the run folder's `external-test-result.md`, which is the artifact
node bc6b17ec's own exit criterion names (`file:<run_folder>/external-test-
result.md`); the cold walk's is the governed report its receipt cites.
"""
from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path
from typing import Optional

from lib import governed_path, release_verify

try:  # the studio's fast reader, with the stock one as the stripped-env fallback
    from lib import fast_yaml as _yaml_mod

    def _yaml_load(text: str):
        return _yaml_mod.safe_load(text)
except Exception:  # pragma: no cover - fallback for a stripped environment
    import yaml

    def _yaml_load(text: str):
        return yaml.safe_load(text)


#: Where the canonical release journals live, and the folder shape the release
#: lock itself writes (`release-pipeline-<run_uid>-<YYYY-MM-DD>`), so the run
#: uid can be read back off the folder without opening the governed run record.
RUN_FOLDER_GLOB = "release-pipeline-*"
#: The uid half is the shape authority's EXTRACTION pattern, never a local
#: length (test_uid_shape_has_one_home); what it captures is admitted through
#: `is_governed_uid_shape` in `run_uid_for` before it is used as an identity.
_RUN_FOLDER = re.compile(
    rf"^release-pipeline-({governed_path.UID_HEX_PATTERN})-(\d{{4}}-\d{{2}}-\d{{2}})$")

#: The run-folder artifact the external test's evidence IS. Not a governed uid:
#: node bc6b17ec's exit criterion is `file:<run_folder>/external-test-result.md`,
#: and `_qualify_one`'s "cites" check has an explicit branch for a record that
#: declares no uid because of exactly this instrument.
EXTERNAL_TEST_ARTIFACT = "external-test-result.md"

#: Loaded once per process. The checker is a VERIFIER (§5); importing it here
#: is a read of its `resolve_evidence`, never an invitation to dispatch.
_HARNESS_CHECKER: dict = {}


class QualificationUnavailable(Exception):
    """The ledger could not be computed, which is never a qualification.

    Raised rather than returning an empty answer ONLY for an environment fault
    the caller must see (an unreadable tools directory, a checker that will not
    import). A journal that simply proves nothing is not a fault: it comes back
    as an unqualified report, which is the strict answer the selector wants.
    """


def _load_harness_checker(vault_root: Path):
    """`tropo-check-harness-receipt.py`, by path — its filename is not importable.

    The same `importlib.util.spec_from_file_location` shape the studio's own
    tests and `tropo-lock-release-plan.py` already use for hyphenated tools, so
    there is one way of reaching a tool that cannot be imported by name.
    """
    path = Path(vault_root) / "vault" / "tools" / "tropo-check-harness-receipt.py"
    key = str(path.resolve()) if path.exists() else str(path)
    if key in _HARNESS_CHECKER:
        return _HARNESS_CHECKER[key]
    if not path.is_file():
        raise QualificationUnavailable(
            f"the harness receipt checker is not at {path}. §3 qualifies the "
            f"release-harness contract on evidence THAT CHECKER resolves; "
            f"without it this layer would have to re-implement the resolution "
            f"it is supposed to reuse."
        )
    spec = importlib.util.spec_from_file_location(
        "release_qualification_harness_checker", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _HARNESS_CHECKER[key] = module
    return module


def _read_frontmatter(path: Path) -> dict:
    """One record's frontmatter, or {}. Read-only, and never a parse crash."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end == -1:
        return {}
    try:
        loaded = _yaml_load(text[4:end])
    except Exception:
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _governed_path(files_dir: Path, uid: str) -> Optional[Path]:
    """`<uid>.md`, or the slug-named `<slug>-<uid>.md` canonical since 2026-08-31.

    The same accepts-both resolution `tropo-lock-release-plan.py:_resolve_path`
    already performs, and for the same measured reason: a bare-uid-only read
    refuses a slug-named record that check-one resolves fine.
    """
    #: A receipt whose `evidence_ref` is prose rather than a uid is real in this
    #: studio's own history (run 7ee91e0b cites a sentence). That makes an
    #: unopenable path, and the ledger already has a word for a receipt pointing
    #: at nothing — it must not arrive as an OSError traceback instead.
    try:
        bare = files_dir / f"{uid}.md"
        if bare.is_file():
            return bare
        candidates = sorted(files_dir.glob(f"*-{uid}.md"))
    except (OSError, ValueError):
        return None
    for candidate in candidates:
        # The closed frontmatter decides, through the one identity reader
        # (f0151743324e): a 64 KB window here missed a longer record, and a
        # `uid:` line anywhere in the window, body included, could confirm one.
        # Its FrontmatterTooLong is a named error, never a None read as "absent".
        if governed_path._frontmatter_uid(candidate) == uid:
            return candidate
    return None


class RunEvidence:
    """The per-instrument evidence resolvers for ONE release journal.

    A class rather than three closures because the three share the run folder
    and the vault they read from, and because `resolvers()` has to hand
    `qualification_report` a mapping whose keys are exactly the claim-excludable
    instruments — a name it does not recognise is refused there by design.
    """

    def __init__(self, vault_root: Path, run_folder: Path):
        self.vault_root = Path(vault_root)
        self.run_folder = Path(run_folder)
        self.files_dir = self.vault_root / "vault" / "files"

    # -- reading ----------------------------------------------------------

    def read_entry(self, uid: str):
        """The `{uid, frontmatter}` shape `resolve_evidence` expects."""
        path = _governed_path(self.files_dir, str(uid))
        if path is None:
            return None
        return {"uid": str(uid), "frontmatter": _read_frontmatter(path)}

    def record(self, uid: str) -> dict:
        path = _governed_path(self.files_dir, str(uid))
        if path is None:
            return {}
        fields = dict(_read_frontmatter(path))
        fields.setdefault("uid", str(uid))
        return fields

    def events(self) -> list:
        """The canonical run journal's rows, skipping anything unparseable.

        A malformed line is dropped rather than raised on: this layer's job is
        to report what the journal PROVES, and a journal it cannot fully read
        proves less, which is the safe direction.
        """
        path = self.run_folder / "run.jsonl"
        rows: list = []
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            return rows
        for line in text.splitlines():
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return rows

    # -- the three resolvers ----------------------------------------------

    def harness_resolver(self, receipt: dict):
        """Production `resolve_evidence`, then the record it resolved to."""
        checker = _load_harness_checker(self.vault_root)
        resolved = checker.resolve_evidence(receipt, self.read_entry)
        return self.record(resolved["uid"])

    def external_test_resolver(self, receipt: dict):
        """`file:<run_folder>/external-test-result.md` — bc6b17ec's own criterion.

        The receipt's `evidence_ref` on this instrument names the founder's
        governed NOTE, and the node's exit criterion names this ARTIFACT; the
        artifact is what the instrument actually produced, so the artifact is
        what gets resolved. It declares no uid, which `_qualify_one`'s cites
        check has an explicit branch for.
        """
        path = self.run_folder / EXTERNAL_TEST_ARTIFACT
        if not path.is_file():
            return None
        return _read_frontmatter(path)

    def cold_walk_resolver(self, receipt: dict):
        """The cold-boot-walk report the receipt names, by uid."""
        uid = str(receipt.get("evidence_ref") or "").strip()
        if not uid:
            return None
        path = _governed_path(self.files_dir, uid)
        if path is None:
            return None
        return self.record(uid)

    def resolvers(self) -> dict:
        return {
            "release-harness": self.harness_resolver,
            "external-test": self.external_test_resolver,
            "cold-walk": self.cold_walk_resolver,
        }


def release_run_folders(vault_root) -> list:
    """Every release journal in this studio, OLDEST FIRST — by date, not by name.

    A folder is `release-pipeline-<uid>-<YYYY-MM-DD>`, so sorting the raw name
    sorts primarily by the uid and only incidentally by the date. That is
    lexicographic order wearing chronological order's docstring, and the
    provenance this feeds — "which run first qualified this instrument" — is
    only meaningful in real time order.

    The date comes out of `_RUN_FOLDER`, which is already the one parser of
    folder-to-uid, so no second reader of the folder name is introduced. The
    full name is the tiebreaker for same-day runs, which keeps the order total
    and stable.
    """
    runs = Path(vault_root) / "vault" / "pipeline-runs"
    if not runs.is_dir():
        return []
    def _chronological(folder):
        match = _RUN_FOLDER.match(folder.name)
        return (match.group(2) if match else "", folder.name)
    return [folder for folder in sorted(runs.glob(RUN_FOLDER_GLOB), key=_chronological)
            if (folder / "run.jsonl").is_file()]


def run_uid_for(run_folder) -> str:
    """The release run uid the folder name carries, or the folder name itself.

    `_RUN_FOLDER` extracts with the authority's case-insensitive pattern, so the
    captured value is ADMITTED here with the exact, lowercase-only predicate:
    an uppercase folder name still yields the folder name, never a uid that a
    case-insensitive filesystem would resolve to someone else's record.
    """
    match = _RUN_FOLDER.match(Path(run_folder).name)
    if match and governed_path.is_governed_uid_shape(match.group(1)):
        return match.group(1)
    return Path(run_folder).name


def current_qualification(vault_root, *, now=None,
                          independent_verification=None) -> tuple:
    """§3's ledger over every release journal: (qualified, per-run reports).

    Returns a `frozenset` of instrument names whose CURRENT contract version
    has earned first-run qualification somewhere in this studio's history, and
    a `{run_uid: {instrument: QualificationRecord}}` map of how each journal
    answered. The frozenset is the argument `resolve_selection(qualified=…)`
    takes; the reports are what makes an unqualified instrument able to say
    what would change its answer.

    THE UNION IS ACROSS JOURNALS AND IS THE POINT. §3: "Reuse historical
    evidence for unchanged instrument contracts… Preserve source references and
    their limitations rather than re-running settled work merely to create newer
    paperwork." An instrument's contract qualified by v1.95's real execution
    stays qualified for v1.97 unless the contract version moved — and when it
    moves, `_qualify_one` compares the evidence's attested version against the
    live one, so the union cannot carry a qualification across a strengthening.

    `independent_verification` is passed straight through in the shape
    `release_verify.qualification_report` documents (a callable, a per-instrument
    mapping, a single record, or None). NONE IS THE DEFAULT AND THE HONEST ONE:
    it makes the ledger read the journal's OWN signoff/verification rows, which
    are records the release actually wrote, rather than a record this layer
    handed itself.

    Does no dispatch and no writes.
    """
    reports: dict = {}
    qualified: set = set()
    for folder in release_run_folders(vault_root):
        evidence = RunEvidence(vault_root, folder)
        rows = evidence.events()
        if not rows:
            continue
        report = release_verify.qualification_report(
            rows,
            evidence_resolvers=evidence.resolvers(),
            independent_verification=independent_verification,
            now=now,
        )
        reports[run_uid_for(folder)] = report
        qualified.update(name for name, record in report.items()
                         if record.qualified)
    return frozenset(qualified), reports


#: What `qualification_binding` records per instrument. Small and stable on
#: purpose: the lock writes it into an immutable run snapshot, so every field
#: here is a fact that cannot move under the record afterwards.
QUALIFICATION_BINDING_KEYS = ("qualified", "contract_version", "run_uid",
                              "evidence_uid", "independently_verified_by")


def qualification_binding(report) -> dict:
    """The lock-sized answer: which instrument qualified, from which run.

    Accepts either shape `current_qualification` produces or reads directly:
    the per-run map `{run_uid: {instrument: record}}`, or ONE report
    `{instrument: record}`. Both arrive in practice — the lock holds the first,
    a caller checking a single journal holds the second — and sniffing them
    apart here keeps every reader on one spelling of the answer.

    Every claim-excludable instrument appears, qualified or not. §3's inventory
    is the primary form ("Inventory every instrument that can be excluded"), and
    a binding that listed only the winners would leave a later reader unable to
    tell "not qualified" from "not evaluated" — which is the difference between
    an instrument this release owes and one nobody looked at.
    """
    per_run = _as_per_run(report)
    out: dict = {}
    for name in release_verify.POLICY_EXCLUDABLE:
        row = {
            "qualified": False,
            "contract_version": release_verify.contract_version_for(name),
            "run_uid": "",
            "evidence_uid": "",
            "independently_verified_by": "",
        }
        #: `per_run` arrives in the order `current_qualification` walked
        #: `release_run_folders()`, which is chronological, and dicts preserve
        #: insertion order. Re-sorting it here imposed a SECOND, lexicographic
        #: order on top of that one and won — so "the first run that qualified
        #: this instrument" named whichever uid sorted lowest. Two orderings of
        #: one sequence is the same shape as two readers of one fact; the fix
        #: is to delete this one, not to make it agree.
        for run_uid in per_run:
            record = per_run[run_uid].get(name)
            if record is None:
                continue
            fields = record.as_dict() if hasattr(record, "as_dict") else dict(record)
            if not fields.get("qualified"):
                continue
            row.update({
                "qualified": True,
                "contract_version": str(fields.get("contract_version") or ""),
                "run_uid": str(run_uid),
                "evidence_uid": str(fields.get("evidence_uid") or ""),
                "independently_verified_by": str(
                    fields.get("independently_verified_by") or ""),
            })
            break
        out[name] = row
    return out


def _as_per_run(report) -> dict:
    """Normalize either accepted shape to `{run_uid: {instrument: record}}`."""
    if not isinstance(report, dict):
        raise TypeError(
            f"a qualification report must be a mapping, got "
            f"{type(report).__name__}")
    if not report:
        return {}
    if all(key in release_verify.POLICY_EXCLUDABLE for key in report):
        return {"": report}
    return {str(key): (value if isinstance(value, dict) else {})
            for key, value in report.items()}
