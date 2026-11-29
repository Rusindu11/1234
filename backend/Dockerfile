FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt constraints.txt ./
RUN pip install --no-cache-dir -c constraints.txt -r requirements.txt && useradd --system --uid 10001 --create-home rsai
COPY rsai ./rsai
COPY migrations ./migrations
COPY catalog.json ./
USER rsai
EXPOSE 8000
CMD ["uvicorn","rsai.main:app","--host","0.0.0.0","--port","8000","--no-access-log"]
