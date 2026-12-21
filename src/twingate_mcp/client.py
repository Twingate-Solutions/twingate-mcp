# Copyright (c) Twingate Inc. and others
# SPDX-License-Identifier: Apache-2.0

"""A read-only TwingateClient, configured from the environment.

Two ways to point the server at a tenant:
  - TWINGATE_NETWORK + TWINGATE_API_KEY (+ TWINGATE_STAGING=true for a staging tenant)
  - TGCLI_SESSION: the name of a session already stored by `tgcli auth login`, read from the OS keychain
"""

from __future__ import annotations

import os
import re
from importlib.metadata import version
from typing import Any

from tgcli.client.client import USER_AGENT as CLI_USER_AGENT, TwingateClient
from tgcli.client.exceptions import TwingateError

#: Sent on every API request so MCP traffic can be told apart from the CLI's in Twingate's request logs.
USER_AGENT = f"TwingateMCP/{version('twingate-mcp')}"

# A GraphQL document is a write when its first operation is a mutation (or a subscription, which we never need).
_WRITE_OPERATION = re.compile(r"^\s*(?:#[^\n]*\n\s*)*(mutation|subscription)\b")


class ReadOnlyViolation(TwingateError):
    """Something tried to send a mutation through the MCP server."""


class ConfigError(TwingateError):
    """The environment does not say which tenant to use or how to authenticate."""


class ReadOnlyClient(TwingateClient):
    """A TwingateClient that refuses to send a mutation, whatever the API key would allow.

    The server only ever imports query strings, so this is a second line of defence, not the only one. Use an
    API key with read-only permission as well.
    """

    def __init__(self, session: str, url: str | None = None, token: str | None = None) -> None:
        super().__init__(session)
        self._url = url
        self._token = token

    def _headers(self) -> dict[str, str]:
        # Keep tgcli's product token after ours, so anything matching the CLI's User-Agent still matches.
        return {**super()._headers(), "User-agent": f"{USER_AGENT} {CLI_USER_AGENT}"}

    def execute(self, query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
        if _WRITE_OPERATION.match(query):
            raise ReadOnlyViolation("This MCP server is read-only and will not send a mutation to the Twingate API.")
        return super().execute(query, variables)


def graphql_url(network: str, staging: bool = False) -> str:
    """The GraphQL endpoint for a tenant given as `acme`, `acme.twingate.com` or a full https URL."""
    network = network.strip().removeprefix("https://").removeprefix("http://").split("/")[0]
    for suffix in (".twingate.com", ".stg.opstg.com"):
        network = network.removesuffix(suffix)
    domain = "stg.opstg.com" if staging else "twingate.com"
    return f"https://{network}.{domain}/api/graphql/"


def client_from_env(env: dict[str, str] | None = None) -> ReadOnlyClient:
    env = os.environ if env is None else env
    network = env.get("TWINGATE_NETWORK", "").strip()
    token = env.get("TWINGATE_API_KEY", "").strip()
    session = env.get("TGCLI_SESSION", "").strip()
    if network and token:
        staging = env.get("TWINGATE_STAGING", "").strip().lower() in ("1", "true", "yes")
        return ReadOnlyClient("twingate-mcp", url=graphql_url(network, staging), token=token)
    if session:
        return ReadOnlyClient(session)  # token and URL come from the keychain on first use
    raise ConfigError(
        "No Twingate tenant configured. Set TWINGATE_NETWORK and TWINGATE_API_KEY, "
        "or TGCLI_SESSION to reuse a `tgcli auth login` session."
    )
