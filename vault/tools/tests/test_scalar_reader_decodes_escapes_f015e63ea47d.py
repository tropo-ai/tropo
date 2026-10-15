#!/usr/bin/env python3
"""The walker's scalar readers decode the escapes older walkers wrote (task f015e63ea47d).

Run alone::

    cd vault/tools && env -u PYTHONPATH python3 -B -m unittest tests.test_scalar_reader_decodes_escapes_f015e63ea47d

THE DEFECT
----------
The walker writes frontmatter strings as JSON-style double-quoted scalars. Before L1
(f015e7123ab1) it wrote every non-ASCII character as ``\\uXXXX`` (``json.dumps`` at its
default ``ensure_ascii=True``) and an astral character as a surrogate pair; since L1 it
writes non-ASCII literally but still escapes U+0085, U+2028, U+2029, DEL, the other C1
controls, U+FFFE, U+FFFF and a lone surrogate. The readers (the walker's
``_parse_scalar``, which ``tropo-folder`` and ``tropo-extract`` use, and the validator's
and the indexer's ``get_scalar``) strip the quotes and keep the escape text. The three
findings this file reproduces (the L1 builder's, unverified until now):

1. a mount the pre-L1 walker adopted reports a false "tampered (body)" on the first
   ``tropo-folder reconcile`` after the upgrade;
2. its files with non-ASCII names stay "unavailable" (tombstoned at adoption, because the
   escaped ``source_path`` read back as a path that does not exist);
3. the always-escaped characters read as escape text even for new writes.

HOW THE PRE-L1 MOUNT IS BUILT
-----------------------------
With the real public calls (``mount``, ``adopt``, ``reconcile``), while the walker that
``tropo-folder`` loaded has its writer put back to ``json.dumps`` and its scalar reader
put back to the pre-cure copy frozen below (``_legacy_parse_scalar``). That pair is the
pre-L1 walker on every surface reconcile compares: before this file was written, a mount
adopted by the real pre-L1 walker (``tropo-import-walker.py`` at ``288f33e2e``) and one
adopted this way were compared file by file (every sidecar, marker and projection,
uids, dates and the temp prefix normalised); they were identical apart from the order of
the folder mirror's Members rows, which sort by random uid. The mount's absolute path
carries a non-ASCII character (``Documents partag\\u00e9s``, SharePoint's French
document-library name), because that is what makes finding 1 appear: the old walker
escaped it in each projection's ``source_path``, and the re-render builds the body's
Source link from that value read back raw. With an ASCII mount path the base reports no
false tamper at all, so a fixture without it would not reproduce finding 1.

Every non-ASCII character is built with chr(), so this source is pure ASCII. Each check
that proves a fixture reached the state it claims fails with ``FIXTURE DID NOT PLANT``.
"""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import yaml

TOOLS = Path(__file__).resolve().parents[1]
REPO = TOOLS.parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, TOOLS / filename)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


FOLDER = _load("tropo_folder_scalar_decode_f015e63ea47d", "tropo-folder.py")
WALKER = FOLDER.walker  # the walker module tropo-folder itself loaded and calls
VALIDATOR = _load("tropo_validate_scalar_decode_f015e63ea47d", "tropo-validate.py")
INDEXER = _load("tropo_rebuild_index_scalar_decode_f015e63ea47d", "tropo-rebuild-index.py")
EXTRACT = _load("tropo_extract_scalar_decode_f015e63ea47d", "tropo-extract.py")
EXPORT = _load("tropo_export_scalar_decode_f015e63ea47d", "tropo-export.py")

APOSTROPHE = chr(0x2019)
E_ACUTE = chr(0xE9)
ROCKET = chr(0x1F680)                     # astral: the old writer wrote a surrogate pair
MOUNT_PARENT = f"Documents partag{E_ACUTE}s"
PLAIN = "quarterly-plan.md"
APOS_NAME = f"Fiona{APOSTROPHE}s notes.md"
ROCKET_NAME = f"launch {ROCKET}.md"
LS_NAME = "line" + chr(0x2028) + "break.md"  # always escaped, old writer and new
NON_ASCII_NAMES = (APOS_NAME, ROCKET_NAME, LS_NAME)
# Always-escaped characters a macOS filename can carry (APFS refuses U+FFFE and U+FFFF,
# and no filename can carry a lone surrogate; those are covered at reader level).
ALWAYS_ESCAPED_FILENAME_CHARS = (0x85, 0x2028, 0x2029, 0x7F, 0x92)


def _legacy_parse_scalar(value):
    """The walker's `_parse_scalar` as it stood before this task (frozen copy)."""
    if not value:
        return ''
    value = value.strip()
    if value.startswith('"') and value.endswith('"'):
        return value[1:-1]
    if value.startswith("'") and value.endswith("'"):
        return value[1:-1]
    if value.lower() in ('true', 'yes'):
        return True
    if value.lower() in ('false', 'no'):
        return False
    if re.fullmatch(r'[0-9a-f]{8}(?:[0-9a-f]{4})?', value):  # accepts-both
        return value
    try:
        return int(value)
    except ValueError:
        pass
    if "." in value:
        try:
            return float(value)
        except ValueError:
            pass
    return value


def _frontmatter_text(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), path
    end = text.find("\n---", 4)
    assert end != -1, path
    return text[4:end]


def _yaml_front(path: Path) -> dict:
    return yaml.safe_load(_frontmatter_text(path))


def _planted(condition, message: str) -> None:
    if not condition:
        raise AssertionError(f"FIXTURE DID NOT PLANT: {message}")


_GIT_AT_START = ""


def _git_status() -> str:
    return subprocess.run(
        ["git", "status", "--porcelain"], cwd=str(REPO), capture_output=True, text=True,
    ).stdout


def setUpModule():
    global _GIT_AT_START
    _GIT_AT_START = _git_status()


def tearDownModule():
    after = _git_status()
    if after != _GIT_AT_START:
        raise AssertionError(
            "this suite changed the checkout's git state; every call must resolve "
            f"paths from the fixture root.\nbefore:\n{_GIT_AT_START}\nafter:\n{after}"
        )


def _new_studio(tmp: Path) -> Path:
    root = tmp / "studio"
    (root / "vault" / "files").mkdir(parents=True)
    (root / ".tropo-studio").mkdir(parents=True)
    (root / "vault" / "00-index.jsonl").write_text("", encoding="utf-8")
    (root / "STUDIO.md").write_text("# fixture studio\n", encoding="utf-8")
    return root


