# Contribution Guidelines

Thanks for helping improve Heym. Bug reports, feature proposals, and documentation improvements are welcome. These guidelines apply equally to manual, automated, and AI-assisted contributions.

## Report an issue

- Search open and closed [issues](https://github.com/heymrun/heym/issues) and [pull requests](https://github.com/heymrun/heym/pulls) before filing. If the problem is already tracked, add any new information to the existing thread.
- For a bug, include the Heym version or commit, relevant deployment details, steps to reproduce, and the expected and actual behavior. Remove credentials and personal data from logs, screenshots, and workflow examples before sharing them.
- For a feature or larger change, describe the use case and proposed scope in [GitHub Discussions](https://github.com/heymrun/heym/discussions).

Maintainers validate reports, consolidate duplicates, and use labels such as `bug`, `enhancement`, and `documentation` to triage them. They prioritize work based on impact, project fit, and available maintenance capacity.

## Get approval before starting work

Ask in the issue or discussion and wait for explicit maintainer approval before implementing or submitting a fix or other change, including a draft pull request. Approval covers the agreed scope. A direct request from a maintainer counts as approval for the requested work. Ask before starting even when an issue is labeled `help wanted` or `good first issue`.

If an issue is assigned or someone is already working on it, coordinate with them and a maintainer before starting. Check with a maintainer before expanding the scope or taking over an assignment. If you need to step away, let people know in the existing thread so the work can be reassigned.

## Use automation responsibly

- Get maintainer approval before automating submissions or running recurring jobs against the repository. Prefer event notifications, keep any polling infrequent, respect GitHub rate limits, and back off on errors.
- Review and verify any AI-generated reports, code, tests, and descriptions before submitting them. Be ready to explain your changes and respond to review feedback.
- Keep discussion in one thread and use one pull request per approved change. Avoid unsolicited fixes, bulk submissions, repeated status comments, and unnecessary CI reruns. Group related edits to reduce review and CI load.

## Prepare a pull request

The runtime and API live in `backend/` (Python, FastAPI, and PostgreSQL). The Vue 3 and TypeScript interface lives in `frontend/` and uses Bun. For local setup and repository conventions, see [README.md](README.md) and [AGENTS.md](AGENTS.md).

- Target `main` and keep the diff focused on the approved scope. Follow the project’s code conventions, include Alembic migrations for schema changes, and update product documentation and the release tour where required.
- Add or extend backend tests for new features and meaningful behavior changes. For frontend changes, add relevant Vitest coverage and cover new UI behavior with Playwright where practical.
- Run `./check.sh` before pushing. Run `(cd frontend && bun run test)` and `./run_e2e.sh` when relevant. GitHub runs the production build and separate browser tests in [PR checks](.github/workflows/pr-checks.yml).
- Summarize the change, link to where it was approved, and report what you tested and any checks you could not run. Include screenshots or a short recording when useful for UI review. Address feedback in the same pull request and wait for maintainer review and required checks.

Submit material you have the right to contribute under Heym’s MIT License with the Commons Clause condition. See [LICENSE](LICENSE) and [COMMONS-CLAUSE.md](COMMONS-CLAUSE.md).

## Moderation

Maintainers may close submissions that are out of scope, unapproved, or duplicative. Repeated violations may lead to further moderation, including locking threads, restricting interactions, or blocking accounts as appropriate. Follow the maintainer’s guidance before reopening or resubmitting closed work.

## Report security vulnerabilities privately

Keep suspected vulnerabilities and proposed fixes out of public issues, discussions, and pull requests. Use GitHub Private Vulnerability Reporting or the fallback email, and follow the coordinated disclosure process in [SECURITY.md](SECURITY.md).
