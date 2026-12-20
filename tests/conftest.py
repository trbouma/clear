"""Opt in with CLEAR_TEST_POSTGRES=1. Never use a configured server or mint."""

import os
import subprocess
import tempfile
from contextlib import contextmanager
from dataclasses import replace
from uuid import uuid4

import psycopg
import pytest
import test_clear as contracts
from psycopg import sql


@pytest.fixture(scope="session")
def cluster():
    if os.getenv("CLEAR_TEST_POSTGRES") != "1":
        pytest.skip("set CLEAR_TEST_POSTGRES=1 for a temporary local cluster")
    # Never inherit a workstation's remote libpq routing or service settings.
    with pytest.MonkeyPatch.context() as patch:
        for key in list(os.environ):
            if key.startswith("PG"):
                patch.delenv(key)
        with isolated_cluster() as server:
            yield server


@contextmanager
def isolated_cluster():
    with tempfile.TemporaryDirectory(prefix="clearpg-", dir="/tmp") as folder:
        data = folder + "/db"
        subprocess.run(
            [
                "initdb",
                "-D",
                data,
                "--no-locale",
                "-E",
                "UTF8",
                "-A",
                "trust",
                "-U",
                "postgres",
            ],
            check=True,
        )
        control = ["pg_ctl", "-D", data, "-w"]
        subprocess.run(
            [
                *control,
                "-l",
                folder + "/log",
                "-o",
                f"-F -k {folder} -c listen_addresses='' -p 55398",
                "start",
            ],
            check=True,
        )
        try:

            def url(user, db):
                return f"postgresql://{user}@/{db}?host={folder}&port=55398"

            with psycopg.connect(url("postgres", "postgres"), autocommit=True) as admin:
                admin.execute("CREATE ROLE installer LOGIN")
                admin.execute("CREATE ROLE mint LOGIN")
                yield admin, url
        finally:
            subprocess.run([*control, "-m", "fast", "stop"], check=True)


@pytest.fixture
def target(cluster, tmp_path):
    return new_target(cluster, tmp_path)


@pytest.fixture
def restore_target(cluster, tmp_path):
    return new_target(cluster, tmp_path)


def new_target(cluster, tmp_path):
    admin, url = cluster
    name = "test_" + uuid4().hex
    admin.execute(
        sql.SQL("CREATE DATABASE {} OWNER installer").format(sql.Identifier(name))
    )
    with psycopg.connect(url("postgres", name)) as db:
        db.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
    config = replace(
        contracts.settings(tmp_path), database_path=None, postgres_url=url("mint", name)
    )
    return url("installer", name), config


@pytest.fixture(params=["fresh", "imported"])
def ready(request, target, tmp_path):
    """Run the same PostgreSQL contracts with fresh and migrated ledgers."""
    from urllib.parse import urlparse

    from clear.main import build_store
    from clear.migration import snapshot, transfer
    from clear.postgres_admin import install

    owner, config = target
    if request.param == "fresh":
        install(owner, "mint", fresh=config)
    else:
        sqlite = contracts.settings(tmp_path)
        build_store(sqlite).initialize()
        path = tmp_path / "v5-copy"
        snapshot(sqlite.database_path, path)
        install(owner, "mint")
        transfer(path, owner, database=urlparse(owner).path[1:], write=True)
    return config
