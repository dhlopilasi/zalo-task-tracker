"""Nhận diện tin giao việc: tin phải nhắc tới một người (tag @, @All, gọi tên) VÀ có hành động hoặc deadline."""
import re
from dataclasses import dataclass, field
from datetime import datetime

from .deadline_parser import parse_deadline
from .normalizer import strip_accents

ALL_NAMES = {"all", "tat ca", "everyone", "moi nguoi"}
# Viết CÓ dấu và so trên chữ thường có dấu: bỏ dấu thì "đang" = "đăng", "lắm" = "làm", "nhỏ" = "nhớ",
# "Việt" = "viết", "bệnh nhân" = "nhận". Tin gõ không dấu thì so trên bản bỏ dấu.
ACTION_CUES = [
    "làm", "gửi", "nộp", "hoàn thành", "xử lý", "check", "kiểm tra", "review", "chuẩn bị", "cập nhật",
    "update", "báo cáo", "gọi", "liên hệ", "sửa", "fix", "thiết kế", "viết", "soạn", "đặt", "book",
    "chốt", "duyệt", "xem", "nhớ", "nhờ", "giúp", "giùm", "phụ trách",
    "giao", "deadline", "hạn chót", "hạn nộp", "nhận", "tổng hợp", "upload", "đăng", "share", "chia sẻ",
    "hỗ trợ", "follow", "theo dõi", "triển khai", "confirm", "xác nhận", "chuyển", "thanh toán", "in ấn",
    "lập", "lên kế hoạch", "test", "deploy", "push", "nhắn", "join", "tích hợp", "ưu tiên", "đưa",
]
_PRONOUN = r"(?:anh|em|chị|mình|tui|tôi|a|e|c)"
_CUE_RE = re.compile(r"(?<!\w)(?:" + "|".join(re.escape(c) for c in ACTION_CUES) + r")(?!\w)"
                     # "cho anh 2 screenshot", "cho em xin link": xin đồ = nhờ việc
                     r"|(?<!\w)cho\s+" + _PRONOUN + r"\s+(?:xin|\d+|mấy|vài|cái|file|link|bản)(?!\w)")
_CUE_FOLDED_RE = re.compile(r"(?<![a-z])(?:" + "|".join(re.escape(strip_accents(c)) for c in ACTION_CUES)
                            + r")(?![a-z])|(?<![a-z])cho\s+" + strip_accents(_PRONOUN)
                            + r"\s+(?:xin|\d+|may|vai|cai|file|link|ban)(?![a-z])")
# Từ ghép không mang nghĩa giao việc ("giao diện", "nhận ra", "tin nhắn"),
# việc đã làm xong ("đã deploy", "vừa gửi") — bỏ khỏi chuỗi trước khi tìm từ hành động.
_NOT_CUE_RE = re.compile(
    r"(?<!\w)(?:giao\s+(?:diện|tiếp|thông|dịch|lưu)|nhận\s+(?:ra|thấy|diện|dạng|xét)|tin\s+nhắn|đăng\s+(?:nhập|ký|xuất))(?!\w)"
    r"|(?<!\w)(?:update|cập nhật)\s*:"  # nhãn "Update: đã xong …" là thông báo
    r"|(?<!\w)(?:vừa|đã)\s+(?:\w+\s+)?(?:" + "|".join(re.escape(c) for c in ACTION_CUES) + r")(?!\w)")
# "mình gửi model weight @Minh" (không kèm nhé/giúp…): người gửi đang đưa đồ, không phải nhờ ai
_DELIVER_RE = re.compile(r"(?<!\w)(?:mình|em|e|anh|a|tui|tôi|chị|c)\s+(?:gửi|up|upload|share|đăng)(?:\s+lại)?(?!\w)")
_REQUEST_PARTICLE_RE = re.compile(
    r"(?<!\w)(?:nhé|nha|nhe|nhá|giúp|giùm|dùm|đi|hen|nghen|ha|với|nhớ|hãy|vui lòng|please)(?!\w)")
