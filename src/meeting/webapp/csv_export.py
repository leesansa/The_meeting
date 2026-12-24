import csv
import io

from meeting.messages import MessageRow

CSV_HEADER = ["시각", "플랫폼", "채널", "작성자", "본문", "원문"]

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
