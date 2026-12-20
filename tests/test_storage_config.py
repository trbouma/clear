"""Storage selection must be explicit and must never echo credentials."""

import sys
from pathlib import Path

import pytest

from clear import cli
from clear.config import Settings


@pytest.fixture
def environment(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CLEAR_MASTER_SECRET", "x" * 32)
    monkeypatch.setenv("CLEAR_OPERATOR_TOKEN", "t" * 32)
    for key in ("CLEAR_STORAGE", "CLEAR_DATABASE", "CLEAR_POSTGRES_URL"):
        monkeypatch.delenv(key, raising=False)
    return monkeypatch


def test_storage_selection(environment):
    assert Settings.from_env().database_path == Path("data/clear.sqlite3")
    environment.setenv("CLEAR_POSTGRES_URL", "postgresql://mint:hidden@localhost/clear")
    with pytest.raises(ValueError):
        Settings.from_env()
    environment.setenv("CLEAR_STORAGE", "postgresql")
    config = Settings.from_env()
    assert config.database_path is None and "hidden" not in repr(config)
    environment.setattr(sys, "argv", ["clear", "--database", "local.sqlite"])
    with pytest.raises(ValueError, match="only valid"):
        cli.main()
    environment.setenv("CLEAR_DATABASE", "other.sqlite")
    with pytest.raises(ValueError):
        Settings.from_env()


@pytest.mark.parametrize(
    "backend,url",
    [
        ("postgresql", ""),
        ("pg", ""),
        ("postgresql", "postgresql://mint:hidden@localhost"),
        ("postgresql", "postgresql://mint:hidden@localhost/db?bad=1"),
    ],
)
def test_invalid_storage(environment, backend, url):
    environment.setenv("CLEAR_STORAGE", backend)
    environment.setenv("CLEAR_POSTGRES_URL", url)
    with pytest.raises(ValueError) as err:
        Settings.from_env()
    assert "hidden" not in str(err.value)
