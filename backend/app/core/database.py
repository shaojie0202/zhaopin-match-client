"""SQLAlchemy 数据库配置"""
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker
from app.core.config import DB_PATH

SQLALCHEMY_DATABASE_URL = f"sqlite:///{DB_PATH}"

engine = create_engine(
    SQLALCHEMY_DATABASE_URL,
    connect_args={"check_same_thread": False},
    echo=False,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


def init_db():
    """初始化数据库表 - 从数据库设计.sql 对应的模型创建"""
    from app.models import (  # noqa: F401
        resume, jd, match, dedupe, task, log, interview, activity, settings,
        question_bank,
    )
    Base.metadata.create_all(bind=engine)
    _migrate_v20_columns()
    _migrate_v21_columns()
    _migrate_v24_columns()
    _migrate_v26_columns()
    _migrate_v210_columns()
    _migrate_v211_columns()


def _migrate_v211_columns():
    """V2.11 自动迁移：正文哈希 + 人工扣分项（只加列，并对历史数据回填正文哈希）"""
    inspector = inspect(engine)
    if "resumes" not in set(inspector.get_table_names()):
        return
    new_columns = {
        "content_hash": "VARCHAR(64)",
        "manual_deductions": "TEXT",
    }
    existing = {c["name"] for c in inspector.get_columns("resumes")}
    # 历史数据回填：已有正文但没算过哈希的，按同一套口径补上（幂等，重复启动不重复算）
    from app.utils.text import content_hash
    with engine.begin() as conn:
        for name, definition in new_columns.items():
            if name not in existing:
                conn.execute(text(f"ALTER TABLE resumes ADD COLUMN {name} {definition}"))
        rows = conn.execute(text(
            "SELECT id, raw_text FROM resumes "
            "WHERE (content_hash IS NULL OR content_hash='') "
            "AND raw_text IS NOT NULL AND raw_text!=''"
        )).fetchall()
        for rid, raw in rows:
            h = content_hash(raw)
            if h:
                conn.execute(text("UPDATE resumes SET content_hash=:h WHERE id=:id"),
                             {"h": h, "id": rid})


def _migrate_v210_columns():
    """V2.10 自动迁移：来源自动识别字段（只加列，不改删数据）"""
    inspector = inspect(engine)
    if "resumes" not in set(inspector.get_table_names()):
        return
    new_columns = {
        "source_auto": "VARCHAR(50)",
        "source_confidence": "INTEGER",
        "source_evidence": "VARCHAR(255)",
        "source_locked": "INTEGER DEFAULT 0",
    }
    existing = {c["name"] for c in inspector.get_columns("resumes")}
    with engine.begin() as conn:
        for name, definition in new_columns.items():
            if name not in existing:
                conn.execute(text(f"ALTER TABLE resumes ADD COLUMN {name} {definition}"))


def _migrate_v26_columns():
    """V2.6 自动迁移：BARS 判档结果字段（只加列，不改删数据）"""
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    new_columns = {
        "resumes": {
            "bars_detail": "TEXT",
            "bars_confidence": "INTEGER",
            "bars_engine": "VARCHAR(20)",
            "bars_review": "INTEGER DEFAULT 0",
            "bars_veto": "INTEGER DEFAULT 0",
        },
        "match_results": {
            "bars_detail": "TEXT",
            "bars_confidence": "INTEGER",
        },
    }
    with engine.begin() as conn:
        for table, columns in new_columns.items():
            if table not in tables:
                continue
            existing = {c["name"] for c in inspector.get_columns(table)}
            for name, definition in columns.items():
                if name not in existing:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {definition}"))


def _migrate_v24_columns():
    """V2.4 自动迁移：筛重工作流与分级入库字段（只加列，不改删数据）"""
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    new_columns = {
        "resumes": {
            "library": "VARCHAR(20) DEFAULT '待筛重'",
            "dedupe_status": "VARCHAR(20) DEFAULT 'pending'",
            "dedupe_group_id": "INTEGER",
            "dedupe_note": "TEXT",
            "screened_at": "DATETIME",
            "graded_at": "DATETIME",
            "score_jd_id": "INTEGER",
        },
        "duplicate_groups": {
            "analysis": "TEXT",
            "jd_id": "INTEGER",
            "handled_by": "VARCHAR(50)",
            "handle_note": "TEXT",
            "source": "VARCHAR(20) DEFAULT 'manual'",
        },
        "duplicate_group_items": {
            "field_details": "TEXT",
            "decision": "VARCHAR(20) DEFAULT 'pending'",
        },
    }
    with engine.begin() as conn:
        for table, columns in new_columns.items():
            if table not in tables:
                continue
            existing = {c["name"] for c in inspector.get_columns(table)}
            for name, definition in columns.items():
                if name not in existing:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {definition}"))

        if "resumes" not in tables:
            return
        # 旧数据平滑过渡：已有等级的按等级归入对应库；只补空值，不覆盖人工结论
        conn.execute(text("UPDATE resumes SET library='待筛重' WHERE library IS NULL"))
        conn.execute(text("UPDATE resumes SET library='重复丢弃' WHERE duplicate_status='discarded'"))
        conn.execute(text("UPDATE resumes SET library='候选人库' WHERE library='待筛重' AND grade IN ('S','A')"))
        conn.execute(text("UPDATE resumes SET library='人才库' WHERE library='待筛重' AND grade='B'"))
        conn.execute(text("UPDATE resumes SET library='甄别库' WHERE library='待筛重' AND grade='C'"))
        conn.execute(text("UPDATE resumes SET library='暂存库' WHERE library='待筛重' AND jd_id IS NOT NULL"))
        conn.execute(text("UPDATE resumes SET dedupe_status='confirmed' WHERE library!='待筛重' AND dedupe_status='pending'"))


def _migrate_v21_columns():
    """V2.1 自动迁移：招聘流程字段（候选人阶段/等级/面试/日志）"""
    inspector = inspect(engine)
    existing_tables = inspector.get_table_names()
    new_columns = {
        "resumes": {
            "stage": "VARCHAR(20) DEFAULT '待评估'",
            "grade": "VARCHAR(4)",
            "match_score": "INTEGER",
            "source_channel": "VARCHAR(50)",
            "jd_id": "INTEGER",
            "review_note": "TEXT",
        },
        "jds": {
            "headcount": "INTEGER DEFAULT 1",
        },
    }
    with engine.begin() as conn:
        for table, columns in new_columns.items():
            if table not in existing_tables:
                continue
            existing_cols = {c["name"] for c in inspector.get_columns(table)}
            for col_name, col_type in columns.items():
                if col_name not in existing_cols:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_type}"))
        # 为旧数据补默认阶段
        if "resumes" in existing_tables:
            conn.execute(text("UPDATE resumes SET stage='待评估' WHERE stage IS NULL"))


