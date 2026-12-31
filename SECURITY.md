# Security Policy

We take the security of Heym seriously. Thank you for helping keep Heym and its
users safe.

## Reporting a Vulnerability

**Please do not report security vulnerabilities through public GitHub issues,
discussions, or pull requests.** Public disclosure before a fix is available puts
all users at risk.

Instead, report privately through one of these channels:

- **Preferred — GitHub Private Vulnerability Reporting:** open a private report at
  <https://github.com/heymrun/heym/security/advisories/new>. This lets us
  collaborate on a fix in a private temporary fork and request a CVE where
  appropriate.
- **Email (fallback):** support@heym.run

### What to include

To help us triage quickly, please include as much of the following as you can:

- A clear description of the vulnerability and its security impact.
- The affected component, file(s), and the version or commit hash you tested
  against.
- Step-by-step reproduction instructions or a proof of concept.
- The deployment configuration relevant to the issue (impact can be
  deployment-dependent).
- Any suggested remediation, if you have one.

Non-destructive proofs of concept are greatly appreciated.

## Coordinated Disclosure

We follow a coordinated disclosure process:

- We aim to acknowledge your report within **3 business days**.
- We will confirm the issue, assess its impact, and keep you updated on progress.
- We develop and test the fix in a private temporary fork before any public
  change is pushed.
- We coordinate the disclosure timeline with you and request a CVE where
  appropriate.
- We credit reporters in the published advisory unless you ask to remain
  anonymous.

Please give us a reasonable amount of time to investigate and ship a fix before
any public disclosure.

## Testing Guidelines

When researching vulnerabilities, please:

- Only test against your own self-hosted instance. **Do not** test against
  instances you do not own or operate.
- Never access, modify, or exfiltrate data that does not belong to you.
- Avoid actions that could degrade service availability (e.g. denial of service).

## Supported Versions

Heym is distributed as a self-hosted application. Security fixes are released
against the latest version, and we recommend always running the most recent
release.

| Version               | Supported          |
| --------------------- | ------------------ |
| Latest release / main | :white_check_mark: |
| Older versions        | :x:                |

## Supply Chain Security & Artifact Verification

Official release images (`ghcr.io/heymrun/heym`) are built and pushed only by
the `Publish Release Image` workflow
(`.github/workflows/publish-release-image.yml`) from a `v*` tag on `main`. Every
release image:

