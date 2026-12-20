from datetime import datetime

from meeting.messages import MessageRow
from meeting.webapp.views import rows_to_csv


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
    assert default_period(datetime(2026, 12, 20, 16, 0, tzinfo=UTC)) == (date(2026, 12, 14), date(2026, 12, 21))
