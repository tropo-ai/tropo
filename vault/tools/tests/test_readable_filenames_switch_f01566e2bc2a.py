"""Item 7, slice 5 (task f01566e2bc2a; Argus's ruling, evt 4216): one flag parser, a small switch tool, and
warnings that name the cure.

  - `lib/governed_path.read_readable_flag` names a state for every switch file (absent, on, off, legacy-on,
    legacy-off, future-schema, malformed, unreadable) and its `enabled` is the verdict the reader before it
    returned, for every shared vector and every case here (a frozen copy of that reader sits below).
  - `tropo-readable-filenames.py status` reads and writes nothing; `enable` / `disable` are atomic and
    idempotent, keep the file's other keys in their order, and refuse a file this version cannot read.
  - The boot status (both reports), the validator and the mint warn for legacy-on, future-schema, malformed
    and unreadable, and for nothing else.
  - Switching off after a titled mint renames nothing: the first record keeps its slug name and resolves.

Every command runs through its real entry in a disposable Studio, with telemetry pointed outside it.

    python3 -B -m pytest -q vault/tools/tests/test_readable_filenames_switch_f01566e2bc2a.py
"""
from __future__ import annotations

import ast
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

WORKTREE = Path(__file__).resolve().parents[3]
TOOLS = WORKTREE / "vault" / "tools"
TOOL_REL = "vault/tools/tropo-readable-filenames.py"
FLAG_REL = ".tropo-studio/readable-filenames.json"
SKELETON = WORKTREE / "vault" / "templates" / ".tropo-studio-skeleton" / "readable-filenames.json"
#: The flag file every box shipped before v1.106 slice 6 (`enabled: true` and no `schema_version`), byte for byte: what
#: every EXISTING Studio still holds. The live skeleton file now says `on` (the default flip), so the legacy-on cases
#: read this frozen copy and not the skeleton.
LEGACY_SHIPPED = b'{\n  "enabled": true,\n  "note": "3d430852: the shipped default \\u2014 colleague boxes boot with readable filenames ON (Mike-ruled 2026-08-29)."\n}\n'
VECTORS = TOOLS / "tests" / "fixtures" / "governed-path-vectors.json"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


gp = _load("slice5_governed_path", TOOLS / "lib" / "governed_path.py")


# ── The reader before this slice, frozen: every verdict must stay what it was ─────────────────────────────

def _reject(token):
    raise ValueError(token)


def old_reader(root: Path) -> bool:
    try:
        text = (Path(root) / FLAG_REL).read_text(encoding="utf-8")
        raw = json.loads(text, parse_constant=_reject)
    except (OSError, ValueError):
        return False
    if not isinstance(raw, dict):
        return False
    schema = raw.get("schema_version")
    if isinstance(schema, bool) or not isinstance(schema, (int, float)):
        return False
    return raw.get("enabled") is True and schema == 1


# ── The cases: (name, what to put at the flag path, the state it must read as) ────────────────────────────

NO_FOLDER, FOLDER, NO_PERMISSION = object(), object(), object()

CASES = [
    ("absent", None, "absent"),
    ("absent-no-.tropo-studio", NO_FOLDER, "absent"),
    ("on", '{"schema_version": 1, "enabled": true}', "on"),
    ("on-1.0", '{"enabled": true, "schema_version": 1.0}', "on"),
    ("off", '{"schema_version": 1, "enabled": false}', "off"),
    ("off-no-enabled", '{"schema_version": 1}', "off"),
    ("legacy-on", '{"enabled": true}', "legacy-on"),
    ("legacy-on-skeleton", LEGACY_SHIPPED, "legacy-on"),
    ("legacy-off", '{"enabled": false}', "legacy-off"),
    ("legacy-off-with-note", '{"enabled": false, "note": "the owner opted out"}', "legacy-off"),
    ("legacy-off-empty", "{}", "legacy-off"),
    ("future-2", '{"enabled": true, "schema_version": 2}', "future-schema"),
    ("future-string-1", '{"enabled": true, "schema_version": "1"}', "future-schema"),
    ("future-bool", '{"enabled": true, "schema_version": true}', "future-schema"),
    ("future-null", '{"enabled": false, "schema_version": null}', "future-schema"),
    ("malformed-empty", "", "malformed"),
    ("malformed-not-json", "{not json", "malformed"),
    ("malformed-truncated", '{"enabled": true, "schema_version": 1', "malformed"),
    ("malformed-array", "[]", "malformed"),
    ("malformed-string", '"on"', "malformed"),
    ("malformed-bare-true", "true", "malformed"),
    ("malformed-nan", '{"enabled": true, "schema_version": NaN}', "malformed"),
    ("malformed-infinity", '{"enabled": Infinity, "schema_version": 1}', "malformed"),
    ("malformed-enabled-string", '{"enabled": "true", "schema_version": 1}', "malformed"),
    ("malformed-enabled-1", '{"enabled": 1, "schema_version": 1}', "malformed"),
    ("malformed-not-utf8", b'\xff\xfe{"enabled": true}', "malformed"),
    ("unreadable-a-folder", FOLDER, "unreadable"),
    ("unreadable-no-permission", NO_PERMISSION, "unreadable"),
]
IDS = [case[0] for case in CASES]
PROBLEMS = {"legacy-on", "future-schema", "malformed", "unreadable"}
#: One case per state, for the slower surfaces (boot status, mint).
ONE_PER_STATE = ["absent", "on", "off", "legacy-on", "legacy-off", "future-2", "malformed-not-json",
                 "unreadable-a-folder"]