class UpgradeFromPreL1MountTests(unittest.TestCase):
    """Findings 1 and 2: a mount the pre-L1 walker adopted, reconciled after the upgrade."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = Path(tempfile.mkdtemp(prefix="scalar-decode-upgrade-")).resolve()
        try:
            cls._build()
        except BaseException:
            shutil.rmtree(cls._tmp, ignore_errors=True)
            raise

    @classmethod
    def _build(cls) -> None:
        cls.root = _new_studio(cls._tmp)
        cls.cloud = cls._tmp / "sync" / MOUNT_PARENT / "Marketing"
        cls.cloud.mkdir(parents=True)
        for name in (PLAIN, *NON_ASCII_NAMES):
            (cls.cloud / name).write_text(f"# {name[:4]}\n", encoding="utf-8")
        record = FOLDER.mount(cls.root, cls.cloud, name="Marketing")
        cls.mount_uid = record.mount_uid
        # The pre-L1 walker: its writer and its reader, on the module tropo-folder calls.
        with mock.patch.object(WALKER, "_yaml_str", json.dumps), \
                mock.patch.object(WALKER, "_parse_scalar", _legacy_parse_scalar):
            FOLDER.adopt(cls.root, cls.mount_uid)
        cls.sidecar = {
            name: cls.cloud / ".tropo-studio" / f"{name}.tropo.md"
            for name in (PLAIN, *NON_ASCII_NAMES)
        }
        cls.uid = {}
        for name, path in cls.sidecar.items():
            _planted(path.is_file(), f"no sidecar for {ascii(name)}")
            match = re.search(r"^uid:\s*\"?([0-9a-f]{8,12})\"?\s*$",
                              _frontmatter_text(path), re.M)
            _planted(match, f"no uid in the sidecar of {ascii(name)}")
            cls.uid[name] = match.group(1)
        cls.projection = {
            name: cls.root / "vault" / "files" / f"{uid}.md" for name, uid in cls.uid.items()
        }
        cls.before = {name: path.read_text(encoding="utf-8")
                      for name, path in cls.projection.items()}
        cls.sidecar_text = {name: path.read_text(encoding="utf-8")
                            for name, path in cls.sidecar.items()}
        cls.first = FOLDER.reconcile(cls.root, cls.mount_uid)
        cls.after_first = {name: path.read_text(encoding="utf-8")
                           for name, path in cls.projection.items()}
        cls.second = FOLDER.reconcile(cls.root, cls.mount_uid)

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls._tmp, ignore_errors=True)

    def test_fixture_is_the_pre_l1_state(self):
        """Controls on the fixture: the bytes and the tombstones the old walker left."""
        escaped = {
            APOS_NAME: "\\u2019",
            ROCKET_NAME: "\\ud83d\\ude80",
            LS_NAME: "\\u2028",
        }
        for name, escape in escaped.items():
            # The frontmatter only: both writers put the real name in the body.
            text = _frontmatter_text(self.sidecar[name])
            _planted(escape in text, f"{ascii(name)}: sidecar lacks the old escape {escape}")
            _planted(name not in text,
                     f"{ascii(name)}: sidecar frontmatter carries the literal name")
            _planted("availability: unavailable" in self.before[name],
                     f"{ascii(name)}: the old walker did not tombstone it at adoption")
        _planted("partag\\u00e9s" in self.before[PLAIN],
                 "the plain file's projection does not carry the escaped mount path")
        _planted("availability: available" in self.before[PLAIN],
                 "the plain file's projection is not available before the upgrade")

    def test_upgrade_reconcile_does_not_report_the_available_projection_tampered(self):
        """Finding 1 as reproduced: nothing was edited, so no tamper may be reported."""
        tampered = {item["uid"]: item["edits"] for item in self.first.projections_tampered}
        self.assertNotIn(
            self.uid[PLAIN], tampered,
            f"false tamper on the untouched projection of {PLAIN}: {tampered}",
        )

    def test_upgrade_reconcile_reports_no_tampering_at_all(self):
        """The task's acceptance verbatim: the first reconcile after upgrade reports none."""
        self.assertEqual(
            [(item["uid"], item["edits"]) for item in self.first.projections_tampered],
            [],
            "the first reconcile after the upgrade reported tampering nobody did",
        )

    def test_non_ascii_named_files_are_available_and_resolve_after_upgrade(self):
        """Finding 2: the escaped sidecar source_path must read as the real file."""
        for name in NON_ASCII_NAMES:
            with self.subTest(name=ascii(name)):
                front = _yaml_front(self.projection[name])
                self.assertEqual(front.get("availability"), "available")
                self.assertEqual(front.get("source_path"), str(self.cloud / name))
                self.assertTrue(Path(front["source_path"]).is_file())

    def test_projection_titles_carry_the_real_characters_after_upgrade(self):
        """PyYAML reads each resurrected projection's title as the real name. The astral
        name is the known limit below, and is held there, not here."""
        for name in (APOS_NAME, LS_NAME):
            with self.subTest(name=ascii(name)):
                self.assertEqual(_yaml_front(self.projection[name]).get("title"), name)

    def test_the_walker_reads_the_old_astral_title_as_the_real_name(self):
        """The hand readers this task cures do read it right."""
        projection = WALKER.parse_frontmatter(self.projection[ROCKET_NAME])
        self.assertEqual(projection.get("title"), ROCKET_NAME)

    @unittest.expectedFailure
    def test_pyyaml_reads_the_old_astral_title_as_the_real_name(self):
        """KNOWN LIMIT, NOT CURED (round 1 decision 2; T109 round 2 brief).

        A projection re-rendered from an old sidecar copies the sidecar's frontmatter
        bytes, so its title keeps the surrogate pair the old writer spelled the emoji with
        (`\\ud83d\\ude80`). The hand readers decode the pair; PyYAML does not reassemble
        it and returns two lone surrogates. The task forbids rewriting the stored sidecar;
        curing this would mean re-serialising the copied scalars in
        `render_projection_from_sidecar` (a writer change). When that lands this test
        passes and unittest reports an unexpected success: remove the decorator then.
        """
        self.assertEqual(_yaml_front(self.projection[ROCKET_NAME]).get("title"), ROCKET_NAME)

    def test_the_validator_finds_the_sources_the_old_sidecars_name(self):
        for name in (PLAIN, *NON_ASCII_NAMES):
            with self.subTest(name=ascii(name)):
                findings: list[str] = []
                VALIDATOR._check_sidecar_pair(
                    self.sidecar[name], self.cloud, self.cloud, findings
                )
                self.assertEqual(findings, [])

    def test_the_indexer_reads_the_old_escaped_title_as_the_real_name(self):
        for name in NON_ASCII_NAMES:
            with self.subTest(name=ascii(name)):
                fm = INDEXER.split_frontmatter(self.sidecar_text[name])
                self.assertEqual(INDEXER.get_scalar(fm, "title"), name)
                self.assertEqual(INDEXER.get_scalar(fm, "source_path"), f"../{name}")

    def test_second_reconcile_after_upgrade_is_a_no_op(self):
        self.assertEqual(self.second.projections_repaired, 0)
        self.assertEqual(self.second.projections_tampered, [])


