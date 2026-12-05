"""The purge log's timestamps are real UTC, not local time wearing a Z.

Found by the vault-janitor report passes 056-065 and carried ten times: the cutoff in
tropo-recycle-purge.py reads the UTC clock, but the line it appends to recycle/purge.log
formatted the naive local clock with a literal Z, so the log said 03:43Z when UTC was 07:43Z.

The control is the timezone, not a mock. The tool runs as a subprocess against a throwaway
git vault with TZ set to Pacific/Kiritimati (UTC+14, the furthest-ahead zone). A local-time
stamp lands about 14 hours from UTC; a UTC stamp lands within seconds. Remove the fix and
this test fails by 14 hours; keep it and the stamp is within the tolerance.
"""
import datetime as dt
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

VAULT_ROOT = Path(__file__).resolve().parents[3]
TOOL = VAULT_ROOT / "vault" / "tools" / "tropo-recycle-purge.py"
TOLERANCE_SECONDS = 300


def _git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True)


class PurgeLogClock(unittest.TestCase):
    def test_purge_log_stamp_is_utc_when_local_zone_is_far_from_utc(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _git(root, "init", "-q")
            _git(root, "config", "user.email", "test@example.invalid")
            _git(root, "config", "user.name", "purge-clock-test")
            old = root / "recycle" / "agent-deletions" / "2000-01-01"
            old.mkdir(parents=True)
            (old / "old-item.md").write_text("an item deleted long ago\n", encoding="utf-8")
            _git(root, "add", "-A")
            _git(root, "commit", "-q", "-m", "fixture: an old recycle item, git-backed")

            env = dict(os.environ, TZ="Pacific/Kiritimati")
            run = subprocess.run(
                [sys.executable, str(TOOL), "--apply", "--vault-root", str(root)],
                capture_output=True, text=True, env=env, cwd=str(root),
            )
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)

            log = (root / "recycle" / "purge.log").read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(log), 1, "the fixture purges one folder, so one log line: %r" % log)
            stamp = log[0].split(" ", 1)[0]
            logged = dt.datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
            skew = abs((dt.datetime.now(dt.timezone.utc) - logged).total_seconds())
            self.assertLess(
                skew, TOLERANCE_SECONDS,
                "purge.log stamp %s is %.0f s from real UTC; a local clock labelled Z in a UTC+14 zone "
                "would be about 50400 s out" % (stamp, skew),
            )


if __name__ == "__main__":
    unittest.main()
