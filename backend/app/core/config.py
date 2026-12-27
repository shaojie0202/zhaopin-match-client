"""应用配置 - 全部本地化，无任何外部服务"""
from pathlib import Path
import os

# 应用数据根目录：环境变量优先（exe 打包场景指向 exe 所在目录），
# 未设置时回退到源码 backend 目录（开发场景）。
# 数据库/简历目录统一为 <应用根目录>/data/
_env_app_dir = os.environ.get("LOCALAI_APP_DIR")
APP_DIR = Path(_env_app_dir).resolve() if _env_app_dir else Path(__file__).resolve().parent.parent.parent

# 数据库
DB_PATH = APP_DIR / "data" / "recruit.db"
UPLOAD_DIR = APP_DIR / "data" / "resumes"

# Ollama 本地服务
OLLAMA_BASE_URL = "http://localhost:11434"
LLM_MODEL = "qwen2.5:7b"
EMBEDDING_MODEL = "bge-m3"

# 去重阈值
DEDUPE_EXACT_THRESHOLD = 0.98
DEDUPE_SUSPECT_THRESHOLD = 0.85

# 上传限制
MAX_FILE_SIZE = 20 * 1024 * 1024  # 20MB
ALLOWED_EXTENSIONS = {".pdf", ".docx"}

# 匹配
MATCH_TOP_N_REASON = 10  # 生成 LLM 理由的 Top-N 数量
# 归集阈值：总分达到该值的简历才自动挂到所匹配的职位下（60 = B 级起）
MATCH_COLLECT_SCORE = 60

# V2.4 简历库归属（筛重 → 暂存库 → AI 分级入库）
LIBRARY_PENDING = "待筛重"        # 刚导入，等待筛重与人工处理
LIBRARY_STAGING = "暂存库"        # 人工处理完，按岗位归集，等待人工触发 AI 筛选
LIBRARY_CANDIDATE = "候选人库"    # S / A
LIBRARY_TALENT = "人才库"         # B
LIBRARY_SCREENING = "甄别库"      # C
LIBRARY_DISCARDED = "重复丢弃"    # 人工判定为重复副本，不进任何岗位暂存库
ALL_LIBRARIES = (
    LIBRARY_PENDING, LIBRARY_STAGING, LIBRARY_CANDIDATE,
    LIBRARY_TALENT, LIBRARY_SCREENING, LIBRARY_DISCARDED,
)

# 分级阈值（按总分定级）
GRADE_S_SCORE = 85
GRADE_A_SCORE = 75
GRADE_B_SCORE = 60

# V2.6 BARS 行为锚定判档
BARS_ENGINE_RULE = "rule"        # 纯规则判档：可批量、离线
BARS_ENGINE_LLM = "llm"          # 全部走 LLM 按评分卡判档
BARS_ENGINE_HYBRID = "hybrid"    # 规则判档 + 高潜候选人 LLM 复核（默认）
BARS_ENGINES = (BARS_ENGINE_RULE, BARS_ENGINE_LLM, BARS_ENGINE_HYBRID)
BARS_ENGINE_DEFAULT = BARS_ENGINE_HYBRID
BARS_CONFIDENCE_MIN = 70         # 置信度低于该值标记「需人工复核」
BARS_LLM_REVIEW_TOP_N = 8        # hybrid 模式下按规则分排序，前 N 名调 LLM 复核

# 模型接入默认配置：本地 Ollama 优先，云端走 OpenAI 兼容协议
MODEL_PROVIDER_LOCAL = "local"
MODEL_PROVIDER_CLOUD = "cloud"
DEFAULT_SETTINGS = {
    "model_provider": MODEL_PROVIDER_LOCAL,
    "local_base_url": OLLAMA_BASE_URL,
    "local_model": LLM_MODEL,
    "cloud_base_url": "",
    "cloud_api_key": "",
    "cloud_model": "",
    "bars_engine": BARS_ENGINE_DEFAULT,
    "bars_confidence_min": str(BARS_CONFIDENCE_MIN),
    "bars_llm_top_n": str(BARS_LLM_REVIEW_TOP_N),
}

# 确保目录存在
DB_PATH.parent.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
