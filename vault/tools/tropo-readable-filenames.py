#!/usr/bin/env python3
"""
---
uid: f01571c11f79
name: tropo-readable-filenames
type: tool
status: active
owner: talos
domain: "See and set the Studio's readable-filenames switch: whether a new record with a title is named after it (budget-review-<id>.md) or by number only (<id>.md), why, and how to fix a switch file this version cannot read."
trigger_description: "Reach for this when the boot status, the validator or a mint warns about .tropo-studio/readable-filenames.json, or when the owner asks whether new records are named after their titles. status reads and changes nothing, and names the exact fix. enable and disable change the switch and are run only on the owner's yes, never by default; they never overwrite a file they cannot read, and existing records keep their names either way."
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-readable-filenames.py [--studio-root PATH] {status [--json] | enable | disable}"
script_path: vault/tools/tropo-readable-filenames.py
input:
  type: object
  properties:
    command: {type: string, enum: [status, enable, disable]}
    json: {type: boolean, description: "status: print the parsed state (enabled, state, path, reason, raw) as JSON"}
    studio_root: {type: string, description: "the Studio folder; default the Studio this tool sits in"}
  required: [command]
output:
  type: object
  properties:
    state: {type: string, enum: [absent, on, off, legacy-on, legacy-off, future-schema, malformed, unreadable]}
    exit_code: {type: integer, description: "0 status in every state, and enable or disable done or already so; 1 enable or disable refused (a file this version cannot read is never overwritten) or the write failed; 2 usage error"}
governance_category: write
spawnable_by:
  - all-executives
  - all-companions
created: 2026-12-17
created_by: talos-t137
governed_by: d5e1b4a3
member_of:
  - 8dd772a0
extraction_scope: ship
schema_version: 2
belt: false
---
"""
"""tropo-readable-filenames: the readable-filenames switch, seen and set (task f01566e2bc2a, slice 5).

WHY THIS EXISTS. `.tropo-studio/readable-filenames.json` decides whether a new governed record
with a title is named `<slug>-<uid>.md` or `<uid>.md`. The reader is fail-closed, and the
skeleton shipped `{"enabled": true}` with no `schema_version`, so every Studio built from it
read OFF while its file said ON, and nothing said so. This tool says what the switch is and
why, through the one parser every surface uses (`lib/governed_path.read_readable_flag`), and
sets it on the owner's word. Argus's ruling (evt 4216) is the contract.

  status   read only. The effective setting, the state, the file, the reason; for a problem
           state (legacy-on, future-schema, malformed, unreadable) the exact commands that fix
           it. Exit 0 in every state. --json prints the parsed state.
  enable   owner-directed only. Writes schema_version 1 and enabled true, merged over the
  disable  file's own keys (an unrelated key such as `note` stays, in its place; a new key goes
           last). Atomic: a temp file in the same folder, fsync, os.replace. Idempotent: when
           the file already says so, nothing is written and the line says so. A file this
           version cannot read (future-schema, malformed, unreadable) is refused, never
           overwritten: the owner moves it aside, or asks the person who set it. No --force.

The switch gates MINTING only. Records already named after their title keep their names and
still open when it goes off; nothing here renames a record.

WHEN TWO CHANGE THE SWITCH AT ONCE (Argus, evt 4218 and 4221). Where the platform has `flock` (macOS, Linux)
competing switches take turns on an exclusive lock on the `.tropo-studio` folder itself; no lock file is left
behind. On every platform the file's exact bytes are read before the parse and again after it, and once more
just before the write, and a file that changed is never replaced; an absent file is created by linking, which
fails if the name is taken. Where `flock` is NOT available (Windows) there is no lock, and one window remains:
a competing writer that lands in the instant between that last comparison and the replace is overwritten. The
same window exists on any platform for a hand edit, which takes no lock. It is a few microseconds wide.
"""
import argparse
import contextlib
import errno
import json
import math
import os
import stat
import sys
import tempfile
from pathlib import Path

try:  # not on Windows: there, competing switches are held apart by the compare-and-no-clobber guards alone
    import fcntl
except ImportError:  # pragma: no cover - a Windows copy
    fcntl = None

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

try:
    from lib import governed_path as gp  # noqa: E402
except ImportError:
    print("This copy of tropo-readable-filenames.py has no lib/ folder beside it, so it cannot read the switch. "
          "Run the copy in the Studio's own vault/tools folder.", file=sys.stderr)
    sys.exit(2)

HOME = TOOLS.parents[1]

OWNER_ONLY = ("enable and disable change how the owner's new records are named. An agent runs them only on "
              "the owner's yes, never by default; status is always safe.")


def _studio_root(given: "str | None") -> "Path | None":
    root = Path(given) if given else HOME
    return root if root.is_dir() else None