def _migrate_v20_columns():
    """V2.0 自动迁移：为旧库补齐新增列（不删数据）"""
    inspector = inspect(engine)
    existing_tables = inspector.get_table_names()

    # 列名 -> SQL 类型定义
    new_columns = {
        "resumes": {
            "industry": "VARCHAR(100)",
            "expected_salary": "VARCHAR(100)",
            "expected_location": "VARCHAR(100)",
            "company_history": "TEXT",
            "major": "VARCHAR(100)",
            "certificates": "TEXT",
            "age": "INTEGER",
            "gender": "VARCHAR(10)",
        },
        "jds": {
            "weight_hard": "INTEGER DEFAULT 20",
            "weight_skill": "INTEGER DEFAULT 35",
            "weight_industry": "INTEGER DEFAULT 15",
            "weight_stability": "INTEGER DEFAULT 10",
            "weight_salary_location": "INTEGER DEFAULT 20",
            "min_education": "VARCHAR(50)",
            "min_years": "INTEGER",
            "required_major": "VARCHAR(100)",
            "required_certificates": "TEXT",
            "target_industry": "VARCHAR(100)",
            "salary_range": "VARCHAR(100)",
            "work_location": "VARCHAR(100)",
        },
    }

    with engine.begin() as conn:
        for table, columns in new_columns.items():
            if table not in existing_tables:
                continue  # create_all 已建好新表
            existing_cols = {c["name"] for c in inspector.get_columns(table)}
            for col_name, col_type in columns.items():
                if col_name not in existing_cols:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_type}"))


def get_db():
    """FastAPI 依赖注入"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
