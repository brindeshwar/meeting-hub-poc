from meeting_common.settings import find_env_file, load_env_file


def test_finds_env_in_a_parent_folder(tmp_path):
    (tmp_path / ".env").write_text("X=1\n")
    nested = tmp_path / "services" / "hub"
    nested.mkdir(parents=True)
    assert find_env_file(nested) == tmp_path / ".env"


def test_nearest_env_wins(tmp_path):
    (tmp_path / ".env").write_text("X=1\n")
    nested = tmp_path / "svc"
    nested.mkdir()
    (nested / ".env").write_text("X=2\n")
    assert find_env_file(nested) == nested / ".env"


def test_none_when_missing(tmp_path):
    assert find_env_file(tmp_path, name=".env-that-does-not-exist") is None


def test_load_env_file_keeps_existing_values(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("MH_TEST_A=from-file\nMH_TEST_B=from-file\n")
    monkeypatch.setenv("MH_TEST_A", "from-shell")
    monkeypatch.delenv("MH_TEST_B", raising=False)
    assert load_env_file(tmp_path) == tmp_path / ".env"
    import os

    assert os.environ["MH_TEST_A"] == "from-shell"
    assert os.environ["MH_TEST_B"] == "from-file"
    monkeypatch.delenv("MH_TEST_B")
