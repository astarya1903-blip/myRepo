import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from novaops import db  # noqa: E402


@pytest.fixture
def conn():
    """A fresh in-memory NovaOps database seeded from the shipped SQL."""
    c = db.connect(":memory:")
    db.reseed(c)
    yield c
    c.close()