BY_NAME = {case[0]: case for case in CASES}

ROOTED = os.name != "nt" and os.geteuid() == 0


def place(root: Path, content) -> None:
    """Put `content` at the flag path of `root` (replacing whatever is there)."""
    folder = root / ".tropo-studio"
    flag = root / FLAG_REL
    if flag.is_dir() and not flag.is_symlink():
        flag.rmdir()
    elif flag.exists():
        os.chmod(flag, 0o644)
        flag.unlink()
    if content is NO_FOLDER:
        if folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()
        return
    folder.mkdir(parents=True, exist_ok=True)
    if content is None:
        return
    if content is FOLDER:
        flag.mkdir()
    elif content is NO_PERMISSION:
        flag.write_text('{"schema_version": 1, "enabled": true}', encoding="utf-8")
        os.chmod(flag, 0)
    elif isinstance(content, bytes):
        flag.write_bytes(content)
    else:
        flag.write_text(content, encoding="utf-8")


def skip_if_permission_case_cannot_run(name: str) -> None:
    if name == "unreadable-no-permission" and ROOTED:
        pytest.skip("root reads a file with no read permission")


def _link_tree(source: Path, target: Path) -> None:
    def ignore(_directory, names):
        return [name for name in names if name in ("tests", "__pycache__")]

    def link(src, dst):
        try:
            os.link(src, dst)
        except OSError:
            shutil.copy2(src, dst)

    shutil.copytree(source, target, ignore=ignore, copy_function=link)


def env(telemetry: Path) -> dict:
    out = dict(os.environ, TROPO_TELEMETRY_ROOT=str(telemetry), TROPO_ORIGIN="test", PYTHONDONTWRITEBYTECODE="1")
    out.pop("PYTHONPATH", None)
    out.pop("TROPO_ACTIVATION_UID", None)
    return out


class Studio:
    """A disposable Studio: the tools linked in (so `parents[2]` of each is this root), `.tropo/`, `vault/`."""

    def __init__(self, root: Path, telemetry: Path) -> None:
        self.root = root.resolve()
        (self.root / ".tropo").mkdir(parents=True)
        (self.root / "vault").mkdir()
        _link_tree(TOOLS, self.root / "vault" / "tools")
        self.telemetry = telemetry
        telemetry.mkdir(parents=True, exist_ok=True)

    @property
    def flag(self) -> Path:
        return self.root / FLAG_REL

    def tool(self, *args: str) -> subprocess.CompletedProcess:
        """From the Studio root, the way a person runs it."""
        return subprocess.run([sys.executable, TOOL_REL, *args], cwd=self.root, env=env(self.telemetry),
                              capture_output=True, text=True, timeout=60)

    def tool_from_elsewhere(self, *args: str) -> subprocess.CompletedProcess:
        """The worktree's copy, pointed at this Studio with --studio-root, from another folder."""
        return subprocess.run([sys.executable, str(TOOLS / "tropo-readable-filenames.py"), "--studio-root",
                               str(self.root), *args], cwd=self.telemetry, env=env(self.telemetry),
                              capture_output=True, text=True, timeout=60)

    def snapshot(self, folder_times: bool = True) -> dict:
        """Every path outside the linked tools: kind, mode, bytes where readable, and mtime (a folder's
        mtime too unless `folder_times` is False: a temp file made and removed moves it, and nothing else)."""
        seen = {}
        for path in sorted(self.root.rglob("*")):
            rel = path.relative_to(self.root).as_posix()
            if rel.startswith("vault/tools"):
                continue
            info = path.lstat()
            when = info.st_mtime_ns if folder_times or not stat.S_ISDIR(info.st_mode) else None
            entry = [stat.S_IFMT(info.st_mode), stat.S_IMODE(info.st_mode), when]
            if path.is_file():
                try:
                    entry.append(path.read_bytes())
                except OSError:
                    entry.append("<unreadable>")
            seen[rel] = entry
        return seen

    def strays(self) -> list:
        folder = self.root / ".tropo-studio"
        return sorted(p.name for p in folder.iterdir() if p.name != "readable-filenames.json") \
            if folder.is_dir() else []


@pytest.fixture
def studio(tmp_path):
    built = Studio(tmp_path / "studio", tmp_path / "telemetry")
    yield built
    flag = built.flag
    if flag.exists() and not flag.is_dir():
        os.chmod(flag, 0o644)


