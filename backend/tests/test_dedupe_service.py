"""去重服务单元测试"""
from types import SimpleNamespace
from app.services.dedupe_service import scan_duplicates, _text_similarity
from app.services.embedding_service import embedding_service


def make_resume(id, name, phone, email, text, file_hash=None):
    return SimpleNamespace(
        id=id, name=name, phone=phone, email=email,
        raw_text=text, file_hash=file_hash, duplicate_status="normal",
    )


def test_text_similarity():
    assert _text_similarity("hello world", "hello world") == 1.0
    assert _text_similarity("abc", "xyz") == 0.0
    assert 0 < _text_similarity("abcdef", "abcdeg") < 1


def test_exact_duplicate_detection():
    text = "张三 Python工程师 5年经验 本科"
    resumes = [
        make_resume(1, "张三", "13800138000", "z@example.com", text, "hash1"),
        make_resume(2, "张三", "13800138000", "z@example.com", text, "hash1"),
        make_resume(3, "李四", "13900139000", "l@example.com", "李四 Java工程师", "hash2"),
    ]
    report = scan_duplicates(resumes)
    assert len(report["exact_groups"]) == 1
    assert len(report["exact_groups"][0]["resumes"]) == 2


def test_suspect_same_person_detection():
    resumes = [
        make_resume(1, "王五", "13700137000", "w@example.com", "王五 2020-2023 A公司 Python开发"),
        make_resume(2, "王五", "13700137000", "w@example.com", "王五 2023-2025 B公司 Java开发"),
    ]
    report = scan_duplicates(resumes)
    assert len(report["suspect_groups"]) >= 1
    group = report["suspect_groups"][0]
    assert group["match_field"] == "phone"


def test_suspect_survives_exact_group():
    """回归 B-03：完全重复组的组长必须留在池中，否则同人不同版本漏报"""
    text = "张三 Python工程师 5年经验"
    resumes = [
        make_resume(1, "张三", "13800138000", "z@example.com", text, "hash1"),
        make_resume(2, "张三", "13800138000", "z@example.com", text, "hash1"),  # 完全重复
        make_resume(3, "张三", "13800138000", "z@example.com", "张三 Python工程师 6年经验 Redis", "hash3"),  # 同人不同版本
    ]
    report = scan_duplicates(resumes)
    assert len(report["exact_groups"]) == 1
    assert len(report["suspect_groups"]) >= 1, "同人不同版本不应因完全重复组而漏报"
    assert report["suspect_groups"][0]["match_field"] == "phone"


def test_no_duplicates():
    resumes = [
        make_resume(1, "A", "13800138001", "a@x.com", "完全不同内容AAAA"),
        make_resume(2, "B", "13800138002", "b@x.com", "另一个人的简历BBBB"),
    ]
    report = scan_duplicates(resumes)
    assert len(report["exact_groups"]) == 0
    assert len(report["suspect_groups"]) == 0


def test_cosine_similarity_matrix():
    import numpy as np
    a = np.array([[1, 0], [0, 1]], dtype=np.float32)
    b = np.array([[1, 0]], dtype=np.float32)
    sims = embedding_service.cosine_similarity_matrix(a, b)
    assert sims.shape == (2, 1)
    assert abs(sims[0][0] - 1.0) < 0.01
    assert abs(sims[1][0]) < 0.01