def _setting(flag: gp.FlagState) -> str:
    return "on" if flag.enabled else "off"


def _read_flag(root: Path) -> gp.FlagState:
    """The shared parser, with one guard of this tool's own: a file nested too deeply for Python's reader is a
    file this version cannot read (malformed), not a traceback. The verdict the writers act on is unchanged."""
    try:
        return gp.read_readable_flag(root)
    except RecursionError:
        return gp.FlagState(False, "malformed", str(root / gp.FLAG_PATH),
                            "The switch file is nested too deeply to read, so it reads as off and new records "
                            "are named by number only.", None)


def _json_safe(value, depth: int = 0):
    """`status --json` must be JSON: a number too big for a float (1e400) is Infinity, which JSON does not have."""
    if depth > 200:
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return repr(value)
    if isinstance(value, dict):
        return {key: _json_safe(item, depth + 1) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_safe(item, depth + 1) for item in value]
    return value


def cmd_status(root: Path, as_json: bool) -> int:
    flag = _read_flag(root)
    if as_json:
        print(json.dumps(_json_safe(flag._asdict()), indent=2, allow_nan=False))
        return 0
    print(f"Readable names: {_setting(flag)}")
    print(f"State: {flag.state}")
    print(f"File: {flag.path}")
    print(f"Why: {flag.reason}")
    cures = gp.readable_flag_cures(flag)
    if cures:
        if flag.state == "future-schema":
            print("To fix: ask the person who set it, or update Tropo. If the owner wants this version to "
                  "decide, run from the Studio folder, on the owner's yes:")
        else:
            print("To fix, run from the Studio folder, on the owner's yes:")
        width = max(len(command) for command, _ in cures)
        for command, what in cures:
            print(f"  {command.ljust(width)}   {what}")
    return 0


def _snapshot(path: Path):
    """The file's exact bytes; None when there is no file; ("error", errno) when it is there and cannot be read.
    What the parser saw is compared with this, byte for byte, before anything is written."""
    try:
        return path.read_bytes()
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as exc:
        return ("error", exc.errno)


@contextlib.contextmanager
def _switch_lock(folder: Path):
    """Competing switches (two people, two agents) take turns: an exclusive lock on the `.tropo-studio` folder
    itself, so no lock file is left behind. Where flock is not available the guards below still stop a lost update."""
    if fcntl is None:
        yield
        return
    handle = os.open(str(folder), os.O_RDONLY)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield
    finally:
        try:
            fcntl.flock(handle, fcntl.LOCK_UN)
        finally:
            os.close(handle)


