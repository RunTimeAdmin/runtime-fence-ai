import pytest


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    """No policy file or shared threshold database leaks into a test."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("FENCE_POLICY_PATH", raising=False)
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path))
