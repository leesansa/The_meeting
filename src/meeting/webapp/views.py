"""조회 화면과 관리 화면 (설계 5.5)."""
import csv
import io
from datetime import UTC, date, datetime, timedelta

import streamlit as st
from sqlalchemy import select
from sqlalchemy.orm import Session

from meeting.auth import Role, log_access, set_role
from meeting.channels import set_channel_enabled, sync_channels
from meeting.db.tables import access_log, channels, collection_state, identities, people
from meeting.messages import KST, MessageRow, search_messages

CSV_HEADER = ["시각", "플랫폼", "채널", "작성자", "본문", "원문"]
ROLE_LABELS = {Role.NONE: "권한 없음", Role.VIEWER: "조회자", Role.ADMIN: "관리자"}


def rows_to_csv(rows: list[MessageRow]) -> bytes:
    """엑셀에서 한글이 깨지지 않도록 UTF-8 BOM을 붙인다."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(CSV_HEADER)
    for r in rows:
        w.writerow([r.created_at_kst.strftime("%Y-%m-%d %H:%M"), r.platform, r.channel_name,
                    r.author_name, r.body, r.permalink])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def default_period(now: datetime) -> tuple[date, date]:
    """기본 조회 기간: 한국 날짜 기준 최근 7일 (서버 시간대와 무관)."""
    today = now.astimezone(KST).date()
    return today - timedelta(days=7), today


def search_view(session: Session, viewer: tuple[int, Role]) -> None:
    st.header("발언 조회")
    person_rows = session.execute(
        select(people.c.id, people.c.name, people.c.email).order_by(people.c.name)).all()
    channel_rows = session.execute(
        select(channels.c.id, channels.c.platform, channels.c.name).order_by(channels.c.name)).all()

    with st.form("search"):
        c1, c2 = st.columns(2)
        person = c1.selectbox("사람", [None, *person_rows],
                              format_func=lambda p: "전체" if p is None else f"{p.name} ({p.email})")
        period = c2.date_input("기간 (한국 시간)", default_period(datetime.now(UTC)))
        c3, c4 = st.columns(2)
        platforms = c3.multiselect("플랫폼", ["slack", "discord", "notion"], placeholder="전체")
        chans = c4.multiselect("채널", channel_rows,
                               format_func=lambda c: f"{c.platform} #{c.name}", placeholder="전체")
        keyword = st.text_input("키워드")
        submitted = st.form_submit_button("검색")

    if submitted:
        dates = list(period) if isinstance(period, (tuple, list)) else [period]
        start, end = dates[0], dates[-1]  # 날짜를 하나만 고르면 그 하루
        params = {
            "person_id": person.id if person else None,
            "start": start.isoformat(), "end": end.isoformat(),
            "platforms": platforms, "channel_ids": [c.id for c in chans], "keyword": keyword,
        }
        rows = search_messages(session, person_id=params["person_id"], start=start, end=end,
                               channel_ids=params["channel_ids"] or None,
                               platforms=platforms or None, keyword=keyword or None)
        log_access(session, viewer[0], "search", params)
        session.commit()
        st.session_state["results"] = rows
        st.session_state["result_params"] = params

    rows: list[MessageRow] = st.session_state.get("results", [])
    if not rows:
        if submitted:
            st.info("조건에 맞는 메시지가 없습니다.")
        return
    st.caption(f"{len(rows)}건 (최대 500건, 최신순)")
    st.dataframe(
        [{"시각": r.created_at_kst.strftime("%Y-%m-%d %H:%M"), "플랫폼": r.platform,
          "채널": r.channel_name, "작성자": r.author_name, "본문": r.body, "원문": r.permalink}
         for r in rows],
        column_config={"원문": st.column_config.LinkColumn("원문", display_text="원문")},
        hide_index=True, use_container_width=True,
    )

    def _log_export():
        with st.session_state["_sessions"].begin() as s:
            log_access(s, viewer[0], "export_csv", st.session_state.get("result_params", {}))

    st.download_button("CSV 내려받기", rows_to_csv(rows), file_name="messages.csv",
                       mime="text/csv", on_click=_log_export)


def admin_view(session: Session, admin: tuple[int, Role], slack_collector_factory) -> None:
    st.header("관리")

    st.subheader("수집 채널")
    if st.button("Slack 채널 목록 새로고침"):
        try:
            sync_channels(session, "slack", slack_collector_factory().list_channels())
            session.commit()
            st.success("채널 목록을 가져왔습니다. 새 채널은 꺼진 상태입니다.")
        except Exception as e:
            session.rollback()
            st.error(f"채널 목록을 가져오지 못했습니다: {e}")
    rows = session.execute(
        select(channels.c.id, channels.c.platform, channels.c.name, channels.c.enabled,
               collection_state.c.last_run_at, collection_state.c.last_error)
        .outerjoin(collection_state, collection_state.c.channel_id == channels.c.id)
        .order_by(channels.c.platform, channels.c.name)
    ).all()
    if not rows:
        st.info("등록된 채널이 없습니다. 위 버튼으로 채널 목록을 가져오세요.")
    for r in rows:
        c1, c2 = st.columns([3, 2])
        on = c1.checkbox(f"{r.platform} #{r.name}", value=bool(r.enabled), key=f"ch-{r.id}")
        if on != bool(r.enabled):
            set_channel_enabled(session, r.id, on)
            session.commit()
        status = "아직 수집 안 함" if r.last_run_at is None else f"마지막 수집 {r.last_run_at:%m-%d %H:%M} UTC"
        c2.caption(status + (f" · 오류: {r.last_error}" if r.last_error else ""))

    st.subheader("권한")
    for p in session.execute(select(people.c.id, people.c.name, people.c.email, people.c.role)
                             .order_by(people.c.name)).all():
        current = Role(p.role)
        chosen = st.selectbox(f"{p.name} ({p.email})", list(Role), index=list(Role).index(current),
                              format_func=ROLE_LABELS.get, key=f"role-{p.id}")
        if chosen is not current:
            set_role(session, admin, p.id, chosen)
            session.commit()
            st.success(f"{p.name}: {ROLE_LABELS[chosen]}")

    st.subheader("미확인 사용자 (사내 이메일과 연결되지 않은 계정)")
    unknown = session.execute(select(identities.c.platform, identities.c.external_id,
                                     identities.c.display_name)
                              .where(identities.c.person_id.is_(None))).all()
    st.dataframe([dict(r._mapping) for r in unknown], hide_index=True) if unknown else st.caption("없음")

    st.subheader("최근 조회 기록 (100건)")
    logs = session.execute(
        select(access_log.c.created_at, people.c.name, access_log.c.action, access_log.c.params)
        .join(people, people.c.id == access_log.c.person_id)
        .order_by(access_log.c.created_at.desc()).limit(100)
    ).all()
    st.dataframe([{"시각(UTC)": l.created_at, "사람": l.name, "작업": l.action, "조건": l.params}
                  for l in logs], hide_index=True)
