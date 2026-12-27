"""来源自动识别单测（V2.10）

核心断言不是「能认出来」，而是「不该认的绝不认」：
企业名里带「智联」、简历里写「应届生」，都必须留在未标注。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services import source_service as ss


def g(fn, raw):
    return ss.detect(fn, raw)


# ---------------------------------------------------------------------------
# 真实样本：智联导出的简历
# ---------------------------------------------------------------------------
def test_zhaopin_by_filename_and_header():
    fn = "周五郭菁芸_25岁_设备机修工_南阳_智联简历_20382.pdf"
    raw = ("扫码获取最新联系方式\nID：dzFXw3\n支持: 微信 智联App\n"
           "简历下载于：2026年09月13日17:14:17\n点击此处在电脑端查看简历\n郭菁芸")
    r = g(fn, raw)
    assert r["channel"] == "智联招聘"
    assert r["auto_ok"] is True
    assert r["confidence"] >= ss.AUTO_MIN
    assert "智联简历" in r["evidence"]


def test_ocr_spaces_still_match():
    # PDF 抽取常把文案拆成「智 联 A p p」
    raw = "支持: 微信 智 联 A p p\n简历下载于：2025年01月01日\n张三"
    r = g("张三.pdf", raw)
    assert r["channel"] == "智联招聘"
    assert r["auto_ok"] is True


def test_header_only_zhaopin_is_enough():
    # 只有页眉文案、文件名无标识，也应能判定
    raw = "点击此处在电脑端查看简历\n扫码获取人才最新简历\n李四 男 30岁"
    r = g("李四.pdf", raw)
    assert r["channel"] == "智联招聘"


# ---------------------------------------------------------------------------
# 负例：不能误判
# ---------------------------------------------------------------------------
def test_company_named_zhilian_is_not_source():
    raw = "工作经历\n智联科技有限公司 运维工程师\n2020-2024 负责服务器维护"
    r = g("张伟_简历.pdf", raw)
    assert r["channel"] == ss.UNKNOWN
    assert r["auto_ok"] is False


def test_fresh_graduate_is_not_a_source():
    # 「应届生」是身份描述，只有「应届生求职网」才是来源
    raw = "自我评价\n应届生，学习能力强，可立即到岗"
    r = g("李娜简历.pdf", raw)
    assert r["channel"] == ss.UNKNOWN


def test_plain_resume_without_marks():
    r = g("吴磊.pdf", "吴磊\n工作经历 某公司 会计")
    assert r["channel"] == ss.UNKNOWN
    assert r["confidence"] == 0
    assert r["evidence"] == ""


# ---------------------------------------------------------------------------
# 其他来源与投递方式
# ---------------------------------------------------------------------------
def test_boss_by_filename():
    r = g("王强_BOSS直聘_运营.pdf", "王强 工作经历 某公司运营")
    assert r["channel"] == "BOSS直聘"
    assert r["auto_ok"] is True


def test_referral_and_headhunter():
    assert g("内推_孙浩.pdf", "孙浩 男 30岁")["channel"] == "内推"
    r = g("周杰.pdf", "周杰\n内部推荐人：李经理\n工作经历 某厂")
    assert r["channel"] == "内推" and r["auto_ok"] is True
    assert g("郑爽_猎聘.pdf", "郑爽 财务经理\n猎聘网推荐")["channel"] == "猎聘"


def test_weak_signal_not_auto():
    # 正文提一句来源、无页眉证据：只作弱提示，不自动落库
    raw = "工作经历 某公司\n" + "填充内容" * 60 + "\n曾通过智联招聘找到上一份工作"
    r = g("某人.pdf", raw)
    assert r["auto_ok"] is False
    assert "弱信号" in r["evidence"]


# ---------------------------------------------------------------------------
# 落库覆盖规则
# ---------------------------------------------------------------------------
class _R:
    def __init__(self, **kw):
        self.file_name = kw.get("file_name")
        self.raw_text = kw.get("raw_text")
        self.source_channel = kw.get("source_channel")
        self.source_auto = None
        self.source_confidence = None
        self.source_evidence = None
        self.source_locked = kw.get("source_locked", 0)


def test_apply_overwrites_placeholder_only():
    r = _R(file_name="刘某_智联简历_1.pdf", raw_text="支持: 微信 智联App", source_channel="批量导入")
    out = ss.apply(r, overwrite=True)
    assert out["changed"] is True
    assert r.source_channel == "智联招聘"
    assert r.source_confidence >= ss.AUTO_MIN


def test_apply_keeps_manual_channel():
    r = _R(file_name="刘某_智联简历_1.pdf", raw_text="支持: 微信 智联App", source_channel="猎头")
    out = ss.apply(r, overwrite=True)
    assert out["changed"] is False
    assert r.source_channel == "猎头"
    # 但识别结果仍要记下来，方便对比人工是否选错
    assert r.source_auto == "智联招聘"


def test_apply_respects_lock():
    r = _R(file_name="刘某_智联简历_1.pdf", raw_text="支持: 微信 智联App",
           source_channel="未标注", source_locked=1)
    assert ss.apply(r, overwrite=True)["changed"] is False
    assert r.source_channel == "未标注"


def test_placeholder_detection():
    assert ss.is_placeholder(None) and ss.is_placeholder("") and ss.is_placeholder("批量导入")
    assert ss.is_placeholder("未标注")
    assert not ss.is_placeholder("智联招聘")
