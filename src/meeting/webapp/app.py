"""Streamlit 진입점: streamlit run src/meeting/webapp/app.py

로그인(Slack OIDC) → 권한 확인 → 조회 / 관리 화면.
"""
import streamlit as st

from meeting.auth import Role, can_view, login_email, oidc_identity_ok, resolve_role
from meeting.collectors.discord import DiscordCollector
from meeting.collectors.notion import NotionCollector
from meeting.collectors.slack import SlackCollector
from meeting.config import get_settings
from meeting.db.engine import make_engine, session_factory
from meeting.webapp.views import admin_view, digests_view, search_view

st.set_page_config(page_title="회의 자료 · 발언 조회", layout="wide")


@st.cache_resource
def _sessions():
    return session_factory(make_engine(get_settings().database_url))


def _oidc_email(team_id: str) -> str | None:
    """회사 Slack 워크스페이스 사용자이고 이메일이 인증된 경우에만 이메일을 돌려준다."""
    try:
        if not st.user.is_logged_in:
            return None
        claims = st.user.to_dict()
    except Exception:  # 인증 설정(secrets.toml)이 없으면 로그인되지 않은 것으로 본다
        return None
    if not oidc_identity_ok(claims, team_id):
        st.error("회사 Slack 워크스페이스 계정으로만 로그인할 수 있습니다.")
        if st.button("로그아웃"):
            st.logout()
        st.stop()
    return claims.get("email")


def _collector_factories(settings) -> dict:
    """토큰이 설정된 플랫폼만 채널 목록 새로고침 버튼을 보여준다."""
    factories = {}
    if settings.slack_bot_token:
        factories["slack"] = lambda: SlackCollector.from_settings(settings)
    if settings.discord_bot_token and settings.discord_guild_id:
        factories["discord"] = lambda: DiscordCollector.from_settings(settings)
    if settings.notion_reader_token:
        factories["notion"] = lambda: NotionCollector.from_settings(settings)
    return factories


def main() -> None:
    settings = get_settings()
    sessions = _sessions()
    st.session_state["_sessions"] = sessions

    oidc = None if settings.env == "dev" and settings.dev_login_email else _oidc_email(settings.slack_team_id)
    email = login_email(oidc, settings)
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

    pages = ["조회", "주간 자료"] + (["관리"] if can_view(role, "admin") else [])
    with st.sidebar:
        page = st.radio("메뉴", pages)
        st.caption(f"{email} · {role.value}")
        if settings.env != "dev" and st.button("로그아웃"):
            st.logout()

    with sessions() as s:
        if page == "조회":
            search_view(s, (person_id, role))
        elif page == "주간 자료":
            digests_view(s, (person_id, role))
        else:
            admin_view(s, (person_id, Role.ADMIN), _collector_factories(settings))


main()
