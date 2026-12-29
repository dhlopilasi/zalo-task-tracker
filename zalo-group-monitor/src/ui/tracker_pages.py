"""Trang Streamlit: Task, Kho tài nguyên, Cài đặt Zalo."""
import json
import os
import urllib.request
from collections import defaultdict
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from config import TZ_NAME
from src.ai import task_reviewer as tr
from src.ai.gemini_client import AIError, GeminiClient, load_key, save_key
from src.ai.providers import PROVIDERS, OpenAICompatClient, build_chain
from src.database.tracker import Tracker

TZ = ZoneInfo(TZ_NAME)
KIND_ICON = {"Thư mục": ":material/folder:", "Tài liệu": ":material/description:", "Bảng tính": ":material/table_chart:",
             "Trình chiếu": ":material/slideshow:", "Thiết kế": ":material/palette:", "Biểu mẫu": ":material/assignment:",
             "Video": ":material/movie:", "Hình ảnh": ":material/image:", "Nén": ":material/folder_zip:",
             "Khác": ":material/link:"}


def server_status():
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{os.getenv('ZGM_INGEST_PORT', '8765')}/health", timeout=1) as r:
            return json.loads(r.read())
    except Exception:
        return None


def _relative(deadline, now):
    if not deadline:
        return "chưa rõ hạn"
    d = datetime.fromisoformat(deadline).astimezone(TZ)
    delta = d - now
    label = d.strftime("%H:%M %a %d/%m").replace("Mon", "T2").replace("Tue", "T3").replace("Wed", "T4") \
        .replace("Thu", "T5").replace("Fri", "T6").replace("Sat", "T7").replace("Sun", "CN")
    secs = delta.total_seconds()
    if secs < 0:
        span = -delta
        rel = f"quá hạn {span.days} ngày" if span.days else f"quá hạn {int(span.seconds // 3600)} giờ"
    elif secs < 3600 * 24:
        rel = f"còn {int(secs // 3600)} giờ {int(secs % 3600 // 60)} phút"
    else:
        rel = f"còn {delta.days} ngày"
    return f"{label} ({rel})"