# ── 1. The parser ────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name,content,expected", CASES, ids=IDS)
def test_every_state_is_named_with_a_reason_and_the_old_verdict(tmp_path, name, content, expected):
    skip_if_permission_case_cannot_run(name)
    root = tmp_path / "studio"
    root.mkdir()
    place(root, content)
    try:
        flag = gp.read_readable_flag(root)
        assert flag.state == expected, flag
        assert flag.enabled is (expected == "on")
        assert flag.enabled is old_reader(root), "the verdict moved: " + name
        assert gp.readable_minting_enabled(root) is old_reader(root)
        assert flag.path == str(root / FLAG_REL)
        assert flag.reason and flag.reason.endswith(".") and "\n" not in flag.reason
        if expected in ("absent", "unreadable") or (expected == "malformed" and not name.startswith(
                "malformed-enabled")):
            assert flag.raw is None
        else:
            assert isinstance(flag.raw, dict)
        if expected != "on":
            assert "number only" in flag.reason, flag.reason
        assert set(flag._fields) == {"enabled", "state", "path", "reason", "raw"}
    finally:
        place(root, None)


def test_every_shared_vector_keeps_its_verdict(tmp_path):
    """The file both adapters execute: each vector's expected verdict, the old reader's, and the new one agree."""
    vectors = json.loads(VECTORS.read_text(encoding="utf-8"))["flag"]
    assert len(vectors) >= 15
    for case in vectors:
        root = tmp_path / ("v%d" % vectors.index(case))
        root.mkdir()
        place(root, case["content"])
        flag = gp.read_readable_flag(root)
        assert flag.enabled is case["enabled"] is old_reader(root), case["name"]
        assert gp.readable_minting_enabled(root) is case["enabled"], case["name"]
        assert flag.state in gp.FLAG_STATES


def test_the_legacy_boolean_is_named_both_ways():
    raw = json.loads(LEGACY_SHIPPED.decode("utf-8"))
    assert raw.get("enabled") is True and "schema_version" not in raw, "the old shipped file is the legacy-on form"
    live = json.loads(SKELETON.read_text(encoding="utf-8"))  # slice 6, the default flip: the shipped file now says on
    assert live.get("enabled") is True and live.get("schema_version") == 1, live


# ── 2. status ────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name,content,expected", CASES, ids=IDS)
def test_status_names_the_setting_state_file_reason_and_cure_and_writes_nothing(studio, name, content, expected):
    skip_if_permission_case_cannot_run(name)
    place(studio.root, content)
    before = studio.snapshot()
    for result in (studio.tool("status"), studio.tool_from_elsewhere("status")):
        assert result.returncode == 0, result.stderr
        out = result.stdout
        assert f"Readable names: {'on' if expected == 'on' else 'off'}\n" in out
        assert f"State: {expected}\n" in out
        assert f"File: {studio.flag}\n" in out
        assert "Why: " in out
        if expected in PROBLEMS:
            assert "To fix" in out
            assert "python3 vault/tools/tropo-readable-filenames.py enable" in out
            assert "python3 vault/tools/tropo-readable-filenames.py disable" in out
            if expected != "legacy-on":
                assert f"mv -n {FLAG_REL} {FLAG_REL}.aside" in out
        else:
            assert "To fix" not in out
    assert studio.snapshot() == before, "status wrote"


@pytest.mark.parametrize("name", ONE_PER_STATE)
def test_status_json_is_the_parsed_state(studio, name):
    _, content, expected = BY_NAME[name]
    place(studio.root, content)
    result = studio.tool("status", "--json")
    assert result.returncode == 0, result.stderr
    got = json.loads(result.stdout)
    want = gp.read_readable_flag(studio.root)._asdict()
    assert got == want
    assert got["state"] == expected


# ── 3. enable and disable ────────────────────────────────────────────────────────────────────────────────

def _read(studio) -> dict:
    return json.loads(studio.flag.read_text(encoding="utf-8"))


@pytest.mark.parametrize("command,content,want_raw,want_state", [
    ("enable", None, {"schema_version": 1, "enabled": True}, "on"),
    ("disable", None, {"schema_version": 1, "enabled": False}, "off"),
    ("enable", NO_FOLDER, {"schema_version": 1, "enabled": True}, "on"),
    ("enable", '{"enabled": true}', {"enabled": True, "schema_version": 1}, "on"),
    ("disable", '{"enabled": true}', {"enabled": False, "schema_version": 1}, "off"),
    ("disable", '{"enabled": false}', {"enabled": False, "schema_version": 1}, "off"),
    ("enable", '{"enabled": false}', {"enabled": True, "schema_version": 1}, "on"),
    ("enable", "{}", {"schema_version": 1, "enabled": True}, "on"),
    ("disable", '{"schema_version": 1, "enabled": true}', {"schema_version": 1, "enabled": False}, "off"),
    ("enable", '{"schema_version": 1, "enabled": false}', {"schema_version": 1, "enabled": True}, "on"),
    ("disable", '{"schema_version": 1}', {"schema_version": 1, "enabled": False}, "off"),
], ids=["absent-enable", "absent-disable", "no-folder-enable", "legacy-on-enable", "legacy-on-disable",
        "legacy-off-disable", "legacy-off-enable", "legacy-empty-enable", "on-disable", "off-enable",
        "off-no-enabled-disable"])
