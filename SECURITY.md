# Reporting a security concern

For suspected data exposure or a vulnerability, open the repository’s [Security tab](https://github.com/wanjuyu123/roundweft/security). If “Report a vulnerability” is available, use that private channel. If it is unavailable, ask for a private contact in an issue without describing the vulnerability or posting sensitive details.

Include the Roundweft version, operating system, mode, and a minimal example using invented data. Keep real reports, local paths, credentials, project files and the `.roundweft/` directory private.

## Before monitoring

Use `monitor <project> --basic` for local monitoring without a model. Add `.roundweft/` to your project's ignore rules before committing, or use `--state-dir` outside the project. Reports can contain research data.

Omitting `--basic` selects semantic mode and may reuse a saved agent. Check the file scope with `--dry-run` and read [storage and exclusions](docs/security-and-storage.md) before sharing files with an external agent.
