"""Shared app and account setup for API tests that exercise authenticated routes."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Callable

from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.database import open_database
from backend.app.main import initialize_admin

TEST_ADMIN_EMAIL = "ci-admin@example.test"
TEST_ADMIN_PASSWORD = "ci-admin-passphrase"


def make_test_settings(tmp_path: Path, **overrides) -> Settings:
    values = {
        "_env_file": None,
        "runtime_dir": tmp_path,
        "frontend_dir": tmp_path / "frontend",
        "database_url": "",
        "model_csv": None,
        "admin_email": TEST_ADMIN_EMAIL,
        "admin_password": TEST_ADMIN_PASSWORD,
        "cookie_secure": False,
    }
    values.update(overrides)
    return Settings(**values)


def app_test_lifespan(
    settings: Settings,
    *,
    setup: Callable | None = None,
    cleanup: Callable | None = None,
):
    @asynccontextmanager
    async def lifespan(app):
        engine, factory = open_database(settings)
        app.state.db = factory
        app.state.settings = settings
        initialize_admin(factory, settings)
        if setup is not None:
            setup(app, factory)
        try:
            yield
        finally:
            try:
                if cleanup is not None:
                    cleanup(app, factory)
            finally:
                engine.dispose()

    return lifespan


def login_test_admin(client: TestClient, settings: Settings | None = None) -> None:
    email = settings.admin_email if settings is not None else TEST_ADMIN_EMAIL
    password = (
        settings.admin_password.get_secret_value()
        if settings is not None
        else TEST_ADMIN_PASSWORD
    )
    response = client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
