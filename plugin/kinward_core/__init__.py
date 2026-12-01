"""The decision engine behind Phone Senses: scam checks, Kin Verify, Pause rules.

Pure functions and data, standard library only, relative imports only. The same package is loaded as
``phone_senses.kinward_core`` inside the Hermes plugin and as ``kinward_core`` by the backend and tests
(``backend/__init__.py`` loads it from this folder). Nothing here does I/O except reading its own template files.

User-facing text lives in ``templates/<lang>.json`` (English and Hindi); modules return stable codes
and ``say()`` turns a code into a sentence in the user's language.
"""
from __future__ import annotations

import functools
import json
from pathlib import Path

LANGS = ("en", "hi")
TEMPLATES = Path(__file__).with_name("templates")


@functools.cache
def templates(lang: str) -> dict[str, str]:
    return json.loads((TEMPLATES / f"{lang}.json").read_text(encoding="utf-8"))


def say(key: str, lang: str = "en", **values: object) -> str:
    """The sentence for ``key`` in ``lang`` (English when the language is unknown)."""
    return templates(lang if lang in LANGS else "en")[key].format(**values)
