# The_meeting

Slack · Notion · Discord 대화를 모아 **매주 회의 자료를 자동으로 만들고**, **누가 언제 무슨 말을 했는지** 찾아보는 사내 시스템입니다.

## 할 수 있는 일

- **수집:** Slack·Discord 공개 채널과 스레드, Notion 공유 페이지의 댓글과 생성·수정 기록. 매일 03:00에 자동으로 모읍니다.
- **조회:** 사람·기간·플랫폼·채널·한국어 키워드로 찾고 CSV로 내려받습니다. Slack으로 로그인하고, 허락받은 사람만 볼 수 있습니다.
- **관리:** 수집할 채널, 권한, 계정 연결, 조회 기록, 자동 실행 기록
- **주간 회의 자료 (선택):** 사내 LLM으로 요약해 금요일 16:00에 Notion에 게시합니다. LLM이 없으면 끄고 수집과 조회만 쓸 수 있습니다.
- **운영:** Docker Compose 배포, 실패하면 Slack 알림, 매일 DB 백업(Google Cloud 구성), 메시지 보관 기간 1년

## 문서

| 문서 | 내용 |
|---|---|
| [docs/google-cloud.md](docs/google-cloud.md) | Google Cloud VM에 설치하기 |
| [docs/setup.md](docs/setup.md) | 토큰 발급, 화면 사용법, 사내 서버 설치 |
| [설계 문서](docs/superpowers/specs/2026-12-20-meeting-pipeline-design.md) | 구조와 결정 사항 |
| [docs/superpowers/plans/](docs/superpowers/plans/) | 단계별 구현 계획 (기록) |

## 현재 상태

Google Cloud VM에서 시험용 Slack으로 동작을 확인했습니다. 2주 연속 자동 실행 확인이 남아 있고, 실제 사내 대화는 보안·개인정보 담당자의 승인 뒤에 연결합니다.
