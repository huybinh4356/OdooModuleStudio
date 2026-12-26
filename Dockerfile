FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    ODOO_ADDONS_DIR=/output/addons

WORKDIR /app

COPY server.py generator.py db.py docker_ops.py presets.py index.html requirements.txt ./

RUN mkdir -p /output/addons

EXPOSE 8765

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/api/health', timeout=3)" || exit 1

CMD ["python", "server.py", "--host", "0.0.0.0", "--port", "8765", "--no-browser"]
