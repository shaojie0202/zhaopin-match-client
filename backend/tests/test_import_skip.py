"""导入去重单测（V2.11.5）

场景：上一批导入被中断（应用被关掉），用户把同一批文件重新导一次。
期望：已经入库的"同一个文件"直接跳过，不再堆出一堆待人工处理的重复组。
"""
import hashlib

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.models.resume import Resume
# 触发模型注册
from app.models import activity, dedupe, interview, match, question_bank, settings, task  # noqa: F401


@pytest.fixture()
def env(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    # _save_and_parse 内部是 `from app.core.database import SessionLocal`，
    # 必须改 app.core.database 上的那个，否则会写进真实的库
    monkeypatch.setattr("app.core.database.SessionLocal", lambda: session)
    monkeypatch.setattr("app.api.resumes.SessionLocal", lambda: session)
    monkeypatch.setattr("app.services.task_service.SessionLocal", lambda: session)
    return session


def _fake_parse(path):
    return {
        "raw_text": "正文内容", "name": "张三", "phone": "13800000000", "email": None,
        "skills": "[]", "experience_years": 3, "education": "本科", "summary": "",
        "industry": None, "expected_salary": None, "expected_location": None,
        "company_history": "[]", "major": None, "certificates": "[]", "age": 28,
        "gender": "男", "parse_status": "success", "parse_method": "test",
        "file_hash": hashlib.sha256(open(path, "rb").read()).hexdigest(),
        "content_hash": "h1",
    }


def _fake_parse_as(name, phone, content_hash):
    """造一个指定姓名/电话的解析结果（文件名不同 → file_hash 不同，不会被"同一文件"跳过）"""
    def _p(path):
        return {
            "raw_text": f"{name}的正文", "name": name, "phone": phone, "email": None,
            "skills": "[]", "experience_years": 3, "education": "本科", "summary": "",
            "industry": None, "expected_salary": None, "expected_location": None,
            "company_history": "[]", "major": None, "certificates": "[]", "age": 28,
            "gender": "男", "parse_status": "success", "parse_method": "test",
            "file_hash": hashlib.sha256(open(path, "rb").read()).hexdigest(),
            "content_hash": content_hash,
        }
    return _p


def test_same_file_is_skipped_on_reimport(env, monkeypatch):
    from app.api import resumes as api
    from app.services.task_service import task_service

    content = b"%PDF-1.4 fake resume bytes"
    monkeypatch.setattr(api.parser_service, "parse_resume", _fake_parse)

    # 先正常导入一次
    t1 = task_service.create("import", {"count": 1})
    api._save_and_parse([("张三.pdf", content)], t1, "智联招聘", None)
    assert env.query(Resume).count() == 1

    # 再导一次同一个文件：应被跳过，不再新增简历
    t2 = task_service.create("import", {"count": 1})
    api._save_and_parse([("张三.pdf", content)], t2, "智联招聘", None)
    assert env.query(Resume).count() == 1

    row = env.query(task.Task).filter(task.Task.task_id == t2).first()
    assert row is not None
    import json
    result = json.loads(row.result_summary)
    assert result["skipped"] == 1
    assert result["imported"] == 0


def test_cross_task_duplicate_is_detected(env, monkeypatch):
    """并发导入两批相同的人：第二个任务的池子快照是旧的，也必须检出重复并建组。

    真实场景：用户同时导入两批同样的文件，两个任务各看各的快照，
    结果「贾瑞峰 ×2」「任时琼 ×2」这类重复对压根不生成重复组，
    简历就卡在待筛重里，既不能转入岗位暂存库，也进不了匹配。
    """
    from app.api import resumes as api
    from app.services.task_service import task_service
    from app.models.dedupe import DuplicateGroup, DuplicateGroupItem

    # 第一批入库
    monkeypatch.setattr(api.parser_service, "parse_resume",
                        _fake_parse_as("贾瑞峰", "13800138000", "hash_a"))
    t1 = task_service.create("import", {"count": 1})
    api._save_and_parse([("贾瑞峰简历.pdf", b"bytes-1")], t1, "智联招聘", None)

    # 第二批：同名同电话但文件内容不同 → 不会被"同一文件"跳过；且任务池快照是旧的
    monkeypatch.setattr(api.parser_service, "parse_resume",
                        _fake_parse_as("贾瑞峰", "13800138000", "hash_b"))
    t2 = task_service.create("import", {"count": 1})
    api._save_and_parse([("贾瑞峰简历(重下).pdf", b"bytes-2")], t2, "智联招聘", None)

    assert env.query(Resume).count() == 2
    groups = env.query(DuplicateGroup).all()
    assert len(groups) == 1, "重复对必须生成一个待处理组"
    items = env.query(DuplicateGroupItem).filter(
        DuplicateGroupItem.group_id == groups[0].id).all()
    assert len(items) == 2
    assert {i.resume_id for i in items} == {r.id for r in env.query(Resume).all()}
