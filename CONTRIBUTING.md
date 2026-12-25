# Contributing to Pantrybox-Core

Thank you for helping make household inventory, grocery shopping and meal planning easier. You do not need to be a developer to contribute: installation feedback, usability suggestions, documentation fixes and reproducible bug reports are valuable.

## Before starting

- Check [open issues](https://github.com/eric-heil01/Pantrybox-Core/issues) and the [roadmap](ROADMAP.md). For larger changes, open an issue first so the scope can be agreed.
- For security vulnerabilities, follow [SECURITY.md](SECURITY.md) rather than posting technical details in a public issue.
- Use a fork and a focused branch. Keep unrelated refactoring out of feature or bug-fix pull requests.
- Read the [installation and development guide](README.md) and the [design system](docs/DESIGN_SYSTEM.md).
- Test only against an isolated, disposable Grocy instance or Pantrybox's in-memory preview. Never use a real household API key, webhook, data export, or production server in tests or screenshots.

## Local validation

Install Python and Node dependencies as described in the README. From the backend directory:

```sh
python -m unittest discover -s tests -v
```

From the frontend directory:

```sh
npm ci
npm test
npm run lint
npm run typecheck
npm run build
npx playwright install chromium
npm run test:browser
```

Use the configured virtual environment when applicable. Mock tests cannot establish live Grocy compatibility. If you verify a workflow against a disposable real Grocy installation, record its version, feature flags, steps, and observed results without secrets or private data.

## Pull requests

Explain the problem and proposed change, link related issues, document compatibility or migration implications, and describe which checks passed (or could not run). Include synthetic screenshots for visual changes. Preserve reviewed confirmations before stock mutations, error recovery and existing data. Do not weaken authentication or network restrictions or automatically retry uncertain writes to make tests pass.

Contributions are submitted under the repository's [GPL-3.0 license](LICENSE). Only submit material you have the right to contribute. AI-assisted contributions are welcome; identify AI use when it materially helped produce a change, review generated code yourself, and verify the result. The maintainer does not promise acceptance or a particular response time.

## Community

Be respectful and constructive. See the [Code of Conduct](CODE_OF_CONDUCT.md).
