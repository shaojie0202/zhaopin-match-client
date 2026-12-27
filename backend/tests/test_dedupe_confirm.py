"""重复组人工确认单元测试（V2.11.5）

用户反馈「重复简历选择后无法转入暂存库，没有反应」，根因是：
前端固定传 note: null，而后端 `note: str = None` 会把 null 判为类型不符 → 422，
前端又没有 catch，错误被吞掉，看起来就是"点了没反应"。

这里守住两条：
1) note / jd_id 允许显式传 null；
2) 确认成功后保留份真的进了「暂存库」，其余标记「重复丢弃」。
"""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.dedupe import ConfirmGroupRequest, confirm_by_id
from app.core.config import LIBRARY_DISCARDED, LIBRARY_STAGING
from app.core.database import Base
from app.models.dedupe import DuplicateGroup, DuplicateGroupItem
from app.models.jd import JD
from app.models.resume import Resume
# 触发模型注册，保证 activities 等表也被 create_all 建出来
from app.models import activity, interview, match, question_bank, settings, task  # noqa: F401


@pytest.fixture()
def db():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def _resume(db, name):
    r = Resume(name=name, file_name=f"{name}.pdf", file_path="", raw_text="正文",
               parse_status="success", library="待筛重", stage="待评估")
    db.add(r)
    db.commit()
    db.refresh(r)
    return r


def _group(db, a, b):
    g = DuplicateGroup(group_type="exact", source="import")
    db.add(g)
    db.commit()
    db.add_all([DuplicateGroupItem(group_id=g.id, resume_id=a.id),
                DuplicateGroupItem(group_id=g.id, resume_id=b.id)])
    db.commit()
    return g


def test_confirm_request_accepts_null_note():
    """前端不填说明时传的就是 null，不能因此 422"""
    req = ConfirmGroupRequest(keep_resume_id=1, jd_id=None, note=None)
    assert req.note is None and req.jd_id is None


def test_confirm_moves_keep_resume_to_staging(db):
    jd = JD(title="ERP运维工程师", text="岗位要求", user_id=1)
    db.add(jd)
    db.commit()
    a = _resume(db, "齐利华")
    b = _resume(db, "齐利华二")
    g = _group(db, a, b)

    # 前端实际发送的载荷：note 为 null
    resp = confirm_by_id(g.id, ConfirmGroupRequest(keep_resume_id=a.id, jd_id=jd.id, note=None), db)
    out = resp["data"]

    assert out["library"] == LIBRARY_STAGING
    assert out["jd_id"] == jd.id
    db.refresh(a)
    db.refresh(b)
    assert a.library == LIBRARY_STAGING
    assert a.jd_id == jd.id
    assert b.library == LIBRARY_DISCARDED
    assert b.duplicate_status == "discarded"