# Lời nhờ rõ ràng của người gửi: vẫn là giao việc dù câu mở đầu bằng "dạ" hay là câu trả lời
_POLITE_REQUEST_RE = re.compile(
    r"(?<!\w)cho\s+(?:em|anh|chị|mình|tui|tôi|a|e|c)\s+xin(?!\s+(?:dl|deadline|thêm thời gian|gia hạn|phép|lỗi))"
    r"|(?<!\w)(?:nhờ|vui lòng|please)(?!\w)")
_IMPERATIVE_RE = re.compile(r"(?<!\w)(?:giúp|giùm|dùm|hãy|nhớ)(?!\w)")
_SELF_TAKE_RE = re.compile(
    r"^(?:(?:ok\w*|vang|da|de|roi|vay|thi)[\s,.!]+)*(?:em|minh|toi|tui|anh|chi)\s+"
    r"(?:xin\s+(?:nhan|dl|deadline|them thoi gian|gia han)|nhan|lam luon|se lam|xu ly|lo|dang|se)(?![a-z])"
    r"|(?<![a-z])cho\s+(?:em|minh|toi|tui)\s+xin\s+(?:dl|deadline|them thoi gian|gia han)(?![a-z])")
# Câu không phải giao việc
_REPORT_RE = re.compile(r"(?<![a-z])(?:did|doing|done)\s*:|^(?:da\s+)?(?:em|minh|tui|toi)?\s*xin\s+bao\s+cao")
_THANKS_RE = re.compile(r"^(?:thank|thanks|cam on|cam on)(?![a-z])")
_REPLY_RE = re.compile(r"^(?:da|vang|ok\w*|uh|u|yes|okela|roi)(?![a-z])")
# "đây em: <link>" — đưa đồ được xin, không phải giao việc
_DELIVERY_START_RE = re.compile(r"^(?:dạ\s+)?(?:link|file)?\s*(?:đây|nè)(?!\w)")
# áp lên chữ thường CÓ dấu: "à" (hỏi) khác "a" (anh); "ha" miền Nam là "nhé" nên không tính
_QUESTION_END_RE = re.compile(r"(?:\?|(?<!\w)(?:à|hả|không|ko|chưa|sao|nhỉ)(?:\s+\w+){0,2}\s*[.!]*)\s*$")
# câu hỏi lựa chọn: "còn họp T3 không anh ơi hay là dời sang T4"
# ("không dùng slide hay file notes" là liệt kê, không phải hỏi)
_ALT_QUESTION_RE = re.compile(
    r"(?<!\w)(?:không|ko|chưa)\s+(?:(?:anh|chị|em|bạn|ạ|a|ơi|vậy|nhỉ|ta)\s+){0,3}hay(?:\s+là)?(?!\w)"
    r"|(?<!\w)hay\s+(?:không|ko|chưa)(?=\s*(?:[?.!,]|$|(?:anh|chị|em|ạ|vậy|nhỉ)(?!\w)))")
# Câu hỏi nhưng thực chất là nhờ: "xem … được hay không?", "deploy … có kịp không?"
_REQUEST_QUESTION_RE = re.compile(
    r"(?<!\w)(?:xem|coi|kiểm tra|check|tìm hiểu|đánh giá)(?!\w).*(?:hay|được|đc)\s+(?:không|ko|k|chưa)(?!\w)"
    r"|(?<!\w)kịp(?!\w)", re.S)
# kế hoạch của chính người gửi ("hôm nay mình sẽ họp"): mốc giờ trong đó không phải hạn của ai
_OWN_PLAN_RE = re.compile(r"(?<!\w)(?:mình|tôi|tui|ta|chúng ta|chúng tôi|bọn mình)\s+(?:sẽ|ko|không)(?!\w)")
_DEADLINE_WORD_RE = re.compile(r"(?<!\w)(?:deadline|dl|hạn|trước|trc|chậm nhất|muộn nhất|kịp|tới|đến|trong)(?!\w)")
_VOCATIVE_RE = re.compile(r"(?<!\w)(?i:anh|chị|em|bạn|chú|cô|sếp|a|c|e)\s+((?:[^\W\d_][\w]*)(?:\s+[^\W\d_][\w]*)?)")
# Gọi tên trần ("nhờ Bình deploy", "Hi Sơn", "Bình ơi", "test trước đi Long,"): chỉ nhận khi khớp người trong nhóm
_BARE_NAME_RE = re.compile(
    r"(?<!\w)(?i:nhờ|hi|hello|chào)\s+([^\W\d_]\w*(?:\s+[^\W\d_]\w*)?)"
    r"|([^\W\d_]\w*(?:\s+[^\W\d_]\w*)?)\s+ơi(?!\w)"
    r"|(?<!\w)(?i:đi|nhé|nha|nhe|nhá|ha|nghen|nhen|luôn|đó|nhỉ)\s+([^\W\d_]\w*)(?=\s*(?:[,.!?;:\n]|$))")
