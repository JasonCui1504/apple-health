import pytest

from healthdash.db import Store
from healthdash.synth import generate


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HEALTHDASH_HOME", str(tmp_path / "home"))
    return tmp_path / "home"


@pytest.fixture
def store(home):
    s = Store()
    yield s
    s.close()


@pytest.fixture(scope="session")
def export_zip(tmp_path_factory):
    path = tmp_path_factory.mktemp("exp") / "export.zip"
    generate(path, days=120, seed=1)
    return path