class FreshMountAlwaysEscapedTests(unittest.TestCase):
    """Finding 3: the characters the current writer still escapes, on a fresh mount."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = Path(tempfile.mkdtemp(prefix="scalar-decode-fresh-")).resolve()
        try:
            cls.root = _new_studio(cls._tmp)
            cls.cloud = cls._tmp / "sync" / "OneDrive - Acme" / "Marketing"
            cls.cloud.mkdir(parents=True)
            cls.names = [f"a{chr(cp)}b {cp:04x}.md" for cp in ALWAYS_ESCAPED_FILENAME_CHARS]
            for name in cls.names:
                (cls.cloud / name).write_text("x\n", encoding="utf-8")
            record = FOLDER.mount(cls.root, cls.cloud, name="Marketing")
            FOLDER.adopt(cls.root, record.mount_uid)
            cls.sidecar = {n: cls.cloud / ".tropo-studio" / f"{n}.tropo.md" for n in cls.names}
            for name, path in cls.sidecar.items():
                _planted(path.is_file(), f"no sidecar for {ascii(name)}")
                _planted(name not in _frontmatter_text(path),
                         f"{ascii(name)}: the current writer no longer escapes it")
        except BaseException:
            shutil.rmtree(cls._tmp, ignore_errors=True)
            raise

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls._tmp, ignore_errors=True)

    def test_the_walker_reads_the_always_escaped_source_path(self):
        for name in self.names:
            with self.subTest(name=ascii(name)):
                front = WALKER.parse_frontmatter(self.sidecar[name])
                self.assertEqual(front.get("source_path"), f"../{name}")
                self.assertEqual(front.get("title"), name)

    def test_always_escaped_names_are_available_on_a_fresh_mount(self):
        for name in self.names:
            with self.subTest(name=ascii(name)):
                uid = _yaml_front(self.sidecar[name])["uid"]
                projection = self.root / "vault" / "files" / f"{uid}.md"
                self.assertEqual(_yaml_front(projection).get("availability"), "available")

    def test_the_validator_finds_the_source_an_always_escaped_sidecar_names(self):
        for name in self.names:
            with self.subTest(name=ascii(name)):
                findings: list[str] = []
                VALIDATOR._check_sidecar_pair(self.sidecar[name], self.cloud, self.cloud, findings)
                self.assertEqual(findings, [])

    def test_the_validator_and_indexer_read_the_always_escaped_source_path(self):
        for name in self.names:
            fm = VALIDATOR.split_frontmatter(self.sidecar[name].read_text(encoding="utf-8"))
            for label, reader in (("validator", VALIDATOR.get_scalar),
                                  ("indexer", INDEXER.get_scalar)):
                with self.subTest(name=ascii(name), reader=label):
                    self.assertEqual(reader(fm, "source_path"), f"../{name}")


# --------------------------------------------------------------------------- #
# ROUND 2 (Argus A210's four conditions): the tamper classifier forgives the    #
# older reading only where the two readings render a projection differently.    #
# Each class builds its own pre-L1 mount, so no case can borrow another's state. #
# --------------------------------------------------------------------------- #

ASCII_MOUNT_PARENT = "OneDrive - Acme"
LEGACY_ENTRY_KEY = "projections_legacy_reading_repaired"


def _uid_in(path: Path) -> str:
    match = re.search(r"^uid:\s*[\"']?([0-9a-f]{8,12})[\"']?\s*$", _frontmatter_text(path), re.M)
    _planted(match, f"no uid in {ascii(path.name)}")
    return match.group(1)


def _adopt_the_old_way(tmp: Path, mount_parent: str, names) -> types.SimpleNamespace:
    """A mount adopted by the pre-L1 walker (its writer and its reader), as above."""
    root = _new_studio(tmp)
    cloud = tmp / "sync" / mount_parent / "Marketing"
    cloud.mkdir(parents=True)
    for name in names:
        (cloud / name).write_text(f"# {name[:4]}\n", encoding="utf-8")
    mount_uid = FOLDER.mount(root, cloud, name="Marketing").mount_uid
    with mock.patch.object(WALKER, "_yaml_str", json.dumps), \
            mock.patch.object(WALKER, "_parse_scalar", _legacy_parse_scalar):
        FOLDER.adopt(root, mount_uid)
    uid = {name: _uid_in(cloud / ".tropo-studio" / f"{name}.tropo.md") for name in names}
    mirror_uid = _uid_in(cloud / ".tropo-studio" / ".tropo-folder.md")
    files = root / "vault" / "files"
    for path in (*(files / f"{u}.md" for u in uid.values()), files / f"{mirror_uid}.md"):
        _planted(path.is_file(), f"the old-way adoption wrote no projection {path.name}")
    return types.SimpleNamespace(root=root, cloud=cloud, mount_uid=mount_uid, uid=uid,
                                 mirror_uid=mirror_uid, files=files)


def _tampered(report) -> list:
    return [(item["uid"], item["edits"]) for item in report.projections_tampered]


def _legacy_entries(report) -> list:
    return [item for entry in report.mounts for item in (entry.get(LEGACY_ENTRY_KEY) or [])]


def _forge(path: Path, how: str) -> str:
    """One genuine hand edit; returns the forged text (checked to differ)."""
    before = path.read_text(encoding="utf-8")
    if how == "body":
        after = before + "\nFORGED HAND EDIT\n"
    elif how == "source_hash":
        after = re.sub(r"^source_hash:.*$", "source_hash: " + "f" * 64, before, count=1, flags=re.M)
    else:
        raise ValueError(how)
    _planted(after != before, f"the {how} forgery did not change {path.name}")
    path.write_text(after, encoding="utf-8")
    return after


class _MountCase:
    """Mixin (not a TestCase, so the abstract bases below are never collected)."""

    MOUNT_PARENT = MOUNT_PARENT
    NAMES = (PLAIN, *NON_ASCII_NAMES)

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = Path(tempfile.mkdtemp(prefix="scalar-decode-r2-")).resolve()
        try:
            cls.m = _adopt_the_old_way(cls._tmp, cls.MOUNT_PARENT, cls.NAMES)
            cls.prepare()
        except BaseException:
            shutil.rmtree(cls._tmp, ignore_errors=True)
            raise

    @classmethod
    def prepare(cls) -> None:
        raise NotImplementedError

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls._tmp, ignore_errors=True)


class OldReadingOnlyWhereReadingsDifferTests(_MountCase, unittest.TestCase):
    """Condition 1: an ALL-ASCII pre-L1 mount, one genuinely edited body. Both readings
    render every projection here alike, so the verdict must be today's and the classifier
    must make no second compare (counted by a spy on `_projection_tamper_reasons`)."""

    MOUNT_PARENT = ASCII_MOUNT_PARENT
    NAMES = (PLAIN, "notes.txt")

    @classmethod
    def prepare(cls) -> None:
        cls.forged_uid = cls.m.uid[PLAIN]
        cls.forged = _forge(cls.m.files / f"{cls.forged_uid}.md", "body")
        calls = []
        original = FOLDER._projection_tamper_reasons

        def spy(current, canonical):
            calls.append(current)
            return original(current, canonical)

        with mock.patch.object(FOLDER, "_projection_tamper_reasons", spy):
            cls.report = FOLDER.reconcile(cls.m.root, cls.m.mount_uid)
        cls.compares_of_forged = sum(1 for c in calls if c == cls.forged)
        cls.all_compares = len(calls)

    def test_the_edited_body_is_reported_exactly_as_today(self):
        self.assertEqual(_tampered(self.report), [(self.forged_uid, ["body"])])

    def test_no_second_compare_is_made_when_both_readings_render_alike(self):
        self.assertEqual(self.compares_of_forged, 1,
                         f"the edited projection was compared {self.compares_of_forged} times")
        self.assertEqual(self.all_compares, 1, "a projection nobody edited was compared")

    def test_nothing_is_excused_on_an_all_ascii_mount(self):
        self.assertEqual(_legacy_entries(self.report), [])


class _UntouchedPreL1Mount(_MountCase):
    """Condition 2(a): the untouched pre-L1 mount, reconciled twice after the upgrade."""

    @classmethod
    def prepare(cls) -> None:
        cls.first = FOLDER.reconcile(cls.m.root, cls.m.mount_uid)
        cls.second = FOLDER.reconcile(cls.m.root, cls.m.mount_uid)

    def test_first_reconcile_reports_no_tampering(self):
        self.assertEqual(_tampered(self.first), [],
                         "the first reconcile after the upgrade reported tampering nobody did")

    def test_the_second_chance_is_recorded_for_each_old_walker_projection(self):
        entries = _legacy_entries(self.first)
        expected = {self.m.uid[n] for n in NON_ASCII_NAMES} | {self.m.mirror_uid}
        self.assertEqual({e["uid"] for e in entries}, expected)
        for entry in entries:
            with self.subTest(uid=entry["uid"]):
                self.assertTrue(entry.get("reason"), "a second chance must say why")
                self.assertTrue(entry.get("excused"), "and which reasons it excused")

    def test_second_reconcile_is_a_no_op(self):
        self.assertEqual(self.second.projections_repaired, 0)
        self.assertEqual(_tampered(self.second), [])
        self.assertEqual(_legacy_entries(self.second), [])

    def test_every_non_ascii_file_is_available_and_resolves(self):
        for name in NON_ASCII_NAMES:
            with self.subTest(name=ascii(name)):
                front = _yaml_front(self.m.files / f"{self.m.uid[name]}.md")
                self.assertEqual(front.get("availability"), "available")
                self.assertEqual(front.get("source_path"), str(self.m.cloud / name))


class UntouchedPreL1MountAsciiPathTests(_UntouchedPreL1Mount, unittest.TestCase):
    MOUNT_PARENT = ASCII_MOUNT_PARENT


class UntouchedPreL1MountNonAsciiPathTests(_UntouchedPreL1Mount, unittest.TestCase):
    MOUNT_PARENT = MOUNT_PARENT


class _ForgedEditOnPreL1Mount(_MountCase):
    """Condition 2(b): one genuine edit on the pre-L1 mount (non-ASCII mount path)."""

    TARGET = None   # "plain" | "tombstone" | "mirror"
    HOW = None      # "body" | "source_hash"
    EDITS = None    # the edits the report must name

    @classmethod
    def prepare(cls) -> None:
        cls.forged_uid = {"plain": cls.m.uid[PLAIN], "tombstone": cls.m.uid[APOS_NAME],
                          "mirror": cls.m.mirror_uid}[cls.TARGET]
        cls.path = cls.m.files / f"{cls.forged_uid}.md"
        _forge(cls.path, cls.HOW)
        cls.report = FOLDER.reconcile(cls.m.root, cls.m.mount_uid)

    def test_the_forged_edit_is_reported(self):
        """Guard: green before and after the cure."""
        self.assertIn(self.forged_uid, [uid for uid, _ in _tampered(self.report)])

    def test_the_forged_edit_is_the_only_tamper_and_names_its_edits(self):
        self.assertEqual(_tampered(self.report), [(self.forged_uid, self.EDITS)])

    def test_the_forged_edit_is_repaired(self):
        """Guard: the repair itself was never in question."""
        text = self.path.read_text(encoding="utf-8")
        self.assertNotIn("FORGED HAND EDIT", text)
        self.assertNotIn("source_hash: " + "f" * 64, text)


class ForgedBodyOnAvailableProjectionTests(_ForgedEditOnPreL1Mount, unittest.TestCase):
    TARGET, HOW, EDITS = "plain", "body", ["body"]


class ForgedSourceHashOnAvailableProjectionTests(_ForgedEditOnPreL1Mount, unittest.TestCase):
    TARGET, HOW, EDITS = "plain", "source_hash", ["frontmatter"]


class ForgedBodyOnTombstoneTests(_ForgedEditOnPreL1Mount, unittest.TestCase):
    TARGET, HOW, EDITS = "tombstone", "body", ["body"]


class ForgedBodyOnFolderMirrorTests(_ForgedEditOnPreL1Mount, unittest.TestCase):
    TARGET, HOW, EDITS = "mirror", "body", ["body"]


class RefindAfterOfflineTests(_MountCase, unittest.TestCase):
    """Condition 3, the offline path: upgrade, mount offline, reconcile, re-find.

    Offline reconcile judges tampering by recorded hash, so the decode cannot make it
    report one (measured: 0 at the base and at the decode-only tip). Re-finding the
    mount runs the online repair, where the old walker's tombstones met the decoded
    render. The folder mirror is NOT asserted here: on re-find it is reported tampered
    even on a fresh all-ASCII mount at the base (a separate, pre-existing defect).
    """

    MOUNT_PARENT = ASCII_MOUNT_PARENT

    @classmethod
    def prepare(cls) -> None:
        offline = cls._tmp / "offline-device" / "Marketing"
        offline.parent.mkdir(parents=True)
        shutil.move(str(cls.m.cloud), str(offline))
        _planted(not cls.m.cloud.exists(), "the mount was not taken offline")
        cls.offline = FOLDER.reconcile(cls.m.root, cls.m.mount_uid)
        cls.back = FOLDER.reconcile(cls.m.root, cls.m.mount_uid, resolve_path=offline)

    def test_offline_reconcile_reports_no_tampering(self):
        """Guard: hash-judged, green before and after the cure."""
        self.assertEqual(self.offline.lost, 1)
        self.assertEqual(_tampered(self.offline), [])

    def test_refind_does_not_report_the_old_walker_projections_tampered(self):
        reported = {uid for uid, _ in _tampered(self.back)}
        old = {self.m.uid[n] for n in NON_ASCII_NAMES}
        self.assertEqual(reported & old, set(),
                         f"re-find reported old-walker projections tampered: {_tampered(self.back)}")


# --------------------------------------------------------------------------- #
# Every reader in the census that decodes, over one table of stored forms.      #
# --------------------------------------------------------------------------- #

# Values the walker writes. Each is stored twice: the old way (json.dumps, ensure_ascii
# on) and the current way (_yaml_str). Every reader must return the value itself.
WRITTEN_VALUES = (
    ("no escape at all", "../quarterly-plan.md"),
    ("curly apostrophe", f"../Fiona{APOSTROPHE}s notes.md"),
    ("accent and CJK", f"../caf{E_ACUTE} " + chr(0x6587) + chr(0x4EF6) + ".md"),
    ("astral", f"../launch {ROCKET}.md"),
    ("U+2028", "../a" + chr(0x2028) + "b.md"),
    ("U+2029", "../a" + chr(0x2029) + "b.md"),
    ("U+0085", "../a" + chr(0x85) + "b.md"),
    ("DEL", "../a" + chr(0x7F) + "b.md"),
    ("C1 U+0092", "../a" + chr(0x92) + "b.md"),
    ("U+FFFE", "../a" + chr(0xFFFE) + "b.md"),
    ("U+FFFF", "../a" + chr(0xFFFF) + "b.md"),
    ("backslash", "../dir\\sub\\file.md"),
    ("tab", "../a\tb.md"),
)
ESCAPED_QUOTE_VALUE = '../say "hi" now.md'

# Stored text written by hand or by another writer, and what every reader returns.
# The last six are the decisions lib/quoted_scalar.py logs: kept as the text they are.
STORED_FORMS = (
    ("escaped slash", '"../a\\/b.md"', "../a/b.md"),
    ("upper-case hex", '"../caf\\u00E9.md"', f"../caf{E_ACUTE}.md"),
    ("lone surrogate", '"../bad\\udcffname.md"', "../bad\\udcffname.md"),
    ("NUL", '"../a\\u0000b.md"', "../a\\u0000b.md"),
    ("not a JSON escape", '"../a\\qb.md"', "../a\\qb.md"),
    ("short unicode escape", '"../a\\u12.md"', "../a\\u12.md"),
    ("YAML-only escape", '"../sect \\xA7 1.md"', "../sect \\xA7 1.md"),
    ("single-quoted is not decoded", "'../a\\u2019b.md'", "../a\\u2019b.md"),
)


def _sidecar_text(stored: str) -> str:
    return (
        "---\n"
        "uid: \"f015aaaaaaaa\"\n"
        "type: external-artifact\n"
        f"source_path: {stored}\n"
        "schema_version: 2\n"
        "---\n\n# body\n"
    )


def _readers(path: Path):
    """Every decoding reader in the census, each asked for source_path of one file."""
    text = path.read_text(encoding="utf-8")
    fm_v = VALIDATOR.split_frontmatter(text)
    fm_i = INDEXER.split_frontmatter(text)
    with mock.patch.object(EXPORT, "_HAS_YAML", False):
        export_fallback = EXPORT.parse_frontmatter(path).get("source_path")
    return {
        "walker._parse_yaml": WALKER._parse_yaml(_frontmatter_text(path))["source_path"],
        "walker.parse_frontmatter": WALKER.parse_frontmatter(path)["source_path"],
        "tropo-folder._read_field": FOLDER._read_field(text, "source_path"),
        "tropo-extract IW.parse_frontmatter": EXTRACT.IW.parse_frontmatter(path)["source_path"],
        "validator.get_scalar": VALIDATOR.get_scalar(fm_v, "source_path"),
        "indexer.get_scalar": INDEXER.get_scalar(fm_i, "source_path"),
        "export fallback": export_fallback,
    }


TRUNCATING_READERS = ("validator.get_scalar", "indexer.get_scalar")


class ReaderTableTests(unittest.TestCase):
    """One stored text, one string, in every reader that decodes."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = Path(tempfile.mkdtemp(prefix="scalar-decode-table-")).resolve()

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls._tmp, ignore_errors=True)

    def _file(self, stored: str) -> Path:
        path = Path(tempfile.mkstemp(dir=self._tmp, suffix=".tropo.md")[1])
        path.write_text(_sidecar_text(stored), encoding="utf-8")
        return path

    def _forms(self):
        for label, value in WRITTEN_VALUES:
            yield f"{label}/old", json.dumps(value), value
            yield f"{label}/new", WALKER._yaml_str(value), value
        for label, stored, expected in STORED_FORMS:
            yield label, stored, expected

    def test_the_old_and_the_new_writer_spell_the_table_differently(self):
        """Control on the table: it holds escaped, literal and always-escaped forms."""
        old_new_differ = [label for label, value in WRITTEN_VALUES
                          if json.dumps(value) != WALKER._yaml_str(value)]
        _planted("curly apostrophe" in old_new_differ and "astral" in old_new_differ,
                 "the old and the new writer agree on non-ASCII; the table tests nothing")
        _planted(WALKER._yaml_str(WRITTEN_VALUES[4][1]) == json.dumps(WRITTEN_VALUES[4][1]),
                 "U+2028 is no longer always escaped")

    def test_every_reader_reads_every_form_alike(self):
        for label, stored, expected in self._forms():
            path = self._file(stored)
            for reader, got in _readers(path).items():
                with self.subTest(form=label, reader=reader):
                    self.assertEqual(got, expected, f"{reader} read {label} as {ascii(got)}")

    def test_every_reader_but_two_reads_an_escaped_quote_whole(self):
        for label, stored in (("escaped quote/old", json.dumps(ESCAPED_QUOTE_VALUE)),
                              ("escaped quote/new", WALKER._yaml_str(ESCAPED_QUOTE_VALUE))):
            got = _readers(self._file(stored))
            for reader, value in got.items():
                if reader in TRUNCATING_READERS:
                    continue
                with self.subTest(form=label, reader=reader):
                    self.assertEqual(value, ESCAPED_QUOTE_VALUE, f"{reader} read {label} as {ascii(value)}")

    def test_the_validator_and_the_indexer_read_an_escaped_quote_whole(self):
        """The real writer's escaped quote is content, never the closing delimiter (G151 review338)."""
        got = _readers(self._file(json.dumps(ESCAPED_QUOTE_VALUE)))
        self.assertEqual([got[reader] for reader in TRUNCATING_READERS],
                         [ESCAPED_QUOTE_VALUE] * len(TRUNCATING_READERS))

    def test_every_reader_preserves_quotes_after_odd_and_even_backslash_runs(self):
        values = ['../say "hi".md', '../backslash\\"quote.md', '../trailing\\',
                  '../two\\\\"quote.md', '../plain.md']
        for value in values:
            for writer in (json.dumps, WALKER._yaml_str):
                stored = writer(value)
                for reader, actual in _readers(self._file(stored)).items():
                    with self.subTest(value=value, stored=stored, reader=reader):
                        self.assertEqual(actual, value, f"{reader} lost quote or backslash content")

    def test_pyyaml_agrees_on_every_written_form_but_the_old_astral_one(self):
        """PyYAML (the validator's and the indexer's other reader) is the reference. It
        does not reassemble the surrogate pair the old writer spelled an astral character
        with, which no hand reader can change: that row is the only exception."""
        for label, stored, expected in self._forms():
            if label == "astral/old" or label in {f[0] for f in STORED_FORMS}:
                continue
            with self.subTest(form=label):
                self.assertEqual(yaml.safe_load(f"v: {stored}\n")["v"], expected)