# "phát hiện", "phát triển"… viết hoa đầu câu không phải gọi tên
_NAME_COMPOUND_NEXT = ("hiện", "triển", "sinh", "hành", "biểu", "âm", "ngôn", "minh", "động", "huy", "tán",
                       "thanh", "ra", "lộ", "giác", "tiết", "điện", "sóng", "đạt", "thưởng", "tài")
@dataclass
class Identity:
    display_name: str
    strong_aliases: list = field(default_factory=list)
    weak_aliases: list = field(default_factory=list)


def _ws(text):
    """Zalo hay chèn khoảng trắng không ngắt (\\xa0) vào tên."""
    return re.sub(r"[ \t\xa0]+", " ", text or "").strip()


def _fold(name):
    return _ws(strip_accents(name))


def split_quote(content):
    """Tin trả lời (quote) có dạng 'Tên người được quote / nội dung quote / @Tên <trả lời>'.
    Trả về (phần trả lời, phần quote); tin thường trả về (content, "")."""
    lines = content.split("\n")
    if len(lines) >= 3:
        name = _ws(lines[0])
        words = name.split()
        if 0 < len(words) <= 6 and "@" not in name and all(w[:1].isupper() for w in words):
            for i in range(2, len(lines)):
                if _ws(lines[i]).startswith("@" + name):
                    return "\n".join(lines[i:]), "\n".join(lines[1:i])
    return content, ""


def _is_question(text, names=()):
    low = _ws(_mask_names(text, names)).lower()
    return bool(_QUESTION_END_RE.search(low) or _ALT_QUESTION_RE.search(low))


def _mask_names(text, names):
    """Bỏ tên người khỏi chuỗi để "Bảo Đăng" không bị đọc thành "đăng"."""
    for name in sorted(names, key=len, reverse=True):
        text = re.sub(r"@?" + re.escape(name) + r"(?!\w)", " ", text)
    return text


def _has_cue(text, names=()):
    """Có từ chỉ hành động (đã loại tên người, từ ghép và việc đã xong)."""
    low = _mask_names(text, names).lower()
    if strip_accents(low) == low:  # tin gõ không dấu
        return bool(_CUE_FOLDED_RE.search(low))
    masked = _NOT_CUE_RE.sub(" ", low)
    if not _REQUEST_PARTICLE_RE.search(masked):
        masked = _DELIVER_RE.sub(" ", masked)
    return bool(_CUE_RE.search(masked))


def _sentences(text):
    return [x for x in re.split(r"(?<=[.!?;])\s+|\n+", text) if x.strip()]


def _pick_deadline(body, ref, names=()):
    """Hạn lấy từ câu chứa việc được nhờ; câu khác chỉ tính khi có chữ báo hạn ("trước", "deadline"…)."""
    sents = _sentences(body)
    cue_sents = [x for x in sents if _has_cue(x, names)]
    if not cue_sents:
        return parse_deadline(body, ref)
    fallback = None
    for x in cue_sents:
        d = parse_deadline(x, ref)
        if d and d.when:
            return d
        fallback = fallback or d
    for x in sents:
        if x not in cue_sents and _DEADLINE_WORD_RE.search(x.lower()):
            d = parse_deadline(x, ref)
            if d and d.when:
                return d
    return fallback


def _contains_word(haystack_folded, needle):
    return re.search(r"(?<![a-z0-9])" + re.escape(_fold(needle)) + r"(?![a-z0-9])", haystack_folded) is not None


