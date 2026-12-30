FROM python:3.12-slim

WORKDIR /app
COPY app ./app
COPY static ./static
COPY run.py ./run.py

# No third-party dependencies: standard library only.
# DEEPSEEK_API_KEY (optional) is injected at runtime, never baked in.
ENV HOST=0.0.0.0 PORT=8000 SUPPORT_DB_PATH=/data/support.db
RUN mkdir -p /data && useradd --create-home appuser && chown -R appuser /data /app
USER appuser
VOLUME ["/data"]
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health')"
CMD ["python3", "run.py"]