def test_enable_and_disable_write_schema_1_over_the_files_own_keys(studio, command, content, want_raw, want_state):
    place(studio.root, content)
    result = studio.tool(command)
    assert result.returncode == 0, result.stderr
    assert len(result.stdout.strip().splitlines()) == 1, result.stdout
    assert result.stdout.startswith(f"Readable names are now {'on' if command == 'enable' else 'off'}: ")
    raw = _read(studio)
    assert raw == want_raw and list(raw) == list(want_raw), raw
    assert gp.read_readable_flag(studio.root).state == want_state
    assert studio.strays() == []


def test_legacy_on_enable_adds_schema_version_and_changes_nothing_else(studio):
    place(studio.root, LEGACY_SHIPPED)
    original = json.loads(LEGACY_SHIPPED.decode("utf-8"))
    result = studio.tool("enable")
    assert result.returncode == 0, result.stderr
    assert "added schema_version 1" in result.stdout and "your other settings in it are kept" in result.stdout
    assert "had not been in effect until now" in result.stdout  # it says what is new: names were off before
    raw = _read(studio)
    assert list(raw) == list(original) + ["schema_version"]
    assert {k: v for k, v in raw.items() if k != "schema_version"} == original
    assert raw["schema_version"] == 1 and type(raw["schema_version"]) is int


def test_unrelated_keys_and_their_order_are_kept_both_ways(studio):
    content = '{"note": "kept", "enabled": false, "zeta": [1, {"a": null}], "schema_version": 1, "alpha": 2.5}'
    place(studio.root, content)
    for command, value in (("enable", True), ("disable", False)):
        result = studio.tool(command)
        assert result.returncode == 0, result.stderr
        raw = _read(studio)
        assert list(raw) == ["note", "enabled", "zeta", "schema_version", "alpha"]
        assert raw["note"] == "kept" and raw["zeta"] == [1, {"a": None}] and raw["alpha"] == 2.5
        assert raw["enabled"] is value


@pytest.mark.parametrize("command", ["enable", "disable"])
@pytest.mark.parametrize("content", [None, '{"enabled": true}', '{"enabled": false}',
                                     '{"schema_version": 1, "enabled": true, "note": "x"}'],
                         ids=["absent", "legacy-on", "legacy-off", "on"])
def test_a_second_run_changes_nothing_and_writes_nothing(studio, command, content):
    place(studio.root, content)
    first = studio.tool(command)
    assert first.returncode == 0, first.stderr
    data, mtime, inode = studio.flag.read_bytes(), studio.flag.stat().st_mtime_ns, studio.flag.stat().st_ino
    second = studio.tool(command)
    assert second.returncode == 0, second.stderr
    assert "nothing changed, nothing written" in second.stdout
    assert studio.flag.read_bytes() == data
    assert studio.flag.stat().st_mtime_ns == mtime and studio.flag.stat().st_ino == inode
    assert studio.strays() == []


REFUSED = [name for name, _, state in CASES if state in ("future-schema", "malformed", "unreadable")]


@pytest.mark.parametrize("command", ["enable", "disable"])
@pytest.mark.parametrize("name", REFUSED)
def test_a_file_this_version_cannot_read_is_refused_never_overwritten(studio, command, name):
    skip_if_permission_case_cannot_run(name)
    _, content, _ = BY_NAME[name]
    place(studio.root, content)
    before = studio.snapshot()
    result = studio.tool(command)
    assert result.returncode != 0
    assert result.stdout == ""
    assert "Refused, nothing written" in result.stderr
    assert FLAG_REL in result.stderr and f"mv -n {FLAG_REL} {FLAG_REL}.aside" in result.stderr
    assert "ask the person who set it" in result.stderr
    assert studio.snapshot() == before
    assert studio.strays() == []


def test_there_is_no_force(studio):
    place(studio.root, "{not json")
    before = studio.snapshot()
    result = studio.tool("enable", "--force")
    assert result.returncode == 2 and "unrecognized arguments: --force" in result.stderr
    assert studio.snapshot() == before


def test_help_says_enable_and_disable_are_the_owners_call(studio):
    for args in (("--help",), ("enable", "--help"), ("disable", "--help")):
        result = studio.tool(*args)
        assert result.returncode == 0
        assert "only on the owner's yes, never by default" in " ".join(result.stdout.split())


PLANTED_REPLACE_FAILS = (
    "import os, runpy, sys\n"
    "def boom(*a, **k):\n"
    "    raise OSError(28, 'No space left on device (planted between the temp write and the replace)')\n"
    "os.replace = boom\n"
    "os.link = boom\n"
    "sys.argv = [sys.argv[1], sys.argv[2]]\n"
    "runpy.run_path(sys.argv[0], run_name='__main__')\n"
)


@pytest.mark.parametrize("command,content", [("enable", '{"enabled": true, "note": "x"}'),
                                             ("disable", '{"schema_version": 1, "enabled": true}'),
                                             ("enable", None)], ids=["legacy-on", "on", "absent"])
