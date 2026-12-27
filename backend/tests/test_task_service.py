"""任务服务单元测试（V2.11.5）

要守住的三条底线：
1) 应用重启后，任务结果仍能从数据库里取回来（否则用户看到"匹配结果凭空消失"）；
2) 残留的 pending/running 任务必须被标记为已中断（否则永远卡在"进行中"）；
3) 匹配生成 AI 理由时要逐条回报进度（否则几分钟静默像卡死）。
"""
import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.models.task import Task
from app.services import match_service
from app.services.task_service import TaskService


@pytest.fixture()
def svc(monkeypatch):
    """把任务服务的 SessionLocal 指向内存库，避免污染真实数据"""
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    monkeypatch.setattr("app.services.task_service.SessionLocal", lambda: session)
    return TaskService(), session


def test_get_falls_back_to_db_after_restart(svc):
    """内存里没有（=应用重启过）也要能从库里把结果捞回来"""
    s, db = svc
    db.add(Task(
        task_id="task-old", type="match_jd", status="completed", progress=100,
        message="任务完成", params=json.dumps({"jd_id": 1}),
        result_summary=json.dumps({"results": [{"name": "张三", "score": 88}], "collected": 1}),
    ))
    db.commit()

    t = s.get("task-old")
    assert t is not None
    assert t["status"] == "completed"
    assert t["progress"] == 100
    assert t["result"]["collected"] == 1
    assert t["result"]["results"][0]["name"] == "张三"
    assert t["params"]["jd_id"] == 1


def test_list_running_picks_up_db_rows(svc):
    """重启后前端要能接上任务，列表必须把数据库里的待办也带出来"""
    s, db = svc
    db.add(Task(task_id="task-run", type="match_jd", status="running",
                progress=45, message="正在生成 AI 匹配理由 3/10…"))
    db.commit()

    items = s.list_running(task_type="match_jd")
    ids = [i["task_id"] for i in items]
    assert "task-run" in ids
    assert any(i["progress"] == 45 for i in items)


def test_mark_interrupted_closes_stale_tasks(svc):
    """残留的 pending/running 要被标记为已中断，否则用户永远等不到结果"""
    s, db = svc
    db.add(Task(task_id="t1", type="import", status="running", progress=45))
    db.add(Task(task_id="t2", type="match_jd", status="pending"))
    db.add(Task(task_id="t3", type="match_jd", status="completed", progress=100))
    db.commit()

    n = s.mark_interrupted()
    assert n == 2
    assert db.query(Task).filter(Task.task_id == "t1").first().status == "failed"
    assert db.query(Task).filter(Task.task_id == "t1").first().message == "任务已中断"
    assert db.query(Task).filter(Task.task_id == "t3").first().status == "completed"


def test_match_jd_reports_reason_progress(monkeypatch):
    """生成 AI 理由是耗时大头，必须逐条回调进度"""
    calls = []

    class FakeResume:
        def __init__(self, i):
            self.id = i
            self.name = f"简历{i}"
            self.raw_text = "正文"
            self.summary = "摘要"
            self.skills = '["Python"]'
            self.education = "本科"
            self.experience_years = 3
            self.major = "计算机"
            self.certificates = "[]"
            self.industry = "互联网"
            self.expected_salary = ""
            self.expected_location = ""
            self.company_history = "[]"
            self.age = 28
            self.gender = "男"

    class FakeEmb:
        @staticmethod
        def embed_pair(a, b):
            import numpy as np
            return np.array([[1.0, 0.0]]), np.array([[1.0, 0.0] for _ in b])

        @staticmethod
        def cosine_similarity_matrix(a, b):
            import numpy as np
            return np.array([[1.0] for _ in range(len(b))])

    monkeypatch.setattr(match_service.embedding_service, "embed_pair", FakeEmb.embed_pair)
    monkeypatch.setattr(match_service.embedding_service, "cosine_similarity_matrix",
                        FakeEmb.cosine_similarity_matrix)
    monkeypatch.setattr(match_service.llm_service, "generate_match_reason",
                        lambda jd, txt, score: "理由")
    monkeypatch.setattr(match_service, "MATCH_TOP_N_REASON", 3)

    resumes = [FakeResume(i) for i in range(5)]
    out = match_service.match_jd("JD 文本", resumes, generate_reason=True,
                                 on_progress=lambda i, total: calls.append((i, total)))
    assert len(out) == 5
    assert calls == [(1, 3), (2, 3), (3, 3)]   # 只对前 N 条生成理由
