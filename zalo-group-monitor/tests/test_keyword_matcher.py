from src.processing.normalizer import strip_accents
from src.processing.keyword_matcher import KeywordMatcher


def kw(word, mode="phrase", category="Test", exclude=False):
    return {"id": 1, "keyword": word, "category": category, "enabled": 1,
            "match_mode": mode, "priority": 1, "exclude": int(exclude)}


def test_accent_and_case_insensitive():
    assert strip_accents("ĐỘC Lập") == "doc lap"
    matches = KeywordMatcher([kw("hoan thanh")]).match("Nhớ HOÀN THÀNH báo cáo")
    assert matches


def test_exact_phrase():
    assert KeywordMatcher([kw("báo cáo")]).match("báo cáo tháng")
    assert not KeywordMatcher([kw("báo cáo")]).match("báo cáoá")


def test_exclusion_keyword():
    matcher = KeywordMatcher([kw("họp"), kw("huỷ", exclude=True)])
    assert matcher.match("Cuộc họp huỷ") == []


def test_regex():
    assert KeywordMatcher([kw(r"23h\d{2}", "regex")]).match("Nộp trước 23h59")