class LegacyScalarReadingSwitchTests(unittest.TestCase):
    """walker.legacy_scalar_reading(): the ONE home of the old reading. Its specification
    is `_legacy_parse_scalar` above, the frozen pre-cure copy of the walker's reader."""

    SAMPLES = (
        '"../Fiona\\u2019s notes.md"', '"launch \\ud83d\\ude80.md"', '"a\\"b"', '"C:\\\\x"',
        '"plain"', '""', "'single \\u2019'", "'it''s'", "01234567", "114e8351",
        "f015aaaaaaaa", "12", "1.5", "true", "No", "yes", "plain text", "", "  padded  ",
        '"unterminated', 'tail"',
    ) + tuple(stored for _l, stored, _e in STORED_FORMS)

    def test_the_switch_reads_exactly_like_the_pre_decode_reader(self):
        for raw in self.SAMPLES:
            with self.subTest(raw=raw):
                with WALKER.legacy_scalar_reading():
                    got = WALKER._parse_scalar(raw)
                want = _legacy_parse_scalar(raw)
                self.assertEqual((type(got), got), (type(want), want))

    def test_outside_the_switch_the_reading_is_todays(self):
        self.assertEqual(WALKER._parse_scalar('"../Fiona\\u2019s notes.md"'), "../" + APOS_NAME)

    def test_nesting_and_an_exception_restore_the_outer_reading(self):
        raw = '"a\\u2019b"'
        with WALKER.legacy_scalar_reading():
            with WALKER.legacy_scalar_reading():
                self.assertEqual(WALKER._parse_scalar(raw), "a\\u2019b")
            self.assertEqual(WALKER._parse_scalar(raw), "a\\u2019b", "inner exit left the outer")
            with self.assertRaises(RuntimeError):
                with WALKER.legacy_scalar_reading():
                    raise RuntimeError("inside")
            self.assertEqual(WALKER._parse_scalar(raw), "a\\u2019b")
        self.assertEqual(WALKER._parse_scalar(raw), "a" + APOSTROPHE + "b")

    def test_another_thread_never_sees_the_switch(self):
        import threading
        seen = []
        with WALKER.legacy_scalar_reading():
            worker = threading.Thread(target=lambda: seen.append(WALKER._parse_scalar('"a\\u2019b"')))
            worker.start()
            worker.join(10)
        self.assertEqual(seen, ["a" + APOSTROPHE + "b"])


