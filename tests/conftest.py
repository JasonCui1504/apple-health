import pytest

from healthdash import db
from healthdash.synth import generate


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A fresh, empty data folder and database for each test."""
    monkeypatch.setenv("HEALTHDASH_HOME", str(tmp_path / "home"))
    db.open_database()
    yield tmp_path / "home"
    db.close_database()


@pytest.fixture(scope="session")
def export_zip(tmp_path_factory):
    """A made-up 120-day Apple Health export, shared by all tests."""
    path = tmp_path_factory.mktemp("exp") / "export.zip"
    generate(path, days=120, seed=1)
    return path
