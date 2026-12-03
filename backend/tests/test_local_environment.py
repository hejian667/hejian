from fastapi.testclient import TestClient

from backend.app import config, main


def test_windows_dotenv_paths_use_project_root(tmp_path, monkeypatch):
    project = tmp_path / "project"
    working_dir = tmp_path / "elsewhere"
    project.mkdir()
    working_dir.mkdir()
    (project / "yield.csv").touch()
    env_file = project / ".env.local"
    env_file.write_text(
        "AGRI_RUNTIME_DIR=本地数据\n"
        "AGRI_MODEL_CSV=yield.csv\n"
        "AGRI_MQTT_CA_FILE=certs/ca.crt\n",
        encoding="utf-8-sig",
    )
    monkeypatch.chdir(working_dir)
    monkeypatch.setattr(config, "ROOT", project)

    settings = config.Settings(_env_file=env_file, frontend_dir=working_dir)

    assert settings.runtime_dir == project / "本地数据"
    assert settings.model_csv == project / "yield.csv"
    assert settings.mqtt_ca_file == str(project / "certs" / "ca.crt")
    assert settings.frontend_dir == working_dir


def test_served_frontend_only_long_caches_versioned_assets(tmp_path, monkeypatch):
    settings = config.Settings(_env_file=None, frontend_dir=tmp_path)
    monkeypatch.setattr(main, "Settings", lambda: settings)
    (tmp_path / "index.html").write_text("<!doctype html>", encoding="utf-8")
    assets = tmp_path / "assets"
    assets.mkdir()
    hashed_asset = "bundle-Df3S4_8Z.js"
    (assets / hashed_asset).write_text("export {}", encoding="utf-8")
    (assets / "unversioned.js").write_text("export {}", encoding="utf-8")

    client = TestClient(main.create_app())

    assert client.get("/").headers["Cache-Control"] == "no-cache"
    response = client.get(f"/assets/{hashed_asset}")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "public, max-age=31536000, immutable"
    assert client.get(f"/assets/{hashed_asset}", headers={"If-None-Match": response.headers["ETag"]}).status_code == 304
    assert "immutable" not in client.get("/assets/unversioned.js").headers.get("Cache-Control", "")
    assert client.get("/assets/missing-Df3S4_8Z.js").status_code == 404
