# CRA Incident Response Runbook

Internal runbook for Article 14 reporting under the EU Cyber Resilience Act
(Regulation (EU) 2024/2847) for Heym core: this repository and the
`ghcr.io/heymrun/heym` release images.

Manufacturer: HEYM Technologies GmbH, Elsa-Neumann-Straße 41, 13629 Berlin,
Germany. Registered at Amtsgericht Charlottenburg, HRB 294950 B.

Date: 2026-12-16
Status: in force. Article 14 has applied since 11 September 2026.
Owner: Ceren Kaya Akgün
Review: every 12 months and after every incident handled on the CRA track.
Sources: CRA Articles 3, 13, 14 and 15; ENISA Single Reporting Platform FAQ
(updated 17 November 2026). Re-read both when this runbook is reviewed.
Git history is this file's change log; review changes to it like code.

## Roles

Keep this table current. The reporting clock does not wait for a meeting.

| Role | Person | Duty |
|------|--------|------|
| Incident lead | Ceren Kaya Akgün | Owns the clock, decides the track, signs off each report |
| Primary Assigned Representative | Ceren Kaya Akgün | Files in the SRP with a personal EU Login account (MFA on) |
| Secondary Assigned Representative | Mehmet Burak Akgün | Files when the primary is unavailable |
| Fix owner | Ceren Kaya Akgün, Mehmet Burak Akgün | Private fork, patch, release tag |

Both Assigned Representatives have EU Login accounts with a passkey and MFA
(since 2026-11-29). A new representative creates one at
<https://ecas.ec.europa.eu/cas/login> ("Create an account", then turn on MFA,
for example with the EU Login mobile app). ENISA advises registering the
manufacturer in the SRP only when a notification is due, so registration is a
step in the checklist below, not a prerequisite.

## 1. Choose the track

| | Standard track | CRA reporting track |
|---|---|---|
| Trigger | A vulnerability with no reliable evidence of exploitation: a private report, a GHSA draft, a Trivy or Dependabot finding | An **actively exploited vulnerability** in Heym, or a **severe incident** affecting Heym's security (definitions below) |
| Process | `SECURITY.md`: acknowledge within 3 business days, fix in a private temporary fork, publish a GHSA, request a CVE where appropriate | Everything in the standard track, plus the 24 hour, 72 hour and final reports in section 3 |
| Report to ENISA / BSI | No. Article 15 allows voluntary reports, but the SRP does not accept them yet | Mandatory |

**Actively exploited vulnerability** (Article 3(42)): there is reliable evidence
that a malicious actor exploited the vulnerability in a system without the
owner's permission. Treat a vulnerability in a bundled component (a Python or npm
package, a Debian package in the image) the same way when that code ships in a
Heym release.

A vulnerability report alone is not evidence of exploitation. For every security
message, ask: is there reliable evidence that someone used this against a real
system without permission? Evidence usually arrives as one of these:

- a user or customer writes to support@heym.run that their instance was
  compromised through it;
- a researcher's report or a GHSA submission says it is being exploited in the
  wild;
- a CVE of a component in the image appears on CISA's Known Exploited
  Vulnerabilities catalog or ENISA's EUVD list of exploited vulnerabilities, and
  Heym uses the affected code;
- a news article, security blog or threat report describes attacks on Heym;
- BSI or another CSIRT contacts us about it;
- the logs of an instance we operate show the attack.

**Severe incident** (Article 14(5)): an incident that affects, or can affect,
Heym's ability to protect the availability, authenticity, integrity or
confidentiality of sensitive or important data or functions, or that led or can
lead to malicious code running in Heym or on a user's systems. Examples: a
tampered image on GHCR, a compromised release workflow or GitHub Action, stolen
maintainer credentials used against the repository.

**Scanner findings that do not affect Heym** stay on the standard track. When a
release scan reports a CRITICAL vulnerability that cannot be exploited in Heym
and has no fix to take, record it in `docs/security/heym.openvex.json` with a
justification the incident lead signs off. HIGH and lower findings get no VEX
statement: they stay visible in the scan and close with normal updates. Each
release scan lists the statements under "Suppressed by VEX"; review them every
90 days and whenever the code that uses the component changes.

When the evidence is unclear, take the CRA track. An early warning can be
corrected in the 72 hour notification; a missed deadline cannot.

The clock starts when Heym becomes aware of the exploitation or incident, not
when a fix ships. Write the awareness time (UTC) into the incident log the moment
the incident lead is told.

## 2. Where to file

- Portal: <https://portal.cra-srp.enisa.europa.eu>. Choose "Assigned
  Representative" and sign in with EU Login.
- Recipient: the CSIRT designated as coordinator in the Member State of the
  manufacturer's main establishment (Berlin, Germany), which is **BSI**. One SRP
  submission reaches BSI and ENISA at the same time. Picking the wrong CSIRT can
  invalidate the notification.