- is signed by digest with [Sigstore Cosign](https://docs.sigstore.dev/) using
  keyless GitHub Actions OIDC, so there is no long-lived signing key to leak;
- ships with CycloneDX (`.cdx.json`) and SPDX (`.spdx.json`) SBOMs for
  `linux/amd64` and `linux/arm64`, attached to its
  [GitHub Release](https://github.com/heymrun/heym/releases) as
  `heym-<version>-linux-<arch>.cdx.json` and `.spdx.json`, with the CycloneDX
  SBOM also attached to the image as a signed attestation;
- carries signed build provenance and is scanned with Trivy in the same
  workflow;
- ships with an OpenVEX document on the same release
  (`heym-<version>.openvex.json`, maintained in
  `docs/security/heym.openvex.json`) that lists scanner findings which do not
  affect Heym, each with its justification.

Images published before signing was introduced (0.0.172 and earlier) are not
signed. Verify a release before you deploy it (Cosign v3 or later):

```sh
VERSION=0.0.173   # the release you deploy

cosign verify \
  --certificate-identity-regexp '^https://github\.com/heymrun/heym/\.github/workflows/publish-release-image\.yml@refs/tags/v[0-9]+\.[0-9]+\.[0-9]+$' \
  --certificate-oidc-issuer "https://token.actions.githubusercontent.com" \
  "ghcr.io/heymrun/heym:${VERSION}"

cosign verify-attestation --type cyclonedx \
  --certificate-identity-regexp '^https://github\.com/heymrun/heym/\.github/workflows/publish-release-image\.yml@refs/tags/v[0-9]+\.[0-9]+\.[0-9]+$' \
  --certificate-oidc-issuer "https://token.actions.githubusercontent.com" \
  "ghcr.io/heymrun/heym:${VERSION}" > heym-sbom-attestations.json
```

The build provenance can also be checked with the GitHub CLI:
`gh attestation verify "oci://ghcr.io/heymrun/heym:${VERSION}" --repo heymrun/heym`.
Deploy the verified digest (`ghcr.io/heymrun/heym@sha256:...`) rather than a
tag; `latest` moves with every release. To apply our VEX statements in your own
scans, pass the release's VEX document to your scanner, for example
`trivy image --vex "heym-${VERSION}.openvex.json" "ghcr.io/heymrun/heym:${VERSION}"`.

## Acknowledgments

We are grateful to the security researchers who responsibly disclose
vulnerabilities in Heym:

- [@jashidsany](https://github.com/jashidsany) for a sandbox escape in
  user-defined Python tools (GHSA-wcgw-9hfw-f6f2).
- [@okcomputerfan](https://github.com/okcomputerfan) (also known as pixileaf) for
  authentication and RCE issues across the condition evaluator, Slack and
  Telegram webhooks, OAuth `redirect_uri` validation, and token storage
  (GHSA-pm6h-x3h5-j38h).
- [@sajdakabir](https://github.com/sajdakabir) for four reports: SSRF in the MCP
  HTTP/SSE transports and a template IDOR (GHSA-5748-x76g-v68m), a missing
  creator gate in team member management (GHSA-vxpw-x7j7-8723), unsandboxed
  Agent Python skills (GHSA-hcv7-mg77-pg73), and command execution via the MCP
  `stdio` transport (GHSA-378x-q589-34mv).
- [@EQSTLab](https://github.com/EQSTLab) (reporter) and
  [@min8282](https://github.com/min8282) (finder) for backend RCE via the
  Playwright node's custom `playwrightCode` field (GHSA-mp23-7m6r-jfw4).
- [@0neOfU4](https://github.com/0neOfU4) for SSRF in the HTTP workflow node,
  which was guarded on the MCP transports but not there (GHSA-8wj7-v2w6-wfcx).
- [@euriconicacio](https://github.com/euriconicacio) for SSRF in the WebSocket
  Send and WebSocket Trigger egress paths (GHSA-mqw6-g845-w596), and for
  contributing the remediation.
- [@SashaMIT](https://github.com/SashaMIT) for three reports: an
  expression-engine sandbox escape via DotList item expressions and the
  simpleeval fallback (GHSA-87x2-9jwx-7gh4), SSRF in the LLM image-edit input
  loader, where a caller-controlled URL got a scheme-only check instead of the
  egress guard, and contributing that fix (GHSA-6rph-qqcv-jqh4), and a cluster
  of capability secrets stored or returned in plaintext across webhook auth,
  MCP keys, portal sessions, and Discord interactions (GHSA-6x65-w7q7-wg93).
- [@fatihkaratash](https://github.com/fatihkaratash) for two reports: the Redis
  node reading an inaccessible or missing credential as an empty configuration,
  so an authorization result fell through to the `localhost:6379` connection
  defaults instead of failing closed, and contributing that remediation
  (GHSA-fmpw-hj3m-xvj6), and credential-controlled base URL SSRF across Jira,
  Sentry, GitHub, Grist, Supabase, and custom OpenAI-compatible integrations
  (GHSA-xchj-mw74-2232).
- [@roonakyadav](https://github.com/roonakyadav) for credential exfiltration via
  the connection-test endpoint, where a collaborator could point a shared
  credential at a destination of their own (GHSA-39qx-wp7x-69rq).
- [@unbengable12](https://github.com/unbengable12) for credential-controlled URL
  SSRF in the Slack, Discord, and Crawler nodes, which reached the shared HTTP
  client directly and so were never covered by the egress guard
  (GHSA-39j3-6x3x-8rcr).
- [@xiaodu55](https://github.com/xiaodu55) for HITL review links built from the
  request's `Origin` and `X-Forwarded-Host` headers, so a single request could
  decide which host the workflow's own notification branch delivered a live
  review token to (GHSA-6rv3-wh25-7pg5).
- [@Aman-goel-04](https://github.com/Aman-goel-04) for workflow execution tokens
  that kept working after the minting user's access to the workflow was removed,
  because validation never rechecked that user's current access
  (GHSA-pwr6-6377-3cgv).
- [@manus-use](https://github.com/manus-use) (Jace, also known as zx) for
  credential exfiltration via the error workflow setting, where a collaborator
  could point a shared workflow's error workflow at a workflow of their own,
  which then ran with the owner's credentials (GHSA-c3f4-2mrj-jfqr).
- [@maluyckx](https://github.com/maluyckx) for backend code execution through
  Playwright step fields, where a `$` reference embedded in a step value was
  spliced into the generated script, and for contributing the remediation
  (GHSA-7qrv-28q7-w8rj).
- [@amasolov](https://github.com/amasolov) for step-based Playwright navigating
  to `file://` URLs inside the backend, which let any signed-in user read the
  backend's files, including the Kubernetes ServiceAccount token that leads to
  every stored credential, and for contributing the remediation
  (GHSA-hmfh-wpg2-vff4).
- [@Shxsu1x](https://github.com/Shxsu1x) for two reports: stored XSS through HTML
  page workflows, where a page served by an `htmlOutputMapper` workflow ran on the
  instance's own origin with the session of whoever opened it
  (GHSA-hhvf-v27f-g7c7), and one-click credential theft through workflow execute
  links, where the browser's session cookie alone made whoever followed the link
  the run's actor, so the workflow's author read their credentials and global
  variables from run history (GHSA-m2cg-mg73-qc82), and for contributing both
  remediations.
- [@BrookeYangRui](https://github.com/BrookeYangRui) for the Decision node
  loading its credential by id alone, so a signed-in user who saw another user's
  credential id in a shared workflow, even a read-only one, could spend that
  user's Decision Model key from a workflow of their own (GHSA-hxj5-pg96-qxcv).
- [@0xluk3](https://github.com/0xluk3) (Lukasz Mikula, Monethic) for coding
  agent sandboxes that could write the clone's `.git`, so a setting the agent
  planted ran when Heym ran git on the backend (GHSA-ccv5-pm5h-v86p), and for
  plugin nodes that loaded a plugin from any folder, so a signed-in user could
  run their own uploaded Python in the backend (GHSA-5cp4-mmj5-c797).
- [@DogukanK](https://github.com/DogukanK) (Dogukan Kurnaz) for the IMAP,
  RabbitMQ, Telegram, Slack and Discord triggers loading their credential by id
  alone, so a signed-in user who saw another user's credential id in a shared
  workflow, even a read-only one, could receive that user's mail, queue messages
  and webhook events in a workflow of their own (GHSA-m783-xxxr-873v), and for
  contributing the remediation.
- [@mujtahid-akon](https://github.com/mujtahid-akon) (Mujtahid Akon, The
  Pennsylvania State University) for a named MCP server's session token that was
  also accepted on the default MCP server (GHSA-vc2f-33pm-vvgm).
