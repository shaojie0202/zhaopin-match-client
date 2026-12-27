"""模型设置 API - 本地 Ollama / 云端 OpenAI 兼容 API"""
from pydantic import BaseModel
from fastapi import APIRouter
from typing import Optional

from app.core.config import (
    MODEL_PROVIDER_LOCAL, MODEL_PROVIDER_CLOUD, BARS_ENGINES, BARS_ENGINE_DEFAULT,
    BARS_CONFIDENCE_MIN, BARS_LLM_REVIEW_TOP_N,
)
from app.schemas.common import ok
from app.services import settings_service
from app.services.llm_service import llm_service

router = APIRouter(prefix="/api/v1/settings", tags=["设置"])

EDITABLE_KEYS = (
    "model_provider", "local_base_url", "local_model",
    "cloud_base_url", "cloud_api_key", "cloud_model",
    "bars_engine", "bars_confidence_min", "bars_llm_top_n",
)


class ModelSettingsIn(BaseModel):
    model_provider: Optional[str] = None
    local_base_url: Optional[str] = None
    local_model: Optional[str] = None
    cloud_base_url: Optional[str] = None
    cloud_api_key: Optional[str] = None
    cloud_model: Optional[str] = None
    bars_engine: Optional[str] = None
    bars_confidence_min: Optional[int] = None
    bars_llm_top_n: Optional[int] = None


@router.get("/model")
def get_model_settings():
    raw = settings_service.get_all()
    return ok({
        "model_provider": raw.get("model_provider", MODEL_PROVIDER_LOCAL),
        "local_base_url": raw.get("local_base_url", ""),
        "local_model": raw.get("local_model", ""),
        "cloud_base_url": raw.get("cloud_base_url", ""),
        "cloud_api_key": settings_service.mask_secret(raw.get("cloud_api_key", "")),
        "cloud_model": raw.get("cloud_model", ""),
        "bars_engine": raw.get("bars_engine") or BARS_ENGINE_DEFAULT,
        "bars_confidence_min": int(raw.get("bars_confidence_min") or BARS_CONFIDENCE_MIN),
        "bars_llm_top_n": int(raw.get("bars_llm_top_n") or BARS_LLM_REVIEW_TOP_N),
        "available": llm_service.is_available(),
        "current": llm_service.current_config() | {
            "api_key": settings_service.mask_secret(raw.get("cloud_api_key", ""))
        },
    })


@router.put("/model")
def update_model_settings(payload: ModelSettingsIn):
    data = payload.model_dump(exclude_none=True)
    if data.get("model_provider") not in (None, MODEL_PROVIDER_LOCAL, MODEL_PROVIDER_CLOUD):
        return ok(None, "模型类型无效")
    if data.get("bars_engine") not in (None, *BARS_ENGINES):
        return ok(None, "BARS 判档引擎无效")
    # 前端回传脱敏值时视为未修改，保留原密钥
    if "cloud_api_key" in data and "***" in str(data["cloud_api_key"]):
        data.pop("cloud_api_key")
    settings_service.set_many({k: v for k, v in data.items() if k in EDITABLE_KEYS})
    return get_model_settings()


@router.get("/model/providers")
def list_providers():
    return ok([
        {
            "value": MODEL_PROVIDER_LOCAL,
            "label": "本地模型（Ollama）",
            "hint": "数据不出本机，默认使用 qwen2.5:7b",
        },
        {
            "value": MODEL_PROVIDER_CLOUD,
            "label": "云端 API（OpenAI 兼容）",
            "hint": "兼容 DeepSeek / 通义 / Kimi / OpenAI，填写地址与密钥即可",
        },
    ])


@router.post("/model/test")
def test_model_connection():
    return ok(llm_service.test_connection())
