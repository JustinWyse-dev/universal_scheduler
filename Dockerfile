# NAC Roundup as a container: Azure Web App for Containers, or any Docker host.
#
#   docker build -t nac-roundup .
#   docker run --rm -p 8000:8000 nac-roundup          # sample data: invented names, safe anywhere
#
# The image never holds real data, secrets or sign-in settings (.dockerignore keeps data/raw/,
# data_private/ and .env* out). Real data and Microsoft sign-in are switched on by the host's app
# settings (DATA_MODE=real, ROUNDUP_DATA_DIR, ROUNDUP_AUTH=azure): see docs/AZURE_DEPLOY.md.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=8000 \
    DATA_MODE=sample \
    TZ=America/Denver \
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false

WORKDIR /app

# A user without a login shell or rights to change the app's own files.
RUN groupadd --system roundup \
 && useradd --system --gid roundup --create-home --home-dir /home/roundup --shell /usr/sbin/nologin roundup

COPY requirements.txt constraints.txt ./
RUN pip install --no-cache-dir -r requirements.txt -c constraints.txt

# The app stays owned by root (read-only to the app); only data/raw/ is writable, for a host that
# mounts real data there instead of setting ROUNDUP_DATA_DIR.
COPY . .
RUN mkdir -p /app/data/raw && chown roundup:roundup /app/data/raw

USER roundup

EXPOSE 8000

# Streamlit's own health endpoint (slim images have no curl, so Python asks).
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
  CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/_stcore/health' % os.environ.get('PORT', '8000'), timeout=4)" || exit 1

CMD ["sh", "-c", "exec python -m streamlit run app.py --server.port ${PORT:-8000} --server.address 0.0.0.0 --server.headless true --server.fileWatcherType none"]
