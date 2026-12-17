# Security policy

## Reporting a vulnerability

Please **don't open a public issue** for a security problem. Report it privately through
GitHub: go to the repository's **Security** tab and choose **Report a vulnerability**
([direct link](https://github.com/Twingate-Solutions/twingate-mcp/security/advisories/new)).

Include the version (`pip show twingate-mcp`), the MCP client you use, steps to reproduce, and
what an attacker could do. Never include a real API key or tenant data; use a placeholder.

This is an unsupported community tool, so there is no response-time commitment, but reports
are read and fixed on a best-effort basis.

For vulnerabilities in the Twingate product itself (the Admin API, Client, Connector or Admin
Console), contact Twingate directly rather than this repository.

## Scope

In scope:

- Anything that lets this server **change a tenant**: a bypass of the read-only guard in
  `src/twingate_mcp/client.py`, or a tool that sends a mutation.
- Anything that makes it **leak secrets**: API keys, Service Account key secrets or Connector
  tokens in tool output, errors or logs.
- Anything that sends tenant data or credentials **anywhere other than the tenant's own API**.

Out of scope:

- What an MCP client or language model does with data the server returns. Tool output is
  tenant data written by people, and clients should treat it as untrusted.
- Over-privileged API keys. Use a key with **Read** permission, as the README says.
- Issues in dependencies (tgcli, the MCP SDK), which belong to their own projects. Tell us if
  a dependency issue affects this server, though.

## Supported versions

Only the latest release gets fixes.
