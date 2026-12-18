FROM ghcr.io/astral-sh/uv:0.11.31 AS uv
FROM python:3.12-slim
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 LOCAL_DEMO=false LYOR_HOSTED=true
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project --no-cache
COPY backend/main.py backend/domain.py backend/db.py backend/provider.py backend/sop.py backend/hosted.py ./
USER 10001:10001
CMD ["sh","-c","exec .venv/bin/uvicorn main:app --host 0.0.0.0 --port ${PORT:-8080} --no-proxy-headers"]
