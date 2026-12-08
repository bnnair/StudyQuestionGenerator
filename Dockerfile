FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1

# Chromium prints the paper to PDF; Noto fonts cover English + Devanagari (Hindi, Marathi)
RUN apt-get update \
 && apt-get install -y --no-install-recommends chromium fonts-noto-core fonts-dejavu-core tzdata \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY .streamlit ./.streamlit
COPY qgapp ./qgapp
COPY app.py .

RUN useradd --create-home --uid 1000 app && mkdir -p /data/output && chown -R app /data
USER app

# Defaults; override in docker-compose.yml / .env
ENV QG_DATA_DIR=/data \
    QG_OUTPUT_DIR=/data/output \
    QG_ROOT=/library/Std-4 \
    QG_BASE_URL=http://freellmapi:3001/v1 \
    QG_MODEL=auto:fast

EXPOSE 5701
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:5701/_stcore/health')"

# The background question writer starts with the container (the app also restarts it if it stops).
CMD ["sh", "-c", "python -m qgapp.worker & exec streamlit run app.py --server.address=0.0.0.0 --server.port=5701"]
