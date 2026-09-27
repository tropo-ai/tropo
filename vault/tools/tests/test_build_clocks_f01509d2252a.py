"""The build clocks stay out of the box — dev-spec f01509d2252a AC6, activation f01593a569d5.

Written by talos-t81, 2026-09-16, after two builds of one commit found ELEVEN clock-bearing
members where the spec named five.

WHY THIS FILE EXISTS RATHER THAN TRUSTING THE BOX COMPARISON. The box-level judge — build
twice, compare member for member — is the real instrument, and it is the one that found the
other six. But it is slow (about three minutes a pair) and, far worse, it is a COIN FLIP
unless the two builds land on different local dates: six of the eleven were
day-granularity, so two builds in the same hour are byte-identical with every one of them
still in the box. That is how five survived as the honest count from a shipped zip, and how
the other six survived unmeasured until a pair of builds happened to straddle midnight UTC.

These tests pin the cures directly and cheaply, so a regression is caught by `pytest` in a
second rather than by a release night. They do not replace the box judge; they make it
unnecessary for the specific facts they name.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parent.parent


def _load(name: str, filename: str):
    if str(TOOLS) not in sys.path:
        sys.path.insert(0, str(TOOLS))
    spec = importlib.util.spec_from_file_location(name, TOOLS / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def builder():
    return _load("_clocks_builder", "tropo-build-release.py")


CATALOG_BODY = """---
uid: aaaa0001
type: kb-article
generated_at: {date}
---

*Auto-generated {date} from vault entries.*

| tool | what |
|---|---|

*Tropo Toolbelt | {date} | v1.15 substrate*
"""


class TheClocksTheBuildUsedToWrite:
    """The four writers that stamped the moment of the build into the box."""


def test_manifest_carries_no_generated_line(builder):
    """MANIFEST.md's `**Generated:**` header is gone from the writer.

    It was the build's clock in the box's most-read file. Nothing consumes it: the update
    namespace predicate parses this file's TABLE ROWS, never its header.
    """
    source = (TOOLS / "tropo-build-release.py").read_text()
    body = source[source.index("def step_9_generate_manifest"):]
    body = body[:body.index("\ndef ", 1)]
    assert "**Generated:**" not in body, (
        "step_9_generate_manifest writes a Generated header again; that is a build clock "
        "in the box's most-read file")


def test_image_manifest_carries_no_generated_utc(builder):
    """The image manifest is the one record a recipient integrity-checks the box against."""
    source = (TOOLS / "tropo-build-release.py").read_text()
    body = source[source.index("def step_9d_emit_image_manifest"):]
    body = body[:body.index("\ndef ", 1)]
    assert "'generated_utc'" not in body, "step_9d writes generated_utc again"


def test_vendor_refs_manifest_carries_no_generated(builder):
    source = (TOOLS / "tropo-build-release.py").read_text()
    body = source[source.index("def step_9c_generate_vendor_ref_manifest"):]
    body = body[:body.index("\ndef ", 1)]
    assert "'generated':" not in body, "step_9c writes a generated key again"


def test_the_purge_covers_every_recreated_state_file(builder):
    """The five members the purge must remove AFTER the in-box rebuild recreates them.

    Two of these — dirty-counter.json and gardener-wall-clock.json — are already named by
    lib/package_state_exclusions.py as state that must never travel in a box, and this
    module loads it, so the exclusion is wired and it RUNS. The in-box rebuild then puts
    both back. The gate worked and a later step undid it, which is why the purge (which
    runs after the rebuild) is the placement that holds.
    """
    for rel in ('.tropo-studio/shards/index-rebuild-run.json',
                'vault/events/00-events.jsonl',
                '.tropo-studio/dirty-counter.json',
                '.tropo-studio/gardener-wall-clock.json'):
        assert rel in builder.PORTABLE_PURGE_EXACT_RELATIVE, (
            f"{rel} is no longer purged; it carries a build clock and the in-box rebuild "
            f"recreates it after every other guard has run")


def test_catalog_clock_pin_replaces_every_date_site(builder, tmp_path):
    """The pin covers the front matter, the body line AND the footer — not just `generated_at`.

    Each catalog carries the date two or three times. A pin that fixed only the front
    matter would leave the box differing by date in the other sites, which is the failure
    mode this asserts against by counting residual occurrences rather than by checking one
    field.
    """
    for rel in builder.CATALOG_CLOCK_MEMBERS:
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(CATALOG_BODY.format(date="2026-09-15"), encoding="utf-8")

    pinned = builder.step_9b4_pin_catalog_clocks(
        str(tmp_path), "2026-09-14", build_date="2026-09-15")

    assert pinned == 3 * len(builder.CATALOG_CLOCK_MEMBERS), (
        f"expected three date sites per catalog, pinned {pinned}")
    for rel in builder.CATALOG_CLOCK_MEMBERS:
        text = (tmp_path / rel).read_text()
        assert "2026-09-15" not in text, f"{rel} still carries the build date"
        assert text.count("2026-09-14") == 3, f"{rel} did not get the commit date everywhere"


def test_catalog_pin_reports_when_it_finds_nothing(builder, tmp_path, capsys):
    """A pin that silently does nothing is worse than no pin.

    If the generator stops writing the date, or writes it in another form, the step must
    SAY so — otherwise the clock stays in the box behind a step that reports success. This
    is the skip-must-emit rule applied to a cure rather than to a gate.
    """
    for rel in builder.CATALOG_CLOCK_MEMBERS:
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("---\nuid: aaaa0002\n---\n\nno date here\n", encoding="utf-8")

    pinned = builder.step_9b4_pin_catalog_clocks(
        str(tmp_path), "2026-09-14", build_date="2026-09-15")

    assert pinned == 0
    out = capsys.readouterr().out
    for rel in builder.CATALOG_CLOCK_MEMBERS:
        assert rel in out and "WARN" in out, (
            f"the pin found no date in {rel} and did not say so")


def test_catalog_pin_is_a_noop_when_the_dates_already_agree(builder, tmp_path, capsys):
    """Building on the commit's own date must not be a special case that hides a bug."""
    for rel in builder.CATALOG_CLOCK_MEMBERS:
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(CATALOG_BODY.format(date="2026-09-14"), encoding="utf-8")

    pinned = builder.step_9b4_pin_catalog_clocks(
        str(tmp_path), "2026-09-14", build_date="2026-09-14")

    assert pinned == 0
    assert "already equal the commit date" in capsys.readouterr().out


