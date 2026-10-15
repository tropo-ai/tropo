"""One release-page call per gesture (Argus ruling 2664, Metis G152 1458; dev-spec f015075f4be2 AC10).

`tropo-rebuild-index.py --only <uid>` is the adapter's call site A: after it rewrites one index row it asks the release board to refresh the pages
that row can affect. `tropo-list.py` and `tropo-close-task.py` refresh their own index row by starting that very command as a CHILD process, and
then make their own call to the adapter (after the row's change event, so a page's history can show it). Each gesture therefore called the adapter
twice, and a gesture's added cost is the sum of what it adds, each piece counted once.

A caller that makes its own call starts its `--only` child with this signal set, and the child then does not make call site A's call. The caller's
single call covers the union of what both calls touched. A BARE `rebuild-index --only` (the hand-edit route and every other caller of it) does not
set the signal and still makes call site A's call.

The signal is an environment variable, and it is set ONLY on the environment passed to a child (`child_env`), never on this process: a shell that
exports it would silence the hand-edit route, which is why the name says what it means and the tests run the bare route in a clean environment.

This module imports `os` and nothing else, so the indexer can read the signal without importing the adapter or anything it imports."""
import os

#: The variable. Its value is "1" when the caller that started this process makes the one release-page call itself.
BY_CALLER_ENV = "TROPO_RELEASE_PAGES_BY_CALLER"


def child_env(env=None) -> dict:
    """A copy of `env` (default: this process's environment) for a `tropo-rebuild-index.py --only` child whose caller makes the release-page call."""
    child = dict(os.environ if env is None else env)
    child[BY_CALLER_ENV] = "1"
    return child


def by_caller(env=None) -> bool:
    """True when the process that started this one makes the release-page call itself: call site A does not."""
    return (os.environ if env is None else env).get(BY_CALLER_ENV) == "1"
