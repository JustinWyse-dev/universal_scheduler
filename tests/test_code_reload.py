"""roundup/code_reload.py: a running app loads the newest code when its files change.

Uses small invented packages written to a temporary folder, never the app's own files.
"""
from __future__ import annotations

import importlib
import sys

import pytest

from roundup import code_reload


def _write(path, text):
    path.write_text(text, encoding="utf-8")


def _package(tmp_path, name, stamped=True):
    pkg = tmp_path / name
    pkg.mkdir()
    _write(pkg / "__init__.py",
           "from pathlib import Path\n"
           "from roundup.code_reload import code_stamp\n"
           "LOADED_STAMP = code_stamp(Path(__file__).parent, ())\n" if stamped else "")
    _write(pkg / "mod.py", "VALUE = 1\n")
    return pkg


@pytest.fixture
def forget():
    names = []
    yield names.append
    for name in names:
        for n in [n for n in sys.modules if n == name or n.startswith(name + ".")]:
            sys.modules.pop(n, None)


def test_the_stamp_changes_when_a_file_is_edited_added_or_removed(tmp_path):
    pkg = _package(tmp_path, "rb_stamp_pkg")
    first = code_reload.code_stamp(pkg, ())
    assert first == code_reload.code_stamp(pkg, ())
    _write(pkg / "mod.py", "VALUE = 22\n")
    edited = code_reload.code_stamp(pkg, ())
    assert edited != first
    _write(pkg / "new.py", "X = 1\n")
    added = code_reload.code_stamp(pkg, ())
    assert added != edited
    (pkg / "new.py").unlink()
    assert code_reload.code_stamp(pkg, ()) == edited


def test_compiled_files_and_hidden_folders_do_not_count(tmp_path):
    pkg = _package(tmp_path, "rb_cache_pkg")
    first = code_reload.code_stamp(pkg, ())
    (pkg / "__pycache__").mkdir()
    _write(pkg / "__pycache__" / "mod.py", "VALUE = 3\n")
    (pkg / ".hidden").mkdir()
    _write(pkg / ".hidden" / "mod.py", "VALUE = 4\n")
    assert code_reload.code_stamp(pkg, ()) == first


def test_changed_code_loads_fresh_and_all_at_once(tmp_path, monkeypatch, forget):
    name = "rb_reload_pkg"
    pkg = _package(tmp_path, name)
    monkeypatch.syspath_prepend(str(tmp_path))
    forget(name)
    assert importlib.import_module(f"{name}.mod").VALUE == 1
    assert code_reload.drop_stale_modules(name, pkg, ()) == code_reload.NOTHING  # nothing changed

    _write(pkg / "mod.py", "VALUE = 22\n")  # what a pull from GitHub does
    assert code_reload.drop_stale_modules(name, pkg, ()) == code_reload.MODULES
    assert name not in sys.modules and f"{name}.mod" not in sys.modules  # every module, not just one
    assert importlib.import_module(f"{name}.mod").VALUE == 22
    assert code_reload.drop_stale_modules(name, pkg, ()) == code_reload.NOTHING  # loaded fresh


def test_a_changed_main_script_asks_for_a_rerun_and_a_changed_module_does_not(tmp_path, monkeypatch, forget):
    name = "rb_main_pkg"
    pkg = tmp_path / name
    pkg.mkdir()
    main = tmp_path / "main.py"
    _write(main, "print('first')\n")
    _write(pkg / "__init__.py",
           "from pathlib import Path\n"
           "from roundup.code_reload import code_stamp\n"
           "LOADED_STAMP = code_stamp(Path(__file__).parent, (Path(__file__).parent.parent / 'main.py',))\n")
    _write(pkg / "mod.py", "VALUE = 1\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    forget(name)
    importlib.import_module(f"{name}.mod")
    assert code_reload.drop_stale_modules(name, pkg, (main,)) == code_reload.NOTHING

    _write(pkg / "mod.py", "VALUE = 22\n")
    assert code_reload.drop_stale_modules(name, pkg, (main,)) == code_reload.MODULES  # no rerun: stay on the page
    importlib.import_module(f"{name}.mod")

    _write(main, "print('second, longer')\n")
    assert code_reload.drop_stale_modules(name, pkg, (main,)) == code_reload.SCRIPT


def test_code_loaded_before_the_stamp_existed_counts_as_old(tmp_path, monkeypatch, forget):
    name = "rb_old_pkg"
    pkg = _package(tmp_path, name, stamped=False)
    monkeypatch.syspath_prepend(str(tmp_path))
    forget(name)
    importlib.import_module(f"{name}.mod")
    assert code_reload.drop_stale_modules(name, pkg, ()) == code_reload.SCRIPT  # app.py may be old too
    assert name not in sys.modules


def test_a_package_that_is_not_loaded_is_left_alone(tmp_path):
    pkg = _package(tmp_path, "rb_absent_pkg")
    assert code_reload.drop_stale_modules("rb_absent_pkg", pkg, ()) == code_reload.NOTHING


def test_roundup_records_the_code_it_loaded_including_app_py():
    import roundup
    assert roundup.LOADED_STAMP == code_reload.code_stamp()
    assert any(path.replace("\\", "/").endswith("../app.py") for path, _, _ in roundup.LOADED_STAMP)


def test_a_stamp_never_taken_or_no_longer_on_disk_is_stale():
    """code_reload.stale: for a fragment, which reruns without app.py (so drop_stale_modules never runs for it)."""
    now = code_reload.code_stamp()
    assert code_reload.stale(None)
    assert not code_reload.stale(now)
    assert code_reload.stale(now[1:])  # a file added or removed since
    assert code_reload.stale(tuple((path, size + 1, at) for path, size, at in now))  # one edited


def test_the_tv_board_reruns_the_whole_app_once_for_each_new_stamp(monkeypatch):
    """The TV board's fragment looks for new code itself (views/tv._follow_new_code): new code on disk reruns the
    whole app once, so app.py loads it. Only once it is the same at two refreshes in a row (a pull still writing
    its files is never loaded half done), and never twice for one stamp, so code that can't load can't make it
    go round."""
    from types import SimpleNamespace

    from roundup.views import tv as tv_view
    reruns: list[str] = []
    monkeypatch.setattr(tv_view, "st", SimpleNamespace(session_state={},
                                                       rerun=lambda scope="fragment": reruns.append(scope)))
    on_disk = [tv_view._LOADED]
    monkeypatch.setattr(tv_view.code_reload, "code_stamp", lambda *a, **k: on_disk[0])

    def refreshes(n: int) -> list[str]:
        for _ in range(n):
            tv_view._follow_new_code()
        return reruns

    assert refreshes(2) == []  # the code the board was loaded from
    on_disk[0] = (("views/tv.py", 1, 2),)
    assert refreshes(1) == []  # just seen: a pull may still be writing files
    assert refreshes(3) == ["app"]  # the same at the next refresh: once, the whole app, whatever the rerun brought
    for size in (3, 4, 5):  # a pull still being written: new at every refresh
        on_disk[0] = (("views/tv.py", size, 2),)
        assert refreshes(1) == ["app"]
    assert refreshes(1) == ["app", "app"]  # done: once more
    monkeypatch.setattr(tv_view, "_LOADED", None)  # a board loaded before the stamp existed counts as old
    assert refreshes(2) == ["app", "app"]  # still once for the stamp on disk
