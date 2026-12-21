# Copyright (c) Twingate Inc. and others
# SPDX-License-Identifier: Apache-2.0

"""Tests against a fake GraphQL API: the client is swapped for one that answers from canned data."""

from __future__ import annotations

import asyncio
import json
import base64
from datetime import datetime, timedelta, timezone

import pytest

from twingate_mcp import server
from twingate_mcp.client import ConfigError, ReadOnlyClient, ReadOnlyViolation, client_from_env, graphql_url


def tid(kind: str, n: int) -> str:
    return base64.b64encode(f"{kind}:{n}".encode()).decode()


def conn(nodes: list[dict], edge_extra: list[dict] | None = None) -> dict:
    edges = [{"node": n, **((edge_extra or [{}] * len(nodes))[i])} for i, n in enumerate(nodes)]
    return {"totalCount": len(nodes), "pageInfo": {"hasNextPage": False, "endCursor": None}, "edges": edges}


def page(nodes: list[dict]) -> dict:
    return {"pageInfo": {"hasNextPage": False, "endCursor": None}, "edges": [{"node": n} for n in nodes]}


class FakeClient(ReadOnlyClient):
    """Answers each query from ``routes``: the first key found in the query text wins."""

    def __init__(self, routes: dict) -> None:
        super().__init__("test", url="https://test.twingate.com/api/graphql/", token="fake")
        self.routes = routes
        self.sent: list[str] = []

    def _execute_once(self, query, variables=None):
        self.sent.append(query)
        for marker, answer in self.routes.items():
            if marker in query:
                return {"data": answer(variables) if callable(answer) else answer}
        raise AssertionError(f"unexpected query: {query[:80]}")


@pytest.fixture
def use(monkeypatch):
    def install(routes: dict) -> FakeClient:
        fake = FakeClient(routes)
        monkeypatch.setattr(server, "_client", fake)
        return fake

    return install


# ---------------------------------------------------------------------------
# Client configuration and the read-only guard
# ---------------------------------------------------------------------------


def test_mutations_are_refused_before_any_request():
    fake = FakeClient({})
    for doc in ("mutation { userDelete(id: 1) { ok } }", "  # comment\nmutation X { a }", "subscription { x }"):
        with pytest.raises(ReadOnlyViolation):
            fake.execute(doc)
    assert fake.sent == []


def test_queries_pass_the_guard():
    fake = FakeClient({"users": {"users": []}})
    fake.execute("query { users { id } }")
    fake.execute("{ users { id } }")
    assert len(fake.sent) == 2


@pytest.mark.parametrize("given", ["acme", "acme.twingate.com", "https://acme.twingate.com/", " acme "])
def test_graphql_url_normalises_the_network(given):
    assert graphql_url(given) == "https://acme.twingate.com/api/graphql/"


def test_graphql_url_staging():
    assert graphql_url("acme", staging=True) == "https://acme.stg.opstg.com/api/graphql/"


def test_client_from_env():
    c = client_from_env({"TWINGATE_NETWORK": "acme", "TWINGATE_API_KEY": "k"})
    assert c.url == "https://acme.twingate.com/api/graphql/" and c.token == "k"
    assert client_from_env({"TGCLI_SESSION": "BlueDog"}).session == "BlueDog"
    with pytest.raises(ConfigError):
        client_from_env({"TWINGATE_NETWORK": "acme"})


def test_no_tool_query_is_a_mutation():
    """Every query string the server imports from tgcli must be a read."""
    import inspect

    source = inspect.getsource(server)
    for module in ("connector_q", "device_q", "dns_q", "gateway_q", "group_q", "key_q", "network_q", "policy_q", "resource_q", "user_q"):
        used = {name for name in dir(getattr(server, module)) if f"{module}.{name}" in source}
        for name in used:
            value = getattr(getattr(server, module), name)
            texts = value.values() if isinstance(value, dict) else [value]
            for text in texts:
                assert not text.lstrip().startswith("mutation"), f"{module}.{name} is a mutation"


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------


def connector(name, state, network, version="1.80.0"):
    return {"id": name, "name": name, "state": state, "version": version, "remoteNetwork": {"id": network, "name": network}}


def test_connector_health_summary(use):
    use(
        {
            "connectors(": {"connectors": page([
                connector("a1", "ALIVE", "AWS"),
                connector("a2", "DEAD_NO_HEARTBEAT", "AWS", "1.70.0"),
                connector("g1", "DEAD_NO_RELAYS", "GCP"),
            ])},
            "remoteNetworks(": {"remoteNetworks": page([
                {"id": "AWS", "name": "AWS", "isActive": True},
                {"id": "GCP", "name": "GCP", "isActive": True},
                {"id": "Old", "name": "Old", "isActive": False},
            ])},
        }
    )
    summary = server.connector_health_summary()
    assert summary["by_state"] == {"ALIVE": 1, "DEAD_NO_HEARTBEAT": 1, "DEAD_NO_RELAYS": 1}
    assert [c["name"] for c in summary["not_alive"]] == ["a2", "g1"]
    assert summary["networks_with_no_live_connector"] == ["GCP"]  # Old is inactive, so not an outage
    assert summary["networks_with_one_connector"] == ["GCP"]
    assert summary["versions"] == {"1.80.0": 2, "1.70.0": 1}