- First filing: the Primary Assigned Representative registers HEYM Technologies
  GmbH as the manufacturer, selects BSI and invites the Secondary Assigned
  Representative. BSI validates the association in parallel, and notifications
  can be filed while validation is pending.
- One notification per actively exploited vulnerability or severe incident.
- SRP down: contact BSI directly, then file through the SRP once it is back.
- Counter caveat: the SRP currently shows the 72 hour due date 48 hours after the
  early warning. The legal deadline is 72 hours from awareness; the counter is not
  the law.

## 3. Statutory timeline

| Deadline | Actively exploited vulnerability | Severe incident |
|----------|----------------------------------|-----------------|
| 24 hours after awareness | Early warning (template A) | Early warning (template A), including whether unlawful or malicious acts are suspected |
| 72 hours after awareness | Vulnerability notification (template B) | Incident notification with an initial assessment (template B) |
| Final report | No later than **14 days after a fix or mitigation is available** (template C) | Within **one month after the 72 hour notification** (template C) |

BSI may ask for intermediate status reports at any point. Answer them in the SRP.

## 4. Inform users

After becoming aware, Article 14(8) requires informing the impacted users, and
all users where appropriate, in a timely manner, with mitigations where needed,
in a structured, machine-readable format where appropriate. If we do not, the
CSIRT may inform users itself. Heym is self-hosted, so:

1. Publish the GitHub Security Advisory
   (<https://github.com/heymrun/heym/security/advisories>) with affected
   versions, the fixed version and any workaround. GHSAs are published to the
   GitHub Advisory Database in machine-readable OSV format.
2. Link the advisory from the release notes of the fixed version.
3. Answer affected users and customers from support@heym.run.

Do not wait for the final report to inform users. If users can mitigate before a
patch exists, publish the workaround now and update the advisory later.

## 5. Checklist

- [ ] Awareness time (UTC), source and evidence recorded in the incident log
      (keep it in the private GHSA draft).
- [ ] Track decided and the reason written down.
- [ ] Private GHSA draft and temporary private fork opened.
- [ ] Affected releases identified from the release SBOMs (see below).
- [ ] T+24h: early warning filed in the SRP; SRP reference recorded.
- [ ] T+72h: notification filed.
- [ ] Fix released through a `v*` tag: signed image and SBOMs published. Time
      recorded, because it starts the 14 day final report clock.
- [ ] Users informed: GHSA published, release notes linked, support replies sent.
- [ ] Vulnerable third-party component: reported to its maintainer
      (Article 13(6)).
- [ ] Final report filed.
- [ ] Review: rotate any credential the incident touched, check the release
      workflow and its pinned actions, update this runbook.

Find which releases ship a component (CycloneDX SBOMs are release assets):

```sh
gh release download v<version> -R heymrun/heym -p '*.cdx.json'
jq -r '.components[] | select(.name == "<package>") | "\(.name) \(.version)"' \
  heym-<version>-linux-amd64.cdx.json
```

## 6. Templates

Copy into the SRP form fields. Keep each report factual; mark unknowns as
unknown rather than guessing.

### A. Early warning (24 hours)

```markdown
Type: actively exploited vulnerability | severe incident
Manufacturer: HEYM Technologies GmbH, Elsa-Neumann-Straße 41, 13629 Berlin,
  Germany; Amtsgericht Charlottenburg, HRB 294950 B; contact: support@heym.run
Product: Heym, self-hosted, image ghcr.io/heymrun/heym
Affected versions: <range, or "under investigation">
Aware since (UTC): <yyyy-mm-dd hh:mm>
Summary: <one or two sentences, no exploit details>
Member States where the product is available: all EU Member States
  (public image on GHCR, public GitHub releases)
Incidents only, unlawful or malicious act suspected: yes | no | unknown
Internal reference: <GHSA-xxxx-xxxx-xxxx draft>
```

### B. Vulnerability or incident notification (72 hours)

```markdown
SRP reference: <early warning id>
Affected component: <file / node / dependency and version>
Nature of the vulnerability and exploit, or of the incident: <description>
CVE / EUVD ID: <id or "requested">
Severity: <CVSS vector and score, or initial assessment>
Impact: <data or functions at risk; known exploitation>
Corrective or mitigating measures taken: <patch in progress, config change>
Measures users can take now: <workaround, upgrade path>
Sensitivity of this information: <e.g. do not share before the fix ships>
```

### C. Final report (14 days after the fix, or one month for incidents)

```markdown
SRP reference: <early warning id>
Description: <full description, severity and impact>
Root cause or threat type: <cause>
Malicious actor, where known: <information or "unknown">
Fix: <fixed version, release tag, GHSA link>
Mitigations applied and ongoing: <list>
User notification: GHSA <link> published on <date>, release notes <link>,
  support@heym.run replies on <date>
```
