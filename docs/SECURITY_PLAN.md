# Security plan: control mapping

How Pinpoint 311's security features line up with common NIST SP 800-53
control families, as a starting point for a town's own system security plan.

> [!IMPORTANT]
> This is a mapping, not an assessment. Pinpoint 311 has not been audited or
> certified against NIST SP 800-53, FedRAMP, StateRAMP or any other framework.
> Many controls depend on how a town deploys and runs its instance: its
> identity provider, hosting, key management, backups and procedures. The
> town confirms each control for its own deployment.

How each layer works is described in [SECURITY_MODEL.md](SECURITY_MODEL.md);
privacy in [PRIVACY_ASSESSMENT.md](PRIVACY_ASSESSMENT.md); records, retention
and accessibility in [COMPLIANCE.md](../COMPLIANCE.md).

## System overview

A civic request platform: residents report non-emergency problems without an
account, and town staff route, work and close them. It has an Open311
GeoReport v2 API; the remaining differences from the spec are listed in
[API.md](API.md#remaining-differences-from-georeport-v2).

| Component | Technology | Exposure |
| --- | --- | --- |
| Reverse proxy | Caddy | The only public listener, ports 80 and 443 |
| Frontend | React app served by nginx | Loopback only, behind Caddy |
| Backend | FastAPI (Python) | Loopback only, behind Caddy |
| Worker | Celery worker and scheduler | Not published |
| Database | PostgreSQL 15 with PostGIS | Loopback only |
| Queue and cache | Redis | Loopback only |
| Host updater (optional) | systemd service outside the stack | Reaches the backend on loopback |

## Control mapping

| Family | What Pinpoint provides | Town's part |
| --- | --- | --- |
| **AC** Access control | Staff sign in through the town's identity provider (Auth0, Microsoft Entra ID, Okta or generic OIDC). Roles: `staff` (scoped to their departments), `admin`, `researcher` (anonymized research data only). Department scoping on every staff read and write. Residents need no account. | Provider policies, joiner/leaver process, who is an admin |
| **AU** Audit and accountability | Two hash-chained audit logs (request changes; sign-ins, admin actions and authenticated writes), anchored nightly, with an integrity check in the console. Resident-history lookups, research access, legal holds, Open311 key changes and upgrades are audited. | Reviewing logs, retention of the application log |
| **IA** Identification and authentication | No staff passwords stored; MFA and passkeys are the identity provider's. Signing out revokes every session the account holds. The bootstrap login stops working once a provider is configured. | MFA and password policy in the provider |
| **SC** System and communications protection | TLS and security headers at Caddy (HSTS, CSP, frame denial); every port but 80/443 on loopback. Resident PII encrypted with AES-256-GCM under data keys wrapped by Google Cloud KMS, Azure Key Vault, AWS KMS or a local key. Credentials in the chosen secret store. | KMS key ownership and protection, host firewall, DNS |
| **SI** System and information integrity | CodeQL and dependency scanning in CI, container image scanning, Dependabot. Faces and plates blurred in photos; explicit text and images refused. | Applying upgrades, monitoring the health alerts |
| **CM** Configuration management | Docker Compose stack; releases signed with cosign and pinned by digest in `release.lock`; upgrades only through the host updater, with a second admin's approval by default. No Docker socket in any container. | Change approval, keeping `release.lock` under control |
| **CP** Contingency planning | Daily GPG-encrypted backups to S3-compatible storage; restore procedure and key-loss guidance in [DISASTER_RECOVERY.md](DISASTER_RECOVERY.md). | Off-server copies of `SECRET_KEY` and the backup passphrase; restore tests |
| **MP / SI** Data retention | Retention set by the clerk (anonymize or delete), legal holds, recoverable deletions. | Retention schedule under state rules |

## Data flow

1. A resident submits a report: browser → Caddy → backend → database. Photos
   are screened and blurred before they are stored.
2. Staff work the report: identity provider sign-in → backend (signed session,
   role and department checks) → database.
3. Optional services, each off until the town configures it: AI analysis
   (Vertex AI, Azure OpenAI or Bedrock), translation, email and text
   messaging, cloud face detection, maps and geocoding, connections to town
   systems.

## Vulnerability reports

Use **Report a vulnerability** on the repository's
[Security tab](https://github.com/Pinpoint-311/Pinpoint-311/security). Do not
open a public issue.

## Authorization

For the town's use:

**System name:** ____________________
**Authorizing official:** ____________________
**Date:** ____________________
