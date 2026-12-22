#!/bin/bash
# 외부 MySQL을 한 번 덤프해 압축 파일로 남긴다 (docs/oracle-cloud.md 8절).
# 끝까지 받은 덤프만 정식 이름을 얻고, 그 뒤에만 오래된 백업을 지운다.
set -uo pipefail
umask 077

dir="${BACKUP_DIR:-/backups}"
keep_days="${BACKUP_KEEP_DAYS:-14}"
: "${MEETING_DB_HOST:?}" "${MEETING_DB_USER:?}" "${MEETING_DB_PASSWORD:?}" "${MEETING_DB_NAME:?}"

fail() { echo "백업 실패: $*" >&2; exit 1; }
[[ "$keep_days" =~ ^[1-9][0-9]*$ ]] || fail "BACKUP_KEEP_DAYS는 1 이상의 숫자여야 합니다"

final="$dir/meeting-$(date -u +%Y%m%d-%H%M%S).sql.gz"
partial="$dir/.partial-$$.sql"
options="$(mktemp)" || fail "임시 파일을 만들 수 없습니다"
trap 'rm -f "$options" "$partial" "$partial.gz"' EXIT
trap 'exit 1' INT TERM

# 비밀번호는 명령줄에 넘기면 프로세스 목록에 보이므로 권한 600인 옵션 파일로 넘긴다.
password="${MEETING_DB_PASSWORD//\\/\\\\}"
password="${password//\"/\\\"}"
printf '[client]\npassword="%s"\n' "$password" > "$options"

# GTID와 테이블스페이스 정보는 앱 계정 권한으로 읽을 수 없고 복구에도 필요 없다.
mysqldump --defaults-extra-file="$options" --ssl-mode=REQUIRED \
  --host="$MEETING_DB_HOST" --port="${MEETING_DB_PORT:-3306}" --user="$MEETING_DB_USER" \
  --default-character-set=utf8mb4 --single-transaction --no-tablespaces --set-gtid-purged=OFF \
  "$MEETING_DB_NAME" > "$partial" || fail "mysqldump가 오류로 끝났습니다"
[[ "$(tail -n 1 "$partial")" == "-- Dump completed"* ]] || fail "덤프가 도중에 끊겼습니다"
gzip -f "$partial" && mv "$partial.gz" "$final" || fail "압축 파일을 저장할 수 없습니다"

now="$(date +%s)"
for f in "$dir"/meeting-*.sql.gz; do
  if (( now - $(stat -c %Y "$f") > keep_days * 86400 )); then
    rm -f -- "$f"
  fi
done
echo "백업 완료: $(basename "$final") ($(stat -c %s "$final") bytes)"
