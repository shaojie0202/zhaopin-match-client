"""上手引导 API —— 对外交付必备

新用户打开软件面对的是一片空白，不知道从哪下手。
本接口把「当前进度」翻译成「下一步该做什么」，
前端据此展示引导卡片，而不是让人对着空看板猜。

判断依据全部是真实数据，不猜：
- 有没有建岗位（jds）
- 有没有导入简历（resumes）
- 有没有做过匹配（match_results）
- 有没有配好模型（app_settings）
"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from sqlalchemy import func, select

from app.core.database import get_db
from app.models.resume import Resume
from app.models.jd import JD
from app.models.match import MatchResult
from app.schemas.common import ok

router = APIRouter(prefix="/api/v1/onboarding", tags=["上手引导"])


@router.get("/status")
def onboarding_status(db: Session = Depends(get_db)):
    """返回上手进度与下一步提示"""

    resume_count = db.execute(select(func.count(Resume.id))).scalar() or 0
    jd_count = db.execute(select(func.count(JD.id))).scalar() or 0
    match_count = db.execute(select(func.count(MatchResult.id))).scalar() or 0

    # 待筛重库里还有多少份 = 筛重/入库这件事干了多少
    from app.core.config import LIBRARY_PENDING
    pending_count = db.execute(
        select(func.count(Resume.id)).where(Resume.library == LIBRARY_PENDING)
    ).scalar() or 0

    # 模型是否真的能用：不是看「配置填了没」——默认值本来就填好了，
    # 而是实测服务可达（本地模式探 Ollama，云端模式校验配置完整）
    from app.services.llm_service import llm_service
    model_ready = llm_service.is_available()

    steps = [
        {
            "key": "position",
            "title": "建一个在招职位",
            "desc": "写清岗位名称、描述和硬性要求（学历、年限、证书）。描述越具体，匹配越准。",
            "done": jd_count > 0,
            "action": "去建职位",
            "path": "/positions",
        },
        {
            "key": "import",
            "title": "导入简历",
            "desc": "在「简历管理」上传 PDF 或 Word。支持扫描版（已内置 OCR）。导入后进待筛重库。",
            "done": resume_count > 0,
            "action": "去导入简历",
            "path": "/resumes",
        },
        {
            "key": "dedupe",
            "title": "处理重复简历",
            "desc": "同一份简历常被重复投递。在「简历筛重」里把重复的合并、丢弃，再推进到岗位暂存库。",
            # 待筛重库清空 = 筛重这步做完了；没导入过简历则跳过这一步
            "done": resume_count == 0 or pending_count == 0,
            "action": "去筛重",
            "path": "/dedupe",
        },
        {
            "key": "match",
            "title": "发起匹配",
            "desc": "在「简历匹配」选岗位跑一次，系统按 BARS 五维给档位（S/A/B/C）、证据和置信度，够分的自动入库。",
            "done": match_count > 0,
            "action": "去匹配",
            "path": "/match",
        },
        {
            "key": "model",
            "title": "启用大模型（可选）",
            "desc": "判档分数由内置规则算出，不配模型也能用。配了才能生成 AI 评价理由、面试题库和月度报告。"
                    "本地装 Ollama 免费，云端 API 更省事。",
            "done": model_ready,
            "optional": True,
            "action": "去配置",
            "path": "/settings",
        },
    ]

    next_step = None
    for s in steps:
        if not s["done"] and not s.get("optional"):
            next_step = s
            break
    if next_step is None and not model_ready:
        next_step = next((s for s in steps if s["key"] == "model"), None)

    # 关键提示：软件核心功能不需要模型。HR 常常第一反应是「要装什么模型」，
    # 这句话能直接消掉九成安装障碍。
    model_tip = None
    if not model_ready:
        model_tip = {
            "headline": "不用装模型也能用",
            "detail": "简历判档、档位评分、证据溯源全部由内置规则引擎完成，"
                      "不连任何模型服务也能跑通。只有 AI 评价理由、面试题库、月度报告需要模型。",
        }

    return ok({
        "resume_count": resume_count,
        "jd_count": jd_count,
        "match_count": match_count,
        "pending_count": pending_count,
        "model_ready": model_ready,
        "model_tip": model_tip,
        "steps": steps,
        "next_step": next_step,
        # 全空 = 全新用户，概览页换成上手引导
        "is_fresh": resume_count == 0 and jd_count == 0,
        "completed": next_step is None,
    })
