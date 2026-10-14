<!-- [TEMPLATE:FILE id=01KR6NJHDP7R5CH14GVDBGM18F] -->
# Security Policy

## Reporting a Vulnerability

<!-- How reporters reach you. Choose the appropriate channel: private email (recommended for most projects), GitHub Security Advisory (for public GitHub repos), a bug-bounty platform URL, or similar. Do NOT direct reporters to public issue trackers. -->

Please report security vulnerabilities by emailing <TODO: security-contact@example.com> (or by filing a [GitHub Security Advisory](https://github.com/RoscoeTheDog/claude-jsonl-mcp/security/advisories/new) for this repo).

Do **not** open a public GitHub issue or discussion for security reports — this exposes users to unpatched vulnerabilities.

### What to include

- A description of the vulnerability and the potential impact
- Steps to reproduce (minimum viable example)
- Affected versions
- Any suggested fixes or mitigations (optional)
- Your contact information for follow-up

### PGP / encrypted communication (optional)

<!-- If you accept encrypted reports, publish a key fingerprint and link. Otherwise delete this subsection. -->

<!--
Key fingerprint: XXXX XXXX XXXX XXXX XXXX  XXXX XXXX XXXX XXXX XXXX
Key: https://keybase.io/RoscoeTheDog or https://keys.openpgp.org/...
-->

## Response Expectations

- **Acknowledgment**: within <TODO: e.g. 2 business days>
- **Triage**: within <TODO: e.g. 7 days> — we will confirm whether the report is a valid vulnerability and its severity
- **Fix**: depends on severity
  - Critical: fix within 14 days; coordinated disclosure
  - High: fix within 30 days
  - Medium: fix in next minor release
  - Low: fix in next release or within 90 days, whichever is sooner
- **Disclosure**: coordinated with reporter; public disclosure only after a fix is released (or after a 90-day deadline if no fix is possible)

## Supported Versions

<!-- Which versions receive security updates? Fill in as the project grows. -->

| Version | Supported          |
| ------- | ------------------ |
| latest  | :white_check_mark: |
| <older> | :x:                |

## Disclosure Policy

We follow a **coordinated disclosure** model:

1. Reporter submits vulnerability privately
2. We acknowledge within the stated window
3. We work with the reporter to verify and develop a fix
4. We release a patch and security advisory simultaneously
5. Reporter receives credit in the advisory (unless anonymity is requested)

## Scope

<!-- Define what's in and out of scope. Examples below — adjust per project. -->

**In scope**:
- Vulnerabilities in the latest released version of claude-jsonl-mcp
- Supply-chain risks in direct dependencies (we'll coordinate upstream)

**Out of scope**:
- Vulnerabilities in transitive dependencies already covered by upstream advisories
- Issues in third-party integrations not maintained by this project
- Social engineering, physical attacks, denial of service via resource exhaustion (unless amplified)
