"""JD 相关 Schema"""
from pydantic import BaseModel, Field
from typing import Optional, List


class JDCreate(BaseModel):
    title: str
    text: str
    requirements: Optional[str] = None
    tags: Optional[List[str]] = None
    # V2.0 五维权重
    weight_hard: int = Field(default=20, ge=0, le=100)
    weight_skill: int = Field(default=35, ge=0, le=100)
    weight_industry: int = Field(default=15, ge=0, le=100)
    weight_stability: int = Field(default=10, ge=0, le=100)
    weight_salary_location: int = Field(default=20, ge=0, le=100)
    # V2.0 硬性条件
    min_education: Optional[str] = None
    min_years: Optional[int] = None
    required_major: Optional[str] = None
    required_certificates: Optional[List[str]] = None
    # V2.0 匹配基准
    target_industry: Optional[str] = None
    salary_range: Optional[str] = None
    work_location: Optional[str] = None
    # V2.1 需求人数
    headcount: Optional[int] = Field(default=1, ge=1)


class JDUpdate(BaseModel):
    title: Optional[str] = None
    text: Optional[str] = None
    requirements: Optional[str] = None
    tags: Optional[List[str]] = None
    weight_hard: Optional[int] = Field(default=None, ge=0, le=100)
    weight_skill: Optional[int] = Field(default=None, ge=0, le=100)
    weight_industry: Optional[int] = Field(default=None, ge=0, le=100)
    weight_stability: Optional[int] = Field(default=None, ge=0, le=100)
    weight_salary_location: Optional[int] = Field(default=None, ge=0, le=100)
    min_education: Optional[str] = None
    min_years: Optional[int] = None
    required_major: Optional[str] = None
    required_certificates: Optional[List[str]] = None
    target_industry: Optional[str] = None
    salary_range: Optional[str] = None
    work_location: Optional[str] = None
    headcount: Optional[int] = Field(default=None, ge=1)


class JDOut(BaseModel):
    id: int
    title: str
    text: str
    requirements: Optional[str] = None
    tags: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None

    class Config:
        from_attributes = True