def tasks_page(repo):
    tracker = Tracker(repo.conn)
    me = tracker.identity()
    now = datetime.now(TZ)
    st.title("Task")
    status = server_status()
    if status:
        st.caption(f":material/sync: Đang nhận tin từ Zalo · {status['messages']} tin đã lưu · lần nhận cuối: "
                   f"{(status.get('last_ingest') or '—')[:16].replace('T', ' ')}")
    else:
        st.warning("Chạy `./run.sh` (hoặc `.venv/bin/python ingest_server.py`) để bắt đầu nhận tin từ tiện ích.",
                   title="Server nhận tin chưa chạy")

    all_tasks = tracker.tasks()
    mine = [t for t in all_tasks if t["kind"] in ("mine", "delegated") and t["status"] == "open"]
    mine.sort(key=lambda t: (t["deadline"] is None, t["deadline"] or "", t["message_time"]))

    st.subheader(f"Task của {me.display_name} ({len(mine)})")
    if not mine:
        st.info("Chưa có task nào của bạn.")
    for t in mine:
        overdue = t["deadline"] and datetime.fromisoformat(t["deadline"]) < now
        badges = []
        if t["kind"] == "delegated":
            badges.append(f"↗ mình giao cho {', '.join(t['assignees'])} — đang chờ")
        if "All" in t["assignees"]:
            badges.append("@All")
        if t["needs_confirm"]:
            badges.append("cần xác nhận có phải bạn không")
        if t["deadline_inferred"] and t["deadline"]:
            badges.append("giờ ước đoán")
        if t["urgent"]:
            badges.append("GẤP")
        if t.get("source") == "ai":
            badges.append(":material/auto_awesome: AI xác nhận" + (f" ({t['ai_note']})" if t.get("ai_note") else ""))
        with st.container(border=True):
            st.markdown(f"{':red[:material/warning: QUÁ HẠN] ' if overdue else ''}**{t['title']}**")
            st.caption(f":material/schedule: {_relative(t['deadline'], now)} · {t['group_name']} · từ {t['assigner']}"
                       + (f" · {' · '.join(badges)}" if badges else ""))
            with st.container(horizontal=True):
                if st.button("Xong", icon=":material/check:", key=f"done-{t['id']}"):
                    tracker.update_task(t["id"], status="done"); st.rerun()
                if st.button("Bỏ qua", icon=":material/close:", key=f"dis-{t['id']}"):
                    tracker.update_task(t["id"], status="dismissed"); st.rerun()
                if t["needs_confirm"] and st.button("Không phải tôi", icon=":material/person_off:", key=f"nm-{t['id']}"):
                    tracker.update_task(t["id"], kind="other", involves_me=0, needs_confirm=0); st.rerun()
            with st.expander("Tin gốc / sửa hạn"):
                st.write(f"**{t['sender_name']}** · {t['message_time'][:16].replace('T', ' ')}")
                st.text(t["message_content"])
                cur = datetime.fromisoformat(t["deadline"]).astimezone(TZ) if t["deadline"] else now + timedelta(days=1)
                d = st.date_input("Ngày", cur.date(), key=f"dd-{t['id']}")
                h = st.time_input("Giờ", cur.time().replace(second=0, microsecond=0) if t["deadline"] else time(17, 0),
                                  key=f"dt-{t['id']}")
                if st.button("Lưu hạn", icon=":material/save:", key=f"sv-{t['id']}"):
                    tracker.update_task(t["id"], deadline=datetime.combine(d, h, TZ).isoformat(), deadline_inferred=0)
                    st.rerun()

    st.subheader("Thống kê task của mọi người")
    others = [t for t in all_tasks if t["kind"] == "other"]
    week_start = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    stats = defaultdict(lambda: {"Đang mở": 0, "Quá hạn": 0, "Xong tuần này": 0, "Tổng": 0})
    for t in others:
        for person in t["assignees"]:
            s = stats[person]
            s["Tổng"] += 1
            if t["status"] == "open":
                s["Đang mở"] += 1
                if t["deadline"] and datetime.fromisoformat(t["deadline"]) < now:
                    s["Quá hạn"] += 1
            elif t["status"] == "done" and datetime.fromisoformat(t["updated_at"]) >= week_start:
                s["Xong tuần này"] += 1
    if stats:
        df = pd.DataFrame([{"Người": k, **v} for k, v in stats.items()]).sort_values(["Đang mở", "Tổng"], ascending=False)
        st.dataframe(df, hide_index=True, alt="Số task đang mở, quá hạn và đã xong của từng người")
        with st.expander("Danh sách chi tiết"):
            person = st.selectbox("Người", ["Tất cả"] + sorted(stats), key="stats_person")
            rows = [t for t in others if person == "Tất cả" or person in t["assignees"]]
            st.dataframe(pd.DataFrame([{
                "Việc": t["title"], "Người nhận": ", ".join(t["assignees"]), "Người giao": t["assigner"],
                "Hạn": _relative(t["deadline"], now), "Nhóm": t["group_name"], "Trạng thái": t["status"]} for t in rows]),
                hide_index=True, alt="Danh sách task của người được chọn")
    else:
        st.caption("Chưa có dữ liệu.")

    closed = [t for t in all_tasks if t["kind"] in ("mine", "delegated") and t["status"] != "open"]
    if closed:
        with st.expander(f"Task đã xong / bỏ qua ({len(closed)})"):
            for t in closed:
                c1, c2 = st.columns([6, 1])
                c1.markdown(f"{':material/check_circle: Xong' if t['status'] == 'done' else ':material/skip_next: Bỏ qua'}"
                            f" · {t['title']} · {t['group_name']}")
                if c2.button("Mở lại", icon=":material/undo:", key=f"re-{t['id']}"):
                    tracker.update_task(t["id"], status="open"); st.rerun()

    rejected = tr.rejected(repo.conn)
    if rejected:
        with st.expander(f"AI cho là không phải task ({len(rejected)})", icon=":material/auto_awesome:"):
            st.caption("Luật từng coi các tin này là task nhưng AI loại ra. Bấm **Đây là task** nếu AI sai.")
            for r in rejected:
                reason = json.loads(r["verdict"]).get("reason") or ""
                c1, c2 = st.columns([6, 1])
                c1.markdown(f"**{r['sender_name']}** · {r['group_name']} · {r['timestamp'][:16].replace('T', ' ')}"
                            + (f" · _AI: {reason}_" if reason else ""))
                c1.text(r["message_content"][:300])
                if c2.button("Đây là task", icon=":material/undo:", key=f"ov-{r['message_id']}"):
                    tr.set_override(repo, tracker, r["message_id"], me); st.rerun()


