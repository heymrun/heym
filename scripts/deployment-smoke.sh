#!/usr/bin/env bash
# Exercise a locally built release on disposable volumes and an isolated k3d cluster.
# Usage: scripts/deployment-smoke.sh heym-test:local
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
export HEYM_IMAGE="${1:?Pass a locally built release image tag}"
docker image inspect "$HEYM_IMAGE" >/dev/null
command -v k3d >/dev/null
scratch=$(mktemp -d)
name="heym-test-$(openssl rand -hex 5)"
export KUBECONFIG="$scratch/kubeconfig" COMPOSE_PROJECT_NAME="$name"
export HEYM_ADMIN_EMAILS=owner@example.com BACKEND_WORKERS=1 ALLOW_REGISTER=false
export HEYM_PORT=0 HEYM_BIND_ADDRESS=127.0.0.1 FRONTEND_URL=https://heym.example.com
export SECRET_KEY="" ENCRYPTION_KEY="" ENCRYPTION_KEYS_EXTRA="" CORS_ORIGINS="" OAUTH_ISSUER=""
POSTGRES_PASSWORD=$(openssl rand -hex 24)
export POSTGRES_PASSWORD

compose() { docker compose --env-file /dev/null -p "$name" -f deploy/docker/compose.yaml "$@"; }
cleanup() {
    compose down -v >/dev/null 2>&1 || true
    k3d cluster delete "$name" >/dev/null 2>&1 || true
    rm -rf "$scratch"
}
trap cleanup EXIT
compose up -d --wait --wait-timeout 180
url="http://$(compose port heym 4017)"
curl -fsS "$url/api/health" | grep -q '"healthy"'
compose exec -T heym test ! -e /var/run/docker.sock
compose exec -T heym sh -c 'test "$(stat -c %a /app/data/.heym-secrets)" = 600'
before=$(compose exec -T heym sha256sum /app/data/.heym-secrets)
printf 'Aa9%s\n' "$(openssl rand -hex 20)" | compose exec -T -w /app/backend heym \
    .venv/bin/python -m app.bootstrap_admin "$HEYM_ADMIN_EMAILS"
compose up -d --force-recreate --no-deps --wait --wait-timeout 180 heym
test "$before" = "$(compose exec -T heym sha256sum /app/data/.heym-secrets)"
test "$(compose exec -T postgres psql -U heym -tAc 'SELECT count(*) FROM users')" = 1
compose down -v

# k3d writes port 0 literally into kubeconfig. Ask the OS for a local port.
port=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')
k3d cluster create "$name" --api-port "127.0.0.1:$port" --no-lb \
    --kubeconfig-update-default=false --kubeconfig-switch-context=false \
    --k3s-arg '--disable=traefik,servicelb,metrics-server@server:0' \
    --k3s-arg '--kubelet-arg=pod-max-pids=1024@server:0' --timeout 180s
k3d kubeconfig get "$name" > "$KUBECONFIG"
test "$(kubectl config current-context)" = "k3d-$name"
kubectl get nodes
docker save "$HEYM_IMAGE" pgvector/pgvector:pg16 | docker exec -i "k3d-$name-server-0" ctr -n k8s.io images import -
kubectl create namespace heym
# Keep the fixture database outside the namespace that enforces restricted pods.
kubectl create namespace database
printf 'POSTGRES_PASSWORD=%s\n' "$POSTGRES_PASSWORD" > "$scratch/pg.env"
kubectl -n database create secret generic db --from-env-file="$scratch/pg.env"
kubectl create deployment postgres --image=pgvector/pgvector:pg16 --dry-run=client -o yaml | \
    kubectl patch --local -f - --type=json -o yaml -p='[
      {"op":"add","path":"/spec/template/spec/automountServiceAccountToken","value":false},
      {"op":"add","path":"/spec/template/spec/containers/0/envFrom","value":[{"secretRef":{"name":"db"}}]},
      {"op":"add","path":"/spec/template/spec/containers/0/readinessProbe","value":{"tcpSocket":{"port":5432}}}
    ]' | kubectl apply -n database -f -
kubectl expose deployment postgres -n database --port 5432
kubectl -n database rollout status deployment/postgres --timeout=120s
printf 'DATABASE_URL=postgresql+asyncpg://postgres:%s@postgres.database.svc:5432/postgres\nHEYM_ADMIN_EMAILS=%s\n' \
    "$POSTGRES_PASSWORD" "$HEYM_ADMIN_EMAILS" > "$scratch/heym.env"
kubectl -n heym create secret generic heym-secrets --from-env-file="$scratch/heym.env"
cp -R deploy/kubernetes "$scratch/manifests"
cat > "$scratch/kustomization.yaml" <<EOF
resources:
  - manifests/overlays/restricted
components:
  - manifests/components/ingress
namespace: heym
images:
  - name: ghcr.io/heymrun/heym
    newName: ${HEYM_IMAGE%:*}
    newTag: "${HEYM_IMAGE##*:}"
patches:
  - target: {kind: PersistentVolumeClaim, name: heym-data}
    patch: |-
      - op: replace
        path: /spec/accessModes
        value: [ReadWriteOnce]
EOF
kubectl apply -k "$scratch"
kubectl -n heym rollout status deployment/heym --timeout=220s
pod() { kubectl -n heym exec deploy/heym -- "$@"; }
pod curl -fsS http://localhost:4017/api/health | grep -q '"healthy"'
before=$(pod sha256sum /app/data/.heym-secrets)
kubectl -n heym rollout restart deployment/heym
kubectl -n heym rollout status deployment/heym --timeout=220s
test "$before" = "$(pod sha256sum /app/data/.heym-secrets)"
echo "Docker and Kubernetes startup and persistence checks passed."
