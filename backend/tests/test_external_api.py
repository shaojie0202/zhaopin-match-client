"""对外交付接口测试 —— 数据备份 + 上手引导

这两个接口是给外部使用者用的，契约不能随便改。
"""
import io
import os
import sys
import tempfile
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """隔离数据目录 + 启动完整的 FastAPI 应用

    隔离方式：不重载任何模块（重载会破坏其他模块持有的 get_db 引用），
    而是把 engine 的 SQLite 文件路径直接改到临时目录，并重建 SessionLocal。
    这样所有 API 路由（它们 import 时就绑定了 get_db）都会走新库。
    """
    monkeypatch.setenv("LOCALAI_APP_DIR", str(tmp_path))
    import importlib
    import app.core.config as config
    importlib.reload(config)

    import app.core.database as database
    import app.main as main
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    test_db = tmp_path / "data" / "recruit.db"
    test_db.parent.mkdir(parents=True, exist_ok=True)

    old_engine = database.engine
    old_session_factory = database.SessionLocal

    database.engine = create_engine(
        f"sqlite:///{test_db}",
        connect_args={"check_same_thread": False},
        echo=False,
    )
    database.SessionLocal = sessionmaker(
        autocommit=False, autoflush=False, bind=database.engine
    )
    # get_db 内部用的是模块全局 SessionLocal，改属性即对所有路由生效，
    # 不需要动各模块 import 时绑定的 get_db 引用。

    from fastapi.testclient import TestClient
    with TestClient(main.app) as c:
        yield c

    # 还原，避免影响后续测试
    database.engine = old_engine
    database.SessionLocal = old_session_factory


class TestBackupApi:
    def test_stats_returns_wrapped_response(self, client):
        r = client.get("/api/v1/backup/stats")
        assert r.status_code == 200
        body = r.json()
        # 统一响应包装：code/message/data/timestamp
        assert body["code"] == 200
        assert body["message"] == "success"
        assert "data_dir" in body["data"]
        assert "total_size_human" in body["data"]

    def test_pack_returns_zip(self, client):
        r = client.get("/api/v1/backup/pack")
        assert r.status_code == 200
        assert r.headers["content-type"] == "application/zip"
        assert "attachment" in r.headers.get("content-disposition", "")
        assert r.content[:2] == b"PK"
        with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
            assert zf.testzip() is None

    def test_restore_rejects_non_zip(self, client):
        r = client.post(
            "/api/v1/backup/restore",
            files={"file": ("evil.zip", b"not a zip", "application/zip")},
        )
        assert r.status_code == 400

    def test_restore_rejects_non_zip_extension(self, client):
        r = client.post(
            "/api/v1/backup/restore",
            files={"file": ("evil.txt", b"PKxxxx", "text/plain")},
        )
        assert r.status_code == 400

    def test_restore_roundtrip(self, client):
        # 先备份，再恢复
        pack = client.get("/api/v1/backup/pack").content
        r = client.post(
            "/api/v1/backup/restore",
            files={"file": ("backup.zip", pack, "application/zip")},
        )
        assert r.status_code == 200
        assert r.json()["code"] == 200

    def test_purge_requires_confirm(self, client):
        r = client.post("/api/v1/backup/purge", json={"confirm": False})
        assert r.status_code == 400

    def test_purge_with_confirm(self, client):
        r = client.post("/api/v1/backup/purge", json={"confirm": True})
        assert r.status_code == 200
        assert r.json()["code"] == 200


class TestOnboardingApi:
    def test_status_on_empty_db(self, client):
        r = client.get("/api/v1/onboarding/status")
        assert r.status_code == 200
        d = r.json()["data"]
        assert d["resume_count"] == 0
        assert d["jd_count"] == 0
        assert d["is_fresh"] is True
        assert d["next_step"]["key"] == "position"

    def test_steps_have_required_fields(self, client):
        d = client.get("/api/v1/onboarding/status").json()["data"]
        for s in d["steps"]:
            assert s["key"]
            assert s["title"]
            assert s["desc"]
            assert s["path"].startswith("/")
            assert "done" in s

    def test_next_step_points_to_existing_route(self, client):
        d = client.get("/api/v1/onboarding/status").json()["data"]
        paths = {s["path"] for s in d["steps"]}
        assert d["next_step"]["path"] in paths

    def test_model_tip_present_when_model_unavailable(self, client, monkeypatch):
        from app.services.llm_service import llm_service
        monkeypatch.setattr(llm_service, "is_available", lambda: False)
        d = client.get("/api/v1/onboarding/status").json()["data"]
        assert d["model_ready"] is False
        assert d["model_tip"] is not None
        assert "不用装模型也能用" in d["model_tip"]["headline"]

    def test_is_fresh_false_when_data_exists(self, client):
        import app.core.database as database
        from app.models.resume import Resume
        db = database.SessionLocal()
        try:
            db.add(Resume(name="测试", file_name="a.pdf", file_path="/tmp/a.pdf"))
            db.commit()
        finally:
            db.close()
        d = client.get("/api/v1/onboarding/status").json()["data"]
        assert d["resume_count"] == 1
        assert d["is_fresh"] is False