def resources_page(repo):
    tracker = Tracker(repo.conn)
    st.title("Kho tài nguyên")
    company = tracker.get_setting("company_groups")
    categories = tracker.get_setting("resource_categories")
    if not company:
        st.info("Chưa chọn nhóm công ty trong **Cài đặt Zalo** — đang hiện tài nguyên từ mọi cuộc trò chuyện.")
    rows = tracker.resources(groups=company or None)

    c1, c2, c3 = st.columns([3, 2, 2])
    search = c1.text_input("Tìm", type="search", placeholder="tên, người gửi, link…", key="res_search")
    kinds = sorted({r["kind"] for r in rows})
    kind = c2.selectbox("Loại", ["Tất cả"] + kinds, key="res_kind")
    cat = c3.selectbox("Danh mục", ["Tất cả", "(chưa xếp)"] + categories, key="res_cat")
    if search:
        s = search.lower()
        rows = [r for r in rows if s in (r["title"] or "").lower() or s in (r["url"] or "").lower()
                or s in (r["first_sender"] or "").lower() or s in (r["first_group"] or "").lower()]
    if kind != "Tất cả":
        rows = [r for r in rows if r["kind"] == kind]
    if cat == "(chưa xếp)":
        rows = [r for r in rows if not r["category"]]
    elif cat != "Tất cả":
        rows = [r for r in rows if r["category"] == cat]

    st.caption(f"{len(rows)} tài nguyên · xếp theo số lần được nhắc")
    for r in rows:
        with st.container(border=True):
            a, b = st.columns([5, 2])
            link = f"[{r['title']}]({r['url']})" if r["url"] else r["title"]
            a.markdown(f"{KIND_ICON.get(r['kind'], ':material/link:')} **{link}**")
            a.caption(f"{r['kind']} · {r['domain'] or ''} · {r['first_sender']} · {r['first_group']} · "
                      f"{r['first_seen'][:10]} · được nhắc {r['mention_count']} lần")
            options = ["(chưa xếp)"] + categories
            current = r["category"] if r["category"] in categories else "(chưa xếp)"
            chosen = b.selectbox("Danh mục", options, index=options.index(current), key=f"cat-{r['id']}",
                                 label_visibility="collapsed")
            if chosen != current:
                tracker.update_resource(r["id"], category=None if chosen == "(chưa xếp)" else chosen); st.rerun()
            with st.expander("Ngữ cảnh / đổi tên"):
                for c in tracker.resource_contexts(r["id"]):
                    st.caption(f"{c['sender_name']} · {c['group_name']} · {c['timestamp'][:16].replace('T', ' ')}")
                    st.text(c["message_content"][:500])
                new_title = st.text_input("Tên hiển thị", r["title"], key=f"rt-{r['id']}")
                if new_title != r["title"] and st.button("Lưu tên", icon=":material/save:", key=f"rs-{r['id']}"):
                    tracker.update_resource(r["id"], title=new_title); st.rerun()


