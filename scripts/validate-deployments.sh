#!/usr/bin/env bash
# Validate without expanding the operator's .env into CI output.
set -euo pipefail
cd "$(dirname "$0")/.."
export POSTGRES_PASSWORD=validation-only HEYM_ADMIN_EMAILS=operator@example.com
export SECRET_KEY=validation-only ENCRYPTION_KEY=validation-only OAUTH_ISSUER=https://heym.example.com
export HEYM_DOCKER_SOCKET=/var/run/docker.sock
for file in docker-compose{,.cluster,.worker}.yml deploy/docker/compose.yaml; do
    docker compose --env-file /dev/null -f "$file" config --no-env-resolution --quiet
done
docker compose --env-file /dev/null -f deploy/docker/compose.yaml -f deploy/docker/sandbox.yaml config --quiet
for path in deploy/kubernetes/base deploy/kubernetes/overlays/*; do
    kubectl kustomize "$path" >/dev/null
done
