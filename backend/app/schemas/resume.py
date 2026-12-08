"""简历相关 Schema"""
from pydantic import BaseModel
from typing import Optional, List


class ResumeBase(BaseModel):
    name: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    skills: Optional[List[str]] = None
    experience_years: Optional[int] = None
    education: Optional[str] = None
    summary: Optional[str] = None
    tags: Optional[List[str]] = None


class ResumeOut(ResumeBase):
    id: int
    file_name: str
    parse_status: str
    parse_method: Optional[str] = None
    duplicate_status: str
    raw_text: Optional[str] = None
    created_at: Optional[str] = None

    class Config:
        from_attributes = True


class ResumeListOut(BaseModel):
    total: int
    items: List[ResumeOut]


class TagUpdate(BaseModel):
    tags: List[str]
