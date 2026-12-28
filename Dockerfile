FROM node:24-slim AS frontend
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# 사내 회의 자료 시스템: 조회 화면(webapp)과 스케줄러(scheduler)가 같은 이미지를 쓴다.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY pyproject.toml alembic.ini ./
COPY src ./src
# 편집 가능 설치: migrate 명령이 /app/alembic.ini 를 찾는다
RUN pip install -e . \
 && useradd --create-home --uid 10001 app
COPY --from=frontend /app/frontend/dist /app/frontend/dist
USER app

# 스케줄은 코드에서 한국 시간(Asia/Seoul)으로 계산하므로 TZ 설정은 필요 없다
CMD ["python", "-m", "meeting", "scheduler"]
