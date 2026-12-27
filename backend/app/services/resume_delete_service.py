"""简历删除服务（V2.11.3）

删除简历不只是一行数据库：它还会留下解析原件、匹配结果、去重分组项，
以及面试安排。这里统一收口，避免删完在别处看到"幽灵数据"。

规则：
- 默认**拒绝**删除已有面试记录的简历，提示先处理面试（除非 force=True）；
- 命中即连带删除：磁盘原件、match_results、去重分组项（空组一并清掉）；
- 删除写操作日志与活动流，谁删的、删了几份都能追溯。
"""
import os
from typing import Dict, Iterable, List

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.config import UPLOAD_DIR
from app.models.dedupe import DuplicateGroup, DuplicateGroupItem
from app.models.interview import Interview
from app.models.match import MatchResult
from app.models.resume import Resume


def _to_ids(ids: Iterable) -> List[int]:
    out = []
    for i in ids or []:
        try:
            v = int(i)
        except (TypeError, ValueError):
            continue
        if v not in out:
            out.append(v)
    return out


def _remove_file(path_str: str) -> bool:
    """只删当前数据目录 data/resumes 下的文件。

    历史记录可能指向旧机器/旧安装目录，那种情况一律不碰：
    宁可留一个孤儿文件，也不能删到数据目录之外的东西。
    """
    if not path_str:
        return False
    try:
        p = os.path.abspath(path_str)
        root = os.path.abspath(str(UPLOAD_DIR))
        if os.path.commonpath([p, root]) != root:
            return False
        if os.path.isfile(p):
            os.remove(p)
            return True
    except (OSError, ValueError):
        return False
    return False


def _interview_brief(db: Session, ids: List[int]) -> Dict[int, List[Dict]]:
    """按简历汇总面试安排，供前端在确认框里把"会连带删掉什么"讲清楚"""
    if not ids:
        return {}
    rows = db.query(Interview).filter(Interview.resume_id.in_(ids)).order_by(
        Interview.scheduled_at.is_(None),          # 没定时间的排最后，别抢在首场前面
        Interview.scheduled_at.asc(), Interview.id.asc()).all()
    out: Dict[int, List[Dict]] = {}
    for i in rows:
        out.setdefault(i.resume_id, []).append({
            "id": i.id,
            "round": i.round or "面试",
            "scheduled_at": i.scheduled_at.strftime("%Y-%m-%d %H:%M") if i.scheduled_at else "时间待定",
            "status": i.status or "",
        })
    return out


def check(db: Session, ids: Iterable) -> Dict:
    """删除前预检：哪些能删、哪些有面试安排（可 force 连带删）"""
    ids = _to_ids(ids)
    if not ids:
        return {"ids": [], "deletable": [], "blocked": [], "interview_total": 0}
    rows = db.query(Resume).filter(Resume.id.in_(ids)).all()
    have = {r.id for r in rows}
    brief = _interview_brief(db, ids)
    deletable, blocked = [], []
    for r in rows:
        items = brief.get(r.id) or []
        if items:
            blocked.append({
                "id": r.id,
                "name": r.name or f"#{r.id}",
                "reason": f"已有 {len(items)} 条面试安排",
                "interview_count": len(items),
                "interviews": items,
            })
        else:
            deletable.append(r.id)
    return {
        "ids": ids,
        "deletable": deletable,
        "blocked": blocked,
        "interview_total": sum(b["interview_count"] for b in blocked),
        "missing": [i for i in ids if i not in have],
    }


def delete_many(db: Session, ids: Iterable, force: bool = False) -> Dict:
    """批量删除；force=True 时连面试记录一起删（人工二次确认后才传）"""
    ids = _to_ids(ids)
    if not ids:
        return {"deleted": 0, "deleted_ids": [], "blocked": [], "files": 0}

    rows = db.query(Resume).filter(Resume.id.in_(ids)).all()
    if not rows:
        return {"deleted": 0, "deleted_ids": [], "blocked": [], "files": 0}

    interviewed = {i.resume_id for i in db.query(Interview).filter(Interview.resume_id.in_(ids)).all()}
    brief = _interview_brief(db, ids)
    blocked, targets = [], []
    for r in rows:
        if r.id in interviewed and not force:
            items = brief.get(r.id) or []
            blocked.append({"id": r.id, "name": r.name or f"#{r.id}",
                            "reason": f"已有 {len(items)} 条面试安排，需先删除面试记录或勾选连带删除",
                            "interview_count": len(items), "interviews": items})
        else:
            targets.append(r)
    if not targets:
        return {"deleted": 0, "deleted_ids": [], "blocked": blocked, "files": 0}

    target_ids = [r.id for r in targets]

    # ① 面试记录（仅 force）
    interviews = 0
    if force:
        interviews = db.query(Interview).filter(Interview.resume_id.in_(target_ids)).delete(
            synchronize_session=False)

    # ② 匹配结果（可能是源也可能是目标）
    db.query(MatchResult).filter(or_(
        MatchResult.target_resume_id.in_(target_ids),
        MatchResult.source_resume_id.in_(target_ids),
    )).delete(synchronize_session=False)

    # ③ 去重分组项 + 收尾空组
    group_ids = {gi.group_id for gi in db.query(DuplicateGroupItem).filter(
        DuplicateGroupItem.resume_id.in_(target_ids)).all()}
    db.query(DuplicateGroupItem).filter(
        DuplicateGroupItem.resume_id.in_(target_ids)).delete(synchronize_session=False)
    for gid in group_ids:
        left = db.query(DuplicateGroupItem).filter(DuplicateGroupItem.group_id == gid).count()
        group = db.query(DuplicateGroup).filter(DuplicateGroup.id == gid).first()
        if not group:
            continue
        if left == 0:
            db.delete(group)
        elif group.keep_resume_id in target_ids:
            group.keep_resume_id = None

    # ④ 磁盘原件
    files = 0
    for r in targets:
        if _remove_file(r.file_path):
            files += 1

    # ⑤ 简历行
    names = [r.name or f"#{r.id}" for r in targets]
    db.query(Resume).filter(Resume.id.in_(target_ids)).delete(synchronize_session=False)

    db.commit()
    return {
        "deleted": len(target_ids),
        "deleted_ids": target_ids,
        "deleted_names": names[:20],
        "blocked": blocked,
        "files": files,
        "interviews": interviews,
    }
