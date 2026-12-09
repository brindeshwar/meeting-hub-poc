from meeting_common.settings import find_env_file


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
