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

Requires Python 3.10+ and git. Install a tagged release into its own virtual environment:

```bash
python3 -m venv ~/.twingate-mcp
~/.twingate-mcp/bin/pip install "git+https://github.com/Twingate-Solutions/twingate-mcp.git@v0.3.0"
```

The server binary is then `~/.twingate-mcp/bin/twingate-mcp`.

## Configure

Point the server at a tenant with environment variables:

| Variable | Meaning |
|---|---|
| `TWINGATE_NETWORK` | Tenant domain from the Admin Console address bar, for example `acme.twingate.com` or, for a sharded tenant, `acme.us2.twingate.com`. A bare name such as `acme` means `acme.twingate.com`. |
| `TWINGATE_API_KEY` | A read-only API key for that tenant |
| `TGCLI_SESSION` | Use instead of the two above: the name of a session saved by `tgcli auth login` (read from the OS keychain) |

### Claude Code

```bash
claude mcp add twingate --env TWINGATE_NETWORK=acme.twingate.com --env TWINGATE_API_KEY=<read-only key> -- ~/.twingate-mcp/bin/twingate-mcp
```

Or reuse a tgcli session, so the key stays in the keychain:

```bash
claude mcp add twingate --env TGCLI_SESSION=<session name> -- ~/.twingate-mcp/bin/twingate-mcp
```

To work with several tenants, add one server per tenant (`twingate-acme`, `twingate-globex`, ...), and name the tenant in your question so Claude picks the right one.

Pass the session with the `--env` flag and put the server's command after `--`. Without them, Claude Code saves `TGCLI_SESSION=...` as the program to run and fails with `Executable not found in $PATH`.

### Claude Desktop

Add this to `claude_desktop_config.json` (Settings → Developer → Edit Config), then restart Claude Desktop. This stores the API key in plain text in that file; keep the file private.

```json
{
  "mcpServers": {
    "twingate": {
      "command": "/Users/<you>/.twingate-mcp/bin/twingate-mcp",
      "env": {
        "TWINGATE_NETWORK": "acme.twingate.com",
        "TWINGATE_API_KEY": "<read-only key>"
      }
    }
  }
}
```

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
3. Bump the tgcli pin and this package's `version` in `pyproject.toml`, and move the `[Unreleased]` entries in [CHANGELOG.md](CHANGELOG.md) under the new version.
4. Run the tests and the live check against a test tenant. It prints counts and timings only, no tenant data:

   ```bash
   .venv/bin/python -m pytest
   TGCLI_SESSION=<test tenant session> .venv/bin/python scripts/live_check.py
   ```

5. Commit, tag `vX.Y.Z` and create a GitHub release with `gh release create`, using the version's CHANGELOG entry as the release notes.

## Security

To report a vulnerability, see [SECURITY.md](SECURITY.md). Don't open a public issue.

## License

Apache License 2.0. See [LICENSE](LICENSE).