def text_mentions(content):
    """'@Tấn Phát check' -> ['Tấn Phát']: lấy các từ viết hoa liền sau dấu @ (tối đa 4 từ)."""
    found = []
    for m in re.finditer(r"@(\S+)", content):
        words = [m.group(1)]
        rest = content[m.end():].split()
        for word in rest[:3]:
            if word[:1].isupper() and not word.startswith("@"):
                words.append(word)
            else:
                break
        found.append(" ".join(words).rstrip(",.:;!?"))
    return found


def _capitalised_prefix(text):
    words = []
    for word in text.split():
        if word[:1].isupper():
            words.append(word)
        else:
            break
    return " ".join(words)


def _vocative_names(content, participants=()):
    names = []
    for m in _VOCATIVE_RE.finditer(content):
        name = _capitalised_prefix(m.group(1))
        if name:
            names.append(name)
    known = {_fold(p) for p in participants}
    for m in _BARE_NAME_RE.finditer(content):
        name = _capitalised_prefix(next(g for g in m.groups() if g))
        if name and (_fold(name) in known or canonical_name(name, participants) != name):
            names.append(name)
    return names


def _secondary_mentions(names, text):
    """Người chỉ được cc/FYI hoặc đang được chờ ("chờ @Minh chạy xong") — không phải người nhận việc."""
    out = set()
    for name in names:
        spots = [m.start() for m in re.finditer(re.escape("@" + name), text)]
        if not spots:
            continue
        for pos in spots:
            before = text[text.rfind("\n", 0, pos) + 1:pos].lower()
            if not (re.search(r"(?<!\w)(?:cc|fyi)(?!\w)", before)
                    or re.search(r"(?<!\w)(?:chờ|đợi|(?:bàn|trao đổi|nói|họp)\s+với)\s*(?:(?:bạn|anh|chị|em)\s+)?$",
                                 before)):
                break
        else:
            out.add(_fold(name))
    return out


def _weak_alias_in_text(body, alias):
    """'Phát' viết hoa, đứng riêng — không tính 'phát hiện', 'Phát triển'."""
    forms = {alias, strip_accents(alias).title()}
    pattern = (r"(?<!\w)(?:" + "|".join(re.escape(f) for f in forms) + r")(?!\w)"
               r"(?!\s+(?:" + "|".join(_NAME_COMPOUND_NEXT + tuple(strip_accents(w) for w in _NAME_COMPOUND_NEXT))
               + r")(?!\w))")
    return re.search(pattern, body) is not None


def _dedupe(names):
    seen, out = set(), []
    for n in names:
        key = _fold(n)
        if key and key not in seen:
            seen.add(key)
            out.append(n)
    return out


def _strip_leading_mentions(content, mentions):
    text = content.strip()
    changed = True
    while changed:
        changed = False
        for name in sorted(mentions, key=len, reverse=True):
            prefix = "@" + name
            if text.startswith(prefix):
                text = text[len(prefix):].lstrip(" ,:")
                changed = True
    return text.strip()


def match_me(name, me):
    """Trả về 'strong', 'weak' hoặc None."""
    folded = _fold(name)
    if folded == _fold(me.display_name) or any(_contains_word(folded, a) for a in me.strong_aliases):
        return "strong"
    if any(folded == _fold(a) for a in me.weak_aliases):
        return "weak"
    return None


def canonical_name(name, participants):
    """'Sơn' → 'Son Pham', 'Bình' → 'Văn Bình' khi chỉ có đúng một người trong nhóm khớp tên ngắn."""
    folded = _fold(name)
    if " " in folded:
        return name
    hits = {p for p in participants
            if " " in _fold(p) and folded in (_fold(p).split()[0], _fold(p).split()[-1])}
    return hits.pop() if len(hits) == 1 else name