def settings_page(repo):
    tracker = Tracker(repo.conn)
    st.title("Cài đặt Zalo")
    with st.form("identity"):
        st.subheader("Tôi là ai")
        name = st.text_input("Tên hiển thị", tracker.get_setting("my_display_name"))
        strong = st.text_input("Cách gọi chắc chắn là tôi (phân cách bằng dấu phẩy)",
                               ", ".join(tracker.get_setting("strong_aliases")))
        weak = st.text_input("Cách gọi có thể trùng người khác → đánh dấu 'cần xác nhận'",
                             ", ".join(tracker.get_setting("weak_aliases")))
        st.subheader("Nhóm công ty (dùng cho Kho tài nguyên)")
        groups = tracker.known_groups()
        company = [g for g in tracker.get_setting("company_groups") if g in groups]
        company = st.multiselect("Nhóm", groups, default=company, placeholder="Chọn các nhóm của công ty")
        st.subheader("Danh mục tài nguyên")
        cats = st.text_area("Mỗi dòng một danh mục", "\n".join(tracker.get_setting("resource_categories")))
        if st.form_submit_button("Lưu", icon=":material/save:"):
            split = lambda s: [x.strip() for x in s.split(",") if x.strip()]
            tracker.set_setting("my_display_name", name.strip())
            tracker.set_setting("strong_aliases", split(strong))
            tracker.set_setting("weak_aliases", split(weak))
            tracker.set_setting("company_groups", company)
            tracker.set_setting("resource_categories", [c.strip() for c in cats.splitlines() if c.strip()])
            st.success("Đã lưu. Tin mới sẽ dùng cài đặt này.")

    st.subheader("Nhận diện lại task")
    st.caption("Chạy lại luật nhận diện trên mọi tin đã lưu (sau khi đổi tên/biệt danh hoặc khi luật được cập nhật). "
               "Task bạn đã đánh dấu xong, bỏ qua hoặc sửa hạn được giữ nguyên.")
    if st.button("Nhận diện lại", icon=":material/refresh:", key="reextract"):
        r = tracker.reextract_tasks()
        st.success(f"Giữ {r['kept']} task đã chỉnh · tạo lại {r['created']} task (thay cho {r['removed']} task cũ).")

    ai_settings_section(repo)


# ---- AI trên máy chủ (Gemini) ----------------------------------------------
def _chain(tracker):
    chain = build_chain(tracker)
    return chain if chain.clients else None


def _backup_provider(tracker, pid):
    """Một API dự phòng: key, model, bật/tắt."""
    info = PROVIDERS[pid]
    backups = tracker.get_setting("ai_backups") or {}
    cfg = backups.get(pid) or {}
    key = load_key(pid)
    with st.container(border=True):
        st.markdown(f"**{info['label']}** · tạo key ở {info['key_url']}"
                    + (f" · :material/key: …{key[-4:]}" if key else " · chưa có key"))
        with st.container(horizontal=True, vertical_alignment="bottom"):
            new_key = st.text_input(f"API key {info['label']}", type="password", key=f"bk-key-{pid}",
                                    label_visibility="collapsed", placeholder=f"dán API key {info['label']}")
            if st.button("Lưu key", icon=":material/key:", disabled=not new_key, key=f"bk-save-{pid}"):
                save_key(new_key, pid)
                st.session_state.pop(f"bk-models-{pid}", None)
                st.rerun()
            if key and st.button("Tải model", icon=":material/list:", key=f"bk-list-{pid}"):
                try:
                    st.session_state[f"bk-models-{pid}"] = OpenAICompatClient(pid, key).list_models()
                except AIError as exc:
                    st.error(str(exc), title="Không lấy được danh sách model")
        models = st.session_state.get(f"bk-models-{pid}") or []
        current = cfg.get("model") or info["default_model"]
        options = list(dict.fromkeys([m for m in [current, *models] if m]))
        with st.container(horizontal=True, vertical_alignment="bottom"):
            if options:
                model = st.selectbox(f"Model {info['label']}", options, key=f"bk-model-{pid}",
                                     help="Model lớn nằm đầu danh sách.")
            else:
                model = st.text_input(f"Model {info['label']}", "", key=f"bk-model-{pid}",
                                      placeholder="bấm 'Tải model' sau khi lưu key")
            enabled = st.toggle("Dùng khi Gemini hết lượt", bool(cfg.get("enabled")), key=f"bk-on-{pid}",
                                disabled=not key)
        if (model or "") != (cfg.get("model") or "") or enabled != bool(cfg.get("enabled")):
            backups[pid] = {"model": (model or "").strip(), "enabled": bool(enabled)}
            tracker.set_setting("ai_backups", backups)