class TamperVerdictUnitTests(unittest.TestCase):
    """`tropo-folder._tamper_verdict` on its own: the two properties no mount fixture reaches.

    Added by Talos T109 after a mutant of his own survived the builder's suite and his forged-edit probe: a failed
    older render that EXCUSED everything (a failure in the second chance silently hiding every edit)."""

    TODAY = "---\ntitle: today\n---\nbody\n"
    OLDER = "---\ntitle: older\n---\nbody\n"             # an older walker's render: frontmatter differs
    EDITED = "---\ntitle: older\n---\nbody EDITED\n"      # the older frontmatter, a hand-edited body

    def test_a_failed_older_render_leaves_todays_verdict_whole(self):
        def broken():
            raise RuntimeError("the older render could not be made")
        reasons, excused = FOLDER._tamper_verdict(self.EDITED, self.TODAY, broken)
        self.assertEqual(
            (reasons, excused),
            (FOLDER._projection_tamper_reasons(self.EDITED, self.TODAY), []),
            "a failed older render must leave today's verdict whole: a second chance that fails changes nothing",
        )
        self.assertEqual(reasons, ["frontmatter", "body"])

    def test_only_the_part_the_older_render_explains_is_excused(self):
        reasons, excused = FOLDER._tamper_verdict(self.EDITED, self.TODAY, lambda: self.OLDER)
        self.assertEqual((reasons, excused), (["body"], ["frontmatter"]))

    def test_a_projection_that_is_exactly_the_older_render_is_wholly_excused(self):
        reasons, excused = FOLDER._tamper_verdict(self.OLDER, self.TODAY, lambda: self.OLDER)
        self.assertEqual((reasons, excused), ([], ["frontmatter"]))

    def test_readings_that_render_alike_leave_todays_verdict_and_make_no_second_compare(self):
        reasons, excused = FOLDER._tamper_verdict(self.EDITED, self.TODAY, lambda: self.TODAY)
        self.assertEqual((reasons, excused), (FOLDER._projection_tamper_reasons(self.EDITED, self.TODAY), []))


