from datetime import datetime
from zoneinfo import ZoneInfo

from src.processing.task_extractor import Identity, extract_task

TZ = ZoneInfo("Asia/Ho_Chi_Minh")
TS = datetime(2026, 12, 28, 10, 0, tzinfo=TZ).isoformat()
ME = Identity(display_name="Tấn Phát", strong_aliases=["Tấn Phát"], weak_aliases=["Phát"])


def msg(content, sender="Chị Lan", mentions=None, is_self=False):
    return {"message_content": content, "sender_name": sender, "mentions": mentions or [],
            "is_self": is_self, "group_name": "Nhóm KD", "timestamp": TS}


def test_mention_plus_action_is_task_for_that_person():
    t = extract_task(msg("@Minh gửi chị báo cáo trước 17h thứ 6 nhé", mentions=["Minh"]), ME)
    assert t["assigner"] == "Chị Lan"
    assert t["assignees"] == ["Minh"]
    assert t["kind"] == "other"
    assert t["deadline"].startswith("2027-01-01T17:00")


def test_task_for_me_via_dom_mention():
    t = extract_task(msg("@Tấn Phát làm giúp chị slide nhé", mentions=["Tấn Phát"]), ME)
    assert t["kind"] == "mine" and t["involves_me"] and not t["needs_confirm"]


def test_task_for_me_via_text_mention_without_dom():
    t = extract_task(msg("@Tấn Phát check lại hợp đồng giúp chị"), ME)
    assert t["kind"] == "mine"


def test_all_mention_is_mine():
    t = extract_task(msg("@All mọi người nộp timesheet trước thứ 6", mentions=["All"]), ME)
    assert t["assignees"] == ["All"] and t["kind"] == "mine"


def test_weak_alias_needs_confirmation():
    t = extract_task(msg("Phát ơi gửi chị file thiết kế nhé"), ME)
    assert t["kind"] == "mine" and t["needs_confirm"]


def test_vocative_name_is_assignee():
    t = extract_task(msg("anh Minh xử lý giúp em đơn này trước mai nhé"), ME)
    assert t["assignees"] == ["Minh"]


def test_i_delegate_to_someone():
    t = extract_task(msg("@Minh làm slide giúp anh nhé", sender="Tấn Phát", mentions=["Minh"], is_self=True), ME)
    assert t["kind"] == "delegated" and t["involves_me"]
    assert t["assigner"] == "Tấn Phát"


def test_someone_takes_the_task_from_mentioned_person():
    t = extract_task(msg("@Tấn Phát dạ em nhận, mai em gửi ạ", sender="Minh", mentions=["Tấn Phát"]), ME)
    assert t["assignees"] == ["Minh"] and t["assigner"] == "Tấn Phát"
    assert t["kind"] == "delegated"


def test_no_name_no_task():
    assert extract_task(msg("Mai nộp báo cáo nhé"), ME) is None


def test_name_without_action_is_not_task():
    assert extract_task(msg("@Minh cảm ơn em nhiều", mentions=["Minh"]), ME) is None


def test_title_strips_leading_mentions():
    t = extract_task(msg("@Minh @Hà gửi chị báo cáo tuần", mentions=["Minh", "Hà"]), ME)
    assert t["title"] == "gửi chị báo cáo tuần"
    assert t["assignees"] == ["Minh", "Hà"]


def test_sender_not_listed_as_own_assignee():
    t = extract_task(msg("@Chị Lan @Minh làm báo cáo nhé", mentions=["Chị Lan", "Minh"]), ME)
    assert t["assignees"] == ["Minh"]


def test_capitalised_vocative_at_sentence_start():
    t = extract_task(msg("Anh Minh ơi gửi em báo giá nhé"), ME)
    assert t["assignees"] == ["Minh"]


def test_dom_mention_wins_over_greedy_text_mention():
    t = extract_task(msg("@Minh Gửi chị báo cáo", mentions=["Minh"]), ME)
    assert t["assignees"] == ["Minh"]