def ai_settings_section(repo):
    tracker = Tracker(repo.conn)
    now = datetime.now(TZ)
    settings = tr.ai_settings(tracker)
    st.subheader("AI kiểm tra task (chạy trên máy chủ, không chạy trên máy bạn)")
    st.caption("Luật nhận diện vẫn chạy trước. AI chỉ xem lại tin luật coi là task và tin có tên, @tag hoặc hạn mà luật "
               "bỏ qua, mỗi lần gửi khoảng 15 tin kèm vài tin trước đó làm ngữ cảnh. Gói miễn phí của các dịch vụ AI có thể "
               "dùng dữ liệu gửi lên để cải thiện sản phẩm, nên hãy loại các cuộc trò chuyện riêng tư ở bên dưới.")

    key = load_key()
    with st.container(horizontal=True, vertical_alignment="bottom"):
        new_key = st.text_input("Gemini API key", type="password", key="ai_key",
                                placeholder="dán key tạo ở aistudio.google.com/apikey",
                                help=f"Đang có key …{key[-4:]}" if key else "Chưa có key")
        if st.button("Lưu key", icon=":material/key:", disabled=not new_key, key="ai_key_save"):
            save_key(new_key)
            st.session_state.pop("ai_models", None)
            st.success("Đã lưu key vào data/secrets.json (chỉ tài khoản của bạn đọc được).")
            key = new_key
    if key:
        st.caption(f":material/key: Đang dùng key …{key[-4:]}")

    models = st.session_state.get("ai_models")
    if key and st.button("Tải danh sách model", icon=":material/list:", key="ai_models_btn"):
        try:
            models = GeminiClient(key).list_models()
            st.session_state["ai_models"] = models
        except AIError as exc:
            st.error(str(exc), title="Không lấy được danh sách model")
    options = list(dict.fromkeys([m for m in [settings["ai_model"], *(models or [])] if m]))

    with st.form("ai_form"):
        enabled = st.toggle("Bật AI kiểm tra task (server tự chạy mỗi 10 phút)", settings["ai_enabled"])
        if options:
            model = st.selectbox("Model", options, index=0,
                                 help="Flash hoặc Flash-Lite bản ổn định nằm đầu danh sách.")
        else:
            model = st.text_input("Model", settings["ai_model"], placeholder="bấm 'Tải danh sách model' ở trên")
        c1, c2 = st.columns(2)
        limit = c1.number_input("Số lần gọi tối đa mỗi ngày", 1, 500, int(settings["ai_daily_limit"]),
                                help="Mỗi lần gọi xem khoảng 15 tin.")
        days = c2.number_input("Chỉ xem tin trong (ngày)", 1, 90, int(settings["ai_lookback_days"]))
        groups = tracker.known_groups()
        exclude = st.multiselect("Không gửi các cuộc trò chuyện này lên AI", groups,
                                 default=[g for g in settings["ai_exclude_groups"] if g in groups])
        if st.form_submit_button("Lưu cài đặt AI", icon=":material/save:"):
            tracker.set_setting("ai_enabled", bool(enabled))
            tracker.set_setting("ai_model", (model or "").strip())
            tracker.set_setting("ai_daily_limit", int(limit))
            tracker.set_setting("ai_lookback_days", int(days))
            tracker.set_setting("ai_exclude_groups", exclude)
            st.success("Đã lưu cài đặt AI.")
            settings = tr.ai_settings(tracker)

    pending = tr.pending_count(repo.conn, tracker.identity(), settings, now)
    last = tracker.get_setting("ai_last") or {}
    st.caption(f"Hôm nay đã gọi {tr.usage_today(tracker, now)}/{settings['ai_daily_limit']} lần · còn {pending} tin chờ AI xem"
               + (f" · lượt gần nhất {last['at'][11:16]}: xem {last.get('reviewed', 0)} tin" if last.get("at") else "")
               + (f" · lỗi: {last['error']}" if last.get("error") else ""))
    st.markdown("**API dự phòng khi Gemini hết lượt hoặc quá tải** (thử lần lượt từ trên xuống, đều có gói miễn phí)")
    for pid in PROVIDERS:
        _backup_provider(tracker, pid)

    chain = build_chain(tracker)
    if chain.clients:
        st.caption("Thứ tự sẽ thử: " + " → ".join(
            f"{getattr(c, 'provider', 'gemini')}:{c.model}" for c in chain.clients))
    if st.button("Chạy AI ngay (1 lần gọi)", icon=":material/auto_awesome:", disabled=not chain.clients, key="ai_run"):
        with st.spinner("Đang gửi tin cho AI…"):
            stats = tr.run_review(repo, tracker, chain, now, max_calls=1)
        if stats["error"]:
            st.error(stats["error"], title="AI chưa chạy xong")
        else:
            st.success(f"AI đã xem {stats['reviewed']} tin: {stats['tasks']} là task, {stats['rejected']} không phải.")


