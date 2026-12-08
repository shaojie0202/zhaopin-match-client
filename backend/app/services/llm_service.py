"""LLM 服务 - 本地 Ollama / 云端 OpenAI 兼容 API 双通道"""
import json
import re
import requests

from app.core.config import (
    OLLAMA_BASE_URL, LLM_MODEL, MODEL_PROVIDER_LOCAL, MODEL_PROVIDER_CLOUD,
)
from app.core.exceptions import AIServiceError
from app.services import settings_service


class LLMService:
    def __init__(self, base_url: str = None, model: str = None):
        # 兼容旧调用：显式传入时优先使用；否则每次调用时从设置读取（热切换）
        self.base_url = base_url
        self.model = model

    def current_config(self) -> dict:
        s = settings_service.get_all()
        provider = s.get("model_provider") or MODEL_PROVIDER_LOCAL
        if provider == MODEL_PROVIDER_CLOUD:
            return {
                "provider": provider,
                "base_url": (s.get("cloud_base_url") or "").rstrip("/"),
                "model": s.get("cloud_model") or "",
                "api_key": s.get("cloud_api_key") or "",
            }
        return {
            "provider": provider,
            "base_url": (self.base_url or s.get("local_base_url") or OLLAMA_BASE_URL).rstrip("/"),
            "model": self.model or s.get("local_model") or LLM_MODEL,
            "api_key": "",
        }

    def is_available(self) -> bool:
        """检查当前选中的模型是否可用"""
        cfg = self.current_config()
        if cfg["provider"] == MODEL_PROVIDER_CLOUD:
            # 云端只校验配置完整，连通性由设置页「测试连接」实测，避免健康检查打外网
            return bool(cfg["base_url"] and cfg["model"] and cfg["api_key"])
        try:
            resp = requests.get(f"{cfg['base_url']}/api/tags", timeout=3)
            return resp.status_code == 200
        except requests.RequestException:
            return False

    def test_connection(self, timeout: int = 20) -> dict:
        """实测当前模型能否生成文本"""
        cfg = self.current_config()
        try:
            text = self.generate("只回复两个字：正常", timeout=timeout)
        except AIServiceError as e:
            return {"ok": False, "provider": cfg["provider"], "message": str(e)}
        return {
            "ok": bool(text and text.strip()),
            "provider": cfg["provider"],
            "model": cfg["model"],
            "message": "连接正常" if text and text.strip() else "模型返回为空",
        }

    def generate(self, prompt: str, timeout: int = 120) -> str:
        """调用当前选中的 LLM 生成文本"""
        cfg = self.current_config()
        if cfg["provider"] == MODEL_PROVIDER_CLOUD:
            if not cfg["base_url"] or not cfg["model"] or not cfg["api_key"]:
                raise AIServiceError("云端模型未配置完整，请在设置页填写 API 地址、密钥和模型名")
            url = cfg["base_url"]
            if not url.endswith("/chat/completions"):
                url += "/chat/completions"
            try:
                resp = requests.post(
                    url,
                    headers={
                        "Authorization": f"Bearer {cfg['api_key']}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": cfg["model"],
                        "messages": [{"role": "user", "content": prompt}],
                        "temperature": 0.3,
                        "stream": False,
                    },
                    timeout=timeout,
                )
                resp.raise_for_status()
                data = resp.json()
                choices = data.get("choices") or []
                if not choices:
                    raise AIServiceError("云端模型未返回内容")
                return choices[0].get("message", {}).get("content", "")
            except (requests.RequestException, ValueError, KeyError, IndexError) as e:
                raise AIServiceError(f"云端模型调用失败: {e}")
        try:
            resp = requests.post(
                f"{cfg['base_url']}/api/generate",
                json={"model": cfg["model"], "prompt": prompt, "stream": False},
                timeout=timeout,
            )
            resp.raise_for_status()
            return resp.json().get("response", "")
        except requests.RequestException as e:
            raise AIServiceError(f"本地模型调用失败: {e}")

    def extract_resume_info(self, text: str) -> dict:
        """从简历文本抽取结构化信息"""
        prompt = f"""你是一个简历信息抽取助手。请从下面的简历文本中抽取信息，只输出 JSON（不要任何解释文字），字段如下：
{{
  "name": "姓名",
  "phone": "手机号",
  "email": "邮箱",
  "skills": ["技能1", "技能2"],
  "experience_years": 数字（工作年限，无法确定填0）,
  "education": "最高学历（如 本科/硕士/大专/博士）",
  "major": "专业（如 计算机科学与技术）",
  "industry": "所在行业（如 互联网/金融/制造业/教育，根据工作经历判断）",
  "expected_salary": "期望薪资（原文，如 15-20K，没写填空字符串）",
  "expected_location": "期望工作地点（如 北京/上海/深圳，没写填空字符串）",
  "company_history": [{{"company":"公司名","title":"职位","years":"任职时长如3年"}}],
  "certificates": ["证书1", "证书2"],
  "age": 数字（年龄，能算出就填，否则填0）,
  "gender": "性别（男/女，没写填空字符串）",
  "summary": "50字以内个人简介"
}}

重要：
1. 简历里没写的字段填空字符串""、空数组[]或0，不要编造。
2. 部分简历文字层有“双字重复”缺陷（如“齐齐利利华华”实为“齐利华”），请按正常中文理解还原后再抽取。
3. 电话可能是虚拟号带空格（如“130****5747”），phone 只保留 11 位纯数字。
4. education 只填学历词本身（大专/本科/硕士/博士），不要把专业塞进来；专业填在 major。
5. experience_years 根据工作经历起止时间推算总年限，只填数字。
6. skills 要列出原文出现的专业技能，最多 15 项，不要写“精通”“熟练”等副词，也不要空泛词。

简历文本：
{text[:6000]}

只输出 JSON："""
        response = self.generate(prompt)
        return self._parse_json(response)

    def generate_jd_draft(self, title: str, hints: str = "") -> dict:
        """按职位名称生成通用 JD 草稿（岗位职责 + 任职要求 + 可选硬性条件）"""
        extra = f"\n补充说明（来自用人部门，需体现）：{hints[:300]}" if hints else ""
        prompt = f"""你是资深招聘专员。请为「{title}」这个岗位撰写一份通用、专业、可直接使用的 JD 草稿。
{extra}

只输出 JSON（不要任何解释文字、不要 markdown 代码块），字段如下：
{{
  "responsibilities": ["岗位职责1", "岗位职责2", "岗位职责3", "岗位职责4", "岗位职责5"],
  "requirements": ["任职要求1", "任职要求2", "任职要求3", "任职要求4", "任职要求5"],
  "tags": ["核心技能标签1", "标签2", "标签3", "标签4"],
  "min_education": "最低学历，只能是大专/本科/硕士/博士之一",
  "min_years": 数字（最低工作年限，应届填0）,
  "required_major": "对口专业，没有明确对口专业填空字符串",
  "target_industry": "目标行业，如 互联网/制造业/建筑/金融",
  "salary_range": "参考薪资范围，如 15-25K，不确定填空字符串"
}}

要求：
1. 岗位职责要写具体工作内容，4-6 条，每条 15-40 字，不要空话套话。
2. 任职要求包含学历、年限、专业技能、软素质，4-6 条，每条 15-40 字。
3. 内容要贴合「{title}」这个岗位的真实用人标准，不要编造公司信息。

只输出 JSON："""
        response = self.generate(prompt, timeout=180)
        data = self._parse_json(response)
        if not data:
            raise AIServiceError("AI 未能生成有效的 JD 内容，请重试或手动填写")
        # 结构化拼装正文，保证「岗位职责 / 任职要求」两段式
        resp_list = [str(x).strip() for x in (data.get("responsibilities") or []) if str(x).strip()]
        req_list = [str(x).strip() for x in (data.get("requirements") or []) if str(x).strip()]
        blocks = []
        if resp_list:
            blocks.append("岗位职责：\n" + "\n".join(f"{i + 1}. {x}" for i, x in enumerate(resp_list)))
        if req_list:
            blocks.append("任职要求：\n" + "\n".join(f"{i + 1}. {x}" for i, x in enumerate(req_list)))
        text = "\n\n".join(blocks) or str(data.get("text") or "").strip()
        if not text:
            raise AIServiceError("AI 返回内容为空，请重试")
        years = data.get("min_years")
        try:
            years = int(years) if years not in (None, "") else None
        except (TypeError, ValueError):
            years = None
        return {
            "text": text,
            "tags": [str(t).strip() for t in (data.get("tags") or []) if str(t).strip()][:10],
            "min_education": (data.get("min_education") or "").strip() or None,
            "min_years": years,
            "required_major": (data.get("required_major") or "").strip() or None,
            "target_industry": (data.get("target_industry") or "").strip() or None,
            "salary_range": (data.get("salary_range") or "").strip() or None,
        }

    def generate_match_reason(self, jd_text: str, resume_text: str, score: float) -> str:
        """生成匹配理由"""
        prompt = f"""你是招聘助手。根据岗位要求和简历内容，用中文简要说明匹配点和差距（100字以内）。

岗位要求：
{jd_text[:2000]}

简历内容：
{resume_text[:3000]}

匹配分数：{score:.0f}/100

只输出理由文字："""
        try:
            return self.generate(prompt, timeout=90).strip()
        except AIServiceError:
            return f"语义匹配分数 {score:.0f}（AI 理由生成失败）"

    def _parse_json(self, text: str) -> dict:
        """解析 LLM 输出中的 JSON，带容错"""
        # 尝试直接解析
        text = text.strip()
        # 去掉 markdown 代码块
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass
        # 提取第一个 JSON 对象
        match = re.search(r"\{[\s\S]*\}", text)
        if match:
            try:
                return json.loads(match.group())
            except json.JSONDecodeError:
                pass
        return {}


# 全局单例
llm_service = LLMService()
