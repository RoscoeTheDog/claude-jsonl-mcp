<!-- [TEMPLATE:FILE id=01KR6NJHDN8F6A6EK9V4JZDBYF] -->
# Contributing to claude-jsonl-mcp

Thanks for your interest in contributing. This document explains how.

## Code of Conduct

<!-- If you use an external CoC, link here. Otherwise inline a brief statement. -->

Be respectful, be welcoming, assume good intent. Harassment of any kind is not tolerated. Reports of harassment to <TODO: contact email or channel>.

Or: We follow the [Contributor Covenant](https://www.contributor-covenant.org/).

## Setting Up a Dev Environment

See [docs/development/setup.md](docs/development/setup.md) for first-time setup.

Quick reference:

```bash
# python-specific
# e.g. Python:  uv venv && source .venv/bin/activate && uv pip install -e ".[dev]"
# e.g. Node:    pnpm install
# e.g. Rust:    cargo build
```

## Proposing Changes

1. **Fork** the repo (external contributors) or **branch** from `dev` (maintainers; `main` holds stable checkpoints only)
2. Create a branch: `git checkout -b <type>/<short-description>` (e.g. `feat/add-caching`, `fix/race-condition`)
3. Make your changes, following coding style below
4. Run tests (see [docs/development/testing.md](docs/development/testing.md)) — must pass
5. Run linter — must pass
6. Commit per the [commit conventions](#commit-conventions) below
7. Push and open a PR

### PR description expectations

- **Summary**: what changed, why
- **Testing**: how you verified the change
- **Breaking changes**: call out any API / CLI / schema breaks
- **Related**: link to related BACKLOG entry, ADR, or issue

## Coding Style

claude-jsonl-mcp uses python-conventional style. See [docs/development/setup.md](docs/development/setup.md) for linter and formatter commands.

- **Python**: `ruff` (formatter + linter); follow PEP 8 modulo ruff's opinions
- **JS/TS**: `eslint` + `prettier`
- **Rust**: `rustfmt` + `clippy`
- **Go**: `gofmt` + `go vet`
- **Other**: see adapter `README.md`

Run the formatter before committing — CI may reject unformatted code.

## Testing Expectations

- New features require tests
- Bug fixes require a regression test
- Refactors must not reduce coverage
- See [docs/development/testing.md](docs/development/testing.md) for test conventions

## Commit Conventions (MANDATORY)

This repo uses [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/). This is **required**: `scripts/generate_changelog.sh` parses commit prefixes to populate CHANGELOG at release time.

**Format**: `<type>(<optional-scope>): <description>`

**Types**:

| Type | CHANGELOG section | When to use |
|------|-------------------|-------------|
| `feat` | Added | New user-visible feature |
| `fix` | Fixed | User-visible bug fix |
| `perf` | Changed | Performance improvement without API change |
| `breaking` | Changed (with BREAKING label) | API / CLI / schema break |
| `deprecate` | Deprecated | Marking something for future removal |
| `remove` | Removed | Removing a previously-deprecated feature |
| `security` | Security | Security fix (may be combined with `fix`) |
| `docs` | (excluded from CHANGELOG) | Documentation-only change |
| `chore` | (excluded) | Housekeeping (deps bump, CI, etc.) |
| `refactor` | (excluded) | Code reshape without behavior change |
| `test` | (excluded) | Test-only change |
| `build` | (excluded) | Build system change |
| `ci` | (excluded) | CI config change |

**Scope** (optional): module or area, e.g. `feat(api): add /users endpoint`

**Examples**:
- `feat(cli): add --dry-run flag`
- `fix: race condition in worker pool`
- `breaking(api): remove deprecated /v1 endpoints`
- `docs: update installation for Windows`
- `chore: bump dependencies`

**Why required**: CHANGELOG is auto-generated from these prefixes. Non-conforming commits are silently excluded from the CHANGELOG, so users never see the change listed. Conform, or manually edit CHANGELOG after tag.

## Filing Bug Reports / Feature Requests

<!-- If using GitHub issues; skip or rewrite if using a different tracker. -->

- **Bugs**: Open an issue with: version, environment (OS/lang version), steps to reproduce, expected vs actual behavior.
- **Features**: Check [BACKLOG.md](BACKLOG.md) first. If not there, open an issue describing the use case and desired behavior.

## Security

Do NOT open a public issue for security vulnerabilities. See [SECURITY.md](SECURITY.md).

## License

By contributing, you agree your contributions will be licensed under the same license as the project (MIT — see [LICENSE](LICENSE)).