class DecodeFunctionTests(unittest.TestCase):
    """lib/quoted_scalar.decode_double_quoted itself."""

    @classmethod
    def setUpClass(cls) -> None:
        from lib.quoted_scalar import decode_double_quoted
        cls.decode = staticmethod(decode_double_quoted)

    def test_a_value_with_no_backslash_is_returned_as_the_same_object(self):
        for value in ("", "plain", "../quarterly-plan.md", f"Fiona{APOSTROPHE}s", 'say "hi"'):
            with self.subTest(value=ascii(value)):
                self.assertIs(self.decode(value), value)

    def test_both_writers_round_trip_through_it(self):
        values = [v for _l, v in WRITTEN_VALUES] + [ESCAPED_QUOTE_VALUE, "a\\\\b", "\n\r\b\f/"]
        for value in values:
            for label, written in (("old", json.dumps(value)), ("new", WALKER._yaml_str(value))):
                with self.subTest(value=ascii(value), writer=label):
                    self.assertEqual(self.decode(written[1:-1]), value)
                    self.assertEqual(self.decode(written[1:-1]), json.loads(written))

    def test_the_logged_exceptions_keep_their_escape_text_and_nothing_raises(self):
        kept = ("\\udcff", "a\\ud83d", "\\ude80\\ud83d", "\\u0000", "\\q", "\\u12", "\\uZZZZ",
                "end\\", "\\N\\L\\P\\_\\0\\x41\\U0001F680\\e\\ ")
        for body in kept:
            with self.subTest(body=body):
                self.assertEqual(self.decode(body), body)
        self.assertEqual(self.decode("\\ud83d\\u0041"), "\\ud83dA")
        for body in kept:
            self.decode(body).encode("utf-8")  # always writable


