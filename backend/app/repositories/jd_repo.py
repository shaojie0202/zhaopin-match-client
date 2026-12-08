"""JD 数据访问层"""
from typing import List, Optional
from sqlalchemy.orm import Session
from app.models.jd import JD


def list_all(db: Session) -> List[JD]:
    return db.query(JD).order_by(JD.created_at.desc()).all()


def get(db: Session, jd_id: int) -> Optional[JD]:
    return db.query(JD).filter(JD.id == jd_id).first()


def create(db: Session, data: dict) -> JD:
    jd = JD(**data)
    db.add(jd)
    db.commit()
    db.refresh(jd)
    return jd


def update(db: Session, jd: JD, data: dict) -> JD:
    for key, value in data.items():
        if hasattr(jd, key) and value is not None:
            setattr(jd, key, value)
    db.commit()
    db.refresh(jd)
    return jd


def delete(db: Session, jd_id: int) -> bool:
    jd = get(db, jd_id)
    if not jd:
        return False
    db.delete(jd)
    db.commit()
    return True
