#!/bin/bash
set -e

.venv/bin/python -m app.deployment

echo "Starting application..."
exec .venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 10105 --workers 8 --proxy-headers --forwarded-allow-ips="${FORWARDED_ALLOW_IPS:-127.0.0.1}"
