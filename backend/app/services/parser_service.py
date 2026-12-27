"""文档解析服务 - PDF/Word/OCR 自动分流"""
import hashlib
import re
from pathlib import Path
from app.core.config import UPLOAD_DIR
from app.services.llm_service import llm_service
from app.utils.text import (
    content_hash, extract_identity_fields, from_json_array, normalize_education,
    undo_double_char,
)


def file_sha256(file_path: str) -> str:
    """计算文件 SHA256"""
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_docx(file_path: str) -> str:
    """解析 Word 文档"""
    from docx import Document
    doc = Document(file_path)
    parts = [p.text for p in doc.paragraphs if p.text.strip()]
    # 表格内容
    for table in doc.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    return "\n".join(parts)


def is_scanned_pdf(file_path: str) -> bool:
    """判断 PDF 是否为扫描版（文字层为空或极少）"""
    import pdfplumber
    try:
        with pdfplumber.open(file_path) as pdf:
            total_chars = 0
            for page in pdf.pages[:3]:  # 抽样前3页
                total_chars += len(page.extract_text() or "")
            return total_chars < 50
    except Exception:
        return True


def parse_pdf_text(file_path: str) -> str:
    """解析文字版 PDF"""
    import pdfplumber
    parts = []
    with pdfplumber.open(file_path) as pdf:
        for page in pdf.pages:
            text = page.extract_text() or ""
            if text.strip():
                parts.append(text)
    return "\n".join(parts)


def parse_pdf_ocr(file_path: str) -> str:
    """OCR 解析扫描版 PDF（RapidOCR，随安装包分发）"""
    try:
        import fitz  # PyMuPDF
        from rapidocr_onnxruntime import RapidOCR
    except ImportError as e:
        raise RuntimeError(
            f"扫描版 PDF 需要 OCR 支持，但当前安装包未包含该组件。"
            f"请重新安装完整版，或执行: pip install 'rapidocr_onnxruntime>=1.2.0,<1.3'（缺失: {e.name}）"
        )

    # RapidOCR 内部用「包目录 / models/xxx.onnx」拼接模型路径。
    # PyInstaller 解包后 models/ 会随包落在 _internal 下，结构不变即可自动命中，
    # 无需额外传参（传目录反而会拼错）。
    ocr = RapidOCR()
    parts = []
    doc = fitz.open(file_path)
    for page in doc:
        pix = page.get_pixmap(matrix=fitz.Matrix(2, 2))  # 2x 分辨率
        img_bytes = pix.tobytes("png")
        result, _ = ocr(img_bytes)
        if result:
            parts.append("\n".join([item[1] for item in result]))
    doc.close()
    return "\n".join(parts)


def parse_resume(file_path: str, use_llm: bool = True) -> dict:
    """解析简历主入口：自动分流 + 结构化抽取"""
    ext = Path(file_path).suffix.lower()
    method = ""
    if ext == ".docx":
        text = parse_docx(file_path)
        method = "docx"
    elif ext == ".pdf":
        if is_scanned_pdf(file_path):
            text = parse_pdf_ocr(file_path)
            method = "pdf_ocr"
        else:
            text = parse_pdf_text(file_path)
            method = "text"
    else:
        raise ValueError(f"不支持的文件类型: {ext}")

    # V2.5：先修复智联 PDF 文字层的“双字重复”缺陷（齐齐利利华华 → 齐利华）。
    # 清洗后文本既用于展示，也用于 LLM/正则抽取，避免错姓名与 21 位粘连电话。
    text = undo_double_char(text)

    # LLM 结构化抽取，失败则用正则兜底
    structured = {}
    if use_llm and text.strip():
        try:
            structured = llm_service.extract_resume_info(text)
        except Exception:
            structured = {}
    # 对 LLM 抽出的文本字段也做一次清洗（LLM 可能照抄了重复文本）
    for f in ("name", "education", "major", "industry", "expected_salary",
              "expected_location", "gender", "summary"):
        if structured.get(f):
            structured[f] = undo_double_char(str(structured[f]))
    # 正则兜底身份字段
    identity = extract_identity_fields(text)
    for key, value in identity.items():
        if not structured.get(key):
            structured[key] = value
    # 姓名再兜底：LLM 可能错抽，用清洗文本里紧邻“应聘职位/姓名”等锚点的短词校正
    if not structured.get("name"):
        m = re.search(r"(?:姓名[:：]?\s*)([\u4e00-\u9fa5]{2,4})", text)
        if m:
            structured["name"] = m.group(1)

    skills = structured.get("skills", [])
    if isinstance(skills, str):
        skills = [s.strip() for s in skills.split(",") if s.strip()]

    import json
    company_history = structured.get("company_history", [])
    if isinstance(company_history, str):
        try:
            company_history = json.loads(company_history)
        except (json.JSONDecodeError, TypeError):
            company_history = []
    certificates = structured.get("certificates", [])
    if isinstance(certificates, str):
        certificates = [s.strip() for s in certificates.split(",") if s.strip()]

    # 清洗学历：LLM 有时把"计算机科学与技术 本科"整个塞进 education，拆出纯学历+专业
    education_raw = structured.get("education")
    education, edu_major = normalize_education(education_raw)
    major = (structured.get("major") or "").strip() or edu_major

    return {
        "raw_text": text,
        "name": structured.get("name") or None,
        "phone": structured.get("phone") or None,
        "email": structured.get("email") or None,
        "skills": skills,
        "experience_years": structured.get("experience_years") or 0,
        "education": education,
        "summary": structured.get("summary") or None,
        "major": major,
        "industry": structured.get("industry") or None,
        "expected_salary": structured.get("expected_salary") or None,
        "expected_location": structured.get("expected_location") or None,
        "company_history": company_history,
        "certificates": certificates,
        "age": structured.get("age") or None,
        "gender": structured.get("gender") or None,
        "parse_method": method,
        "file_hash": file_sha256(file_path),
        # V2.11 正文哈希：判「同一份简历」靠它，不靠文件名（换网站重下文件名必变）
        "content_hash": content_hash(text),
    }
