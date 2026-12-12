"""hermes-recursive-learner — plugin entry point.

Hermes loads a plugin by executing this file. The implementation lives in the
``recursive_learner`` package next to it, so this shim guarantees that package
is importable whether Hermes loads us as a package or as a bare file.
"""

from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

try:
    from .recursive_learner import register  # loaded as a package
except ImportError:  # loaded as a bare file (spec_from_file_location)
    from recursive_learner import register  # noqa: F401

__all__ = ["register"]
