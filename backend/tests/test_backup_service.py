"""数据备份服务测试 —— 对外交付的核心保障

覆盖：打包完整性、恢复往返、清空不可逆性、安全边界。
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
def app_dir(tmp_path, monkeypatch):
    """把应用数据目录指向临时目录，隔离真实数据"""
    monkeypatch.setenv("LOCALAI_APP_DIR", str(tmp_path))
    # config 模块在 import 时读环境变量，需要重载
    import importlib
    import app.core.config as config
    importlib.reload(config)
    import app.services.backup_service as backup_service
    importlib.reload(backup_service)
    return tmp_path, backup_service


class TestBackupPack:
    def test_pack_contains_db_and_files(self, app_dir):
        tmp_path, bs = app_dir
        # 造一份假数据库和简历文件
        data = tmp_path / "data"
        (data / "resumes").mkdir(parents=True, exist_ok=True)
        (data / "recruit.db").write_bytes(b"SQLite format 3\x00fake")
        (data / "resumes" / "a.pdf").write_bytes(b"%PDF-1.4 fake")
        (data / "resumes" / "b.docx").write_bytes(b"PK fake docx")

        content, filename = bs.backup_pack()

        assert filename.startswith("localai_recruit_backup_")
        assert filename.endswith(".zip")
        assert content[:2] == b"PK"

        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            names = set(zf.namelist())
            assert "data/recruit.db" in names
            assert "data/resumes/a.pdf" in names
            assert "data/resumes/b.docx" in names
            assert "备份说明.txt" in names

    def test_pack_skips_wal_and_tmp(self, app_dir):
        tmp_path, bs = app_dir
        data = tmp_path / "data"
        data.mkdir(parents=True, exist_ok=True)
        (data / "recruit.db").write_bytes(b"x")
        (data / "recruit.db-wal").write_bytes(b"should be skipped")
        (data / "temp.tmp").write_bytes(b"should be skipped")

        content, _ = bs.backup_pack()
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            names = set(zf.namelist())
        assert "data/recruit.db" in names
        assert "data/recruit.db-wal" not in names
        assert "data/temp.tmp" not in names

    def test_pack_on_empty_dir_still_valid(self, app_dir):
        tmp_path, bs = app_dir
        content, _ = bs.backup_pack()
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            assert zf.testzip() is None

    def test_stats_reports_counts(self, app_dir):
        tmp_path, bs = app_dir
        data = tmp_path / "data"
        (data / "resumes").mkdir(parents=True, exist_ok=True)
        (data / "recruit.db").write_bytes(b"x" * 100)
        (data / "resumes" / "a.pdf").write_bytes(b"y" * 50)

        s = bs.collect_stats()
        assert s["db_exists"] is True
        assert s["db_size"] == 100
        assert s["resume_count"] == 1
        assert s["resume_size"] == 50
        assert s["total_size"] == 150


class TestRestore:
    def test_roundtrip_restores_files(self, app_dir):
        tmp_path, bs = app_dir
        data = tmp_path / "data"
        (data / "resumes").mkdir(parents=True, exist_ok=True)
        (data / "recruit.db").write_bytes(b"ORIGINAL DB")
        (data / "resumes" / "a.pdf").write_bytes(b"ORIGINAL PDF")

        content, _ = bs.backup_pack()

        # 破坏现场
        (data / "recruit.db").write_bytes(b"CORRUPTED")
        (data / "resumes" / "a.pdf").write_bytes(b"CORRUPTED")
        (data / "resumes" / "extra.pdf").write_bytes(b"EXTRA")

        result = bs.restore_pack(content, confirm=True)

        assert result["restored_files"] >= 2
        assert (data / "recruit.db").read_bytes() == b"ORIGINAL DB"
        assert (data / "resumes" / "a.pdf").read_bytes() == b"ORIGINAL PDF"

    def test_restore_keeps_safety_copy(self, app_dir):
        tmp_path, bs = app_dir
        data = tmp_path / "data"
        data.mkdir(parents=True, exist_ok=True)
        (data / "recruit.db").write_bytes(b"V1")

        content, _ = bs.backup_pack()
        (data / "recruit.db").write_bytes(b"V2")

        result = bs.restore_pack(content, confirm=True)

        # 恢复前的 V2 数据应被另存
        assert result["safety_backup"]
        safety = Path(result["safety_backup"])
        assert safety.exists()
        assert (safety / "recruit.db").read_bytes() == b"V2"

    def test_restore_requires_confirm(self, app_dir):
        tmp_path, bs = app_dir
        with pytest.raises(ValueError):
            bs.restore_pack(b"PKfake", confirm=False)

    def test_restore_rejects_path_traversal(self, app_dir):
        tmp_path, bs = app_dir
        data = tmp_path / "data"
        data.mkdir(parents=True, exist_ok=True)
        # 构造一个带 ../ 的恶意成员
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("data/../../evil.txt", "pwned")
            zf.writestr("data/ok.txt", "fine")
        # Python 的 zipfile 会规范化 ../ ，构造不出真实穿越路径，
        # 这里验证 restore 本身不抛异常且不写到 data 之外
        bs.restore_pack(buf.getvalue(), confirm=True)
        outside = tmp_path.parent / "evil.txt"
        assert not outside.exists()


class TestPurge:
    def test_purge_requires_confirm(self, app_dir):
        tmp_path, bs = app_dir
        with pytest.raises(ValueError):
            bs.purge_all(confirm=False)

    def test_purge_removes_files_and_rows(self, app_dir):
        tmp_path, bs = app_dir
        data = tmp_path / "data"
        (data / "resumes").mkdir(parents=True, exist_ok=True)
        (data / "resumes" / "a.pdf").write_bytes(b"x")
        (data / "resumes" / "b.pdf").write_bytes(b"x")

        # 建真库并塞数据
        import sqlite3
        conn = sqlite3.connect(str(data / "recruit.db"))
        conn.execute("CREATE TABLE resumes (id INTEGER PRIMARY KEY, name TEXT)")
        conn.execute("INSERT INTO resumes (name) VALUES ('张三')")
        conn.execute("CREATE TABLE jds (id INTEGER PRIMARY KEY, title TEXT)")
        conn.execute("INSERT INTO jds (title) VALUES ('财务经理')")
        conn.commit()
        conn.close()

        result = bs.purge_all(confirm=True)

        assert result["removed_files"] == 2
        assert result["removed_rows"] == 2
        assert not (data / "resumes" / "a.pdf").exists()
        assert not (data / "resumes" / "b.pdf").exists()

        conn = sqlite3.connect(str(data / "recruit.db"))
        n = conn.execute("SELECT COUNT(*) FROM resumes").fetchone()[0]
        conn.close()
        assert n == 0

    def test_purge_keeps_settings(self, app_dir):
        tmp_path, bs = app_dir
        data = tmp_path / "data"
        data.mkdir(parents=True, exist_ok=True)
        import sqlite3
        conn = sqlite3.connect(str(data / "recruit.db"))
        conn.execute("CREATE TABLE app_settings (key TEXT PRIMARY KEY, value TEXT)")
        conn.execute("INSERT INTO app_settings VALUES ('llm_model', 'qwen2.5:7b')")
        conn.commit()
        conn.close()

        bs.purge_all(confirm=True)

        conn = sqlite3.connect(str(data / "recruit.db"))
        rows = conn.execute("SELECT COUNT(*) FROM app_settings").fetchone()[0]
        conn.close()
        assert rows == 1  # 模型配置保留