def ai_summary_page(repo):
    tracker = Tracker(repo.conn)
    now = datetime.now(TZ)
    settings = tr.ai_settings(tracker)
    st.title("Tóm tắt bằng AI")
    client = _chain(tracker)
    if not client:
        st.info("Vào **Cài đặt Zalo** → mục AI để dán API key và chọn model.", title="Chưa cấu hình AI")
        return
    groups = [g for g in tracker.known_groups() if g not in set(settings["ai_exclude_groups"])]
    chosen = st.multiselect("Cuộc trò chuyện", groups, default=groups, key="sum_groups")
    days = st.segmented_control("Khoảng thời gian", [1, 3, 7, 14], default=1, key="sum_days",
                                format_func=lambda d: "Hôm nay" if d == 1 else f"{d} ngày")
    question = st.text_input("Yêu cầu", "Tóm tắt việc cần làm, hạn chót, quyết định và câu hỏi còn bỏ ngỏ.", key="sum_q")
    if st.button("Tóm tắt", icon=":material/auto_awesome:", disabled=not chosen, key="sum_go"):
        since = (now - timedelta(days=int(days or 1))).isoformat()
        rows = repo.conn.execute(f"""SELECT group_name, sender_name, timestamp, message_content FROM messages
            WHERE timestamp >= ? AND group_name IN ({','.join('?' * len(chosen))}) ORDER BY group_name, timestamp""",
                                 (since, *chosen)).fetchall()
        if not rows:
            st.info("Không có tin nào trong khoảng này.")
            return
        lines, current = [], None
        for r in rows[-1500:]:
            if r["group_name"] != current:
                current = r["group_name"]
                lines.append(f"\n## {current}")
            lines.append(f"{r['timestamp'][5:16].replace('T', ' ')} {r['sender_name']}: "
                         f"{(r['message_content'] or '')[:500].replace(chr(10), ' ')}")
        me = tracker.identity()
        system = (f"Bạn tóm tắt tin nhắn Zalo công việc cho {me.display_name}. Trả lời bằng tiếng Việt, ngắn gọn, "
                  f"dạng gạch đầu dòng, chia mục: Việc của {me.display_name}; Việc của người khác; Hạn sắp tới; "
                  "Quyết định; Câu hỏi còn bỏ ngỏ. Chỉ dùng thông tin trong tin nhắn, ghi rõ ai nói và cuộc trò chuyện nào.")
        with st.spinner("Đang tóm tắt…"):
            try:
                st.session_state["sum_result"] = client.generate_text(system, question + "\n\nTin nhắn:\n" + "\n".join(lines))
                tracker.set_setting("ai_usage", {"date": now.date().isoformat(),
                                                 "calls": tr.usage_today(tracker, now) + 1})
            except AIError as exc:
                st.error(str(exc), title="Gemini báo lỗi")
    if st.session_state.get("sum_result"):
        with st.container(border=True):
            st.markdown(st.session_state["sum_result"])
