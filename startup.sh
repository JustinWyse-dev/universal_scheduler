#!/bin/sh
# Start NAC Roundup on Azure App Service (Linux, Python, code deploy: no container).
# In the web app's Configuration > General settings, set Startup Command to:  bash startup.sh
# App Service installs requirements.txt during deployment (SCM_DO_BUILD_DURING_DEPLOYMENT=true).
# Real data and sign-in are app settings, never in this file: see docs/AZURE_DEPLOY.md.
set -e
cd "$(dirname "$0")"
export DATA_MODE="${DATA_MODE:-sample}"
exec python -m streamlit run app.py \
  --server.port "${PORT:-8000}" \
  --server.address 0.0.0.0 \
  --server.headless true \
  --server.fileWatcherType none
