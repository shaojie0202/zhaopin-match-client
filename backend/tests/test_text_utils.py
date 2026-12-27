"""文本工具单元测试"""
import pytest
from app.utils.text import (
    mask_phone, mask_email, to_json_array, from_json_array,
    normalize_text, extract_identity_fields,
)


def test_mask_phone():
    assert mask_phone("13812345678") == "138****5678"
    assert mask_phone("") == ""
    assert mask_phone(None) is None


def test_mask_email():
    assert mask_email("zhangsan@example.com") == "z***n@example.com"
    assert mask_email("ab@example.com") == "a*@example.com"
    assert mask_email(None) is None
    assert mask_email("invalid") == "invalid"


def test_json_array_roundtrip():
    original = ["Python", "Java"]
    encoded = from_json_array(original)
    assert to_json_array(encoded) == original


def test_to_json_array_invalid():
    assert to_json_array(None) == []
    assert to_json_array("not json") == []
    assert to_json_array("123") == []


def test_normalize_text():
    assert normalize_text("Hello  World") == "helloworld"
    assert normalize_text("") == ""


def test_extract_identity_fields():
    text = "姓名：张三 手机：13812345678 邮箱：zhangsan@example.com"
    result = extract_identity_fields(text)
    assert result["phone"] == "13812345678"
    assert result["email"] == "zhangsan@example.com"