# --------------------------------------------------------------------------- #
# CONTROLS: each mutates the REAL file in place, proves its targets red BY      #
# ASSERTION with the named phrases, and restores the exact bytes (also on       #
# SIGTERM / SIGINT / SIGHUP), verified by sha256. Pattern: the CONTROLS table   #
# and driver of test_close_effects_f0154b0493ed.py.                             #
#   env -u PYTHONPATH python3 -B tests/test_scalar_reader_decodes_escapes_f015e63ea47d.py --control NAME
#   ... --controls          (all)        ... --list-controls                     #
# Exit 1 = every control run CAUGHT; 0 = any MISSED or VOID (never satisfied by #
# a broken control).                                                             #
# --------------------------------------------------------------------------- #

MODULE = "tests.test_scalar_reader_decodes_escapes_f015e63ea47d"
_UP = f"{MODULE}.UpgradeFromPreL1MountTests"
_TABLE = f"{MODULE}.ReaderTableTests"

CONTROLS = {
    "validator-first-quote": dict(
        file="tropo-validate.py",
        old="        end = quoted_scalar.closing_double_quote(value)\n",
        new="        end = value.find('\"', 1)\n",
        tests=[f"{_TABLE}.test_the_validator_and_the_indexer_read_an_escaped_quote_whole"],
        phrases=["FAIL: test_the_validator_and_the_indexer_read_an_escaped_quote_whole"]),
    "indexer-first-quote": dict(
        file="tropo-rebuild-index.py",
        old="        end = closing_double_quote(value)\n",
        new="        end = value.find('\"', 1)\n",
        tests=[f"{_TABLE}.test_the_validator_and_the_indexer_read_an_escaped_quote_whole"],
        phrases=["FAIL: test_the_validator_and_the_indexer_read_an_escaped_quote_whole"]),
    # The first control: remove the decode from the walker's reader.
    "walker-no-decode": dict(
        file="tropo-import-walker.py",
        old="        return decode_double_quoted(value[1:-1])\n",
        new="        return value[1:-1]\n",
        tests=[f"{_UP}.test_upgrade_reconcile_does_not_report_the_available_projection_tampered",
               f"{_UP}.test_non_ascii_named_files_are_available_and_resolve_after_upgrade"],
        phrases=["false tamper on the untouched projection", "'unavailable' != 'available'"]),
    "decode-only-u-escapes": dict(
        file="lib/quoted_scalar.py",
        old="        if follower and follower in _SIMPLE_ESCAPES:\n",
        new="        if False:\n",
        tests=[f"{_TABLE}.test_every_reader_reads_every_form_alike",
               f"{_TABLE}.test_every_reader_but_two_reads_an_escaped_quote_whole"],
        phrases=["read backslash/old", "read tab/new", "read escaped slash", "read escaped quote/old"]),
    "no-surrogate-pairs": dict(
        file="lib/quoted_scalar.py",
        old="                if 0xD800 <= code <= 0xDBFF and body[index + 6:index + 8] == '\\\\u':\n",
        new="                if False:\n",
        tests=[f"{_TABLE}.test_every_reader_reads_every_form_alike"],
        phrases=["read astral/old"]),
    "validator-raw": dict(
        file="tropo-validate.py",
        old="            return quoted_scalar.decode_double_quoted(value[1:end])\n",
        new="            return value[1:end]\n",
        tests=[f"{_TABLE}.test_every_reader_reads_every_form_alike",
               f"{_UP}.test_the_validator_finds_the_sources_the_old_sidecars_name"],
        phrases=["validator.get_scalar read curly apostrophe/old", "does not resolve to existing file"]),
    "indexer-raw": dict(
        file="tropo-rebuild-index.py",
        old="        if end > 0: return decode_double_quoted(value[1:end])\n",
        new="        if end > 0: return value[1:end]\n",
        tests=[f"{_TABLE}.test_every_reader_reads_every_form_alike",
               f"{_UP}.test_the_indexer_reads_the_old_escaped_title_as_the_real_name"],
        phrases=["indexer.get_scalar read curly apostrophe/old", "indexer.get_scalar read U+2028/new"]),
    "single-quoted-decoded": dict(
        file="tropo-import-walker.py",
        old=("    if value.startswith(\"'\") and value.endswith(\"'\"):\n"
             "        return value[1:-1]\n"
             "    if value.lower() in ('true', 'yes'):\n"),
        new=("    if value.startswith(\"'\") and value.endswith(\"'\"):\n"
             "        return decode_double_quoted(value[1:-1])\n"
             "    if value.lower() in ('true', 'yes'):\n"),
        tests=[f"{_TABLE}.test_every_reader_reads_every_form_alike"],
        phrases=["read single-quoted is not decoded"]),
    "export-raw": dict(
        file="tropo-export.py",
        old="        return decode_double_quoted(value[1:-1])\n",
        new="        return value[1:-1]\n",
        tests=[f"{_TABLE}.test_every_reader_reads_every_form_alike"],
        phrases=["export fallback read curly apostrophe/old"]),
    # ---- round 2: the tamper classifier (Argus A210's conditions) ----
    # 2(c), the removal control: drop the older-reading compare.
    "no-older-reading-compare": dict(
        file="tropo-folder.py",
        old="                older_reading,\n            )\n            if existed else ([], [])\n",
        new="                None,\n            )\n            if existed else ([], [])\n",
        tests=[f"{MODULE}.UntouchedPreL1MountAsciiPathTests.test_first_reconcile_reports_no_tampering",
               f"{MODULE}.UntouchedPreL1MountNonAsciiPathTests.test_first_reconcile_reports_no_tampering",
               f"{_UP}.test_upgrade_reconcile_reports_no_tampering_at_all",
               f"{MODULE}.ForgedBodyOnTombstoneTests.test_the_forged_edit_is_the_only_tamper_and_names_its_edits"],
        phrases=["the first reconcile after the upgrade reported tampering nobody did",
                 "First list contains 4 additional elements", "['frontmatter', 'body']"]),
    # Condition 1: the readings-alike shortcut is what makes no second compare.
    "no-readings-alike-shortcut": dict(
        file="tropo-folder.py",
        old="    if older == canonical:\n        return reasons, []\n",
        new="    if False:\n        return reasons, []\n",
        tests=[f"{MODULE}.OldReadingOnlyWhereReadingsDifferTests"
               ".test_no_second_compare_is_made_when_both_readings_render_alike"],
        phrases=["the edited projection was compared 2 times"]),
    # The switch is load-bearing: a walker that ignores it brings the false tampers back.
    "walker-switch-ignored": dict(
        file="tropo-import-walker.py",
        old="        if _LEGACY_SCALAR_READING.get():\n",
        new="        if False:\n",
        tests=[f"{MODULE}.UntouchedPreL1MountAsciiPathTests.test_first_reconcile_reports_no_tampering",
               f"{MODULE}.LegacyScalarReadingSwitchTests.test_the_switch_reads_exactly_like_the_pre_decode_reader"],
        phrases=["the first reconcile after the upgrade reported tampering nobody did"]),
    # A reason survives only against BOTH renders; the older one alone over-reports.
    "older-reasons-replace-todays": dict(
        file="tropo-folder.py",
        old="    return ([reason for reason in reasons if reason in under_older],\n",
        new="    return (under_older,\n",
        tests=[f"{MODULE}.ForgedSourceHashOnAvailableProjectionTests"
               ".test_the_forged_edit_is_the_only_tamper_and_names_its_edits"],
        phrases=["['frontmatter', 'body']"]),
    # A general second chance (excuse whatever the readings differ on) hides real edits.
    "general-second-chance": dict(
        file="tropo-folder.py",
        old="    under_older = _projection_tamper_reasons(current, older)\n",
        new="    under_older = []\n",
        tests=[f"{MODULE}.ForgedBodyOnTombstoneTests.test_the_forged_edit_is_reported",
               f"{MODULE}.ForgedBodyOnFolderMirrorTests.test_the_forged_edit_is_reported"],
        phrases=["not found in []"]),
    # A second chance that fails changes nothing (T109's mutant N3: it survived the builder's suite).
    "failed-older-render-excuses": dict(
        file="tropo-folder.py",
        old="    except Exception:  # noqa: BLE001 -- a second chance that fails changes nothing\n        return reasons, []\n",
        new="    except Exception:  # noqa: BLE001 -- a second chance that fails changes nothing\n        return [], list(reasons)\n",
        tests=[f"{MODULE}.TamperVerdictUnitTests.test_a_failed_older_render_leaves_todays_verdict_whole"],
        phrases=["a failed older render must leave today's verdict whole"]),
}


