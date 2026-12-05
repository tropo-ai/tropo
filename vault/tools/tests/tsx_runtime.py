"""Is the cockpit's TypeScript runner installed here? (f0152a0e62ae)

Two orient tests drive the real cockpit with `node --import tsx` from `tropo-app/`. A fresh clone, a release capture's copy and a sealed box
have no `tropo-app/node_modules`, so that step died with ERR_MODULE_NOT_FOUND and read as a PRODUCT failure in every release capture. The
tests ask this module first and skip, naming the reason, when the runner is not there.

It answers one question and nothing else: it never installs anything and never guesses. A test that skips on it has already run every
assertion that comes before the cockpit step, and with the runner present it runs and asserts as before.
"""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Optional


def unavailable_reason(app_dir) -> Optional[str]:
    """One line saying why `node --import tsx` cannot run from `app_dir` (the tropo-app folder), or None when it can.

    `node_modules/tsx/package.json` is the thing `--import tsx` resolves, so that is what is looked for: a `node_modules` folder with
    nothing in it, which is what a half-finished install leaves, still reads as unavailable."""
    app = Path(app_dir)
    if shutil.which('node') is None:
        return 'node is not on PATH, and the cockpit step runs `node --import tsx`'
    if not (app / 'node_modules' / 'tsx' / 'package.json').is_file():
        return ('tsx is not installed (tropo-app/node_modules/tsx is absent), and the cockpit step runs `node --import tsx`; '
                'run `npm ci` in tropo-app/ to enable it')
    return None
