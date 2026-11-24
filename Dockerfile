FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends jq && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/ /app/
# 前端静态文件 (Vue 单文件) 放到 /app/static
COPY frontend/ /app/static/

ENV DB_PATH=/data/sub.db
ENV PORT=8000

EXPOSE 8000

# 用 gunicorn 跑生产
CMD ["gunicorn", "-w", "2", "--threads", "4", "-b", "0.0.0.0:8000", "--access-logfile", "-", "app:app"]
