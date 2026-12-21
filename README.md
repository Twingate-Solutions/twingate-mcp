# twingate-mcp

A **read-only** [MCP](https://modelcontextprotocol.io) server for the Twingate Admin API. It lets Claude (Claude Code, Claude Desktop) and other MCP clients answer questions about a Twingate tenant. For example:

- "Which Connectors are down, and which Remote Networks have no live Connector?"
- "Who can access `db.prod.internal`, and through which Groups?"
- "What can alice@example.com reach?"
- "Which Service Account keys expire in the next 30 days?"
- "Show me the untrusted macOS devices."

> [!WARNING]
> ⚠️ **Community tool, provided as-is, with no support or warranty.** This is not a supported Twingate product and is not covered by Twingate Support. Review it and test it against a non-production tenant before relying on it. Use is governed by the [Apache License 2.0](LICENSE), including its "AS IS", no-warranty (Section 7) and limitation-of-liability (Section 8) terms. Report problems through [GitHub Issues](https://github.com/Twingate-Solutions/twingate-mcp/issues).

The official Twingate Admin API documentation is at [twingate.com/docs/api-overview](https://www.twingate.com/docs/api-overview).

It is built on [tgcli](https://github.com/Twingate-Labs/Twingate-CLI) and reuses its API client (rate-limit retry, pagination past the API's 50-item pages) and its GraphQL queries.

## Read-only, three ways

1. The server only contains queries. No tool can create, change or delete anything.
2. The client refuses to send any GraphQL `mutation`, even if a query string were changed.
3. **Use an API key with Read-only permission** (Admin Console → Settings → API → Generate Token → *Read*). Then the tenant itself enforces it.

Key secrets and Connector tokens are never returned.

Every API request carries the User-Agent `TwingateMCP/<version> TwingatePythonCLI/<tgcli version>`, so MCP traffic can be told apart from the CLI's. The server sends nothing anywhere else: there is no telemetry.

## Install

The server is a local [MCP](https://modelcontextprotocol.io) server: your AI client starts it on your machine and talks to it over stdio. It works with any MCP client that can run a local server, including Claude Code, Claude Desktop, Cursor, VS Code (GitHub Copilot), Windsurf, Gemini CLI, GitHub Copilot CLI, Grok Build and OpenAI Codex CLI.

**Recommended: run it with `uvx`.** Install [uv](https://docs.astral.sh/uv/getting-started/installation/) once. Then every client config below uses the same command, and uv fetches and caches the release on first start:

```
command: uvx
args:    --from git+https://github.com/Twingate-Solutions/twingate-mcp.git@v0.4.0 twingate-mcp
```

**Or install it with pip** (Python 3.10+ and git), and use the binary's full path as the command with no arguments:

```bash
python3 -m venv ~/.twingate-mcp
~/.twingate-mcp/bin/pip install "git+https://github.com/Twingate-Solutions/twingate-mcp.git@v0.4.0"
# command: ~/.twingate-mcp/bin/twingate-mcp   (Windows: %USERPROFILE%\.twingate-mcp\Scripts\twingate-mcp.exe)
```

## Configure

Point the server at a tenant with environment variables:

| Variable | Meaning |
|---|---|
| `TWINGATE_NETWORK` | Tenant domain from the Admin Console address bar, for example `acme.twingate.com` or, for a sharded tenant, `acme.us2.twingate.com`. A bare name such as `acme` means `acme.twingate.com`. |
| `TWINGATE_API_KEY` | A read-only API key for that tenant |
| `TGCLI_SESSION` | Use instead of the two above: the name of a session saved by `tgcli auth login`, read from the OS keychain |

**Keeping the key safe.** Most client configs are plain-text files, so a key written into them is stored in plain text. Prefer one of these:

- **A tgcli session** (`TGCLI_SESSION`), so the key stays in the macOS Keychain or Windows Credential Manager. This needs a desktop keychain: it doesn't work in Docker or on headless Linux.
- **Your client's secret support:** a password prompt in VS Code, environment-variable references in Cursor, Gemini CLI, Copilot CLI and Codex (shown below).

Add one server per tenant (`twingate-acme`, `twingate-globex`, ...), and name the tenant in your question so the assistant picks the right one.

## Connect your AI client

The examples use `uvx` and an API key. For a tgcli session, replace both `TWINGATE_*` variables with `TGCLI_SESSION`. For a pip install, replace the command and arguments with the binary's path. Start a new chat or session after adding the server so the tools load.

### Claude Code

```bash
claude mcp add --scope user twingate --env TWINGATE_NETWORK=acme.twingate.com --env TWINGATE_API_KEY=<read-only key> -- uvx --from git+https://github.com/Twingate-Solutions/twingate-mcp.git@v0.4.0 twingate-mcp
```

Put the `--env` flags before `--` and the server command after it. Otherwise Claude Code saves `TWINGATE_...=...` as the program to run and fails with `Executable not found in $PATH`.

### Claude Desktop

Settings → Developer → Edit Config opens `claude_desktop_config.json`. Add the server, then restart Claude Desktop:

```json
{
  "mcpServers": {
    "twingate": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/Twingate-Solutions/twingate-mcp.git@v0.4.0", "twingate-mcp"],
      "env": { "TWINGATE_NETWORK": "acme.twingate.com", "TWINGATE_API_KEY": "<read-only key>" }
    }
  }
}
```

If Claude Desktop can't find `uvx`, use its full path (`which uvx`). Desktop apps don't always inherit your shell's `PATH`.

### Cursor

`~/.cursor/mcp.json` (all projects) or `.cursor/mcp.json` (one project). `${env:NAME}` reads the key from your environment instead of the file:

```json
{
  "mcpServers": {
    "twingate": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/Twingate-Solutions/twingate-mcp.git@v0.4.0", "twingate-mcp"],
      "env": { "TWINGATE_NETWORK": "acme.twingate.com", "TWINGATE_API_KEY": "${env:TWINGATE_API_KEY}" }
    }
  }
}
```

### VS Code (GitHub Copilot agent mode)

`.vscode/mcp.json` in a workspace, or your user configuration (Command Palette → **MCP: Open User Configuration**). VS Code asks for the key the first time the server starts and stores it securely:

```json
{
  "inputs": [
    { "type": "promptString", "id": "twingate-api-key", "description": "Twingate read-only API key", "password": true }
  ],
  "servers": {
    "twingate": {
      "type": "stdio",
      "command": "uvx",
      "args": ["--from", "git+https://github.com/Twingate-Solutions/twingate-mcp.git@v0.4.0", "twingate-mcp"],
      "env": { "TWINGATE_NETWORK": "acme.twingate.com", "TWINGATE_API_KEY": "${input:twingate-api-key}" }
    }
  }
}
```

In the Chat view, choose **GitHub Copilot** in the agent picker and switch to **Agent** mode. VS Code also offers other agents, such as Claude, and those don't use VS Code's `mcp.json`. Check that the server is ticked under the tools icon, and approve the tool calls when Copilot asks. Run **MCP: List Servers** to see whether the server started.

### Windsurf

Open the MCP config file from Windsurf's MCP settings, since its location has changed between versions. It uses the same `mcpServers` format as Cursor above.

### Gemini CLI

`~/.gemini/settings.json` (all projects) or `.gemini/settings.json` (one project). `$TWINGATE_API_KEY` is read from your environment:

```json
{
  "mcpServers": {
    "twingate": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/Twingate-Solutions/twingate-mcp.git@v0.4.0", "twingate-mcp"],
      "env": { "TWINGATE_NETWORK": "acme.twingate.com", "TWINGATE_API_KEY": "$TWINGATE_API_KEY" }
    }
  }
}
```

Gemini CLI only starts MCP servers in folders you have trusted, including servers from your user settings. If `gemini mcp list` shows the server as **Disabled**, start `gemini` in that folder and trust it when asked.

Gemini CLI must also be able to reach a model. Its free Google sign-in (Gemini Code Assist for individuals) now refuses Gemini CLI, and a Workspace account needs a Gemini Code Assist license. Without one, use Vertex AI (`GOOGLE_GENAI_USE_VERTEXAI=true`, `GOOGLE_CLOUD_PROJECT` and `GOOGLE_CLOUD_LOCATION`, with `gcloud auth application-default login`) or a `GEMINI_API_KEY`.

### GitHub Copilot CLI

`~/.copilot/mcp-config.json`. `${TWINGATE_API_KEY}` is read from your environment:

```json
{
  "mcpServers": {
    "twingate": {
      "type": "local",
      "command": "uvx",
      "args": ["--from", "git+https://github.com/Twingate-Solutions/twingate-mcp.git@v0.4.0", "twingate-mcp"],
      "env": { "TWINGATE_NETWORK": "acme.twingate.com", "TWINGATE_API_KEY": "${TWINGATE_API_KEY}" },
      "tools": ["*"]
    }
  }
}
```

Or run `copilot mcp add twingate --env TGCLI_SESSION=acme -- uvx --from git+https://github.com/Twingate-Solutions/twingate-mcp.git@v0.4.0 twingate-mcp`.

Copilot asks before each tool call. To allow every Twingate tool for one run, start it with `copilot --allow-tool='twingate'`.

### Grok Build

Grok Build's agent (`grok`) also picks up servers you've already added to Claude Code (`~/.claude.json`) or Cursor (`~/.cursor/mcp.json`). To add the server to Grok itself, in `~/.grok/config.toml`:

```bash
grok mcp add twingate -e TGCLI_SESSION=acme -- uvx --from git+https://github.com/Twingate-Solutions/twingate-mcp.git@v0.4.0 twingate-mcp
```

Add `--scope project` to save it in `./.grok/config.toml` instead. Grok only starts project servers in folders you have trusted. Run `grok mcp doctor` to check that the server starts and lists its tools.

### OpenAI Codex CLI (and the ChatGPT desktop app)

`~/.codex/config.toml`. `env_vars` forwards the key from your environment instead of storing it in the file:

```toml
[mcp_servers.twingate]
command = "uvx"
args = ["--from", "git+https://github.com/Twingate-Solutions/twingate-mcp.git@v0.4.0", "twingate-mcp"]
env_vars = ["TWINGATE_API_KEY"]

[mcp_servers.twingate.env]
TWINGATE_NETWORK = "acme.twingate.com"
```

The ChatGPT desktop app reads the same Codex configuration. **ChatGPT on the web can't use this server**: it only connects to remote MCP servers over HTTPS, and this server runs locally.

### Other clients

Any MCP client that runs local (stdio) servers works: give it the command, arguments and environment variables above. Clients that only accept a remote server URL (ChatGPT web, Microsoft Copilot Studio and similar) aren't supported.

## Where your tenant data goes

The server sends tenant data (user emails, device serial numbers, Resource addresses, Group membership) only to your AI client. The client then sends it to whichever model provider it uses: Anthropic, OpenAI, Google, Microsoft or another. Check that this fits your organization's data policies for that provider before connecting a production tenant.

## Tools

| Tool | What it returns |
|---|---|
| `list_remote_networks`, `get_remote_network` | Remote Networks; one with all its Connectors and Resources |
| `list_connectors` | Connectors, filtered by network, state or name |
| `connector_health_summary` | Counts by state, Connectors that are not alive, networks with no live Connector, single-Connector networks, versions |
| `list_resources`, `get_resource` | Resources with address, ports, policy, routing mode (incl. bypassed), access/approval mode and access count; one in full with every grant |
| `list_groups`, `get_group` | Groups with counts; one with all members and Resources |
| `list_users`, `get_user` | Users by email/name/role/state; one with their Groups |
| `who_can_access` | Every grant on a Resource and the de-duplicated Users behind it |
| `user_access` | Every Resource a User reaches, and through which Groups |
| `list_devices`, `get_device` | Devices by user, trust, state, OS, serial number; one with posture checks |
| `list_security_policies`, `get_security_policy` | Security Policies; one with its Groups |
| `list_service_accounts`, `list_expiring_keys` | Service Accounts and key metadata; keys expiring soon |
| `list_dns_filtering_profiles`, `get_dns_filtering_profile` | DNS filtering profiles; one with domains and Groups |
| `list_gateways` | Gateways with their Remote Network and CAs |

Tools that take an object accept its ID or exact name (Users: ID or email). List tools return `{total, returned, truncated, items}`. The default limit is 100 and the maximum is 1000.

## Limitations

- Every list reads the whole collection from the API, so on large tenants (thousands of users or devices) some calls take a while. Rate limiting is retried automatically.
- `user_access` reports access through Group membership. It does not show per-grant Security Policies; use `get_resource` for those.
- No Network Events or audit data: the Admin API does not expose them.

## Development

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest
```

To work on tgcli at the same time, also install your checkout of it in editable mode: `.venv/bin/pip install -e ../Twingate-CLI`.

Contributions are welcome. The server stays read-only: pull requests that add tools which change a tenant won't be accepted. Add a test for each change, use fictional data only (never a real tenant, user or ID), and add a line to [CHANGELOG.md](CHANGELOG.md). [AGENTS.md](AGENTS.md) has the full rules, and is also the guide for AI assistants working in this repository.

Try the tools by hand with the MCP Inspector:

```bash
npx @modelcontextprotocol/inspector .venv/bin/twingate-mcp
```

## Keeping up with tgcli

The server reuses tgcli's client and queries, but every tool is written by hand: a new CLI command does not become a tool on its own. `pyproject.toml` pins tgcli to a release tag, so an install always gets the CLI version a release was tested with. When tgcli releases:

1. Check which queries changed: `git diff <old tag> <new tag> -- src/tgcli/queries src/tgcli/client src/tgcli/pagination.py src/tgcli/resolve.py` in the CLI repo.
2. Add tools for any new **read** commands. Write commands stay out.
3. Bump the tgcli pin and this package's `version` in `pyproject.toml`, update every `@vX.Y.Z` in this README, and move the `[Unreleased]` entries in [CHANGELOG.md](CHANGELOG.md) under the new version.
4. Run the tests and the live check against a test tenant. It prints counts and timings only, no tenant data:

   ```bash
   .venv/bin/python -m pytest
   TGCLI_SESSION=<test tenant session> .venv/bin/python scripts/live_check.py
   ```

5. Commit, tag `vX.Y.Z` and create a GitHub release with `gh release create`, using the version's CHANGELOG entry as the release notes.

## Security

To report a vulnerability, see [SECURITY.md](SECURITY.md). Don't open a public issue.

## License

Apache License 2.0. See [LICENSE](LICENSE). Contributions to this project are released under the same license ([GitHub Terms of Service, section D.6](https://docs.github.com/en/site-policy/github-terms/github-terms-of-service#6-contributions-under-repository-license)).
