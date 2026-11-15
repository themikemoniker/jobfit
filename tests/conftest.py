"""Pytest bootstrap.

On macOS with Homebrew, WeasyPrint needs Pango/GLib dylibs that live outside
the default dyld search path. The env var only takes effect at process start,
so when it is missing we re-exec pytest once with it set (recursion-guarded
by the env var itself).
"""

import os
import sys

if sys.platform == "darwin" and "DYLD_FALLBACK_LIBRARY_PATH" not in os.environ:
    libdir = os.path.join(os.environ.get("HOMEBREW_PREFIX", "/opt/homebrew"), "lib")
    if os.path.isdir(libdir):
        os.environ["DYLD_FALLBACK_LIBRARY_PATH"] = libdir
        os.execv(sys.executable, [sys.executable, "-m", "pytest", *sys.argv[1:]])
