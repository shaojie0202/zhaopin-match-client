"""简历删除单测（V2.11.3）

三条底线：
1) 有面试记录的简历默认不许删，不能"删了人还剩一场面试"；
2) 删简历必须连带清掉匹配结果与去重分组项，不留幽灵数据；
3) 只删当前数据目录里的原件，历史记录指向别处的文件一律不碰。
"""
import os

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.models.dedupe import DuplicateGroup, DuplicateGroupItem
from app.models.interview import Interview
from app.models.match import MatchResult
from app.models.resume import Resume
from app.services import resume_delete_service as svc


@pytest.fixture()
def db():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def _resume(db, name="张三", path=None, library="候选人库"):
    r = Resume(name=name, file_name=f"{name}.pdf", file_path=path or "", raw_text="正文",
               parse_status="success", library=library, stage="待评估", grade="A",
               match_score=80, source_channel="智联招聘")
    db.add(r)
    db.commit()
    db.refresh(r)
    return r


def test_blocks_resume_with_interview(db):
    r = _resume(db)
    db.add(Interview(resume_id=r.id, jd_id=1, round="初试"))
    db.commit()

    info = svc.check(db, [r.id])
    assert info["deletable"] == []
    assert info["blocked"][0]["id"] == r.id
    assert "面试" in info["blocked"][0]["reason"]

    stat = svc.delete_many(db, [r.id])
    assert stat["deleted"] == 0
    assert db.query(Resume).count() == 1


def test_force_deletes_interview_too(db):
    r = _resume(db)
    db.add(Interview(resume_id=r.id, jd_id=1, round="初试"))
    db.commit()

    stat = svc.delete_many(db, [r.id], force=True)
    assert stat["deleted"] == 1 and stat["interviews"] == 1
    assert db.query(Interview).count() == 0
    assert db.query(Resume).count() == 0


def test_cascades_matches_and_dedupe_items(db):
    r = _resume(db)
    other = _resume(db, name="李四")
    db.add(MatchResult(task_id="t1", match_type="jd", jd_id=1,
                       source_resume_id=other.id, target_resume_id=r.id, score=80))
    group = DuplicateGroup(group_type="exact", keep_resume_id=r.id)
    db.add(group)
    db.commit()
    db.add(DuplicateGroupItem(group_id=group.id, resume_id=r.id))
    db.commit()

    svc.delete_many(db, [r.id])

    assert db.query(MatchResult).count() == 0      # 目标与源都算，一并清掉
    assert db.query(DuplicateGroupItem).count() == 0
    assert db.query(DuplicateGroup).count() == 0   # 空组收尾删除
    assert db.query(Resume).count() == 1


def test_group_survives_when_other_members_remain(db):
    a, b = _resume(db, "张三"), _resume(db, "张三二")
    group = DuplicateGroup(group_type="suspect", keep_resume_id=a.id)
    db.add(group)
    db.commit()
    db.add_all([DuplicateGroupItem(group_id=group.id, resume_id=a.id),
                DuplicateGroupItem(group_id=group.id, resume_id=b.id)])
    db.commit()

    svc.delete_many(db, [a.id])

    assert db.query(DuplicateGroup).count() == 1
    assert db.query(DuplicateGroupItem).count() == 1
    kept = db.query(DuplicateGroup).first()
    assert kept.keep_resume_id is None    # 保留份被删，清掉指针而不是指向不存在的人


def test_file_outside_upload_dir_is_left_alone(db, tmp_path, monkeypatch):
    monkeypatch.setattr(svc, "UPLOAD_DIR", tmp_path / "data" / "resumes")
    (tmp_path / "data" / "resumes").mkdir(parents=True)
    outside = tmp_path / "别处.pdf"
    outside.write_bytes(b"x")
    r = _resume(db, path=str(outside))

    stat = svc.delete_many(db, [r.id])

    assert stat["deleted"] == 1
    assert stat["files"] == 0
    assert outside.exists()


def test_file_inside_upload_dir_is_removed(db, tmp_path, monkeypatch):
    up = tmp_path / "data" / "resumes"
    up.mkdir(parents=True)
    monkeypatch.setattr(svc, "UPLOAD_DIR", up)
    f = up / "a.pdf"
    f.write_bytes(b"x")
    r = _resume(db, path=str(f))

    stat = svc.delete_many(db, [r.id])

    assert stat["files"] == 1
    assert not os.path.exists(f)


def test_empty_ids_is_noop(db):
    r = _resume(db)
    assert svc.delete_many(db, [])["deleted"] == 0
    assert svc.check(db, [])["deletable"] == []
    assert db.query(Resume).count() == 1


def test_check_lists_interviews_for_confirm_text(db):
    """预检要把"会连带删掉哪几场面试"讲清楚，前端确认框才有话可说（2.11.4）"""
    from datetime import datetime
    r = _resume(db)
    db.add_all([
        Interview(resume_id=r.id, jd_id=1, round="初试", scheduled_at=datetime(2026, 12, 10, 10, 0)),
        Interview(resume_id=r.id, jd_id=1, round="复试", scheduled_at=datetime(2026, 12, 12, 14, 30)),
        Interview(resume_id=r.id, jd_id=1, round="终试"),          # 没定时间
    ])
    db.commit()

    info = svc.check(db, [r.id])
    b = info["blocked"][0]
    assert b["interview_count"] == 3
    assert info["interview_total"] == 3
    assert [i["round"] for i in b["interviews"]] == ["初试", "复试", "终试"]
    assert b["interviews"][0]["scheduled_at"] == "2026-12-10 10:00"
    assert b["interviews"][2]["scheduled_at"] == "时间待定"
    assert "3 条面试" in b["reason"]


def test_force_removes_mixed_batch_in_one_call(db):
    """混合勾选：有面试的和没有的，确认后一次全删，不留半截"""
    a, b = _resume(db, "有面试"), _resume(db, "没面试")
    db.add(Interview(resume_id=a.id, jd_id=1, round="初试"))
    db.commit()

    info = svc.check(db, [a.id, b.id])
    assert info["deletable"] == [b.id]
    assert [x["id"] for x in info["blocked"]] == [a.id]

    stat = svc.delete_many(db, [a.id, b.id], force=True)
    assert stat["deleted"] == 2 and stat["interviews"] == 1
    assert db.query(Resume).count() == 0
    assert db.query(Interview).count() == 0
