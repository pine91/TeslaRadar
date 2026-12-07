FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY --chmod=0644 app.py agent.py ingest.py providers.py research.py store.py ./
COPY --chmod=0644 static/index.html static/app.js static/style.css static/
USER 10001
EXPOSE 3000
CMD ["python", "app.py", "--host", "0.0.0.0"]