# ---- các dạng câu gặp trong dữ liệu thật ----

def test_status_report_is_not_task():
    assert extract_task(msg("dạ em xin báo cáo ạ: Did: - none Doing: - refactor schema, gửi anh Sơn review sau",
                            sender="Long"), ME) is None


def test_question_without_deadline_is_not_task():
    assert extract_task(msg("Chứ ko phải báo cáo trên slide ppt à Sơn.", mentions=["Son Pham"]), ME) is None
    assert extract_task(msg("@Minh file báo cáo đâu rồi?", mentions=["Minh"]), ME) is None


def test_reply_starting_with_da_is_not_task():
    assert extract_task(msg("dạ ko cần slides anh. Bên SW báo cáo trên web luôn anh", sender="Son Pham",
                            mentions=["CongTyA"]), ME) is None


def test_reply_with_all_mention_is_still_task():
    t = extract_task(msg("dạ file work task đây ạ mn vào lập sprint 8 cho 2 tuần tới nha", mentions=["All"]), ME)
    assert t and t["assignees"] == ["All"]


def test_thanks_message_is_not_task():
    assert extract_task(msg("Thank you Team, hôm nay mn prepare khá tốt, tuần sau mình review tiếp nhé",
                            mentions=["All"]), ME) is None


def test_sender_doing_it_is_assignee():
    t = extract_task(msg("tui đang viết file bàn giao gửi deploy nha", sender="Vy", mentions=["Văn Bình"]), ME)
    assert t["assignees"] == ["Vy"] and t["assigner"] == "Văn Bình"


def test_asking_for_deadline_extension_means_sender_owns_it():
    t = extract_task(msg("vậy cho tui xin dl tới 5h chiều nay nha", sender="Quang", mentions=["Văn Bình"]), ME)
    assert t["assignees"] == ["Quang"]


def test_short_names_map_to_participants():
    people = ["Son Pham", "Sơn", "Văn Bình", "Lê Hoàng Long"]
    t = extract_task(msg("deploy software trước buổi meeting ngày mai nhé, để anh Sơn review luôn",
                         mentions=["Lê Hoàng Long"]), ME, participants=people)
    assert t["assignees"] == ["Lê Hoàng Long", "Son Pham"]


def test_ambiguous_short_name_is_left_alone():
    people = ["Minh Anh", "Hoàng Minh"]
    t = extract_task(msg("anh Minh gửi báo giá nhé"), ME, participants=people)
    assert t["assignees"] == ["Minh"]


# ---- vòng kiểm tra 2: các mẫu câu sai khi đối chiếu dữ liệu thật (đã đổi tên, viết lại câu) ----
TEAM = ["Minh Tuấn", "Hà Linh", "Đức Quang", "Lan Nguyen", "Tấn Phát", "Bảo Đăng"]


def msg_at(content, hour, **kw):
    m = msg(content, **kw)
    m["timestamp"] = datetime(2026, 12, 28, hour, 0, tzinfo=TZ).isoformat()
    return m


def test_quoted_reply_only_reads_the_reply_part():
    # quote chứa lời giao việc tag Tấn Phát; phần trả lời chỉ là câu hỏi lại
    content = ("Lan Nguyen\n@Hà Linh @Tấn Phát Các bạn update file work_tasks giúp anh trước mai.\n"
               "@Lan Nguyen vậy mình có họp T3 không anh?")
    assert extract_task(msg(content, sender="Hà Linh", mentions=["Lan Nguyen"]), ME, TEAM) is None


def test_quoted_reply_request_goes_to_quoted_person():
    content = "Lan Nguyen\nHôm nay team làm tốt lắm.\n@Lan Nguyen Hi Lan, em up các slide báo cáo lên drive giúp anh nhé"
    t = extract_task(msg(content, sender="Minh Tuấn", mentions=["Lan Nguyen"]), ME, TEAM)
    assert t["assignees"] == ["Lan Nguyen"]
    assert t["title"].startswith("Hi Lan")


