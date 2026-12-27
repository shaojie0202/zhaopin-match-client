"""文本处理工具：脱敏、JSON 数组、相似度"""
import hashlib
import json
import re
from typing import List, Optional


def mask_phone(phone: Optional[str]) -> Optional[str]:
    """手机号中间4位脱敏"""
    if not phone:
        return phone
    digits = re.sub(r"\D", "", phone)
    if len(digits) >= 7:
        return digits[:3] + "****" + digits[-4:]
    return phone


def mask_email(email: Optional[str]) -> Optional[str]:
    """邮箱用户名部分脱敏"""
    if not email or "@" not in email:
        return email
    local, domain = email.split("@", 1)
    if len(local) <= 2:
        masked = local[0] + "*"
    else:
        masked = local[0] + "***" + local[-1]
    return f"{masked}@{domain}"


def to_json_array(value: Optional[str]) -> List[str]:
    """数据库 JSON 字符串转列表"""
    if not value:
        return []
    try:
        parsed = json.loads(value)
        return parsed if isinstance(parsed, list) else []
    except (json.JSONDecodeError, TypeError):
        return []


def from_json_array(value: Optional[List[str]]) -> Optional[str]:
    """列表转数据库 JSON 字符串"""
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False)


def normalize_text(text: str) -> str:
    """文本归一化：去空白、统一大小写"""
    if not text:
        return ""
    return re.sub(r"\s+", "", text).lower()


# 招聘网站导出 PDF 夹带的页眉页脚与操作提示：不是简历内容，算正文哈希前先剔掉。
# 同一个人从智联、BOSS 各下一份，正文一样、页眉不同——剔掉才能认出是同一份简历。
_HASH_NOISE = ("扫码", "点击此处", "虚拟电话", "简历下载于", "应聘企业", "归属地",
               "支持: 微信", "支持：微信", "电脑端查看", "重新获取", "刷新",
               "仅限通过", "本简历由", "简历编号", "打印时间")


def content_hash(text: str) -> str:
    """简历正文哈希：剔除站点页眉页脚 + 修双字重复 + 去全部空白后取 sha256。

    与 file_hash（文件字节哈希）不同：同一个人重排版、换网站重新下载，
    文件哈希必然不同，正文哈希仍能对上，这是判「同一份简历」的关键依据。
    """
    raw = (text or "").replace("\x00", "\n")
    if not raw.strip():
        return ""
    lines = [ln for ln in raw.splitlines()
             if ln.strip() and not any(n in ln for n in _HASH_NOISE)]
    body = undo_double_char("".join(lines))
    body = re.sub(r"[\s\u3000]+", "", body).lower()
    if not body:
        return ""
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


# 学历关键词（按从高到低）
_EDU_KEYWORDS = ["博士", "硕士", "研究生", "本科", "学士", "大专", "专科", "高中", "中专", "初中"]


def normalize_education(text: Optional[str]) -> tuple:
    """清洗学历字段，返回 (纯学历, 从中学到的专业)

    现实问题：LLM 有时把"计算机科学与技术 本科"整个塞进 education，
    导致学历匹配与专业匹配都出错。此函数拆出纯学历词，并把专业部分还回去。
    """
    if not text:
        return None, None
    s = str(text).strip()
    found_edu = None
    for kw in _EDU_KEYWORDS:
        if kw in s:
            found_edu = kw
            break
    if not found_edu:
        return None, None
    # 去掉学历词及其修饰，剩下部分视作专业（如"计算机科学与技术"）
    major_part = s.replace(found_edu, "").strip(" :：,，()（）-")
    return found_edu, (major_part or None)


def undo_double_char(text: str) -> str:
    """修复智联简历 PDF 文字层的“双字重复”渲染缺陷。

    现象：原文被渲染成“齐齐利利华华”“支支持持::”“应应聘聘职职位位”，
    直接抽取会得到“齐齐利利华华”这种错姓名、以及 21 位粘连电话。
    仅当文本中成对重复字符占比明显偏高时才启用，避免误伤正常简历。
    """
    if not text:
        return text
    sample = text[:4000]
    pairs = 0
    i = 0
    while i + 1 < len(sample):
        if sample[i] == sample[i + 1]:
            pairs += 1
            i += 2
        else:
            i += 1
    # 成对重复占比超过 18% 视为双字重复文本
    if len(sample) < 8 or pairs / (len(sample) / 2) < 0.18:
        return text
    out = []
    i = 0
    while i < len(text):
        if i + 1 < len(text) and text[i] == text[i + 1]:
            out.append(text[i])
            i += 2
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def extract_identity_fields(text: str) -> dict:
    """用正则提取身份字段（LLM 抽取的兜底）。

    支持：带空格/横杠的虚拟电话（130****5747）、双字重复文本先还原再抽取、
    避免把 21 位粘连号码当成电话。
    """
    result = {}
    if not text:
        return result
    cleaned = undo_double_char(text)
    # 带空格/横杠的 11 位手机号，如 130****5747 / 138-0013-8000
    phone_match = re.search(r"(?<!\d)(1[3-9]\d[\s\-]?\d{4}[\s\-]?\d{4})(?!\d)", cleaned)
    if phone_match:
        result["phone"] = re.sub(r"\D", "", phone_match.group(1))
    else:
        # 无分隔的 11 位，且前后不能紧邻数字（避免 21 位粘连串）
        m = re.search(r"(?<!\d)(1[3-9]\d{9})(?!\d)", cleaned)
        if m:
            result["phone"] = m.group(1)
    email_match = re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", cleaned)
    if email_match:
        result["email"] = email_match.group()
    return result
