# Heym on Kubernetes

Deploy Heym on Kubernetes without a Docker socket. Run every sandbox as its own pod, with guides for storage, networking, and workers.

Example manifests for running Heym without a Docker socket. Every sandbox (Python
tools, skills, the Code node, file analysis, Playwright, MCP stdio, Codex, OpenCode)
runs as its own pod through the Kubernetes API.

## Requirements

- Kubernetes 1.30 or newer (sandbox stdin uses the `v5.channel.k8s.io` attach protocol).
- A CNI that enforces NetworkPolicy. Heym checks this before the first offline
  sandbox and refuses to run offline sandboxes when a test pod can still connect.
- A kubelet `podPidsLimit`. Pods have no per-pod PID limit field, so this is the only
  fork-bomb guard besides memory, CPU and the deadline. Heym cannot check it: a
  container's `/sys/fs/cgroup/pids.max` is its own cgroup's, not the pod's. Talos
  ships without one.

## Install

Use a dedicated namespace, a PostgreSQL database and persistent storage. The default claim requests 50 GiB of ReadWriteMany storage. Select a compatible storage class or patch the claim to ReadWriteOnce before applying it. The main pod requests 500m CPU and 1 GiB memory, with limits of 4 CPUs and 4 GiB. Allow additional capacity for sandbox pods: a browser pod requests 2 GiB of memory (`HEYM_PLAYWRIGHT_SANDBOX_MEMORY`). Use a direct PostgreSQL connection or session pooling for startup so the advisory lock stays on one connection across migrations.

For a new release installation, start with `deploy/kubernetes/overlays/restricted`. It enforces restricted pod security in the namespace, runs Heym as UID 1000 and keeps the image filesystem read-only. The storage driver must support writes by this user. Keep existing installations on `deploy/kubernetes/base` until you have checked ownership and backed up your files. The base keeps the existing runtime user.

1. Pin a release image containing the startup and administrator commands in your Kustomize overlay.
2. Create `heym-secrets` using your secret manager. A private environment file is also supported. Include `DATABASE_URL` (postgresql+asyncpg), `HEYM_ADMIN_EMAILS` and the public HTTPS `FRONTEND_URL`. For an existing installation or multiple instances, supply the original `SECRET_KEY` and `ENCRYPTION_KEY` explicitly on every instance.
3. Apply the manifests and run the local administrator command once for a fresh database.

```bash
kubectl apply -f deploy/kubernetes/base/namespace.yaml
kubectl -n heym create secret generic heym-secrets --from-env-file=/secure/heym.env
kubectl apply -k deploy/kubernetes/overlays/restricted
kubectl -n heym rollout status deployment/heym
kubectl -n heym exec -it deployment/heym -- sh -c \
  'cd /app/backend && exec .venv/bin/python -m app.bootstrap_admin owner@example.com'
```

Only the operator can create the first administrator. Public registration defaults to closed in these manifests. Change `ALLOW_REGISTER` in your overlay to allow ordinary accounts after setup.

A fresh single-instance deployment can generate missing keys once on the persistent claim. This needs POSIX file permissions and atomic hard links. Back up `/app/data/.heym-secrets` with its owner and mode `0600`. Use a managed Secret when the storage driver changes file permissions. Explicit keys take precedence. Restore the original keys if startup stops after a storage or database change. Recreating the pod preserves the claim. Keep one main replica and use separate worker Deployments for scaling.

### Ingress and access

The ClusterIP Service exposes port 4017. Include `deploy/kubernetes/components/ingress` in a Kustomize overlay when you have an ingress controller. Replace both sample hostnames with the host in `FRONTEND_URL`, select your ingress class and provision the `heym-tls` TLS Secret. Preserve Host and WebSocket upgrades. Verify `/api/health` and `/.well-known/oauth-authorization-server` through HTTPS.

The backend needs permission to create, inspect, list, attach to and delete pods, read pod logs and inspect PVCs. The base role has no direct Secret access. Pod creation is powerful because a pod can mount namespace resources. Keep unrelated workloads and credentials out of this namespace. Each sandbox runs without a service account token. Run `scripts/k8s-sandbox-smoke.sh CONTEXT` on an isolated test cluster before offering sandbox workloads.

## Helm