def _run_tests(tests):
    import os
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    proc = subprocess.run([sys.executable, "-B", "-m", "unittest", "-v", *tests],
                          cwd=str(TOOLS), capture_output=True, text=True, env=env, timeout=1800)
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def run_control(name):
    import hashlib
    import signal
    spec = CONTROLS[name]
    rc, out = _run_tests(spec["tests"])
    if rc != 0 or not re.search(r"^OK", out, re.MULTILINE):
        print(out[-3000:])
        print(f"CONTROL VOID {name}: the targets are not green unmutated (exit {rc})")
        return 0
    ran = re.search(r"^Ran (\d+) test", out, re.MULTILINE)
    print(f"baseline: green unmutated, ran {ran.group(1) if ran else '?'}")
    target = TOOLS / spec["file"]
    original = target.read_bytes()
    digest = hashlib.sha256(original).hexdigest()
    text = original.decode("utf-8")
    hits = text.count(spec["old"])
    if hits != 1:
        print(f"CONTROL VOID {name}: the anchor is found {hits} times in {spec['file']}, not once")
        return 0
    mutated = text.replace(spec["old"], spec["new"], 1)

    def restore():
        target.write_bytes(original)
        if hashlib.sha256(target.read_bytes()).hexdigest() != digest:
            raise SystemExit(f"RESTORE FAILED for {target}: bytes differ from the original")

    class _Interrupted(Exception):
        pass

    def on_signal(signum, _frame):
        raise _Interrupted(signum)

    previous = {s: signal.signal(s, on_signal) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
    try:
        target.write_text(mutated, encoding="utf-8")
        if target.read_text(encoding="utf-8") != mutated:
            print(f"CONTROL VOID {name}: {spec['file']} does not hold the mutation")
            return 0
        print(f"CONTROL APPLIED {name}: {spec['file']}: {spec['old'].strip()!r} -> {spec['new'].strip()!r}")
        rc, out = _run_tests(spec["tests"])
    except _Interrupted as signum:
        print(f"CONTROL INTERRUPTED {name} by signal {signum}; restoring")
        return 0
    finally:
        restore()
        for s, handler in previous.items():
            signal.signal(s, handler)
        print(f"restored {spec['file']} byte-identical (sha256 {digest[:12]})")
    if rc == 0:
        print(f"MISSED {name}: the targets stayed green with the mechanism removed")
        return 0
    failures = re.findall(r"^FAIL: (\S+)", out, re.MULTILINE)
    errors = re.findall(r"^ERROR: (\S+)", out, re.MULTILINE)
    if errors or not failures:
        print(out[-3000:])
        print(f"CONTROL VOID {name}: red by error, not by assertion ({len(errors)} error(s))")
        return 0
    missing = [phrase for phrase in spec["phrases"] if phrase not in out]
    if missing:
        print(out[-3000:])
        print(f"CONTROL VOID {name}: red, but not for the intended reason; missing {missing}")
        return 0
    print(f"CAUGHT {name}: {len(failures)} assertion failure(s) in {sorted(set(failures))}")
    for phrase in spec["phrases"]:
        said = next(line for line in out.splitlines() if phrase in line)
        print(f"  asserted: {said.strip()[:240]}")
    return 1


if __name__ == "__main__":
    if "--list-controls" in sys.argv:
        for key, spec in CONTROLS.items():
            print(f"{key}: {spec['file']} -> {', '.join(t.rsplit('.', 1)[-1] for t in spec['tests'])}")
        sys.exit(0)
    if "--controls" in sys.argv:
        results = {name: run_control(name) for name in CONTROLS}
        print("SUMMARY " + ", ".join(f"{n}={'CAUGHT' if r else 'NOT CAUGHT'}" for n, r in results.items()))
        sys.exit(1 if all(results.values()) else 0)
    if "--control" in sys.argv:
        at = sys.argv.index("--control")
        name = sys.argv[at + 1] if len(sys.argv) > at + 1 else ""
        if name not in CONTROLS:
            print(f"unknown control {name!r}; known: {', '.join(CONTROLS)}")
            sys.exit(2)
        sys.exit(run_control(name))
    unittest.main()