def test_answer_to_a_question_is_not_a_task():
    content = ("Hà Linh\n@Lan Nguyen mình còn họp T3 không anh ơi hay là dời sang T4 luôn vậy anh\n"
               "@Hà Linh Mình họp chung thứ 4 luôn em ha vì anh muốn mọi người share kiến thức cho team.")
    assert extract_task(msg(content, sender="Lan Nguyen", mentions=["Hà Linh"]), ME, TEAM) is None


def test_reply_starting_with_da_but_asking_politely_is_task():
    content = "Lan Nguyen\n@All lịch họp có trên calendar.\n@Lan Nguyen Dạ anh cho em xin link họp trưa nay với ạ"
    t = extract_task(msg_at(content, 9, sender="Quang", mentions=["Lan Nguyen"]), ME, TEAM)
    assert t["assignees"] == ["Lan Nguyen"] and t["deadline"].startswith("2026-12-28T12:00")


def test_handing_over_requested_link_is_not_task():
    content = "Quang\n@Lan Nguyen cho em xin link họp\n@Quang đây em: Project sync 10:00 – 10:45 https://meet.example/x"
    assert extract_task(msg(content, sender="Lan Nguyen", mentions=["Quang"]), ME, TEAM) is None


def test_cues_are_accent_aware():
    # "đang" không phải "đăng", "lắm" không phải "làm", "giao diện" không phải "giao"
    assert extract_task(msg("@Minh anh đang đi công tác, mệt lắm", mentions=["Minh"]), ME) is None
    assert extract_task(msg("@Minh giao diện mới đẹp ghê", mentions=["Minh"]), ME) is None
    assert extract_task(msg("@Minh dang gui file nhe", mentions=["Minh"]), ME) is not None  # gõ không dấu


def test_person_names_are_not_read_as_action_words():
    # tên "Bảo Đăng" không được đọc thành động từ "đăng"
    t = extract_task(msg("Hi team, anh đang bận nên không họp được nhé @Bảo Đăng @Đức Quang",
                         mentions=["Bảo Đăng", "Đức Quang"]), ME, TEAM)
    assert t is None


def test_common_word_phat_hien_is_not_my_name():
    t = extract_task(msg("@Quang các model phát hiện vật thể mình test lại nhé", mentions=["Quang"]), ME)
    assert t["assignees"] == ["Quang"] and t["kind"] == "other"
    assert extract_task(msg("Phát hiện lỗi mới, mình test lại sau"), ME) is None


def test_sender_handing_over_a_file_is_not_task():
    assert extract_task(msg("/data/weights/final.pth mình gửi model weight @Minh", mentions=["Minh"]), ME) is None
    t = extract_task(msg("mình gửi file rồi, @Minh xem giúp nhé", mentions=["Minh"]), ME)
    assert t["assignees"] == ["Minh"]


def test_done_announcement_is_not_task():
    assert extract_task(msg("Update: theme đăng nhập của các app đã được cập nhật ạ\n@All",
                            mentions=["All"]), ME) is None
    t = extract_task(msg("@All update: đã deploy xong bản mới. Mn vào kiểm tra giúp mình nha", mentions=["All"]), ME)
    assert t["assignees"] == ["All"]


def test_cc_and_fyi_people_are_not_assignees():
    t = extract_task(msg("@Tấn Phát em tạo thư mục testcase rồi push code lên nhé. cc: @Minh",
                         mentions=["Tấn Phát", "Minh"]), ME)
    assert t["assignees"] == ["Tấn Phát"] and t["kind"] == "mine"
    t = extract_task(msg("@Tấn Phát bạn xem qua sheet QA và triển khai dần nhé\nFYI: @Minh @Hà",
                         mentions=["Tấn Phát", "Minh", "Hà"]), ME)
    assert t["assignees"] == ["Tấn Phát"]
    # chỉ có người cc thì người đó vẫn là người nhận
    t = extract_task(msg("Deploy giúp tui nha cc: @Minh", sender="Quang", mentions=["Minh"]), ME)
    assert t["assignees"] == ["Minh"]


