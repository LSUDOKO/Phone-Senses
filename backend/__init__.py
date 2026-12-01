"""Phone Senses backend: the app API and the WhatsApp bot. See backend/main.py.

The decision engine lives inside the Hermes plugin tree (plugin/kinward_core/, so the plugin keeps shipping it).
It is not a published package: when it isn't importable yet, load it here, from its place in this repository, as
the top-level package `kinward_core`. Only that package is exposed, not the rest of plugin/.
"""
import importlib.util
import sys
from pathlib import Path

if "kinward_core" not in sys.modules:
    try:
        import kinward_core  # noqa: F401  (already on the path, e.g. installed)
    except ImportError:
        _core = Path(__file__).resolve().parents[1] / "plugin" / "kinward_core"
        _spec = importlib.util.spec_from_file_location("kinward_core", _core / "__init__.py",
                                                       submodule_search_locations=[str(_core)])
        _module = importlib.util.module_from_spec(_spec)
        sys.modules["kinward_core"] = _module
        _spec.loader.exec_module(_module)