def _stage(path: Path, text: str) -> str:
    """The new content in a temp file beside `path`, fsynced, with the mode `path` has (or a new file's)."""
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
    except FileNotFoundError:
        umask = os.umask(0)
        os.umask(umask)
        mode = 0o666 & ~umask
    fd, temp = tempfile.mkstemp(prefix=".readable-filenames.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temp, mode)
    except BaseException:
        _discard(temp)
        raise
    return temp


def _discard(temp: str) -> None:
    try:
        os.unlink(temp)
    except FileNotFoundError:
        pass


def _sync_folder(folder: Path) -> None:
    try:  # the rename or link itself, made durable where the platform allows a folder fsync
        handle = os.open(str(folder), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(handle)
    except OSError:
        pass
    finally:
        os.close(handle)


def _atomic_write(path: Path, text: str) -> None:
    """Replace an existing file: temp file in the same folder, fsync, os.replace; the temp never outlives a failure."""
    temp = _stage(path, text)
    try:
        os.replace(temp, path)
    except BaseException:
        _discard(temp)
        raise
    _sync_folder(path.parent)


def _create_new(path: Path, text: str) -> bool:
    """Create a file that must not exist yet, never replacing one: the content is staged whole, then linked into
    place (os.link fails if the name is taken). False when something is there now; the content is then untouched."""
    temp = _stage(path, text)
    try:
        try:
            os.link(temp, path)
        except FileExistsError:
            return False
        except OSError as exc:
            if exc.errno in (errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EXDEV, errno.EMLINK):
                # No live write as a fallback (Argus, evt 4222): it would show a partly written file, and a failure
                # after the create would leave a file behind that this tool then reports as unchanged.
                raise OSError(exc.errno, "this folder's filesystem cannot create the switch file in one safe step "
                                         "(it has no hard links), so nothing was written; ask whoever looks after "
                                         "this machine, or create the file by hand") from exc
            raise
    finally:
        _discard(temp)
    _sync_folder(path.parent)
    return True


def cmd_switch(root: Path, want: bool) -> int:
    word = "on" if want else "off"
    shown = gp.FLAG_PATH
    if not (root / "vault").is_dir() and not (root / ".tropo-studio").is_dir():
        print(f"Refused, nothing written: {root} does not look like a Studio folder (no vault/ and no .tropo-studio/). "
              f"Run this from the Studio folder, or point --studio-root at it.", file=sys.stderr)
        return 2
    folder = root / ".tropo-studio"
    path = root / gp.FLAG_PATH
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"Failed, {shown} is unchanged: {exc}", file=sys.stderr)
        return 1
    with _switch_lock(folder):
        # What the parser saw is what is compared, byte for byte, before anything is written: the bytes are read
        # before the parse and again after it, and once more just before the write. A file that changed in between
        # (another switch, a hand edit, a newer Tropo) is never replaced on a stale read.
        first = _snapshot(path)
        flag = _read_flag(root)
        if _snapshot(path) != first:
            print(f"Refused, nothing written: {shown} changed while this ran; run it again.", file=sys.stderr)
            return 1
        if flag.state in gp.FLAG_REFUSED_STATES:
            print(f"Refused, nothing written: {flag.reason} Move it aside yourself "
                  f"(mv -n {shown} {shown}.aside) and run this again, or ask the person who set it.",
                  file=sys.stderr)
            return 1
        if flag.state == "absent":
            new = {"schema_version": 1, "enabled": want}
        else:
            new = dict(flag.raw)  # the file's own keys, in their order; a key added below goes last
            changed = False
            if "schema_version" not in new:  # legacy-on, legacy-off: the one form this version knows
                new["schema_version"] = 1
                changed = True
            if new.get("enabled") is not want:
                new["enabled"] = want
                changed = True
            if not changed:
                print(f"Readable names are already {word} ({shown}); nothing changed, nothing written.")
                return 0
            if path.is_symlink():
                print(f"Refused, nothing written: {shown} is a link; change the file it points to yourself, or "
                      f"replace the link with a file and run this again.", file=sys.stderr)
                return 1
            if not os.access(path, os.W_OK):
                print(f"Refused, nothing written: {shown} is read-only. Whoever made it read-only meant it; "
                      f"make it writable yourself, or ask them, and run this again.", file=sys.stderr)
                return 1
        text = json.dumps(new, indent=2, ensure_ascii=False) + "\n"
        try:
            if flag.state == "absent":
                if not _create_new(path, text):
                    print(f"Refused, nothing written: {shown} appeared while this ran; run it again.", file=sys.stderr)
                    return 1
            else:
                if _snapshot(path) != first:
                    print(f"Refused, nothing written: {shown} changed while this ran; run it again.", file=sys.stderr)
                    return 1
                _atomic_write(path, text)
        except OSError as exc:
            print(f"Failed, {shown} is unchanged: {exc}", file=sys.stderr)
            return 1
    if flag.state == "absent":
        did = f"wrote {shown}"
    elif flag.state == "legacy-on" and want:
        did = (f"added schema_version 1 to {shown}, which asked for readable names but had not been in effect "
               f"until now; your other settings in it are kept")
    elif flag.state == "legacy-off" and not want:
        did = f"added schema_version 1 to {shown}, which already said off; your other settings in it are kept"
    else:
        did = f"set enabled to {json.dumps(want)} in {shown}" + (
            " and added schema_version 1" if "schema_version" not in flag.raw else "") + \
            "; your other settings in it are kept"
    after = ("new records with a title are named after it" if want else
             "new records are named by number only; records already named after their title keep their names")
    print(f"Readable names are now {word}: {did}. From now on {after}.")
    return 0


def main(argv=None) -> int:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--studio-root", metavar="PATH", default=argparse.SUPPRESS,
                        help="the Studio folder (default: the Studio this tool sits in)")
    parser = argparse.ArgumentParser(
        prog="tropo-readable-filenames.py", parents=[common],
        description="See and set whether a new record with a title is named after it "
                    "(budget-review-<id>.md) or by number only (<id>.md).",
        epilog=OWNER_ONLY)
    commands = parser.add_subparsers(dest="command", metavar="{status,enable,disable}")
    status = commands.add_parser("status", parents=[common], help="say what the switch is and why (changes nothing)")
    status.add_argument("--json", action="store_true", help="print the parsed state as JSON")
    commands.add_parser("enable", parents=[common], epilog=OWNER_ONLY,
                        help="turn readable names on (only on the owner's yes)")
    commands.add_parser("disable", parents=[common], epilog=OWNER_ONLY,
                        help="turn readable names off (only on the owner's yes)")
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help(sys.stderr)
        return 2
    root = _studio_root(getattr(args, "studio_root", None))
    if root is None:
        print(f"Not a folder: {args.studio_root}", file=sys.stderr)
        return 2
    if args.command == "status":
        return cmd_status(root, args.json)
    return cmd_switch(root, args.command == "enable")


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        sys.exit(main())