def test_a_failure_before_the_replace_leaves_the_original_and_no_temp_file(studio, command, content):
    place(studio.root, content)
    before = studio.snapshot(folder_times=False)
    result = subprocess.run([sys.executable, "-c", PLANTED_REPLACE_FAILS, TOOL_REL, command], cwd=studio.root,
                            env=env(studio.telemetry), capture_output=True, text=True, timeout=60)
    assert result.returncode != 0, result.stdout
    assert "planted" in result.stderr and "unchanged" in result.stderr
    assert studio.snapshot(folder_times=False) == before
    assert studio.strays() == []


# ── 4. The warnings: boot status (both reports), validate, mint ─────────────────────────────────────────

def test_the_warning_names_the_file_meaning_and_exact_commands():
    for name, content, expected in CASES:
        with tempfile.TemporaryDirectory() as tmp:
            if name == "unreadable-no-permission" and ROOTED:
                continue
            place(Path(tmp), content)
            warning = gp.readable_flag_warning(gp.read_readable_flag(Path(tmp)))
            place(Path(tmp), None)
        if expected not in PROBLEMS:
            assert warning is None, name
            continue
        assert warning.startswith(FLAG_REL), name
        assert "number only" in warning
        assert "`python3 vault/tools/tropo-readable-filenames.py enable`" in warning
        assert "`python3 vault/tools/tropo-readable-filenames.py disable`" in warning
        assert "`python3 vault/tools/tropo-readable-filenames.py status`" in warning
        assert "\n" not in warning
    legacy = gp.readable_flag_warning(gp.FlagState(False, "legacy-on", "x", "The switch file says readable names "
                                                   "are on, but this version reads it as off ...", {}))
    assert "says readable names are on, but this version reads it as off" in legacy
    assert "Ask the owner" in legacy


def test_the_status_calls_the_warning_in_both_reports():
    """The wiring, not the words: deleting either call fails here, not in a customer's boot."""
    tree = ast.parse((TOOLS / "tropo-studio-status.py").read_text(encoding="utf-8"))
    callers = {fn.name for fn in ast.walk(tree) if isinstance(fn, ast.FunctionDef)
               for call in ast.walk(fn) if isinstance(call, ast.Call)
               and getattr(call.func, "id", "") == "readable_flag_lines"}
    assert callers == {"main", "report_uninitialised"}


@pytest.mark.parametrize("name", ONE_PER_STATE)
def test_the_boot_status_warns_for_the_four_problem_states_only(studio, name):
    """A fresh Studio has no studio-ops roster: the uninitialised report, the one a customer boots first."""
    _, content, expected = BY_NAME[name]
    place(studio.root, content)
    result = subprocess.run([sys.executable, "-B", "vault/tools/tropo-studio-status.py", "--no-emit"],
                            cwd=studio.root, env=env(studio.telemetry), capture_output=True, text=True,
                            timeout=300)
    assert result.returncode == 0, result.stderr[-2000:]
    assert "NOT INITIALISED" in result.stdout
    if expected in PROBLEMS:
        assert "\nreadable filenames\n" in result.stdout, result.stdout[-1500:]
        section = result.stdout.split("\nreadable filenames\n", 1)[1].split("\n\n", 1)[0]
        assert section.startswith(f"  [WARN] {FLAG_REL} ({expected}): ")
        assert "tropo-readable-filenames.py enable" in section
    else:
        assert "readable filenames" not in result.stdout
        assert FLAG_REL not in result.stdout


def test_the_validator_calls_the_check_from_main():
    tree = ast.parse((TOOLS / "tropo-validate.py").read_text(encoding="utf-8"))
    callers = {fn.name for fn in ast.walk(tree) if isinstance(fn, ast.FunctionDef)
               for call in ast.walk(fn) if isinstance(call, ast.Call)
               and getattr(call.func, "id", "") == "check_readable_filenames_switch"}
    assert callers == {"main"}


@pytest.fixture(scope="module")
def validate_module():
    saved = {n: m for n, m in sys.modules.items() if n == "lib" or n.startswith("lib.")}
    for n in saved:
        del sys.modules[n]
    sys.path.insert(0, str(TOOLS))
    try:
        yield _load("slice5_validate", TOOLS / "tropo-validate.py")
    finally:
        sys.path.remove(str(TOOLS))
        for n in [n for n in sys.modules if n == "lib" or n.startswith("lib.")]:
            del sys.modules[n]
        sys.modules.update(saved)


@pytest.mark.parametrize("name,content,expected", CASES, ids=IDS)
def test_the_validator_warns_once_for_a_problem_state_and_passes_the_rest(tmp_path, validate_module, name,
                                                                         content, expected):
    skip_if_permission_case_cannot_run(name)
    root = tmp_path / "studio"
    root.mkdir()
    place(root, content)
    try:
        findings, warnings = validate_module.check_readable_filenames_switch(root)
    finally:
        place(root, None)
    assert len(findings) == 1
    if expected in PROBLEMS:
        assert warnings == 1 and findings[0].startswith(f"[WARN] {FLAG_REL} ({expected}): ")
        assert "tropo-readable-filenames.py" in findings[0]
    else:
        assert warnings == 0 and findings[0].startswith("[PASS] ") and "[FAIL]" not in findings[0]


# The mint: a real canonical mint, in the fixture the flag gate's own suite uses.

