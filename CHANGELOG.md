# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html). Before 1.0.0, a minor version can
change tool behaviour or output.

Each release is a git tag (`vX.Y.Z`) with a matching
[GitHub release](https://github.com/Twingate-Solutions/twingate-mcp/releases). Install a
specific version with `pip install "git+https://github.com/Twingate-Solutions/twingate-mcp.git@vX.Y.Z"`.

## [Unreleased]

## [0.4.1] - 2026-12-21

Licensing clean-up, plus setup notes for Grok Build and VS Code. No tool changes.

### Changed
- tgcli is pinned to **v3.2.5**, the first release under the Apache License 2.0. Earlier pins
  (v3.2.4 and before) pointed at releases whose LICENSE file was the GNU GPL v3. v3.2.5 changes
  no query, client or pagination code the server uses.

### Added
- A Twingate copyright notice at the top of `LICENSE`, and SPDX license headers in each
  source file.
- A README note that contributions are released under the project's license.
- Setup instructions for Grok Build, tested end to end.
- A VS Code note to choose GitHub Copilot as the chat agent: other agents in VS Code, such as
  Claude, don't use VS Code's `mcp.json`.

## [0.4.0] - 2026-12-21

Works with MCP clients beyond Claude. Tested end to end in GitHub Copilot CLI and Gemini CLI.

### Added
- Setup instructions for Cursor, VS Code (GitHub Copilot), Windsurf, Gemini CLI, GitHub
  Copilot CLI and OpenAI Codex CLI, alongside Claude Code and Claude Desktop.
- A one-line launch with `uvx`, which needs no virtual environment or install path.
- A README section on where tenant data goes: to whichever AI provider the client uses.
- Gemini CLI notes: it only starts MCP servers in trusted folders, and which sign-in methods
  still work.

### Changed
- Tool input schemas use plain JSON Schema types instead of `anyOf [<type>, null]`, and no
  `title` fields, the subset every major function-calling API accepts. Optional
  arguments still default to empty, and an explicit `null` is still accepted.
- Tool descriptions now carry the usage advice that was only in the server instructions (how
  to handle `truncated`, that large tenants are slow, and to prefer `who_can_access` /
  `user_access`), because not every client passes server instructions to its model.

## [0.3.0] - 2026-12-17

First public release.

### Added
- `AGENTS.md`: a guide for AI assistants that set up, use or change the server. `CLAUDE.md`
  points Claude Code at it.
- `SECURITY.md`: how to report a vulnerability privately, and what's in scope.
- `CHANGELOG.md`: this file.

### Changed
- The README is written for public users: a warning banner (unsupported, Apache 2.0 "AS IS"),
  no GitHub authentication step for installs, guidance for sharded tenant domains
  (`acme.us2.twingate.com`), and a contributing section.
- The `scripts/live_check.py` usage example no longer names an internal test tenant.
- `.DS_Store` is now in `.gitignore`.

## [0.2.2] - 2026-12-08

### Changed
- Relicensed from MIT to the **Apache License 2.0**, matching the Twingate CLI. The `LICENSE`
  file ships in the package metadata (`License-Expression: Apache-2.0`). Earlier releases
  remain under MIT.

No tool changes. tgcli is still pinned to v3.2.4.

## [0.2.1] - 2026-12-08

### Added
- Every API request sends the User-Agent `TwingateMCP/<version> TwingatePythonCLI/<tgcli version>`,
  so MCP traffic can be told apart from CLI traffic. The CLI's own name is still in the
  string, so anything that matches CLI traffic still matches. There is no telemetry: the
  server talks only to the Twingate API.

No tool changes. tgcli is still pinned to v3.2.4.

## [0.2.0] - 2026-12-08

### Added
- `list_resources` shows routing mode, access mode (for example auto-lock), approval mode and
  Gateway address for each Resource.
- `list_resources` has a `routing_mode` filter. `BYPASS_TWINGATE` lists Resources whose
  traffic skips Twingate.
- `who_can_access` flags Resources that bypass Twingate.
- `scripts/live_check.py` calls every tool against a test tenant and prints counts and
  timings only. The README documents the release routine.

### Changed
- tgcli is **pinned to v3.2.4** (v0.1.0 followed tgcli `main`), so every install gets the
  CLI version the release was tested with.

No new tools: everything tgcli added since 3.0.0 (`restore`, `remove`, `import`,
`resource bypass`) writes to the tenant, and this server stays read-only.

## [0.1.0] - 2026-11-02

First internal release, for Twingate SEs. Unsupported.

### Added
- 21 read-only tools covering Remote Networks, Connectors, Resources, Groups, Users, Devices
  (with posture), Security Policies, Service Accounts and keys, DNS filtering profiles and
  Gateways.
- Summary tools: `connector_health_summary`, `who_can_access`, `user_access` and
  `list_expiring_keys`.
- `get_resource` and `who_can_access` show the Resource's own Security Policy, alias and tags.
- The server reports its package version to MCP clients.
- Built on tgcli's API client: it retries on rate limits and reads lists past the API's
  50-item pages.
- Read-only by design: there are no write tools, the client refuses any GraphQL mutation, and
  the README asks for a read-only API key.
- Authentication through a `tgcli auth login` keychain session (`TGCLI_SESSION`) or
  `TWINGATE_NETWORK` + `TWINGATE_API_KEY`.

[Unreleased]: https://github.com/Twingate-Solutions/twingate-mcp/compare/v0.4.1...HEAD
[0.4.1]: https://github.com/Twingate-Solutions/twingate-mcp/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/Twingate-Solutions/twingate-mcp/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/Twingate-Solutions/twingate-mcp/compare/v0.2.2...v0.3.0
[0.2.2]: https://github.com/Twingate-Solutions/twingate-mcp/compare/v0.2.1...v0.2.2
[0.2.1]: https://github.com/Twingate-Solutions/twingate-mcp/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/Twingate-Solutions/twingate-mcp/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/Twingate-Solutions/twingate-mcp/releases/tag/v0.1.0