def extract_task(message, me, participants=()):
    raw = (message.get("message_content") or "").replace("\xa0", " ")
    content, quoted = split_quote(raw)
    sender = _ws(message.get("sender_name")) or "Unknown"
    participants = [_ws(p) for p in participants]
    is_self = bool(message.get("is_self")) or match_me(sender, me) == "strong"

    dom_mentions = [_ws(d) for d in (message.get("mentions") or [])]
    typed = [t for t in text_mentions(content)
             if not any(_fold(t).startswith(_fold(d)) for d in dom_mentions)]
    mentions = _dedupe(dom_mentions + typed)
    named = _dedupe(_vocative_names(content, participants))
    # "@Chị Lan" đã là tag thì không tính thêm "Lan" do gọi tên
    named = [n for n in named if not any(_fold(m).endswith(_fold(n)) for m in mentions)]

    body = _strip_leading_mentions(content, mentions)
    body_folded = _fold(body)
    body_lower = _ws(body).lower()

    # Nhắc tên tôi trong chữ mà không tag (vd "Phát ơi ...")
    me_in_text = None
    if not any(match_me(n, me) for n in mentions + named):
        if any(_contains_word(body_folded, a) for a in me.strong_aliases):
            me_in_text = "strong"
        elif any(_weak_alias_in_text(body, a) for a in me.weak_aliases):
            me_in_text = "weak"

    people = _dedupe(mentions + named)
    if not people and not me_in_text:
        return None

    ref = datetime.fromisoformat(message["timestamp"])
    deadline = _pick_deadline(body, ref, people)
    has_cue = _has_cue(body, people)
    if not has_cue and deadline is None:
        return None

    has_all = any(_fold(p) in ALL_NAMES for p in people)
    self_take = bool(_SELF_TAKE_RE.search(body_folded))
    if _REPORT_RE.search(body_folded) or _THANKS_RE.search(body_folded):
        return None
    if not self_take:
        polite = bool(_POLITE_REQUEST_RE.search(body_lower))
        # trả lời một câu hỏi là câu đáp, trừ khi có lời nhờ rõ ràng
        if quoted and _is_question(quoted, participants) and not (polite or _IMPERATIVE_RE.search(body_lower)):
            return None
        if _REPLY_RE.search(body_folded) and not has_all and not polite:
            return None
        if _DELIVERY_START_RE.search(body_lower) and not has_all:
            return None
        # câu hỏi chỉ được coi là nhờ việc khi có hạn rõ VÀ có việc cụ thể ("gửi … trước thứ 6 được không?")
        if (_is_question(body, people) and (deadline is None or deadline.when is None or not has_cue
                                            or _ALT_QUESTION_RE.search(body_lower))
                and not _REQUEST_QUESTION_RE.search(body_lower)):
            return None
        if not has_cue and _OWN_PLAN_RE.search(body_lower):
            return None

    people = _dedupe([canonical_name(p, participants) for p in people])

    sender_folded = _fold(sender)
    def is_sender(p):
        f = _fold(p)
        return f == sender_folded or sender_folded.endswith(" " + f) or f.endswith(" " + sender_folded)
    others = [p for p in people if not is_sender(p) and not (is_self and match_me(p, me))]
    is_all = any(_fold(p) in ALL_NAMES for p in others)

    if self_take:
        assignees = [me.display_name if is_self else sender]
        assigner = others[0] if others else sender
        if match_me(assigner, me):
            assigner = me.display_name
    else:
        assigner = me.display_name if is_self else sender
        if is_all:
            assignees = ["All"]
        else:
            secondary = _secondary_mentions(mentions, content)
            main = [p for p in others if _fold(p) not in secondary] or others
            assignees = [me.display_name if match_me(p, me) == "strong" else p for p in main]
        if me_in_text:
            assignees.append(me.display_name)
    assignees = _dedupe(assignees)
    if not assignees:
        return None

    my_strength = None
    if "All" in assignees:
        my_strength = "strong"
    for p in others:
        my_strength = my_strength or match_me(p, me)
    my_strength = my_strength or me_in_text
    i_am_assignee = any(match_me(a, me) for a in assignees) or "All" in assignees
    i_am_assigner = match_me(assigner, me) == "strong"

    if i_am_assigner and not i_am_assignee:
        kind = "delegated"
    elif i_am_assignee:
        kind = "mine"
    else:
        kind = "other"

    return {
        "title": body[:200] or content[:200],
        "assigner": assigner,
        "assignees": assignees,
        "kind": kind,
        "involves_me": kind != "other",
        "needs_confirm": kind == "mine" and my_strength == "weak",
        "deadline": deadline.when.isoformat() if deadline and deadline.when else None,
        "deadline_text": deadline.text if deadline else "",
        "deadline_inferred": bool(deadline and deadline.inferred_time),
        "urgent": bool(deadline and deadline.urgent),
        "group_name": message.get("group_name"),
    }
