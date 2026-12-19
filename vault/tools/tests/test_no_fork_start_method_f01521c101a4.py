"""No test starts processes by fork, except where it is known safe or skipped on macOS.

Why (record f01521c101a4, 14 and 15 December 2026): on macOS a forked child that opens SQLite
crashes Python inside the system logging library ("crashed on child side of fork pre-exec",
sqlite3 openDatabase -> os_signpost). Each crash puts a "Python quit unexpectedly" dialog in
front of the person at the keyboard; Mike saw it six times in two days. A note telling agents not
to run the forking files did not hold across generations, so the rule lives here instead: a test
that copies a process with fork fails this check unless it is on the short list below.
"""
import re
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent

#: A start method of fork, in any spelling multiprocessing accepts.
FORK_CONTEXT = re.compile(r"""(get_context|set_start_method)\(\s*['"]fork['"]""")
#: A bare os.fork().
OS_FORK = re.compile(r"\bos\.fork\(\)")

#: Allowed, each with its reason. Adding a file here needs the same kind of reason.
ALLOWED = {
    # Its fake worker forks on purpose to model a helper that leaves the process group; the
    # forked child sets signals and writes heartbeat files, and never opens SQLite.
    "test_candidate_rehearsal_f1.py": OS_FORK,
    # Its one forking test skips itself on macOS (the child opens the SQLite store); it runs on
    # Linux until the spawn cure in f01521c101a4.
    "test_orient_adoption.py": FORK_CONTEXT,
}


def offenders(name, text):
    """The fork uses in one test file's text that the short list does not allow."""
    found = []
    for pattern in (FORK_CONTEXT, OS_FORK):
        for match in pattern.finditer(text):
            if ALLOWED.get(name) is pattern:
                continue
            line = text.count("\n", 0, match.start()) + 1
            found.append(f"{name}:{line}: {match.group(0)}")
    return found


class NoForkStartMethod(unittest.TestCase):
    def test_no_test_file_forks_outside_the_short_list(self):
        found = []
        for path in sorted(TESTS.glob("*.py")):
            if path.name == Path(__file__).name:
                continue
            found += offenders(path.name, path.read_text(encoding="utf-8", errors="replace"))
        self.assertEqual(found, [], "use multiprocessing.get_context('spawn'); a forked child that "
                                    "opens SQLite crashes Python on macOS (f01521c101a4)")

    def test_the_orient_exception_still_skips_on_macos(self):
        text = (TESTS / "test_orient_adoption.py").read_text(encoding="utf-8")
        start = text.index("def test_cross_process_reopens_json_and_rebuilds_source_mapping")
        body = text[start:text.index("get_context('fork')", start)]
        self.assertIn("sys.platform=='darwin'", body)
        self.assertIn("self.skipTest(", body)

    def test_control_a_fork_context_is_caught_and_spawn_is_not(self):
        # Someone switches a concurrency test back to fork to make a worker closure pickle-free.
        self.assertTrue(offenders("test_x.py", 'ctx = multiprocessing.get_context("fork")\n'))
        self.assertTrue(offenders("test_x.py", "multiprocessing.set_start_method('fork')\n"))
        self.assertTrue(offenders("test_x.py", "pid = os.fork()\n"))
        # Its sibling, the cure, is not caught.
        self.assertFalse(offenders("test_x.py", 'ctx = multiprocessing.get_context("spawn")\n'))
        # The short list allows only the kind of fork it names.
        self.assertFalse(offenders("test_candidate_rehearsal_f1.py", "pid = os.fork()\n"))
        self.assertTrue(offenders("test_candidate_rehearsal_f1.py", 'get_context("fork")\n'))


if __name__ == "__main__":
    unittest.main()
