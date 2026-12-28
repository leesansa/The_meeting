from sqlalchemy import select

from meeting.db.tables import messages
from meeting.digest.evaluate import evaluate_models
from tests.digest_helpers import NOW, good, seed_week
from tests.fakes import FakeLLM


def test_report_compares_models(session):
    seed_week(session)
    refs = [f"m{i}" for i in session.scalars(select(messages.c.id).order_by(messages.c.id))]
    t1, t2 = good("배포 확정", refs[2]), good("시안 검토", refs[3])

    class Watching(FakeLLM):
        def complete(self, system, user):
            assert not session.in_transaction()
            return super().complete(system, user)

    a = Watching([t1, t2], model="model-a")
    b = FakeLLM(["깨짐", "깨짐", t2], model="model-b")
    report = evaluate_models(session, [a, b], week_start=None, now=NOW, max_threads=2, max_chars=6000,
                             clock=iter(range(100)).__next__)
    assert report.splitlines()[0].startswith("> 이 보고서에는 사내 대화가 담겨")
    assert "| model-a | 2 | 0 |" in report and "| model-b | 1 | 1 |" in report
    assert "배포 확정" in report and "시안 검토" in report
    assert "| 요약 실패 |" in report and "(요약 실패)" in report
