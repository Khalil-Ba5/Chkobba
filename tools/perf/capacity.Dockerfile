# Capacity test image (tools/perf/capacity.py): the app as Render runs it
# (python serve.py, one process), to be started with --cpus 0.5 --memory 512m.
# Only the app's own folders are copied: no .env, no database, no venv.
FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY serve.py ./
COPY ui ui
COPY engine engine
COPY models models
COPY services services
COPY locales locales
COPY assets assets
ENV PYTHONUNBUFFERED=1 PORT=8000 HOST=0.0.0.0
EXPOSE 8000
CMD ["python", "serve.py"]
