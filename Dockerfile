# ローカル実行・Cloud Run デプロイ対応コンテナ（外部pip依存ゼロ）
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080

WORKDIR /app

COPY data/cities_all.csv /app/data/cities_all.csv
COPY model/wellbeing_model.py /app/model/wellbeing_model.py
COPY webapp/ /app/webapp/
COPY cli.py /app/cli.py

EXPOSE 8080

CMD ["python3", "/app/webapp/server.py"]
