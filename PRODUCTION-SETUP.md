# Production Setup

This guide takes a new server from an empty database to a Heym instance with an administrator who can sign in. It covers the scripts that run during the first installation, the command that creates the administrator, and what to do next.

You need Heym 0.0.188 or later. For every option of a deployment type, see [Running & Deployment](frontend/src/docs/content/getting-started/running-and-deployment.md). For every setting, see [ENVIRONMENT-VARIABLES.md](ENVIRONMENT-VARIABLES.md).

## The steps

1. [Choose how to run Heym](#1-choose-how-to-run-heym).
2. [Configure it before the first start](#2-configure-before-the-first-start), including the administrator's email address.
3. [Start it](#3-start-heym). Keys and database tables are created for you.
4. [Create the administrator](#4-create-the-administrator) with `app.bootstrap_admin`.
5. [Finish the setup](#5-finish-the-setup): back up the keys, sign in, give your team access.

Do steps 2 to 4 before the server is reachable from the internet.

## 1. Choose how to run Heym

| Option | Use it when | Started with |
|---|---|---|
| **A. `deploy.sh`** | You have the repository on the server and build the images there. Needs Docker and Python 3 | `./deploy.sh` |
| **B. Release image** | You want the published image and no local build | `docker compose -f deploy/docker/compose.yaml` |
| **C. Kubernetes** | You run a cluster | `kubectl apply -k` |

`run.sh` is for local development only. Do not use it on a server.

## 2. Configure before the first start

Set these values first. Some of them are hard to change later.

| Variable | Set it to | Why before the first start |
|---|---|---|
| `HEYM_ADMIN_EMAILS` | The administrator's email address. Separate several with commas | The command in step 4 accepts only an address on this list |
| `ALLOW_REGISTER` | `false` | While it is `true`, anyone who can open the site can create an account. `.env.example` sets it to `true` |
| `POSTGRES_PASSWORD` | The output of `openssl rand -hex 32` | PostgreSQL stores it when it creates the database. Changing the variable later does not change the password |
| `FRONTEND_URL` | The public address, for example `https://heym.example.com` | Sign-in cookies, OAuth redirects and generated links depend on it |

### A. `deploy.sh`

```bash
cp .env.example .env
```

Edit these lines in `.env`:

```bash
HEYM_ADMIN_EMAILS=owner@example.com
ALLOW_REGISTER=false
POSTGRES_PASSWORD=<output of openssl rand -hex 32>
FRONTEND_URL=https://heym.example.com
CORS_ORIGINS=https://heym.example.com
OAUTH_ISSUER=https://heym.example.com
```

`OAUTH_ISSUER` is not in `.env.example`, so add the line. Leave `SECRET_KEY` and `ENCRYPTION_KEY` empty: `deploy.sh` generates them.

This stack publishes the app on port 4017 and PostgreSQL on port 6543, on every network interface. If your reverse proxy runs on the same server, limit both to that server with a `docker-compose.override.yml` next to `docker-compose.yml` (Docker Compose 2.24.4 or later):

```yaml
services:
  postgres:
    ports: !override
      - "127.0.0.1:6543:5432"
  frontend:
    ports: !override
      - "127.0.0.1:4017:4017"
```

### B. Release image

Create a private environment file outside the repository. Replace `<version>` with a [published release](https://github.com/heymrun/heym/releases), without the `v`.

```bash
umask 077
cat > /secure/heym.env <<EOF
COMPOSE_PROJECT_NAME=heym
HEYM_IMAGE=ghcr.io/heymrun/heym:<version>
HEYM_ADMIN_EMAILS=owner@example.com
POSTGRES_PASSWORD=$(openssl rand -hex 32)
FRONTEND_URL=https://heym.example.com
EOF
```

Registration is already closed here, and the app listens on `127.0.0.1:4017` only. Keep `COMPOSE_PROJECT_NAME` the same forever: the names of the data volumes start with it.

Every Compose command needs this file, so define a short helper and use it from the repository folder. The rest of this guide uses it.

```bash
heymc() { docker compose --env-file /secure/heym.env -f deploy/docker/compose.yaml "$@"; }
```

### C. Kubernetes

Put `DATABASE_URL` (`postgresql+asyncpg://...`), `HEYM_ADMIN_EMAILS` and `FRONTEND_URL` in a private file such as `/secure/heym.env`. Pin the image version in your overlay. Storage, ingress and network requirements are in [deploy/kubernetes/README.md](deploy/kubernetes/README.md).

## 3. Start Heym

**A. `deploy.sh`**

```bash
./deploy.sh
```

**B. Release image**

```bash
heymc up -d --wait
```

**C. Kubernetes**

```bash
kubectl apply -f deploy/kubernetes/base/namespace.yaml
kubectl -n heym create secret generic heym-secrets --from-env-file=/secure/heym.env
kubectl apply -k deploy/kubernetes/overlays/restricted
kubectl -n heym rollout status deployment/heym
```

### What runs during the first start

1. **Keys.** `SECRET_KEY` signs sessions. `ENCRYPTION_KEY` encrypts stored credentials. Missing keys are generated once, and only for a new installation. With `deploy.sh`, `scripts/prepare_env.py` writes them to `.env`. In options B and C, the container writes them to `/app/data/.heym-secrets`.
2. **Database.** The container runs `python -m app.deployment`. It takes a database lock, so only one container prepares the database at a time, and creates all tables with `alembic upgrade head`.
3. **Key check.** `python -m app.key_check` records which encryption key belongs to this database. Later starts stop with an error if the key is different.
4. **Server.** The web server starts only after all of this has succeeded.

You do not run any of these yourself. The same steps run on every start, so updates migrate the database too.

### Check that it is ready

`deploy.sh` prints "Deployment Complete" after five seconds, even if the database is still being prepared. Wait for this command to finish before you continue:

```bash
until curl -fsS "http://localhost:4017/api/health?check=ready"; do sleep 3; done
```

If it does not finish within a few minutes, read the logs with `./deploy.sh --logs` or `heymc logs heym`. On Kubernetes, `rollout status` already waits for this check.

## 4. Create the administrator

Run the command once, with an address from `HEYM_ADMIN_EMAILS`. It asks for the password twice and does not show it.

**A. `deploy.sh`**

```bash
docker compose exec backend .venv/bin/python -m app.bootstrap_admin owner@example.com --name "Jane Doe"
```

**B. Release image**

```bash
heymc exec -w /app/backend heym .venv/bin/python -m app.bootstrap_admin owner@example.com --name "Jane Doe"
```

**C. Kubernetes**

```bash
kubectl -n heym exec -it deployment/heym -- sh -c \
  'cd /app/backend && exec .venv/bin/python -m app.bootstrap_admin owner@example.com --name "Jane Doe"'
```

On success it prints:

```
Administrator created. Sign in with the configured email address.
```

`--name` is optional. The default is `Administrator`.

### Password rules

At least 8 characters and at most 72 bytes, with an uppercase letter, a lowercase letter and a digit.

Store the password in a password manager. **Heym has no password reset command**, and another administrator cannot set a new password for you.

### Without a prompt

For automated installations, the command reads the password from the first line of standard input. Pass it from a file or a secret manager. Never pass it as an argument. Compose needs `-T`:

```bash
docker compose exec -T backend .venv/bin/python -m app.bootstrap_admin owner@example.com < /secure/admin-password
```

On Kubernetes, use `kubectl exec -i` instead of `-it`.

### What the command allows

- It works only while there are no accounts at all. After that, it refuses every time.
- While `HEYM_ADMIN_EMAILS` is set and no account exists, the sign-up page is closed for everyone. Nobody can take the first account before you do.
- An address in `HEYM_ADMIN_EMAILS` can never be registered on the sign-up page.
- Being an administrator comes from `HEYM_ADMIN_EMAILS`, not from the database. Remove an address from the list and that account becomes an ordinary one.

### If it refuses

| Message | Cause | Fix |
|---|---|---|
| `Use the main instance and an address in HEYM_ADMIN_EMAILS.` | The address is not on the list, the container started before you added it, or this is a worker | Correct the list, [apply the change](#change-a-setting), and run the command on the main instance |
| `An account already exists. Initial setup is closed.` | Somebody already has an account | See [Add another administrator](#add-another-administrator) |
| `Check the email, name and password (...)` | The password is too weak, or the email address is not valid | Follow the password rules above |
| `Use a password of at most 72 bytes.` | The password is too long | Use a shorter one |
| A database error that mentions `LOCK TABLE users` | The tables do not exist yet | Wait for the [ready check](#check-that-it-is-ready) and try again |

## 5. Finish the setup

### Back up the keys now

Without `ENCRYPTION_KEY`, the credentials stored in Heym cannot be read again, even if you have a database backup. Store the keys in a secret manager, separately from the database backups.

| Option | Where the keys are |
|---|---|
| A. `deploy.sh` | `.env` in the repository folder |
| B. Release image | `heymc exec -T heym cat /app/data/.heym-secrets` |
| C. Kubernetes | `kubectl -n heym exec deployment/heym -- cat /app/data/.heym-secrets` |

In options B and C, a key you set yourself is not in that file. Back it up from where you set it.

### Put HTTPS in front

Point a reverse proxy with a TLS certificate at port 4017. It must keep the `Host` header and forward WebSocket upgrades. Heym needs HTTPS for every address except `localhost`: over plain HTTP the browser drops the sign-in cookies.

### Sign in

Open `FRONTEND_URL` and sign in with the administrator's address. **Settings** now shows the administrator tabs, for example **Users**, **SSO**, **Instances** and **Encryption**.

To require a second factor, set `HEYM_REQUIRE_MFA=true` and [apply the change](#change-a-setting). With options B and C, add the variable to the Compose file or your overlay too, because they do not pass it on by themselves. Everyone who signs in with a password then sets up an authenticator app at the next sign-in. Save the ten recovery codes, they are shown once.

### Add an AI provider

Open the **Credentials** tab and add a credential for your model provider. Then choose it under **Settings → AI Defaults**, so Chat and the AI Assistant use it.

### Give your team access

- **Single sign-on (recommended).** Set it up under **Settings → SSO**. Turn on **Create an account on first sign-in**, and registration can stay closed. See [Single Sign-On](frontend/src/docs/content/reference/sso.md).
- **Registration.** Set `ALLOW_REGISTER=true` (on Kubernetes in your overlay), [apply the change](#change-a-setting), let people sign up, and set it back to `false`. Heym does not verify email addresses at sign-up, so do this only while the site is limited to your network.

### Add another administrator

The order matters, because an address on the list cannot register.

1. The person gets an ordinary account through SSO or registration.
2. Check under **Settings → Users** that the account really belongs to them.
3. Add the address to `HEYM_ADMIN_EMAILS` and [apply the change](#change-a-setting).

Have at least two administrators. If one loses their authenticator, the other can reset it under **Settings → Users**. Keep one administrator with a password even if everyone uses SSO: administrators can still sign in with a password when the SSO provider is down.

### Check the sandbox

Python tools, skills, the Code node, coding agents and some other features run in separate containers.

- **A. `deploy.sh`** mounts the Docker socket, so they work at once. The socket gives Heym control over Docker on that server, so use a server that runs nothing else.
- **B. Release image** starts without the socket, and these features refuse to run. See [Choose the sandbox runtime](frontend/src/docs/content/getting-started/running-and-deployment.md#choose-the-sandbox-runtime) to turn them on.
- **C. Kubernetes** runs each sandbox as its own pod.

## After the installation

### Back up the data

Back up the database and the files together. The keys are separate, see [above](#back-up-the-keys-now).

```bash
# A. deploy.sh
docker compose exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -Fc "$POSTGRES_DB"' > heym.dump
tar -czf heym-files.tgz data/files data/plugins

# B. Release image
heymc exec -T postgres pg_dump -U heym -Fc heym > heym.dump
heymc exec -T heym sh -c 'mkdir -p /app/data/files /app/data/plugins && tar -C /app/data -czf - files plugins' > heym-files.tgz
```

For recovery, see the [Operations Runbook](frontend/src/docs/content/reference/operations-runbook.md#recovery-and-disaster-response).

### Change a setting

Edit the environment file, then recreate the containers:

```bash
docker compose up -d        # A. deploy.sh
heymc up -d --wait          # B. Release image
```

`./deploy.sh --restart` is not enough. It restarts the existing containers with their old settings.

On Kubernetes, update the `heym-secrets` Secret and run `kubectl -n heym rollout restart deployment/heym`.

### Update Heym

Back up first. Database changes are applied during the start.

```bash
git pull && ./deploy.sh     # A. deploy.sh
heymc up -d --wait          # B. after changing HEYM_IMAGE in the environment file
```

On Kubernetes, change the image version in your overlay and apply it again.

## If Heym does not start

Read the last log lines and look for the message here first.

| Message | Meaning | Fix |
|---|---|---|
| `Existing or external database detected. Restore ENCRYPTION_KEY before startup.` | `deploy.sh` found an earlier database, but `.env` has no encryption key | Put the original `ENCRYPTION_KEY` back in `.env` |
| `Heym startup failed: Restore the original SECRET_KEY and ENCRYPTION_KEY ...` | The database or the data volume is not empty, but the key file is missing | Restore the key file or set both original keys. Check that the volumes are the right ones |
| `Heym key check failed: ENCRYPTION_KEY does not match ...` | The key is not the one this database was encrypted with | Put the original key back. See [The key check](ENVIRONMENT-VARIABLES.md#the-key-check) |
| `Check database connectivity and persistent storage (...)` | PostgreSQL cannot be reached, or the password is wrong | Check that PostgreSQL runs. If you changed `POSTGRES_PASSWORD` after the first start, set the old value again |
| You sign in and land on the sign-in page again | The site is opened over plain HTTP, or `FRONTEND_URL` is a different address | Use HTTPS and set `FRONTEND_URL` to the address in the browser |

Do not delete a volume or generate a new key to get past one of these errors. Deleting a volume destroys your data, and a new key cannot read what the old one encrypted.

### If the message is not in the table

Heym has two guides for problems in production. They also apply later, when a running instance goes down.

| Level | Guide | What it gives you |
|---|---|---|
| **L0** | [Incident Playbook](frontend/src/docs/content/reference/incident-playbook.md) | The first five minutes: confirm the problem, decide how serious it is, and find the right procedure and person |
| **L1** | [Operations Runbook](frontend/src/docs/content/reference/operations-runbook.md) | The commands to diagnose and repair it, step by step |

**L0: a quick look**

1. What changed last: the version, a setting or the server?
2. Is the container running? A failed start shows as `Restarting`, or as `CrashLoopBackOff` on Kubernetes.
3. What do the last log lines say?
4. Is PostgreSQL running and healthy?

```bash
# A. deploy.sh
docker compose ps -a
docker compose logs --tail 50 backend postgres

# B. Release image
heymc ps -a
heymc logs --tail 50 heym postgres

# C. Kubernetes
kubectl -n heym get pods
kubectl -n heym logs deployment/heym --tail=50
```

**L1: the matching procedure**

| What you found | Go to |
|---|---|
| The container runs, but the site or the API does not answer | [UI or API down](frontend/src/docs/content/reference/operations-runbook.md#ui-or-api-down) |
| PostgreSQL is stopped or refuses connections | [PostgreSQL down](frontend/src/docs/content/reference/operations-runbook.md#postgresql-down-or-not-writable) |
| It stopped after an update or a changed setting | [Bad deployment](frontend/src/docs/content/reference/operations-runbook.md#bad-deployment-or-configuration-regression) |
| Out of memory, a full disk, or a pod that stays `Pending` | [Container, pod or storage issue](frontend/src/docs/content/reference/operations-runbook.md#container-pod-oom-or-storage-issue) |
| The database, the files or the keys are lost | [Recovery](frontend/src/docs/content/reference/operations-runbook.md#recovery-and-disaster-response) |

After an update, do not simply go back to the older image. The database may already have the new tables, and the older version can fail with them. The Bad deployment procedure explains how to go back safely.

The Incident Playbook starts with a [table](frontend/src/docs/content/reference/incident-playbook.md#deployment-handover) for contacts, addresses and backup locations. Fill it in while you install, not during the first outage.

## Commands and scripts

| Name | Who runs it | What it does |
|---|---|---|
| `deploy.sh` | You | Prepares `.env`, builds the images and starts the stack. `--status`, `--logs`, `--restart` and `--down` manage it |
| `app.bootstrap_admin` | You, once | Creates the first account |
| `scripts/prepare_env.py` | `deploy.sh` | Creates `.env` and generates missing keys |
| `backend/entrypoint.sh`, `docker/release-entrypoint.sh` | The container | Run `app.deployment`, then start the server |
| `app.deployment` | The container | Prepares keys, database tables and the key check, one container at a time |
| `app.key_check` | The container | Stops the start if the encryption key does not fit the database |