@pytest.fixture(scope="module")
def mint_studio():
    sys.path.insert(0, str(TOOLS / "tests"))
    try:
        from test_identity_layer_v194 import _FlagFixture
    finally:
        sys.path.remove(str(TOOLS / "tests"))
    fixture = _FlagFixture()
    telemetry = Path(tempfile.mkdtemp(prefix="slice5-telemetry-"))
    yield fixture.root, telemetry
    flag = fixture.root / FLAG_REL
    if flag.exists() and not flag.is_dir():
        os.chmod(flag, 0o644)
    fixture.close()
    shutil.rmtree(telemetry, ignore_errors=True)


def mint(root: Path, telemetry: Path, title=None) -> subprocess.CompletedProcess:
    command = [sys.executable, "vault/tools/tropo-mint-id.py", "--type", "task", "--author", "fixture-agent"]
    if title is not None:
        command += ["--title", title]
    run_env = env(telemetry)
    run_env["TROPO_MINT_STUDIO_ROOT"] = str(root)
    return subprocess.run(command, cwd=root, env=run_env, capture_output=True, text=True, timeout=300)


@pytest.mark.parametrize("name", ONE_PER_STATE)
def test_a_titled_mint_warns_once_when_a_problem_state_names_it_by_number(mint_studio, name):
    root, telemetry = mint_studio
    _, content, expected = BY_NAME[name]
    place(root, content)
    try:
        result = mint(root, telemetry, title="Budget Review")
        untitled = mint(root, telemetry) if expected in PROBLEMS else None
    finally:
        place(root, None)
    assert result.returncode == 0, result.stderr
    uid = result.stdout.strip()
    warnings = [line for line in result.stderr.splitlines() if line.startswith("WARNING: named")]
    if expected == "on":
        assert (root / "vault" / "files" / f"budget-review-{uid}.md").is_file()
    else:
        assert (root / "vault" / "files" / f"{uid}.md").is_file()
    if expected in PROBLEMS:
        assert len(warnings) == 1, result.stderr
        assert warnings[0].startswith(f"WARNING: named {uid}.md, not after its title. {FLAG_REL} ({expected}): ")
        assert "tropo-readable-filenames.py" in warnings[0]
        assert untitled.returncode == 0, untitled.stderr
        assert "WARNING: named" not in untitled.stderr, "an untitled mint is bare by design, not by the switch"
    else:
        assert warnings == [], result.stderr


def test_switching_off_after_a_titled_mint_renames_nothing(tmp_path):
    sys.path.insert(0, str(TOOLS / "tests"))
    try:
        from test_identity_layer_v194 import _FlagFixture
    finally:
        sys.path.remove(str(TOOLS / "tests"))
    fixture = _FlagFixture()
    try:
        root, telemetry = fixture.root, tmp_path / "telemetry"
        telemetry.mkdir()
        run = lambda *a: subprocess.run([sys.executable, TOOL_REL, *a], cwd=root, env=env(telemetry),  # noqa: E731
                                        capture_output=True, text=True, timeout=60)
        assert run("enable").returncode == 0
        first = mint(root, telemetry, title="Quarterly Budget")
        assert first.returncode == 0, first.stderr
        uid1 = first.stdout.strip()
        named = root / "vault" / "files" / f"quarterly-budget-{uid1}.md"
        assert named.is_file()
        kept = named.read_bytes()
        listing = sorted(p.name for p in (root / "vault" / "files").iterdir())

        off = run("disable")
        assert off.returncode == 0 and "keep their names" in off.stdout, off.stdout + off.stderr
        assert sorted(p.name for p in (root / "vault" / "files").iterdir()) == listing, "disable renamed"

        second = mint(root, telemetry, title="Quarterly Budget Two")
        assert second.returncode == 0, second.stderr
        uid2 = second.stdout.strip()
        assert "WARNING: named" not in second.stderr, "an owner's off is not a problem state"
        assert (root / "vault" / "files" / f"{uid2}.md").is_file()
        assert sorted(p.name for p in (root / "vault" / "files").iterdir()) == sorted(listing + [f"{uid2}.md"])
        assert named.read_bytes() == kept
        found = gp.resolve_governed_path(uid1, root, home="vault/files")
        assert found is not None and found.name == named.name
        row = next(json.loads(line) for line in (root / "vault" / "00-index.jsonl").read_text().splitlines()
                   if line.strip() and json.loads(line).get("uid") == uid1)
        assert row["path"].endswith(named.name)
    finally:
        fixture.close()


# ── 6. Argus's early review (evt 4218) and the independent read: stale reads, races, odd files ─────────────
# The switch tool never replaces a file on a stale read, takes turns with a competing switch, and a file it
# cannot read is a plain refusal, never a traceback.

def _tool_module():
    return _load("slice5_switch_tool", TOOLS / "tropo-readable-filenames.py")


