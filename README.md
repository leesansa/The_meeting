# The_meeting

Slack · Notion · Discord 대화를 모아 **매주 회의 자료를 자동으로 만들고**, **누가 언제 무슨 말을 했는지** 찾아보는 사내 시스템입니다.

- 설계: [docs/superpowers/specs/2026-12-20-meeting-pipeline-design.md](docs/superpowers/specs/2026-12-20-meeting-pipeline-design.md)
- 1단계 구현 계획: [docs/superpowers/plans/2026-12-20-stage1-slack-lookup.md](docs/superpowers/plans/2026-12-20-stage1-slack-lookup.md)
- 설치·운영 안내: [docs/setup.md](docs/setup.md)
- Google Cloud 배포 안내: [docs/google-cloud.md](docs/google-cloud.md) (`compose.prod.yml` + `compose.cloud.yml`)

## 현재 상태 (1~5단계)

- Slack·Discord 공개 채널(과 공개 스레드) 증분 수집 → MySQL (utf8mb4, ngram 한국어 검색)
- Notion 공유 페이지의 댓글과 페이지 생성·수정 기록 수집 (읽기 전용 연동)
- Slack 로그인 + 권한(조회자/관리자) + 조회 기록
- Streamlit 조회 화면(사람·기간·플랫폼·채널·키워드, CSV) / 관리 화면(채널 켜기, 권한, 계정 연결, 조회 기록)
- 주간 회의 자료: 사내 LLM(vLLM)으로 스레드별 요약 → 근거 검증 → 주제 묶기 → Notion 게시, 조회 화면 "주간 자료" 메뉴
- 2단계 계획: [docs/superpowers/plans/2026-12-20-stage2-weekly-digest.md](docs/superpowers/plans/2026-12-20-stage2-weekly-digest.md)
- 3단계 계획: [docs/superpowers/plans/2026-12-20-stage3-discord.md](docs/superpowers/plans/2026-12-20-stage3-discord.md)
- 4단계 계획: [docs/superpowers/plans/2026-12-20-stage4-notion.md](docs/superpowers/plans/2026-12-20-stage4-notion.md)
- 운영 자동화: 매일 03:00 수집·보관 기간(1년) 정리, 금요일 16:00 주간 자료(한국 시간), 실패 시 Slack 운영 채널 알림, 관리 화면 "자동 실행 기록", Docker Compose 배포(`compose.prod.yml`)
- 5단계 계획: [docs/superpowers/plans/2026-12-20-stage5-operations.md](docs/superpowers/plans/2026-12-20-stage5-operations.md)

다음 단계: 배포해 2주 연속 자동 실행 확인 (docs/google-cloud.md, docs/setup.md 14절).
