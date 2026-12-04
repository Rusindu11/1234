FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/backend/src

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*

COPY requirements.txt pyproject.toml ./
RUN pip install --no-cache-dir -r requirements.txt

COPY backend ./backend
RUN mkdir -p /app/exports /app/apk_releases && useradd -m -u 10001 trader && chown -R trader:trader /app

USER trader
EXPOSE 8000

CMD ["uvicorn", "trading_system.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
