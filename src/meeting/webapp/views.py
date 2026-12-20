"""조회 화면과 관리 화면 (설계 5.5)."""
import csv
from dataclasses import dataclass
import io
from datetime import UTC, date, datetime, timedelta

import streamlit as st
from sqlalchemy import select
from sqlalchemy.orm import Session

from meeting.auth import Role, apply_role_change, log_access, role_list
from meeting.channels import apply_channel_toggle, sync_channels
from meeting.identity import apply_identity_link, link_candidates
from meeting.job_runs import DAILY, DIGEST, job_health_warnings, recent_runs
from meeting.db.tables import access_log, channels, collection_state, digests, people
from meeting.messages import KST, MessageRow, search_messages

CSV_HEADER = ["시각", "플랫폼", "채널", "작성자", "본문", "원문"]
ROLE_LABELS = {Role.NONE: "권한 없음", Role.VIEWER: "조회자", Role.ADMIN: "관리자"}


_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _safe_cell(value: str) -> str:
    """엑셀이 수식으로 실행하지 않도록 수식 시작 문자 앞에 '를 붙인다."""
    return "'" + value if value.startswith(_FORMULA_PREFIXES) else value


def rows_to_csv(rows: list[MessageRow]) -> bytes:
    """엑셀에서 한글이 깨지지 않도록 UTF-8 BOM을 붙인다."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(CSV_HEADER)
    for r in rows:
        w.writerow([r.created_at_kst.strftime("%Y-%m-%d %H:%M"), r.platform,
                    _safe_cell(r.channel_name), _safe_cell(r.author_name), _safe_cell(r.body),
                    r.permalink])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def default_period(now: datetime) -> tuple[date, date]:
    """기본 조회 기간: 한국 날짜 기준 오늘 포함 7일 (서버 시간대와 무관)."""
    today = now.astimezone(KST).date()
    return today - timedelta(days=6), today


def resolve_period(value, now: datetime) -> tuple[date, date]:
    """날짜 입력값 → (시작, 끝). 비우면 기본 기간, 하나만 고르면 그 하루."""
    dates = [d for d in (value if isinstance(value, (tuple, list)) else [value]) if d]
    if not dates:
        return default_period(now)
    return dates[0], dates[-1]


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
        start, end = resolve_period(period, datetime.now(UTC))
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


JOB_LABELS = {DAILY: "매일 수집", DIGEST: "주간 자료"}
PLATFORM_LABELS = {"slack": "Slack", "discord": "Discord", "notion": "Notion"}


def admin_view(session: Session, admin: tuple[int, Role], collector_factories: dict) -> None:
    """collector_factories: 플랫폼 이름 → 수집기를 만드는 함수 (토큰이 설정된 플랫폼만)."""
    st.header("관리")
    if notice := st.session_state.pop("_admin_notice", None):
        st.warning(notice)

    st.subheader("수집 채널")
    for platform, factory in collector_factories.items():
        if st.button(f"{PLATFORM_LABELS.get(platform, platform)} 채널 목록 새로고침"):
            try:
                sync_channels(session, platform, factory().list_channels())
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
    sessions = st.session_state["_sessions"]

    def _toggle(channel_id: int, expected: bool, key: str) -> None:
        # 사용자가 방금 바꾼 값만 쓴다. 화면을 연 뒤 다른 관리자가 바꿨다면 적용하지 않는다.
        with sessions.begin() as s:
            ok = apply_channel_toggle(s, channel_id, expected=expected, enabled=st.session_state[key])
        if not ok:
            st.session_state["_admin_notice"] = "다른 관리자가 먼저 바꿔서 적용하지 않았습니다. 최신 상태로 다시 표시합니다."

    for r in rows:
        c1, c2 = st.columns([3, 2])
        key = f"ch-{r.id}-{int(r.enabled)}"  # DB 값이 바뀌면 위젯도 새로 만든다
        c1.checkbox(f"{r.platform} #{r.name}", value=bool(r.enabled), key=key,
                    on_change=_toggle, args=(r.id, bool(r.enabled), key))
        status = "아직 수집 안 함" if r.last_run_at is None else f"마지막 수집 {r.last_run_at:%m-%d %H:%M} UTC"
        c2.caption(status + (f" · 오류: {r.last_error}" if r.last_error else ""))

    st.subheader("권한")

    def _change_role(person_id: int, expected: Role, key: str) -> None:
        with sessions.begin() as s:
            ok = apply_role_change(s, admin, person_id, expected, st.session_state[key])
        if not ok:
            st.session_state["_admin_notice"] = "다른 관리자가 먼저 바꿔서 적용하지 않았습니다. 최신 상태로 다시 표시합니다."

    query = st.text_input("이름 또는 이메일로 찾기", key="role-query")
    found = role_list(session, query)
    if not query.strip():
        st.caption("권한이 있는 사람만 보입니다. 새로 권한을 주려면 이름이나 이메일로 찾으세요.")
    elif not found:
        st.caption("찾는 사람이 없습니다. 한 번 이상 로그인했거나 Slack에서 수집된 사람만 나옵니다.")
    for p in found:
        current = Role(p.role)
        key = f"role-{p.id}-{current.value}"
        st.selectbox(f"{p.name} ({p.email})", list(Role), index=list(Role).index(current),
                     format_func=ROLE_LABELS.get, key=key,
                     on_change=_change_role, args=(p.id, current, key))

    st.subheader("계정 연결")
    st.caption("Discord 계정과 사내 이메일로 연결되지 않은 계정입니다. 사람을 고르면 그 사람의 발언으로 합쳐집니다. "
               "잘못 연결했다면 '(연결 안 함)'으로 되돌리세요. 바꾼 기록은 조회 기록에 남습니다.")
    choices = [None] + [p.id for p in session.execute(select(people.c.id).order_by(people.c.name))]
    labels = {p.id: f"{p.name} ({p.email})" for p in session.execute(select(people.c.id, people.c.name,
                                                                            people.c.email))}

    def _link(identity_id: int, expected: int | None, key: str) -> None:
        with sessions.begin() as s:
            ok = apply_identity_link(s, admin, identity_id, expected_person_id=expected,
                                     person_id=st.session_state[key])
        if not ok:
            st.session_state["_admin_notice"] = "다른 관리자가 먼저 바꿔서 적용하지 않았습니다. 최신 상태로 다시 표시합니다."

    candidates = link_candidates(session)
    if not candidates:
        st.caption("없음")
    for c in candidates:
        key = f"link-{c.identity_id}-{c.person_id}"
        st.selectbox(f"{PLATFORM_LABELS.get(c.platform, c.platform)} · {c.display_name or c.external_id} "
                     f"({c.external_id}, 발언 {c.message_count}건)",
                     choices, index=choices.index(c.person_id) if c.person_id in choices else 0,
                     format_func=lambda v: "(연결 안 함)" if v is None else labels.get(v, str(v)),
                     key=key, on_change=_link, args=(c.identity_id, c.person_id, key))

    st.subheader("최근 조회 기록 (100건)")
    logs = session.execute(
        select(access_log.c.created_at, people.c.name, access_log.c.action, access_log.c.params)
        .join(people, people.c.id == access_log.c.person_id)
        .order_by(access_log.c.created_at.desc()).limit(100)
    ).all()
    st.dataframe([{"시각(UTC)": l.created_at, "사람": l.name, "작업": l.action, "조건": l.params}
                  for l in logs], hide_index=True)

    st.subheader("자동 실행 기록 (최근 20건)")
    for w in job_health_warnings(session, datetime.now(UTC)):
        st.warning(w)

    def _kst(dt):
        return dt.replace(tzinfo=UTC).astimezone(KST).strftime("%Y-%m-%d %H:%M") if dt else ""
    runs = recent_runs(session, 20)
    if not runs:
        st.info("아직 자동 실행 기록이 없습니다. 스케줄러를 띄우면 매일 작업과 주간 작업이 여기에 남습니다.")
    else:
        st.dataframe([{"작업": JOB_LABELS.get(r.job, r.job), "시작(KST)": _kst(r.started_at),
                       "종료(KST)": _kst(r.finished_at), "상태": r.status, "요약": r.summary}
                      for r in runs], hide_index=True)


@dataclass(frozen=True)
class DigestRow:
    id: int
    week_start: date
    period_end_kst: datetime
    model: str
    notion_url: str | None
    content_md: str


def list_digests(session: Session, limit: int = 52) -> list[DigestRow]:
    rows = session.execute(
        select(digests.c.id, digests.c.week_start, digests.c.period_end, digests.c.model,
               digests.c.notion_page_id, digests.c.content_md)
        .order_by(digests.c.week_start.desc()).limit(limit)
    )
    return [
        DigestRow(r.id, r.week_start, r.period_end.replace(tzinfo=UTC).astimezone(KST), r.model,
                  f"https://www.notion.so/{r.notion_page_id.replace('-', '')}" if r.notion_page_id else None,
                  r.content_md)
        for r in rows
    ]


def digests_view(session: Session, viewer: tuple[int, Role]) -> None:
    st.header("주간 회의 자료")
    log_access(session, viewer[0], "view_digests", {})
    session.commit()
    rows = list_digests(session)
    if not rows:
        st.info("아직 만들어진 주간 자료가 없습니다. `python -m meeting digest`로 만들 수 있습니다.")
        return
    for i, r in enumerate(rows):
        with st.expander(f"{r.week_start:%Y-%m-%d} 주 (~{r.period_end_kst:%m-%d %H:%M} KST)", expanded=(i == 0)):
            if r.notion_url:
                st.link_button("Notion에서 열기", r.notion_url)
            st.markdown(r.content_md)
