from datetime import datetime

from meeting.messages import MessageRow
from meeting.webapp.csv_export import rows_to_csv


def test_csv_has_bom_and_korean_header():
    data = rows_to_csv([MessageRow(1, datetime(2026, 12, 20, 9, 0), "slack", "dev", "김민수",
                                   "결제, 배포", "https://acme.slack.com/x")])
    assert data.startswith("\ufeff".encode())
    text = data.decode("utf-8-sig")
    assert text.splitlines()[0] == "시각,플랫폼,채널,작성자,본문,원문"
    assert '"결제, 배포"' in text
    assert "2026-12-20 09:00" in text


def test_default_period_uses_kst_today():
    from datetime import UTC, date
    from meeting.webapp.views import default_period
    # 12/20 16:00 UTC = 12/21 01:00 KST
    assert default_period(datetime(2026, 12, 20, 16, 0, tzinfo=UTC)) == (date(2026, 12, 15), date(2026, 12, 21))


def test_csv_neutralizes_formulas():
    rows = [MessageRow(1, datetime(2026, 12, 20, 9, 0), "slack", "dev", "@김민수",
                       '=HYPERLINK("http://x")', "https://acme.slack.com/x")]
    text = rows_to_csv(rows).decode("utf-8-sig")
    assert "'=HYPERLINK" in text and "'@김민수" in text


def test_resolve_period_handles_cleared_and_single_dates():
    from datetime import UTC, date
    from meeting.webapp.views import resolve_period
    now = datetime(2026, 12, 20, 3, 0, tzinfo=UTC)
    assert resolve_period((), now) == (date(2026, 12, 14), date(2026, 12, 20))
    assert resolve_period((date(2026, 12, 1),), now) == (date(2026, 12, 1), date(2026, 12, 1))
    assert resolve_period((date(2026, 12, 1), date(2026, 12, 5)), now) == (date(2026, 12, 1), date(2026, 12, 5))


def test_list_digests_newest_first_with_notion_url(session):
    from datetime import date
    from sqlalchemy import insert
    from meeting.db.tables import digests
    from meeting.webapp.digest_list import list_digests

    def add(ws, page_id):
        session.execute(insert(digests).values(week_start=ws, period_end=datetime(2026, 12, 20),
                                               content_md="# 자료", model="m", notion_page_id=page_id,
                                               created_at=datetime(2026, 12, 20), updated_at=datetime(2026, 12, 20)))
    add(date(2026, 12, 7), "1a2b-3c")
    add(date(2026, 12, 14), None)
    rows = list_digests(session)
    assert [r.week_start for r in rows] == [date(2026, 12, 14), date(2026, 12, 7)]
    assert rows[0].notion_url is None and rows[1].notion_url == "https://www.notion.so/1a2b3c"
