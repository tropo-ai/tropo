"""Where a criterion's controls come from: one resolver for every reader (f0155a6cf829).

A dev-spec criterion may carry its own control (`verify.control`). Its paired test-spec,
named in the dev-spec's `triggered_test_spec_uids`, declares controls per behavior
(`behaviors_covered[].control`, with `control_expect` and `verifies_acceptance_criterion`).
tropo-verify and tropo-evidence-bridge each read only the first. So a criterion whose
controls live in the test-spec read as uncontrolled: the verifier receipted `unverified`
beside mutations the shipped harness catches, and the bridge refused C6 for carrying no
control at all.

argus-a199's ruling on Metis 857: fix the readers, never copy the controls into the
locked specs. Both readers resolve through this one function, so they cannot drift apart
again.

THE RULES
  - A criterion's own `verify.control` is used alone. It takes precedence, which keeps
    every criterion that already has one exactly as it was.
  - Otherwise, every `behaviors_covered[]` entry of every paired test-spec whose
    `verifies_acceptance_criterion` names the criterion and which carries a `control`,
    in record order. Each one is run and judged; none is sampled.
  - A paired record that is named but cannot be read (absent at the revision read,
    unreadable, or not a test-spec) is UNRESOLVED and reported by name. It never becomes
    "no controls anywhere", which would be a quiet waiver (Metis G147's verification
    preparation on the task record).
  - A criterion with no control in any record read has none. One is never invented.

The caller supplies `read_record(uid) -> frontmatter dict`, so each reader reads the
revision it means: tropo-verify reads the tested commit, and the bridge reads the live
vault. `read_record` raises LookupError for a record that is absent, and any other
exception for one it cannot read.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

#: The expected verdict when a control does not say, as tropo-verify has always read it.
DEFAULT_EXPECT = "fail"


@dataclass(frozen=True)
class Control:
    command: str
    expect: str
    record: str               # the uid it was read from
    behavior: Optional[int]   # its index in behaviors_covered; None for the criterion's own

    @property
    def source(self) -> str:
        if self.behavior is None:
            return f"dev-spec {self.record}"
        return f"test-spec {self.record} behavior {self.behavior}"


@dataclass(frozen=True)
class Resolution:
    controls: Tuple[Control, ...]
    records_read: Tuple[str, ...]
    unresolved: Tuple[str, ...]

    @property
    def paired(self) -> bool:
        """True when the controls came from a paired test-spec, not the criterion itself."""
        return bool(self.controls) and self.controls[0].behavior is not None

    def describe(self) -> str:
        """One line for a rationale or a report: what was found, and where it looked."""
        read = ", ".join(self.records_read) or "none"
        if self.unresolved:
            return (f"declared control source(s) could not be read: "
                    f"{'; '.join(self.unresolved)} (records read: {read})")
        if not self.controls:
            return f"no control in any record read ({read})"
        sources = sorted({c.record for c in self.controls})
        kind = "test-spec" if self.paired else "dev-spec"
        return f"{len(self.controls)} control(s) from {kind} {', '.join(sources)}"


def _paired_uids(dev_spec: Dict[str, Any]) -> List[str]:
    raw = dev_spec.get("triggered_test_spec_uids") or []
    if isinstance(raw, str):
        raw = [raw]
    return [str(uid).strip() for uid in raw if str(uid).strip()]


def resolve(criterion: Dict[str, Any], dev_spec: Dict[str, Any], dev_uid: str,
            read_record: Callable[[str], Dict[str, Any]]) -> Resolution:
    """The controls that decide `criterion`, and every record consulted to find them."""
    verify = criterion.get("verify") if isinstance(criterion.get("verify"), dict) else {}
    own = str(verify.get("control") or "").strip()
    if own:
        expect = str(verify.get("control_expect") or DEFAULT_EXPECT).strip()
        return Resolution((Control(own, expect, dev_uid, None),), (dev_uid,), ())

    ac = str(criterion.get("id") or "").strip()
    controls: List[Control] = []
    read: List[str] = [dev_uid]
    unresolved: List[str] = []
    for uid in _paired_uids(dev_spec):
        try:
            record = read_record(uid)
        except LookupError as exc:
            unresolved.append(f"{uid}: absent ({exc})" if str(exc) else f"{uid}: absent")
            continue
        except Exception as exc:  # noqa: BLE001 -- named, never taken as "no controls"
            unresolved.append(f"{uid}: unreadable ({type(exc).__name__}: {exc})")
            continue
        if not isinstance(record, dict) or record.get("type") != "test-spec":
            kind = record.get("type") if isinstance(record, dict) else type(record).__name__
            unresolved.append(f"{uid}: not a test-spec (type {kind!r})")
            continue
        read.append(uid)
        for index, behavior in enumerate(record.get("behaviors_covered") or []):
            if not isinstance(behavior, dict):
                continue
            if str(behavior.get("verifies_acceptance_criterion") or "").strip() != ac:
                continue
            command = str(behavior.get("control") or "").strip()
            if command:
                expect = str(behavior.get("control_expect") or DEFAULT_EXPECT).strip()
                controls.append(Control(command, expect, uid, index))
    return Resolution(tuple(controls), tuple(read), tuple(unresolved))
