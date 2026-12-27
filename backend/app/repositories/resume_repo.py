"""简历数据访问层"""
from typing import List, Optional
from sqlalchemy.orm import Session
from app.models.resume import Resume


def list_all(db: Session) -> List[Resume]:
    return db.query(Resume).filter(Resume.duplicate_status != "discarded").all()


def list_paginated(db: Session, page: int = 1, page_size: int = 20, tag: str = None) -> tuple:
    query = db.query(Resume).filter(Resume.duplicate_status != "discarded")
    if tag:
        # JSON 数组模糊匹配
        query = query.filter(Resume.tags.like(f'%"{tag}"%'))
    total = query.count()
    items = query.order_by(Resume.created_at.desc()).offset((page - 1) * page_size).limit(page_size).all()
    return total, items


def get(db: Session, resume_id: int) -> Optional[Resume]:
    return db.query(Resume).filter(Resume.id == resume_id).first()


def create(db: Session, data: dict) -> Resume:
    resume = Resume(**data)
    db.add(resume)
    db.commit()
    db.refresh(resume)
    return resume


def update(db: Session, resume: Resume, data: dict) -> Resume:
    for key, value in data.items():
        if hasattr(resume, key):
            setattr(resume, key, value)
    db.commit()
    db.refresh(resume)
    return resume


def delete(db: Session, resume_id: int) -> bool:
    resume = get(db, resume_id)
    if not resume:
        return False
    db.delete(resume)
    db.commit()
    return True


def find_by_hash(db: Session, file_hash: str) -> Optional[Resume]:
    return db.query(Resume).filter(Resume.file_hash == file_hash).first()
