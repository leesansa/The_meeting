"""Streamlit 진입점: streamlit run src/meeting/webapp/app.py

로그인(Slack OIDC) → 권한 확인 → 조회 / 관리 화면.
"""
import streamlit as st

from meeting.auth import Role, can_view, login_email, resolve_role
from meeting.collectors.slack import SlackCollector
from meeting.config import get_settings
from meeting.db.engine import make_engine, session_factory
from meeting.webapp.views import admin_view, search_view

st.set_page_config(page_title="회의 자료 · 발언 조회", layout="wide")


@st.cache_resource
def _sessions():
    return session_factory(make_engine(get_settings().database_url))


def _oidc_email() -> str | None:
    try:
        return st.user.email if st.user.is_logged_in else None
    except Exception:  # 인증 설정(secrets.toml)이 없으면 로그인되지 않은 것으로 본다
        return None


def main() -> None:
    settings = get_settings()
    sessions = _sessions()
    st.session_state["_sessions"] = sessions

    email = login_email(_oidc_email(), settings)
    if email is None:
        st.title("회의 자료 · 발언 조회")
        st.write("팀장과 회의 담당자만 사용할 수 있습니다.")
        if st.button("Slack으로 로그인", type="primary"):
            st.login("slack")
        return

    with sessions() as s:
        person_id, role = resolve_role(s, email, settings.admin_emails)
        s.commit()

    if not can_view(role, "search"):
        st.title("회의 자료 · 발언 조회")
        st.error("권한이 없습니다. 관리자에게 문의하세요.")
        st.caption(f"로그인: {email}")
        if settings.env != "dev" and st.button("로그아웃"):
            st.logout()
        return

    pages = ["조회"] + (["관리"] if can_view(role, "admin") else [])
    with st.sidebar:
        page = st.radio("메뉴", pages)
        st.caption(f"{email} · {role.value}")
        if settings.env != "dev" and st.button("로그아웃"):
            st.logout()

    with sessions() as s:
        if page == "조회":
            search_view(s, (person_id, role))
        else:
            admin_view(s, (person_id, Role.ADMIN), lambda: SlackCollector.from_settings(settings))


main()
