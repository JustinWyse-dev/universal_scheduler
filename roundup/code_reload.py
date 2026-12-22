"""Load the newest code when Roundup's files change under a running app.

Streamlit notices a changed module only through a browser session that is open when the file changes:
each session watches the files for itself, and it never watches a folder whose name starts with ".".
On Streamlit Community Cloud a push to main is pulled into the running app, so if nobody has the app
open at that moment the app keeps serving the old code until someone reboots it. The same happens to
a local server started from a hidden folder such as `.claude/worktrees/...`.

`app.py` calls `drop_stale_modules()` first thing on every run. When any Roundup file (or app.py) is
not the one that was loaded, it forgets every `roundup` module, so this run imports them all fresh and
never mixes old and new code, and it clears Streamlit's caches, whose results may hold objects that the
old code built. The check costs about a millisecond: one look at each file's size and change time.

A fragment reruns on its own, without app.py, so it would keep the old code (and the old shared sample store)
for as long as its page stays open. The TV board's fragment asks `stale()` at every refresh and, when the code
on disk is newer, reruns the whole app once, so app.py loads the new code for it too.
"""
from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

PACKAGE = "roundup"
ROOT = Path(__file__).resolve().parent
MAIN_SCRIPT = ROOT.parent / "app.py"
_LOCK = threading.Lock()


def code_stamp(root: Path = ROOT, extra: tuple[Path, ...] = (MAIN_SCRIPT,)) -> tuple:
    """Every .py file under `root` (and each file in `extra`) with its size and change time.

    The stamp changes when any file is added, removed or edited, which is all a pull from GitHub does.
    """
    found = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d != "__pycache__" and not d.startswith(".")]
        for name in filenames:
            if name.endswith(".py"):
                found.append(os.path.join(dirpath, name))
    found.extend(str(p) for p in extra)
    stamp = []
    for path in found:
        try:
            info = os.stat(path)
        except OSError:  # a file removed while we looked, or an extra file that isn't there
            continue
        stamp.append((os.path.relpath(path, root), info.st_size, info.st_mtime_ns))
    return tuple(sorted(stamp))


def stale(loaded) -> bool:
    """Is the code stamped `loaded` (a LOADED_STAMP) no longer what's on disk? For a fragment, which reruns
    without app.py, so drop_stale_modules never runs for it: the TV board's (views/tv.py) asks this at every
    refresh and reruns the whole app once when it is. A stamp that was never taken counts as old."""
    return loaded is None or loaded != code_stamp()


NOTHING, MODULES, SCRIPT = "", "modules", "script"


def drop_stale_modules(package: str = PACKAGE, root: Path = ROOT,
                       extra: tuple[Path, ...] = (MAIN_SCRIPT,)) -> str:
    """Forget `package` and its modules when the files on disk differ from the loaded ones.

    The package records the stamp of the code it loaded as `LOADED_STAMP` (roundup/__init__.py).
    A package loaded before that existed has no stamp, so it counts as old. Returns NOTHING when the
    loaded code is current, MODULES when the modules were dropped (the rest of this run imports them
    fresh), and SCRIPT when app.py itself changed too (or can't be told). For SCRIPT, inside a running
    app, it starts the run again so Streamlit reads app.py fresh as well; a rerun this early opens the
    default page, which is why it happens only then. app.py ignores the result: it may be running a
    newer or older copy of this module than its own, so it relies on nothing but this function's name.
    """
    pkg = sys.modules.get(package)
    if pkg is None:
        return NOTHING
    now = code_stamp(root, extra)
    if getattr(pkg, "LOADED_STAMP", None) == now:
        return NOTHING
    with _LOCK:
        pkg = sys.modules.get(package)
        then = getattr(pkg, "LOADED_STAMP", None) if pkg is not None else now
        if then == now:
            return NOTHING  # another visitor's run reloaded it a moment ago
        for name in [n for n in sys.modules if n == package or n.startswith(package + ".")]:
            sys.modules.pop(name, None)
        _clear_streamlit_caches()
    scripts = {os.path.relpath(str(p), root) for p in extra}
    if then is None or {e for e in then if e[0] in scripts} != {e for e in now if e[0] in scripts}:
        _rerun()
        return SCRIPT
    return MODULES


def _rerun() -> None:
    """Start this run again (only inside a running app; Streamlit's rerun ends the run by raising)."""
    import streamlit as st
    from streamlit import runtime
    if runtime.exists():
        st.rerun()


def _clear_streamlit_caches() -> None:
    """Cached results and the compiled app.py may come from the old code: start them again."""
    try:
        import streamlit as st
        st.cache_data.clear()
        st.cache_resource.clear()
    except Exception:  # noqa: BLE001 - outside a running app there may be nothing to clear
        pass
    try:  # Streamlit's own copy of the compiled main script (a private part, so it may move)
        from streamlit.runtime import Runtime
        if Runtime.exists():
            cache = getattr(Runtime.instance(), "_script_cache", None)
            if cache is not None:
                cache.clear()
    except Exception:  # noqa: BLE001
        pass
