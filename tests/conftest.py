import pytest

from bulgu.index import db


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    # Testler gerçek %LOCALAPPDATA%\Bulgu klasörüne asla dokunmasın.
    monkeypatch.setenv("BULGU_HOME", str(tmp_path / "home"))