def test_list_resources_filters_and_limits(use):
    def resource(i, name, address, network):
        return {
            "__typename": "NetworkResource", "id": f"r{i}", "name": name, "address": {"type": "DNS", "value": address},
            "remoteNetwork": {"id": network, "name": network}, "isActive": True, "isVisible": True, "alias": None,
            "securityPolicy": None, "tags": [], "access": conn([{"id": tid("Group", i), "name": "g"}]),
            "protocols": {"allowIcmp": True, "tcp": {"policy": "RESTRICTED", "ports": [{"start": 22, "end": 22}, {"start": 8000, "end": 8100}]}, "udp": {"policy": "DENY_ALL", "ports": []}},
        }

    use({"resources(": {"resources": page([resource(1, "DB prod", "db.prod", "AWS"), resource(2, "DB dev", "db.dev", "AWS"), resource(3, "Wiki", "wiki", "GCP")])}})
    result = server.list_resources(name_contains="db", limit=1)
    assert (result["total"], result["returned"], result["truncated"]) == (2, 1, True)
    item = result["items"][0]
    assert item["ports"] == "TCP 22, 8000-8100; UDP DENY_ALL; ICMP allowed"
    assert item["access_count"] == 1
    assert server.list_resources(remote_network="gcp")["items"][0]["name"] == "Wiki"


def test_who_can_access_dedups_users_and_labels_service_accounts(use):
    g1, g2, sa = tid("Group", 1), tid("Group", 2), tid("ServiceAccount", 9)
    alice = {"id": "u1", "email": "alice@x.com", "firstName": "A", "lastName": "L"}
    bob = {"id": "u2", "email": "bob@x.com", "firstName": "B", "lastName": "B"}
    resource = {
        "__typename": "NetworkResource", "id": tid("Resource", 5), "name": "DB", "isActive": True,
        "address": {"type": "DNS", "value": "db"}, "securityPolicy": {"id": "p", "name": "Default"},
        "access": conn(
            [{"id": g1, "name": "Eng"}, {"id": g2, "name": "Ops"}, {"id": sa, "name": "CI"}],
            [{"securityPolicy": {"name": "Strict"}, "expiresAt": None}, {"securityPolicy": None, "expiresAt": "2027-01-01T00:00:00Z"}, {"securityPolicy": None, "expiresAt": None}],
        ),
        "approverGroups": conn([]),
    }
    groups = {
        g1: {"id": g1, "name": "Eng", "type": "MANUAL", "isActive": True, "users": conn([alice, bob]), "resources": conn([])},
        g2: {"id": g2, "name": "Ops", "type": "SYNCED", "isActive": True, "users": conn([alice]), "resources": conn([])},
    }
    use({"resource(id": {"resource": resource}, "group(id": lambda v: {"group": groups[v["itemID"]]}})

    result = server.who_can_access(resource["id"])
    assert [g["kind"] for g in result["grants"]] == ["group", "group", "service_account"]
    assert result["grants"][0]["security_policy"] == "Strict"
    assert result["grants"][1]["expires_at"] == "2027-01-01T00:00:00Z"
    assert result["user_count"] == 2
    assert result["users"][0]["email"] == "alice@x.com" and result["users"][0]["via_groups"] == ["Eng", "Ops"]
    assert result["notes"] == []


def test_list_expiring_keys(use):
    now = datetime.now(timezone.utc)
    iso = lambda d: (now + timedelta(days=d)).isoformat().replace("+00:00", "Z")
    keys = [
        {"id": "k1", "name": "soon", "status": "ACTIVE", "createdAt": "x", "expiresAt": iso(5), "revokedAt": None},
        {"id": "k2", "name": "later", "status": "ACTIVE", "createdAt": "x", "expiresAt": iso(90), "revokedAt": None},
        {"id": "k3", "name": "never", "status": "ACTIVE", "createdAt": "x", "expiresAt": None, "revokedAt": None},
        {"id": "k4", "name": "gone", "status": "EXPIRED", "createdAt": "x", "expiresAt": iso(-3), "revokedAt": None},
        {"id": "k5", "name": "revoked", "status": "REVOKED", "createdAt": "x", "expiresAt": iso(2), "revokedAt": "y"},
    ]
    use({"serviceAccounts(": {"serviceAccounts": {**page([{"id": "sa", "name": "CI", "keys": conn(keys)}])}}})
    assert [k["key_name"] for k in server.list_expiring_keys(30)["items"]] == ["soon"]
    assert [k["key_name"] for k in server.list_expiring_keys(30, include_expired=True)["items"]] == ["gone", "soon"]