# ---- first-use 007 (f01586e8cc5b): what the build's own tool runs write into a box ----

def _plant(path: Path, text: str = "x\n") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_the_purge_removes_build_telemetry_and_nothing_the_box_ships(builder, tmp_path):
    """The v1.101 tool-call log wraps every tool, so a wrapped run INSIDE the box mints
    .tropo-studio/event-writer-instance.json and writes .tropo-studio/tool-log/. Both must
    leave; the box's own files and a CALLER's log outside the box must stay."""
    box = tmp_path / "box"
    seed = _plant(box / ".tropo-studio" / "event-writer-instance.json",
                  '{"writer_instance_seed":"3fcabb61ed9dc604"}\n')
    shard = _plant(box / ".tropo-studio" / "tool-log" / "3fcabb61ed9dc604" / "claude-s.jsonl")
    unbound = _plant(box / ".tropo-studio" / "tool-log" / "3fcabb61ed9dc604" / "unbound-2026-09.jsonl")
    report = _plant(box / "test-report.md", "# report\n")
    capsule = _plant(box / ".tropo-studio" / "CAPSULE.md", "# capsule\n")
    caller_log = _plant(tmp_path / "caller" / ".tropo-studio" / "tool-log" / "m" / "claude-s.jsonl")

    builder.step_10_2_purge_run_local_artifacts(str(box))

    assert not seed.exists(), "the writer seed a tool run minted would ship to every recipient"
    assert not shard.exists() and not unbound.exists(), "the build's tool-call log would ship"
    assert not (box / ".tropo-studio" / "tool-log").exists(), "the empty log tree would remain"
    assert report.exists() and capsule.exists(), "the purge removed a file the box ships"
    assert caller_log.exists(), "the purge reached outside the box, into a caller's own log"


@pytest.fixture(scope="module")
def release_folder():
    return _load("_clocks_release_folder", "tropo-release-folder.py")


def test_a_box_carrying_build_telemetry_is_not_sealed(release_folder, tmp_path):
    """The guard runs on the box after assembly, before the packing list and the zip. The
    pair: a clean box passes and reports its count; a planted seed stops the build, and so
    does a lone tool-log shard."""
    clean = tmp_path / "clean"
    _plant(clean / "test-report.md")
    _plant(clean / ".tropo-studio" / "CAPSULE.md")
    assert release_folder.check_box_carries_no_build_telemetry(clean) == 2

    seeded = tmp_path / "seeded"
    _plant(seeded / "test-report.md")
    _plant(seeded / ".tropo-studio" / "event-writer-instance.json")
    with pytest.raises(SystemExit):
        release_folder.check_box_carries_no_build_telemetry(seeded)

    logged = tmp_path / "logged"
    _plant(logged / ".tropo-studio" / "tool-log" / "m" / "unbound-2026-09.jsonl")
    with pytest.raises(SystemExit):
        release_folder.check_box_carries_no_build_telemetry(logged)
