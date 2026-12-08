"""数据备份服务 —— 对外交付的核心能力。

HR 敢不敢把候选人简历放进来，取决于两件事：
1. 数据能不能完整带走（换电脑、离职交接、被要求整改时能自证清白）
2. 数据能不能彻底删掉（不再使用时能真正销毁）

本模块提供三个能力：
- backup_pack()  : 打包整个数据目录（数据库 + 简历原文件 + 配置）为一个 zip
- restore_pack() : 从 zip 恢复数据
- purge_all()    : 清空全部业务数据（不可逆，需显式确认）

设计约束：
- 只用标准库，不引入新依赖（对外交付版要尽量小）
- 备份包不含任何密钥文件的明文拷贝之外的敏感内容；配置里的密钥按原样备份（属使用者自己的数据）
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from app.core.config import APP_DIR, DB_PATH, UPLOAD_DIR


# 备份时跳过的运行时产物（可再生，占空间，无价值）
_BACKUP_SKIP_NAMES = {
    "recruit.db-wal", "recruit.db-shm", "recruit.db-journal",
}
_BACKUP_SKIP_SUFFIX = {".tmp", ".lock", ".pyc"}


def _should_skip(name: str) -> bool:
    if name in _BACKUP_SKIP_NAMES:
        return True
    return Path(name).suffix.lower() in _BACKUP_SKIP_SUFFIX


def _human_size(num: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if num < 1024:
            return f"{num:.1f}{unit}"
        num /= 1024
    return f"{num:.1f}TB"


def data_dir() -> Path:
    """数据根目录（数据库与简历文件所在处）"""
    return APP_DIR / "data"


def collect_stats() -> dict:
    """数据概况——用于界面上告诉 HR「你这儿存了什么」"""
    stats: dict = {
        "data_dir": str(data_dir()),
        "db_exists": DB_PATH.exists(),
        "db_size": DB_PATH.stat().st_size if DB_PATH.exists() else 0,
        "resume_dir": str(UPLOAD_DIR),
        "resume_count": 0,
        "resume_size": 0,
    }
    if UPLOAD_DIR.exists():
        files = [f for f in UPLOAD_DIR.rglob("*") if f.is_file()]
        stats["resume_count"] = len(files)
        stats["resume_size"] = sum(f.stat().st_size for f in files)
    stats["total_size"] = stats["db_size"] + stats["resume_size"]
    stats["total_size_human"] = _human_size(stats["total_size"])
    return stats


def _checkpoint_db(db_path: Path) -> None:
    """把 WAL 模式下的数据刷进主库文件，确保备份包含最新数据。"""
    if not db_path.exists():
        return
    try:
        conn = sqlite3.connect(str(db_path))
        conn.execute("PRAGMA wal_checkpoint(FULL)")
        conn.close()
    except Exception:
        # 备份不该因为 checkpoint 失败而整体失败
        pass


def backup_pack() -> tuple[bytes, str]:
    """把整个数据目录打包成 zip。

    返回 (zip 字节流, 建议文件名)
    """
    _checkpoint_db(DB_PATH)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"localai_recruit_backup_{stamp}.zip"

    buf = tempfile.SpooledTemporaryFile(max_size=64 * 1024 * 1024)
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        base = data_dir()
        count = 0
        if base.exists():
            for path in base.rglob("*"):
                if not path.is_file():
                    continue
                rel = path.relative_to(base)
                if _should_skip(path.name) or any(_should_skip(p) for p in rel.parts):
                    continue
                zf.write(path, str(Path("data") / rel))
                count += 1

        # 附带一份说明，便于日后换机时知道这个包是什么
        manifest = (
            f"本地AI招聘助手 数据备份\n"
            f"生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"产品版本: 2.11.6\n"
            f"文件数量: {count}\n\n"
            f"恢复方法: 将本压缩包放回软件安装目录的 data 文件夹内，"
            f"解压覆盖后重新启动软件即可。\n"
            f"注意: 覆盖前请先备份当前 data 目录。\n"
        )
        zf.writestr("备份说明.txt", manifest)

    buf.seek(0)
    return buf.read(), filename


def restore_pack(zip_bytes: bytes, confirm: bool = False) -> dict:
    """从备份 zip 恢复数据。

    会先备份当前数据到 data/_restore_safety_<时间戳>/ 再覆盖，
    避免恢复失败导致数据丢失。
    """
    if not confirm:
        raise ValueError("恢复需要显式确认（confirm=True）")

    base = data_dir()
    base.mkdir(parents=True, exist_ok=True)

    # 安全网：先把现有数据挪一份
    safety = None
    if any(base.iterdir()):
        safety = base / f"_restore_safety_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        safety.mkdir(parents=True, exist_ok=True)
        for item in base.iterdir():
            if item.name.startswith("_restore_safety_"):
                continue
            dest = safety / item.name
            if item.is_dir():
                shutil.copytree(item, dest, dirs_exist_ok=True)
            else:
                shutil.copy2(item, dest)

    restored = 0
    try:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            with zipfile.ZipFile(tmp_path / "pack.zip", "w") as _:
                pass
            (tmp_path / "pack.zip").write_bytes(zip_bytes)

            with zipfile.ZipFile(tmp_path / "pack.zip") as zf:
                for member in zf.namelist():
                    if member.startswith("data/"):
                        rel = member[len("data/"):]
                    elif member.endswith("备份说明.txt"):
                        continue
                    else:
                        continue
                    if not rel or ".." in Path(rel).parts:
                        continue  # 防路径穿越
                    target = base / rel
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(member) as src, open(target, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                    restored += 1
    except Exception:
        # 回滚到安全副本
        if safety and safety.exists():
            for item in list(base.iterdir()):
                if item.name.startswith("_restore_safety_"):
                    continue
                if item.is_dir():
                    shutil.rmtree(item, ignore_errors=True)
                else:
                    try:
                        item.unlink()
                    except OSError:
                        pass
            for item in safety.iterdir():
                dest = base / item.name
                if item.is_dir():
                    shutil.copytree(item, dest, dirs_exist_ok=True)
                else:
                    shutil.copy2(item, dest)
        raise

    return {
        "restored_files": restored,
        "safety_backup": str(safety) if safety else None,
        "message": f"已恢复 {restored} 个文件"
                  + (f"；原数据已另存到 {safety.name}" if safety else ""),
    }


def purge_all(confirm: bool = False) -> dict:
    """清空全部业务数据（简历原文件 + 数据库记录）。

    不可逆。仅在使用者明确要求"清空数据"时调用。
    保留 app_settings（模型配置）——清掉的话还得重新配模型，更烦人。
    """
    if not confirm:
        raise ValueError("清空数据需要显式确认（confirm=True）")

    removed_files = 0
    if UPLOAD_DIR.exists():
        for path in list(UPLOAD_DIR.rglob("*")):
            if path.is_file():
                try:
                    path.unlink()
                    removed_files += 1
                except OSError:
                    pass

    removed_rows = 0
    if DB_PATH.exists():
        conn = sqlite3.connect(str(DB_PATH))
        try:
            conn.execute("PRAGMA foreign_keys = OFF")
            tables = [
                "match_results", "activities", "tasks", "operation_logs",
                "duplicate_group_items", "duplicate_groups",
                "interviews", "question_bank", "resumes", "jds",
            ]
            for tbl in tables:
                try:
                    cur = conn.execute(f"SELECT COUNT(*) FROM {tbl}")
                    n = cur.fetchone()[0]
                    if n:
                        removed_rows += n
                    conn.execute(f"DELETE FROM {tbl}")
                except sqlite3.Error:
                    # 表不存在或结构不符，跳过
                    continue
            conn.commit()
        finally:
            conn.close()

    return {
        "removed_files": removed_files,
        "removed_rows": removed_rows,
        "message": f"已清空 {removed_rows} 条记录与 {removed_files} 个简历文件。"
                  "模型配置已保留。",
    }
