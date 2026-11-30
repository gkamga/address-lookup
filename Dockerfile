FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DISPLAY=:99 \
    LOOKUP_OUT_DIR=/app/out \
    LOOKUP_DATA_DIR=/app/data

WORKDIR /app

# Xvfb provides the virtual display Cloudflare Turnstile requires (headless
# Chromium is rejected; a headful browser on a virtual display passes).
RUN apt-get update \
    && apt-get install -y --no-install-recommends xvfb ca-certificates libatomic1 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install -r requirements.txt \
    && python -m playwright install --with-deps chromium

COPY lookup/ ./lookup/
COPY names.csv entrypoint.sh ./
RUN chmod +x entrypoint.sh && mkdir -p out data

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=5 --start-period=20s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=5)" || exit 1

ENTRYPOINT ["./entrypoint.sh"]
# Default: API service. For a one-off run override the command:
#   docker compose run --rm lookup python -m lookup run --input names.csv
CMD ["python", "-m", "lookup", "serve"]