def test_tool_call_through_the_mcp_layer(use):
    """A call through the MCP server itself returns JSON the client can read, and API errors come back as errors."""
    use({"remoteNetworks(": {"remoteNetworks": page([{"id": "n", "name": "AWS", "isActive": True, "createdAt": "t", "connectors": conn([]), "resources": conn([])}])}})
    result = asyncio.run(server.mcp.call_tool("list_remote_networks", {}))
    assert "AWS" in str(result)


def test_api_errors_reach_the_model_with_their_message(use):
    from mcp.server.mcpserver.exceptions import ToolError
    from tgcli.client.exceptions import TwingateAPIError

    def fail(_):
        raise TwingateAPIError("HTTP 401: invalid API key")

    use({"gateways(": fail})
    with pytest.raises(ToolError, match="invalid API key"):
        asyncio.run(server.mcp.call_tool("list_gateways", {}))
    use({})
    with pytest.raises(ToolError, match="No User with email"):
        server_users = {"users(": {"users": page([])}}
        use(server_users)
        asyncio.run(server.mcp.call_tool("get_user", {"user": "nobody@x.com"}))


def test_show_resource_query_selects_the_resource_policy():
    assert "securityPolicy { id name }" in server.SHOW_RESOURCE and "alias" in server.SHOW_RESOURCE


def test_server_reports_the_package_version():
    from importlib.metadata import version

    assert server.mcp.version == version("twingate-mcp") != ""


def test_list_resources_shows_and_filters_routing_mode(use):
    def resource(name, routing, **extra):
        return {
            "__typename": "NetworkResource", "id": name, "name": name, "address": {"type": "DNS", "value": name},
            "remoteNetwork": {"id": "n", "name": "N"}, "isActive": True, "isVisible": True, "alias": None,
            "securityPolicy": None, "tags": [], "access": conn([]), "protocols": None,
            "routingMode": routing, **extra,
        }

    use({"resources(": {"resources": page([
        resource("saas", "BYPASS_TWINGATE"),
        resource("db", "AUTO", accessPolicy={"mode": "AUTO_LOCK", "durationSeconds": 3600}, approvalMode="MANUAL"),
    ])}})
    items = server.list_resources(routing_mode="bypass_twingate")["items"]
    assert [r["name"] for r in items] == ["saas"]
    db = server.list_resources(name_contains="db")["items"][0]
    assert (db["routing_mode"], db["access_mode"], db["approval_mode"]) == ("AUTO", "AUTO_LOCK", "MANUAL")


def test_requests_identify_the_mcp_server(monkeypatch):
    """The User-Agent names the MCP server first and keeps tgcli's token, so MCP traffic can be told apart."""
    import requests
    from importlib.metadata import version

    sent = {}

    class Response:
        status_code = 200
        text = '{"data": {}}'
        headers = {}

        def json(self):
            return {"data": {}}

    def post(url, json=None, headers=None, timeout=None):
        sent.update(headers)
        return Response()

    monkeypatch.setattr(requests, "post", post)
    ReadOnlyClient("t", url="https://acme.twingate.com/api/graphql/", token="k").execute("{ users { id } }")
    assert sent["User-agent"].startswith(f"TwingateMCP/{version('twingate-mcp')} TwingatePythonCLI/")
    assert sent["X-API-KEY"] == "k"


def test_tool_schemas_are_portable():
    """Input schemas avoid anyOf, null types and titles, which some function-calling APIs (e.g. Gemini) reject."""
    for tool in asyncio.run(server.mcp.list_tools()):
        text = json.dumps(tool.input_schema)
        assert "anyOf" not in text and '"null"' not in text and '"title"' not in text, tool.name


def test_optional_arguments_still_accept_null(use):
    """Dropping null from the advertised schema must not stop a client that sends null explicitly."""
    use({"remoteNetworks(": {"remoteNetworks": page([{"id": "n", "name": "AWS", "isActive": True, "createdAt": "t", "connectors": conn([]), "resources": conn([])}])}})
    result = asyncio.run(server.mcp.call_tool("list_remote_networks", {"name_contains": None}))
    assert "AWS" in str(result)


def test_usage_advice_is_in_tool_descriptions():
    """Clients that ignore server instructions still see the advice in each tool's description."""
    tools = {t.name: t.description for t in asyncio.run(server.mcp.list_tools())}
    assert all("truncated" in d for n, d in tools.items() if n.startswith("list_"))
    assert "who_can_access" in tools["get_resource"]
