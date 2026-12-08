"""公共响应格式"""
from pydantic import BaseModel
from typing import Any, Optional


class ApiResponse(BaseModel):
    code: int = 200
    message: str = "success"
    data: Any = None
    timestamp: int


def ok(data: Any = None, message: str = "success") -> dict:
    import time
    return {
        "code": 200,
        "message": message,
        "data": data,
        "timestamp": int(time.time() * 1000),
    }


def fail(code: int, message: str, errors: Optional[list] = None) -> dict:
    import time
    result = {
        "code": code,
        "message": message,
        "data": None,
        "timestamp": int(time.time() * 1000),
    }
    if errors:
        result["errors"] = errors
    return result