def test_people_being_waited_on_or_discussed_with_are_not_assignees():
    t = extract_task(msg("Để chờ @Hà chạy xong model thì @Minh test lại thử nhé", mentions=["Hà", "Minh"]), ME)
    assert t["assignees"] == ["Minh"]
    t = extract_task(msg("Em tích hợp trước đi Quang, rồi anh bàn với @Minh deploy lên server.",
                         mentions=["Minh"]), ME, ["Đức Quang", "Minh"])
    assert t["assignees"] == ["Đức Quang"]


def test_bare_name_after_nho_is_assignee():
    t = extract_task(msg("có gì tới đó nhờ Tuấn deploy lại giúp mình với", sender="Quang"), ME, TEAM)
    assert t["assignees"] == ["Minh Tuấn"]


def test_capitalised_word_that_is_not_a_member_is_not_a_name():
    assert extract_task(msg("nhờ Google dịch giúp đoạn này"), ME, TEAM) is None


def test_request_phrased_as_question_is_task():
    t = extract_task(msg("@Minh @Hà các bạn xem sản phẩm này rồi xem mình có thể thêm vào app được hay không?",
                         mentions=["Minh", "Hà"]), ME)
    assert t["assignees"] == ["Minh", "Hà"]
    t = extract_task(msg("Tương tự @Minh deploy bản 3D luôn có kịp k?", mentions=["Minh"]), ME)
    assert t["assignees"] == ["Minh"]


def test_question_with_trailing_mention_is_not_task():
    assert extract_task(msg("bản trên web chưa phải bản mới nhất? mình phải cập nhật lại à @Minh",
                            mentions=["Minh"]), ME) is None


def test_alternative_question_is_not_task():
    assert extract_task(msg("@Minh còn chia buổi T3 không anh ơi hay là dời sang T4 luôn vậy anh",
                            mentions=["Minh"]), ME) is None


def test_sender_own_plan_with_date_is_not_task():
    assert extract_task(msg("@All Hi team, hôm nay mình sẽ họp thay t6 vì anh bận nhé", mentions=["All"]), ME) is None


def test_deadline_comes_from_the_request_sentence():
    t = extract_task(msg("@All anh đi công tác nên mình ko họp hôm nay nhé. Anh dời demo sang tuần tới. "
                         "Các bạn update slides nhé.", mentions=["All"]), ME)
    assert t["kind"] == "mine" and t["deadline"] is None
    t = extract_task(msg("@Minh làm báo cáo tuần nhé.\nDeadline: trước 17h thứ 6", mentions=["Minh"]), ME)
    assert t["deadline"].startswith("2027-01-01T17:00")


def test_give_me_request_is_task():
    t = extract_task(msg("@All cho anh 2 screenshot trang login", mentions=["All"]), ME)
    assert t["kind"] == "mine"
    t = extract_task(msg("@Minh em ưu tiên đưa model mới lên server trước nhé", mentions=["Minh"]), ME)
    assert t["assignees"] == ["Minh"]


def test_non_breaking_spaces_in_names_are_normalised():
    t = extract_task(msg("tui đang viết file bàn giao nha @Minh ơi", sender="Hà\xa0Linh", mentions=["Minh"]), ME)
    assert t["assignees"] == ["Hà Linh"]


def test_hay_listing_options_is_not_a_question():
    t = extract_task(msg("@Minh @Hà chuẩn bị demo kỹ trước mai nhé, các bạn chỉ cần nói, ko dùng slides hay file notes.",
                         mentions=["Minh", "Hà"]), ME)
    assert t["assignees"] == ["Minh", "Hà"]
