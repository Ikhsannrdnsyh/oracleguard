"""Plugin pytest: mencatat baris kode fokus yang dieksekusi oleh tiap test (coverage per test)."""
import json
import os
import sys
import threading

import pytest

_TARGETS = {os.path.realpath(p) for p in os.environ.get("OG_TRACE_FILES", "").split(os.pathsep) if p}
_OUT = os.environ.get("OG_TRACE_OUT")
_DATA = {}
_MODULES = {}   # file -> nama modul saat dijalankan (mis. "src.iPhoto.utils.x"), untuk MUTANT_UNDER_TEST

def _trace_on(fn):
    """Pasang tracer di thread utama dan thread lain (mis. run_in_executor / thread pool)."""
    if hasattr(threading, "settrace_all_threads"):   # Python 3.12+: thread lama dan baru
        threading.settrace_all_threads(fn)
    else:
        threading.settrace(fn)                         # thread baru
        sys.settrace(fn)                               # thread utama


def _trace_off():
    if hasattr(threading, "settrace_all_threads"):
        threading.settrace_all_threads(None)
    threading.settrace(None)
    sys.settrace(None)

@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_call(item):
    lines, cache = {}, {}

    def local(frame, event, arg):
        if event == "line":
            lines.setdefault(cache[frame.f_code.co_filename], set()).add(frame.f_lineno)
        return local

    def tracer(frame, event, arg):
        fn = frame.f_code.co_filename
        if fn not in cache:
            real = os.path.realpath(fn)
            cache[fn] = real if real in _TARGETS else None
            if cache[fn]:
                _MODULES.setdefault(real, frame.f_globals.get("__name__"))
        return local if cache[fn] else None

    _trace_on(tracer)
    try:
        yield
    finally:
        _trace_off()
        merged = _DATA.setdefault(item.nodeid.split("[")[0], {})
        for f, ls in lines.items():
            merged.setdefault(f, set()).update(ls)


def pytest_sessionfinish(session):
    if _OUT:
        with open(_OUT, "w", encoding="utf-8") as fh:
            out = {k: {f: sorted(v) for f, v in d.items()} for k, d in _DATA.items()}
            out["__modules__"] = _MODULES
            json.dump(out, fh)