def _run_with_a_change_after_the_read(studio, command: str, landed: str) -> subprocess.CompletedProcess:
    """Run the real tool with the shared parser wrapped: the parse returns what it read, then `landed` appears at the flag
    path (a competing switch, a hand edit, a newer Tropo), exactly Argus's reproduction."""
    script = (
        "import runpy, sys\n"
        "sys.path.insert(0, %r)\n"
        "from lib import governed_path as gp\n"
        "original = gp.read_readable_flag\n"
        "def wrapped(root):\n"
        "    result = original(root)\n"
        "    open(%r, 'w', encoding='utf-8').write(%r)\n"
        "    return result\n"
        "gp.read_readable_flag = wrapped\n"
        "sys.argv = [%r, %r]\n"
        "runpy.run_path(sys.argv[0], run_name='__main__')\n"
    ) % (str(studio.root / "vault" / "tools"), str(studio.flag), landed, TOOL_REL, command)
    return subprocess.run([sys.executable, "-c", script], cwd=studio.root, env=env(studio.telemetry),
                          capture_output=True, text=True, timeout=60)


FUTURE = '{"schema_version": 2, "keep": 123}'


@pytest.mark.parametrize("command", ["enable", "disable"])
@pytest.mark.parametrize("content", [None, '{"schema_version": 1, "enabled": false}', '{"schema_version": 1, "enabled": true}',
                                     '{"enabled": true, "note": "x"}', '{"enabled": false}'],
                         ids=["absent", "off", "on", "legacy-on", "legacy-off"])
def test_a_file_that_changes_after_the_read_is_never_replaced(studio, command, content):
    place(studio.root, content)
    if content is not None and json.loads(content).get("enabled") is (command == "enable") \
            and json.loads(content).get("schema_version") == 1:
        pytest.skip("already so: nothing is written, so there is nothing to protect")
    result = _run_with_a_change_after_the_read(studio, command, FUTURE)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "nothing written" in result.stderr and "while this ran" in result.stderr, result.stderr
    assert studio.flag.read_text(encoding="utf-8") == FUTURE, "the file that landed was replaced"
    assert studio.strays() == []


def test_a_file_that_appears_between_the_last_check_and_the_create_is_not_clobbered(studio):
    tool = _tool_module()
    place(studio.root, None)
    studio.flag.write_text(FUTURE, encoding="utf-8")
    assert tool._create_new(studio.flag, '{"schema_version": 1, "enabled": true}\n') is False
    assert studio.flag.read_text(encoding="utf-8") == FUTURE
    assert studio.strays() == []


