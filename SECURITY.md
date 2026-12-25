# Security policy

Pantrybox-Core is a self-hosted application in active alpha development. Please treat a reachable Pantrybox instance as trusted access to the configured Grocy account. The current application does not provide an independent household login; keep the default loopback-only binding or use a properly authenticated private access layer. Never expose it directly to the public internet.

## Reporting a vulnerability

Use GitHub's [private vulnerability report](https://github.com/eric-heil01/Pantrybox-Core/security/advisories/new) if the option is available under the repository's Security tab. If it is not available, open a public issue requesting a private contact method without including vulnerability details, secrets, exploit instructions, or household data. Do not publish sensitive details before the maintainer has had an opportunity to investigate.

A useful private report includes:
- Affected version or commit, the Grocy version, operating system and deployment method.
- The affected component, security impact and steps to reproduce on an isolated instance.
- Sanitized supporting evidence and, if available, a proposed fix.

Do not test installations or accounts you do not own or have explicit permission to test. Do not attach API keys, webhook URLs, session tokens, personal household records, raw production logs or configuration files.

## Supported versions

This repository is in early development. Security fixes are prioritized for the current main branch and most recent published pre-release, where practical. There is no promise of a fixed support period, response deadline or security guarantee.

## Deployment practices

- Keep Grocy and Pantrybox dependencies updated; review upstream release notes.
- Keep API credentials and webhook URLs out of Git, logs and client-side code.
- Maintain independent backups of Grocy data and Pantrybox's SQLite metadata volume, and test restoration.
- Use a disposable installation for compatibility verification. Mock tests and dependency scans are not a substitute for production security review.

See the [README](README.md) for connection methods, backup instructions and current limitations.