[heym-helm](https://github.com/amasolov/heym-helm) is a community chart maintained by
Alexey Masolov and published on
[Artifact Hub](https://artifacthub.io/packages/helm/heym/heym), with platform presets for
OpenShift, EKS, AKS and GKE:

    helm install heym oci://ghcr.io/amasolov/charts/heym -n heym --create-namespace -f values.yaml

Use an existing Secret, pin the image version and set `env.HEYM_ADMIN_EMAILS` and `env.ALLOW_REGISTER` in your values. On older images that lack a passwd entry for the assigned UID, set `env.LOGNAME` to `heym`. Check the chart defaults separately when upgrading.

## Storage

`heym-data` holds Drive files, plugins and the Codex/OpenCode workspaces. Sandbox
pods mount one subPath of it per run. With `ReadWriteMany` they can run on any node.
With `ReadWriteOnce` they are pinned to the backend's node. `ReadWriteOncePod` does
not work.

## Custom CA bundles

Mount your CA bundle into the backend pod and point `SSL_CERT_FILE` (or
`REQUESTS_CA_BUNDLE`, `NODE_EXTRA_CA_CERTS`) at it. Heym copies the file to
`codex-workspaces/_ca/` on the claim and mounts that copy read-only at the same
path in every sandbox that receives the variable. With a `ReadWriteOnce` claim,
those sandboxes run on the backend's node.

A CA does not open the network. Sandbox egress reaches public addresses only, so an
internal package mirror, proxy or API needs its own rule, for example:

    apiVersion: networking.k8s.io/v1
    kind: NetworkPolicy
    metadata:
      name: heym-sandbox-egress-internal-mirror
    spec:
      podSelector:
        matchLabels:
          app.kubernetes.io/managed-by: heym
          heym.run/network: egress
      policyTypes: [Egress]
      egress:
        - to:
            - ipBlock: {cidr: 10.20.30.40/32}
          ports:
            - {protocol: TCP, port: 443}

## A dedicated sandbox namespace

Set `HEYM_SANDBOX_K8S_NAMESPACE` to run sandboxes elsewhere, label that namespace
`pod-security.kubernetes.io/enforce: restricted`, move the Role there, and keep a
Role in Heym's namespace that grants `get` on `pods`. Workspace sandboxes then need
a claim named `heym-data` in the sandbox namespace bound to the same RWX share
(a second, statically provisioned PersistentVolume).

## Credentials from Kubernetes Secrets

A Secret labelled `heym.run/credential: "true"` becomes a read-only credential.
Values stay in each process's memory and never reach the database or its backups,
and changing the Secret rotates the credential without a restart. Anything that
writes a Secret works: External Secrets Operator, SealedSecrets, SOPS through Flux
or Argo CD, or `kubectl`.

Add the component to your overlay. It grants the ServiceAccount `get`, `list` and
`watch` on Secrets and sets `HEYM_K8S_CREDENTIALS=true` on every Deployment:

    components:
      - ../../components/kubernetes-credentials

Secrets RBAC can't be narrowed by label, so Heym can read every Secret in the
watched namespace. Run Heym in its own namespace, or set
`HEYM_K8S_CREDENTIALS_NAMESPACE` to one that holds only Heym credentials. Startup
refuses while any of `HEYM_PYTHON_TOOL_SANDBOX`, `HEYM_PLAYWRIGHT_SANDBOX` or
`HEYM_MCP_STDIO_SANDBOX` is `subprocess`, because user code would run next to the
ServiceAccount token.

    apiVersion: v1
    kind: Secret
    metadata:
      name: heym-cred-llm-gateway
      labels:
        heym.run/credential: "true"
      annotations:
        heym.run/name: llm-gateway              # credential name shown in Heym
        heym.run/type: custom                   # a credential type
        heym.run/owner: admin@example.com       # an existing user
        heym.run/share-users: alice@example.com # optional, comma-separated emails
        heym.run/share-teams: automation        # optional, comma-separated team names
    stringData:
      base_url: http://llm-gateway.internal/v1
      api_key: sk-...

Each data key is a config field. For a type with nested or non-string fields, put
the whole config as JSON under a single `config.json` key instead. Types that store
refreshed OAuth tokens (Codex, Google, BigQuery, and Linear or Notion in OAuth mode)
can't be read-only and are refused.

With External Secrets Operator, put the label and annotations on the target
template:

    apiVersion: external-secrets.io/v1
    kind: ExternalSecret
    metadata:
      name: heym-cred-llm-gateway
    spec:
      secretStoreRef: {kind: ClusterSecretStore, name: parameter-store}
      target:
        template:
          metadata:
            labels: {heym.run/credential: "true"}
            annotations:
              heym.run/name: llm-gateway
              heym.run/type: custom
              heym.run/owner: admin@example.com
          data:
            base_url: http://llm-gateway.internal/v1
            api_key: "{{ .key }}"
      data:
        - secretKey: key
          remoteRef: {key: /heym/llm-gateway-key}

What to expect:

- **A pod can be Ready before it has synced.** Startup doesn't wait for the API
  server, so the UI stays up without it. Until a process has synced it claims no
  queued runs, and a run that uses one of these credentials fails with
  `not synced from Kubernetes yet` before any node runs. Settings → Kubernetes
  (an admin tab that appears only while `HEYM_K8S_CREDENTIALS` is on) and
  Settings → Instances show the sync state, so don't build a health check that
  assumes Ready means synced.
- **A deleted Secret leaves its credential unavailable**, keeping its id and
  shares, so recreating the Secret (a GitOps prune and re-apply) restores it for
  every workflow. Rows are never removed automatically; an admin removes them
  from Settings → Kubernetes.
- **An owner who hasn't signed in yet** is retried every five minutes.
- **A user credential with the same name and owner** is never taken over; the
  Secret is reported as a conflict instead.

## OpenShift

    kubectl apply -k deploy/kubernetes/overlays/openshift

OVN-Kubernetes evaluates egress policy after the DNS Service is translated to a DNS
pod, and OpenShift's DNS pods listen on 5353, not 53. With the base policy, networked
sandboxes reach the internet by IP but every name lookup times out. The overlay
changes only that rule:

- It allows UDP and TCP 5353, the DNS pods' port, not the Service's 53.
- It selects the DNS namespace by `kubernetes.io/metadata.name: openshift-dns`.
  `network.openshift.io/policy-group: dns` is not set on every cluster.
- The public `ipBlock` rule keeps excluding private, link-local and CGNAT ranges.

## Cilium with kube-proxy replacement

The base gives the backend pod no egress policy. If you add one, a plain `ipBlock`
cannot allow the API server: the Service address is rewritten to a node's `:6443`
before policy applies, and that address carries Cilium's `kube-apiserver` identity.
Allow it with a `CiliumNetworkPolicy`. It also selects workers, which start sandbox
pods too (see Load distribution):

    apiVersion: cilium.io/v2
    kind: CiliumNetworkPolicy
    metadata:
      name: heym-kube-apiserver
    spec:
      endpointSelector:
        matchExpressions:
          - key: app.kubernetes.io/name
            operator: In
            values: [heym, heym-worker]
      egress:
        - toEntities: [kube-apiserver]
          toPorts:
            - ports: [{port: "6443", protocol: TCP}]

## Scheduling

`HEYM_SANDBOX_K8S_POD_OVERRIDES` takes JSON with `nodeSelector`, `tolerations`,
`runtimeClassName` (for example gVisor), `imagePullSecrets` and `priorityClassName`.
Nothing else is accepted.

## Load distribution

Workers are more Deployments of the same image with `HEYM_INSTANCE_ROLE=worker`, the
same `SECRET_KEY` and `ENCRYPTION_KEY`, and the `heym-backend` ServiceAccount, so they
can start sandbox pods too. A worker runs the Code node, so it needs a claim at the
workspace directory for Code node dependencies: its own `ReadWriteOnce` claim works,
because those directories only live for one run. `overlays/orbstack-cluster` adds one
worker; `scripts/k8s-cluster-smoke.sh` checks that queued runs land on it and that
their sandbox pods are the worker's.

Start workers with uvicorn directly, as `overlays/orbstack-cluster/worker.yaml` does.
The image entrypoint runs database migrations, and those belong to main. Give each
worker a unique, stable `HEYM_INSTANCE_ID`; a StatefulSet pod name works. Runs queued
for a worker that stops are moved to another instance by the leader.

## Local test on OrbStack

    docker compose build backend
    kubectl --context orbstack apply -k deploy/kubernetes/overlays/orbstack
    kubectl --context orbstack -n heym create secret generic heym-secrets \
      --from-literal=DATABASE_URL=postgresql+asyncpg://postgres:postgres@postgres:5432/heym \
      --from-literal=SECRET_KEY=$(openssl rand -hex 32) \
      --from-literal=ENCRYPTION_KEY=$(openssl rand -hex 32)
    ./scripts/k8s-sandbox-smoke.sh

For main plus a worker, apply `overlays/orbstack-cluster` instead and run
`./scripts/k8s-cluster-smoke.sh`.

## Related

- [Example manifests and source README](https://github.com/heymrun/heym/tree/main/deploy/kubernetes)
- [Running & Deployment](./running-and-deployment.md)
- [Load Distribution](../reference/cluster.md)