def test_two_switches_at_once_take_turns_and_lose_nothing(studio):
    place(studio.root, '{"enabled": true, "note": "kept", "zeta": [1, 2]}')
    procs = [subprocess.Popen([sys.executable, TOOL_REL, "enable" if i % 2 == 0 else "disable"], cwd=studio.root,
                              env=env(studio.telemetry), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
             for i in range(8)]
    outcomes = [(p.wait(timeout=60), p.stderr.read()) for p in procs]
    assert all(code in (0, 1) for code, _ in outcomes), outcomes
    assert all("Traceback" not in err for _, err in outcomes), outcomes
    raw = _read(studio)
    assert raw["schema_version"] == 1 and isinstance(raw["enabled"], bool)
    assert raw["note"] == "kept" and raw["zeta"] == [1, 2], raw
    assert studio.strays() == []


def test_a_file_nested_too_deeply_to_read_is_malformed_not_a_traceback(studio):
    place(studio.root, "[" * 200000)
    status = studio.tool("status")
    assert status.returncode == 0 and "Traceback" not in status.stderr, status.stderr[-300:]
    assert "State: malformed" in status.stdout
    for command in ("enable", "disable"):
        refused = studio.tool(command)
        assert refused.returncode == 1 and "Traceback" not in refused.stderr, refused.stderr[-300:]
        assert "Refused, nothing written" in refused.stderr
    assert studio.flag.read_text(encoding="utf-8") == "[" * 200000


def test_status_json_is_valid_json_for_a_number_too_big_for_a_float(studio):
    place(studio.root, '{"schema_version": 1e400, "enabled": true}')
    result = studio.tool("status", "--json")
    assert result.returncode == 0, result.stderr

    def reject(token):
        raise ValueError(token)

    parsed = json.loads(result.stdout, parse_constant=reject)
    assert parsed["state"] == "future-schema" and parsed["enabled"] is False


def test_the_legacy_on_cure_says_names_were_off_until_now(studio):
    place(studio.root, LEGACY_SHIPPED)
    said = studio.tool("status").stdout
    assert "turn readable names on, as the file asks (they have not been on until now)" in said
    assert "keep readable names on" not in said
    warning = gp.readable_flag_warning(gp.read_readable_flag(studio.root))
    assert "they have not been on until now" in warning and "keep readable names on" not in warning


def test_a_non_ascii_note_is_written_back_as_it_was_written(studio):
    place(studio.root, '{"enabled": true, "note": "café — kept"}')
    assert studio.tool("enable").returncode == 0
    text = studio.flag.read_text(encoding="utf-8")
    assert "café — kept" in text and "\\u00e9" not in text


def test_a_linked_flag_that_already_says_so_is_not_an_error(studio):
    place(studio.root, None)
    real = studio.root / "real-switch.json"
    real.write_text('{"schema_version": 1, "enabled": true}\n', encoding="utf-8")
    os.symlink(real, studio.flag)
    done = studio.tool("enable")
    assert done.returncode == 0 and "already on" in done.stdout, done.stdout + done.stderr
    refused = studio.tool("disable")
    assert refused.returncode == 1 and "is a link" in refused.stderr
    assert real.read_text(encoding="utf-8") == '{"schema_version": 1, "enabled": true}\n'


def test_a_folder_that_is_not_a_studio_is_refused_and_left_alone(studio, tmp_path):
    elsewhere = tmp_path / "not-a-studio"
    elsewhere.mkdir()
    for command in ("enable", "disable"):
        result = subprocess.run(
            [sys.executable, str(TOOLS / "tropo-readable-filenames.py"), "--studio-root", str(elsewhere), command],
            cwd=tmp_path, env=env(studio.telemetry), capture_output=True, text=True, timeout=60)
        assert result.returncode == 2 and "does not look like a Studio folder" in result.stderr, result.stderr
    assert list(elsewhere.iterdir()) == [], "the tool made a folder in a folder that is not a Studio"


@pytest.mark.skipif(ROOTED, reason="root writes to a read-only file")
def test_a_read_only_flag_is_refused_not_replaced(studio):
    place(studio.root, '{"schema_version": 1, "enabled": false}\n')
    os.chmod(studio.flag, 0o444)
    result = studio.tool("enable")
    assert result.returncode == 1 and "read-only" in result.stderr, result.stderr
    assert studio.flag.read_text(encoding="utf-8") == '{"schema_version": 1, "enabled": false}\n'
    already = studio.tool("disable")
    assert already.returncode == 0 and "already off" in already.stdout


def test_a_copy_of_the_tool_without_lib_says_so_plainly(tmp_path):
    lonely = tmp_path / "vault" / "tools"
    lonely.mkdir(parents=True)
    shutil.copy2(TOOLS / "tropo-readable-filenames.py", lonely / "tropo-readable-filenames.py")
    result = subprocess.run([sys.executable, str(lonely / "tropo-readable-filenames.py"), "status"], cwd=tmp_path,
                            env=env(tmp_path / "telemetry"), capture_output=True, text=True, timeout=60)
    assert result.returncode == 2 and "Traceback" not in result.stderr, result.stderr
    assert "has no lib/ folder beside it" in result.stderr


@pytest.mark.parametrize("content", [None, '{"schema_version": 1, "enabled": false}', '{"enabled": true, "note": "x"}'],
                         ids=["absent", "off", "legacy-on"])
def test_a_file_that_changes_after_the_second_check_is_still_not_replaced(studio, content):
    """The window only the last guard closes: the file changes after the parse and its comparison, just before the
    write. For an existing file that is the compare before the replace; for an absent one, the no-clobber create."""
    tool = _tool_module()
    place(studio.root, content)
    calls = {"n": 0}
    real = tool._snapshot

    def snapshot(path):
        seen = real(path)
        calls["n"] += 1
        if calls["n"] == 2:  # the comparison right after the parse has passed: now a competing writer lands
            Path(path).write_text(FUTURE, encoding="utf-8")
        return seen

    tool._snapshot = snapshot
    try:
        code = tool.cmd_switch(studio.root, True)
    finally:
        tool._snapshot = real
    assert code == 1
    assert studio.flag.read_text(encoding="utf-8") == FUTURE
    assert studio.strays() == []


PLANTED_NO_HARD_LINKS = (
    "import errno, os, runpy, sys\n"
    "def no_link(*a, **k):\n"
    "    raise OSError(errno.ENOTSUP, 'Operation not supported (planted: a filesystem without hard links)')\n"
    "os.link = no_link\n"
    "real_fsync = os.fsync\n"
    "calls = {'n': 0}\n"
    "def flaky_fsync(fd):\n"
    "    calls['n'] += 1\n"
    "    if calls['n'] > 1:\n"
    "        raise OSError(errno.EIO, 'sync (planted)')\n"
    "    return real_fsync(fd)\n"
    "os.fsync = flaky_fsync\n"
    "sys.argv = [sys.argv[1], sys.argv[2]]\n"
    "runpy.run_path(sys.argv[0], run_name='__main__')\n"
)


@pytest.mark.parametrize("command", ["enable", "disable"])
def test_a_filesystem_without_hard_links_refuses_clearly_and_leaves_the_flag_absent(studio, command):
    """Argus, evt 4222: no live write as a fallback. A failure must leave NO file, not a half-written or created one."""
    place(studio.root, None)
    before = studio.snapshot(folder_times=False)
    result = subprocess.run([sys.executable, "-c", PLANTED_NO_HARD_LINKS, TOOL_REL, command], cwd=studio.root,
                            env=env(studio.telemetry), capture_output=True, text=True, timeout=60)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "unchanged" in result.stderr and "no hard links" in result.stderr, result.stderr
    assert "Traceback" not in result.stderr
    assert not studio.flag.exists(), "the flag was created although the tool said it changed nothing"
    assert studio.snapshot(folder_times=False) == before
    assert studio.strays() == []
