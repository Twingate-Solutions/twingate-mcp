# Copyright (c) Twingate Inc. and others
# SPDX-License-Identifier: Apache-2.0

"""Twingate MCP server: read-only tools over the Twingate Admin GraphQL API.

Every tool reuses tgcli's client (throttle retry, pagination) and query strings. No tool sends a mutation, and the
client refuses one even if a query string were changed to be a write (see client.ReadOnlyClient).
"""

from __future__ import annotations

import base64
import binascii
import functools
from importlib.metadata import version
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Literal

import requests
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from tgcli.client.exceptions import TwingateError
from tgcli.pagination import NestedLists, PaginationError, complete_nested_lists, fetch_connection
from tgcli.queries import (
    connectors as connector_q,
    devices as device_q,
    dns_profiles as dns_q,
    gateways as gateway_q,
    groups as group_q,
    keys as key_q,
    networks as network_q,
    policies as policy_q,
    resources as resource_q,
    users as user_q,
)
from tgcli.resolve import GROUP, NETWORK, POLICY, Kind, ResolveError, looks_like_id, lookup_nodes, resolve

from twingate_mcp.client import ReadOnlyClient, client_from_env

DEFAULT_LIMIT = 100
MAX_LIMIT = 1000

INSTRUCTIONS = """\
Read-only access to one Twingate tenant's configuration: Remote Networks, Connectors, Resources, Groups, Users,
Devices, Security Policies, Service Accounts, DNS filtering profiles and Gateways. Nothing here can change the tenant.

Tips:
- Tools that take an object accept its ID or its exact name (users: ID or email).
- List tools return {total, returned, truncated, items}. When truncated is true, narrow the filters rather than
  raising the limit.
- who_can_access and user_access answer access questions in one call; prefer them over chaining list/get calls.
- Large tenants take a while: every list reads the whole collection from the API.
"""

mcp = MCPServer("twingate", instructions=INSTRUCTIONS, version=version("twingate-mcp"))


def tool() -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Register a tool, marked read-only so clients can call it without asking each time.

    The SDK hides an exception's text from the model unless it is a ToolError, so the failures a user can act on
    (bad API key, unknown name, API or network errors) are re-raised as ToolError with their message.
    """

    def register(fn: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            try:
                return fn(*args, **kwargs)
            except (TwingateError, PaginationError, ValueError) as exc:
                raise ToolError(str(exc)) from exc
            except requests.RequestException as exc:
                raise ToolError(f"Could not reach the Twingate API: {exc}") from exc

        annotations = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
        mcp.tool(description=_describe(fn), annotations=annotations)(wrapper)
        registered = mcp._tool_manager.get_tool(fn.__name__)
        registered.parameters = _portable_schema(registered.parameters)
        return fn

    return register


# Advice that INSTRUCTIONS gives once. Not every MCP client passes server instructions to its model, but they all pass
# tool descriptions, so the advice that matters for a tool is repeated in its description.
_LIST_HINT = (
    " Returns {total, returned, truncated, items}. If truncated is true, narrow the filters rather than raising the"
    " limit. Reads the whole collection from the API, so it is slow on large tenants."
)
_ACCESS_HINT = " For access questions, who_can_access and user_access answer in one call."
_ACCESS_HINT_TOOLS = {"get_resource", "get_group", "get_user", "list_users", "list_groups", "list_resources"}


def _describe(fn: Callable[..., Any]) -> str:
    text = " ".join((fn.__doc__ or "").split())
    if fn.__name__.startswith("list_"):
        text += _LIST_HINT
    if fn.__name__ in _ACCESS_HINT_TOOLS:
        text += _ACCESS_HINT
    return text


def _portable_schema(schema: Any) -> Any:
    """Simplify a tool's input schema to the JSON Schema subset every major model API accepts.

    Pydantic writes an optional argument as anyOf [<type>, null] with default null, plus a title for every field.
    Function-calling APIs and MCP clients differ in how much of JSON Schema they accept (some clients rewrite or
    reject anyOf and null types), so the server sends plain types. An argument left out of the call still defaults
    to None, so the plain type, not required, means the same thing.
    """
    if isinstance(schema, list):
        return [_portable_schema(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    out = {k: _portable_schema(v) for k, v in schema.items() if k != "title"}
    any_of = out.get("anyOf")
    if isinstance(any_of, list):
        non_null = [s for s in any_of if s != {"type": "null"}]
        if len(non_null) == 1 and len(non_null) < len(any_of):
            del out["anyOf"]
            out = {**non_null[0], **out}
            if out.get("default", ...) is None:
                del out["default"]
    if isinstance(out.get("properties"), dict):
        out["properties"] = {name: _portable_schema(prop) for name, prop in schema["properties"].items()}
    return out


_client: ReadOnlyClient | None = None


def client() -> ReadOnlyClient:
    global _client
    if _client is None:
        _client = client_from_env()
    return _client


# ----------------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------------


def _all_nodes(query: str, data_key: str, extra_vars: dict[str, Any] | None = None) -> list[dict]:
    pages = client().paginate(query, lambda cursor: {"cursor": cursor, **(extra_vars or {})}, data_key)
    return [edge["node"] for page in pages for edge in page if edge.get("node")]


def _one(query: str, data_key: str, item_id: str, var: str = "itemID") -> dict:
    node = client().execute(query, {var: item_id})["data"][data_key]
    if node is None:
        raise ValueError(f"No {data_key} with ID {item_id}.")
    return node


def _complete(nodes: list[dict], parent: str, continuations: dict[str, str]) -> list[str]:
    """Follow nested lists past the API's 50-item page, in place. Returns problems worth surfacing."""
    return complete_nested_lists(client(), nodes, NestedLists(parent, continuations))


def _edges(connection: dict | None) -> list[dict]:
    return [edge["node"] for edge in (connection or {}).get("edges", []) if edge.get("node")]


def _count(connection: dict | None) -> int:
    """Size of a nested list: the API's totalCount when present, else what was read."""
    connection = connection or {}
    return connection.get("totalCount", len(connection.get("edges", [])))


def _page(items: list[Any], limit: int, **extra: Any) -> dict[str, Any]:
    limit = max(1, min(limit, MAX_LIMIT))
    return {"total": len(items), "returned": min(len(items), limit), "truncated": len(items) > limit, "items": items[:limit], **extra}


def _matches(value: str | None, needle: str | None) -> bool:
    return not needle or needle.lower() in (value or "").lower()


def _resolve(kind: Kind, value: str) -> str:
    try:
        return resolve(client(), kind, [value])[0]
    except ResolveError as exc:
        raise ValueError(str(exc)) from None


def _id_type(item_id: str) -> str:
    """The object type a Twingate ID encodes (base64 of "<Type>:<id>"), for labelling only."""
    try:
        return base64.b64decode(item_id, validate=True).decode("ascii").split(":", 1)[0]
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return "Unknown"


def _with_warnings(result: dict[str, Any], problems: list[str]) -> dict[str, Any]:
    if problems:
        result["warnings"] = problems[:10]
    return result


# ----------------------------------------------------------------------------
# Remote Networks and Connectors
# ----------------------------------------------------------------------------


@tool()
def list_remote_networks(name_contains: str | None = None, limit: int = DEFAULT_LIMIT) -> dict[str, Any]:
    """List Remote Networks with how many Connectors and Resources each has."""
    items = [
        {
            "id": n["id"],
            "name": n["name"],
            "is_active": n["isActive"],
            "connector_count": _count(n.get("connectors")),
            "resource_count": _count(n.get("resources")),
            "created_at": n["createdAt"],
        }
        for n in _all_nodes(network_q.LIST_NETWORKS, "remoteNetworks")
        if _matches(n["name"], name_contains)
    ]
    return _page(items, limit)


@tool()
def get_remote_network(remote_network: str) -> dict[str, Any]:
    """One Remote Network (ID or exact name) with every Connector and Resource in it."""
    node = _one(network_q.SHOW_NETWORK, "remoteNetwork", _resolve(NETWORK, remote_network))
    problems = _complete([node], "remoteNetwork", network_q.NETWORK_CONTINUATIONS)
    return _with_warnings(
        {
            "id": node["id"],
            "name": node["name"],
            "is_active": node["isActive"],
            "created_at": node["createdAt"],
            "updated_at": node["updatedAt"],
            "connectors": _edges(node.get("connectors")),
            "resources": _edges(node.get("resources")),
        },
        problems,
    )


def _connector(c: dict) -> dict[str, Any]:
    return {
        "id": c["id"],
        "name": c["name"],
        "state": c["state"],
        "remote_network": (c.get("remoteNetwork") or {}).get("name"),
        "version": c.get("version"),
        "hostname": c.get("hostname"),
        "public_ip": c.get("publicIP"),
        "private_ips": c.get("privateIPs"),
        "last_heartbeat_at": c.get("lastHeartbeatAt"),
        "status_notifications": c.get("hasStatusNotificationsEnabled"),
    }


@tool()
def list_connectors(
    remote_network: str | None = None,
    state: str | None = None,
    name_contains: str | None = None,
    limit: int = DEFAULT_LIMIT,
) -> dict[str, Any]:
    """List Connectors. Filter by Remote Network name (substring), state (ALIVE, DEAD_NO_HEARTBEAT,
    DEAD_HEARTBEAT_TOO_OLD, DEAD_NO_RELAYS) or Connector name."""
    items = [
        _connector(c)
        for c in _all_nodes(connector_q.LIST_CONNECTORS, "connectors")
        if _matches((c.get("remoteNetwork") or {}).get("name"), remote_network)
        and (not state or c["state"] == state.upper())
        and _matches(c["name"], name_contains)
    ]
    return _page(items, limit)


@tool()
def connector_health_summary() -> dict[str, Any]:
    """Connector health across the tenant: counts by state, Connectors that are not ALIVE, Remote Networks with no
    live Connector (an outage for their Resources), Remote Networks with a single point of failure, and versions."""
    connectors = _all_nodes(connector_q.LIST_CONNECTORS, "connectors")
    by_state: dict[str, int] = {}
    versions: dict[str, int] = {}
    alive_per_network: dict[str, int] = {}
    total_per_network: dict[str, int] = {}
    for c in connectors:
        by_state[c["state"]] = by_state.get(c["state"], 0) + 1
        versions[c.get("version") or "unknown"] = versions.get(c.get("version") or "unknown", 0) + 1
        network = (c.get("remoteNetwork") or {}).get("name") or "unknown"
        total_per_network[network] = total_per_network.get(network, 0) + 1
        alive_per_network[network] = alive_per_network.get(network, 0) + (c["state"] == "ALIVE")
    networks = _all_nodes(network_q.LIST_NETWORKS, "remoteNetworks")
    return {
        "connector_count": len(connectors),
        "by_state": by_state,
        "not_alive": [_connector(c) for c in connectors if c["state"] != "ALIVE"],
        "networks_with_no_live_connector": sorted(
            n["name"] for n in networks if n["isActive"] and alive_per_network.get(n["name"], 0) == 0
        ),
        "networks_with_one_connector": sorted(name for name, total in total_per_network.items() if total == 1),
        "versions": dict(sorted(versions.items(), key=lambda kv: -kv[1])),
    }


# ----------------------------------------------------------------------------
# Resources
# ----------------------------------------------------------------------------


def _protocols(p: dict | None) -> str:
    if not p:
        return "unknown"

    def side(name: str, rule: dict | None) -> str:
        if not rule:
            return f"{name} ?"
        if rule["policy"] != "RESTRICTED":
            return f"{name} {rule['policy']}"
        ports = ", ".join(str(r["start"]) if r["start"] == r["end"] else f"{r['start']}-{r['end']}" for r in rule["ports"])
        return f"{name} {ports or 'none'}"

    return "; ".join([side("TCP", p.get("tcp")), side("UDP", p.get("udp")), f"ICMP {'allowed' if p.get('allowIcmp') else 'blocked'}"])


def _resource_summary(r: dict) -> dict[str, Any]:
    return {
        "id": r["id"],
        "name": r["name"],
        "type": r.get("__typename"),
        "address": (r.get("address") or {}).get("value"),
        "alias": r.get("alias"),
        "remote_network": (r.get("remoteNetwork") or {}).get("name"),
        "is_active": r.get("isActive"),
        "is_visible": r.get("isVisible"),
        "security_policy": (r.get("securityPolicy") or {}).get("name"),
        "routing_mode": r.get("routingMode"),
        "access_mode": (r.get("accessPolicy") or {}).get("mode"),
        "approval_mode": r.get("approvalMode"),
        "gateway": (r.get("gateway") or {}).get("address"),
        "ports": _protocols(r.get("protocols")),
        "access_count": _count(r.get("access")),
        "tags": {t["key"]: t["value"] for t in r.get("tags") or []},
    }


# tgcli's `resource show` leaves out the Resource's own Security Policy, alias and tags; the tools need them.
SHOW_RESOURCE = resource_q.SHOW_RESOURCE.replace(
    "    isActive\n", "    isActive\n    alias\n    securityPolicy { id name }\n    tags { key value }\n", 1
)


def _resource_id(resource: str) -> str:
    if looks_like_id(resource):
        return resource
    found = lookup_nodes(client(), "resources", "name", [resource])
    if not found:
        raise ValueError(f"No Resource named '{resource}' (exact, case-sensitive). Use list_resources to search.")
    if len(found) > 1:
        ids = ", ".join(f"{n['id']}" for n in found)
        raise ValueError(f"'{resource}' matches {len(found)} Resources ({ids}); pass the ID of the one you mean.")
    return found[0]["id"]


def _access(resource: dict) -> list[dict[str, Any]]:
    """A Resource's grants, each to a Group or a Service Account, with any per-grant policy and expiry."""
    grants = []
    for edge in (resource.get("access") or {}).get("edges", []):
        node = edge.get("node") or {}
        if not node:
            continue
        grants.append(
            {
                "id": node["id"],
                "name": node.get("name"),
                "kind": "service_account" if _id_type(node["id"]) == "ServiceAccount" else "group",
                "security_policy": (edge.get("securityPolicy") or {}).get("name"),
                "expires_at": edge.get("expiresAt"),
            }
        )
    return grants


@tool()
def list_resources(
    name_contains: str | None = None,
    address_contains: str | None = None,
    remote_network: str | None = None,
    resource_type: Literal["NetworkResource", "SSHResource", "WebAppResource", "KubernetesResource"] | None = None,
    routing_mode: str | None = None,
    limit: int = DEFAULT_LIMIT,
) -> dict[str, Any]:
    """List Resources with address, ports, Remote Network, Security Policy, routing mode, access and approval mode,
    Gateway, and how many Groups/Service Accounts can access each. Name, address and network filters are
    case-insensitive substrings; routing_mode is exact (e.g. BYPASS_TWINGATE finds Resources whose traffic skips
    Twingate). Use get_resource or who_can_access for the grants."""
    items = [
        _resource_summary(r)
        for r in _all_nodes(resource_q.LIST_RESOURCES, "resources")
        if _matches(r["name"], name_contains)
        and _matches((r.get("address") or {}).get("value"), address_contains)
        and _matches((r.get("remoteNetwork") or {}).get("name"), remote_network)
        and (not resource_type or r.get("__typename") == resource_type)
        and (not routing_mode or r.get("routingMode") == routing_mode.upper())
    ]
    return _page(items, limit)


@tool()
def get_resource(resource: str) -> dict[str, Any]:
    """One Resource (ID or exact name) in full: address, ports, Security Policy, access mode and approvals, Gateway
    (for SSH/web/Kubernetes Resources), and every Group and Service Account granted access."""
    node = _one(SHOW_RESOURCE, "resource", _resource_id(resource))
    problems = _complete([node], "resource", resource_q.RESOURCE_SHOW_CONTINUATIONS)
    detail = _resource_summary(node)
    detail.pop("access_count")
    detail.update(
        {
            "created_at": node.get("createdAt"),
            "updated_at": node.get("updatedAt"),
            "routing_mode": node.get("routingMode"),
            "access_policy": node.get("accessPolicy"),
            "approval_mode": node.get("approvalMode"),
            "approver_groups": [g["name"] for g in _edges(node.get("approverGroups"))],
            "gateway": node.get("gateway"),
            "upstream": node.get("upstream"),
            "downstream": node.get("downstream"),
            "cluster_ref": node.get("clusterRef"),
            "browser_shortcut": node.get("isBrowserShortcutEnabled"),
            "access": _access(node),
        }
    )
    return _with_warnings({k: v for k, v in detail.items() if v is not None}, problems)


# ----------------------------------------------------------------------------
# Groups, Users and access questions
# ----------------------------------------------------------------------------


@tool()
def list_groups(
    name_contains: str | None = None,
    group_type: Literal["MANUAL", "SYNCED", "SYSTEM"] | None = None,
    limit: int = DEFAULT_LIMIT,
) -> dict[str, Any]:
    """List Groups with their type (MANUAL, SYNCED from an IdP, SYSTEM such as Everyone) and member/Resource counts."""
    items = [
        {
            "id": g["id"],
            "name": g["name"],
            "type": g["type"],
            "is_active": g["isActive"],
            "user_count": _count(g.get("users")),
            "resource_count": _count(g.get("resources")),
        }
        for g in _all_nodes(group_q.LIST_GROUPS, "groups")
        if _matches(g["name"], name_contains) and (not group_type or g["type"] == group_type)
    ]
    return _page(items, limit)


def _group(group_id: str, fields: dict[str, str]) -> tuple[dict, list[str]]:
    node = _one(group_q.SHOW_GROUP, "group", group_id)
    return node, _complete([node], "group", fields)


@tool()
def get_group(group: str) -> dict[str, Any]:
    """One Group (ID or exact name) with every member and every Resource it grants."""
    node, problems = _group(_resolve(GROUP, group), group_q.GROUP_CONTINUATIONS)
    return _with_warnings(
        {
            "id": node["id"],
            "name": node["name"],
            "type": node["type"],
            "is_active": node["isActive"],
            "users": _edges(node.get("users")),
            "resources": [
                {"id": r["id"], "name": r["name"], "address": (r.get("address") or {}).get("value"), "is_active": r.get("isActive")}
                for r in _edges(node.get("resources"))
            ],
        },
        problems,
    )


def _user_summary(u: dict) -> dict[str, Any]:
    return {
        "id": u["id"],
        "email": u["email"],
        "name": " ".join(p for p in (u.get("firstName"), u.get("lastName")) if p),
        "role": u["role"],
        "state": u["state"],
        "group_count": _count(u.get("groups")),
        "created_at": u.get("createdAt"),
    }


@tool()
def list_users(
    search: str | None = None,
    role: Literal["ADMIN", "DEVOPS", "SUPPORT", "MEMBER"] | None = None,
    state: Literal["ACTIVE", "DISABLED", "PENDING"] | None = None,
    limit: int = DEFAULT_LIMIT,
) -> dict[str, Any]:
    """List Users. `search` matches email or name (case-insensitive substring)."""
    items = [
        _user_summary(u)
        for u in _all_nodes(user_q.LIST_USERS, "users")
        if (_matches(u["email"], search) or _matches(f"{u.get('firstName')} {u.get('lastName')}", search))
        and (not role or u["role"] == role)
        and (not state or u["state"] == state)
    ]
    return _page(items, limit)


def _user_id(user: str) -> str:
    if looks_like_id(user):
        return user
    wanted = user.strip().lower()
    for u in _all_nodes(user_q.LIST_USERS, "users"):
        if u["email"].lower() == wanted:
            return u["id"]
    raise ValueError(f"No User with email '{user}'. Use list_users to search.")


@tool()
def get_user(user: str) -> dict[str, Any]:
    """One User (ID or email) with every Group they belong to."""
    node = _one(user_q.SHOW_USER, "user", _user_id(user))
    problems = _complete([node], "user", user_q.USER_SHOW_CONTINUATIONS)
    detail = _user_summary(node)
    detail.pop("group_count")
    detail["updated_at"] = node.get("updatedAt")
    detail["groups"] = _edges(node.get("groups"))
    return _with_warnings(detail, problems)


@tool()
def who_can_access(resource: str) -> dict[str, Any]:
    """Everyone who can reach a Resource (ID or exact name): each grant (Group or Service Account, with its Security
    Policy and expiry) and the de-duplicated Users who get access through those Groups."""
    node = _one(SHOW_RESOURCE, "resource", _resource_id(resource))
    problems = _complete([node], "resource", resource_q.RESOURCE_SHOW_CONTINUATIONS)
    grants = _access(node)
    users: dict[str, dict[str, Any]] = {}
    for grant in grants:
        if grant["kind"] != "group":
            continue
        group, group_problems = _group(grant["id"], group_q.GROUP_USERS_CONTINUATIONS)
        problems += group_problems
        grant["group_is_active"] = group["isActive"]
        grant["user_count"] = len(_edges(group.get("users")))
        for u in _edges(group.get("users")):
            entry = users.setdefault(u["id"], {**u, "via_groups": []})
            entry["via_groups"].append(group["name"])
    notes = []
    if not node.get("isActive"):
        notes.append("This Resource is disabled, so nobody can currently reach it.")
    if node.get("routingMode") == "BYPASS_TWINGATE":
        notes.append("This Resource bypasses Twingate: its traffic goes straight to the internet, not through a Connector.")
    if any(g["kind"] == "group" and not g.get("group_is_active", True) for g in grants):
        notes.append("Some granting Groups are inactive; their members are listed but do not get access through them.")
    result = {
        "resource": {"id": node["id"], "name": node["name"], "address": (node.get("address") or {}).get("value"), "is_active": node.get("isActive")},
        "default_security_policy": (node.get("securityPolicy") or {}).get("name"),
        "grants": grants,
        "user_count": len(users),
        "users": sorted(users.values(), key=lambda u: u.get("email") or ""),
        "notes": notes,
    }
    return _with_warnings(result, problems)


@tool()
def user_access(user: str) -> dict[str, Any]:
    """Every Resource a User (ID or email) can reach through their Group memberships, and which Groups grant each."""
    node = _one(user_q.SHOW_USER, "user", _user_id(user))
    problems = _complete([node], "user", user_q.USER_SHOW_CONTINUATIONS)
    resources: dict[str, dict[str, Any]] = {}
    groups = []
    for g in _edges(node.get("groups")):
        group, group_problems = _group(g["id"], {"resources": group_q.GROUP_CONTINUATIONS["resources"]})
        problems += group_problems
        groups.append({"id": group["id"], "name": group["name"], "type": group["type"], "is_active": group["isActive"]})
        if not group["isActive"]:
            continue
        for r in _edges(group.get("resources")):
            entry = resources.setdefault(
                r["id"],
                {"id": r["id"], "name": r["name"], "address": (r.get("address") or {}).get("value"), "is_active": r.get("isActive"), "via_groups": []},
            )
            entry["via_groups"].append(group["name"])
    result = {
        "user": {"id": node["id"], "email": node["email"], "role": node["role"], "state": node["state"]},
        "groups": groups,
        "resource_count": len(resources),
        "resources": sorted(resources.values(), key=lambda r: r["name"]),
        "notes": ["Per-grant Security Policies are not shown here; use get_resource for one Resource's grants."]
        + (["This User is not ACTIVE, so they cannot currently connect."] if node["state"] != "ACTIVE" else []),
    }
    return _with_warnings(result, problems)


# ----------------------------------------------------------------------------
# Devices
# ----------------------------------------------------------------------------


def _device(d: dict) -> dict[str, Any]:
    user = d.get("user") or {}
    return {
        "id": d["id"],
        "name": d.get("name"),
        "user_email": user.get("email"),
        "os": " ".join(p for p in (d.get("osName"), d.get("osVersion")) if p),
        "device_type": d.get("deviceType"),
        "is_trusted": d.get("isTrusted"),
        "active_state": d.get("activeState"),
        "client_version": d.get("clientVersion"),
        "serial_number": d.get("serialNumber"),
        "hostname": d.get("hostname"),
        "last_connected_at": d.get("lastConnectedAt"),
        "last_failed_login_at": d.get("lastFailedLoginAt"),
    }


@tool()
def list_devices(
    user_email: str | None = None,
    is_trusted: bool | None = None,
    active_state: Literal["ACTIVE", "ARCHIVED", "BLOCKED"] | None = None,
    os_name: str | None = None,
    serial_number: str | None = None,
    limit: int = DEFAULT_LIMIT,
) -> dict[str, Any]:
    """List Devices. Trust, state and serial number are filtered by the API; user_email and os_name are
    case-insensitive substrings."""
    flt: dict[str, Any] = {}
    if is_trusted is not None:
        flt["isTrusted"] = {"eq": is_trusted}
    if active_state:
        flt["activeState"] = {"in": [active_state]}
    if serial_number:
        flt["serialNumber"] = {"eq": serial_number}
    items = [
        _device(d)
        for d in _all_nodes(device_q.LIST_DEVICES, "devices", {"filter": flt or None})
        if _matches((d.get("user") or {}).get("email"), user_email) and _matches(d.get("osName"), os_name)
    ]
    return _page(items, limit)


@tool()
def get_device(device_id: str, include_posture: bool = True) -> dict[str, Any]:
    """One Device by ID, with its posture checks (disk encryption, firewall, screen lock, OS version, antivirus and
    EDR/MDM integrations) unless include_posture is false."""
    node = _one(device_q.SHOW_DEVICE, "device", device_id, var="deviceID")
    detail = _device(node)
    detail.update({"manufacturer": node.get("manufacturerName"), "hardware_model": node.get("hardwareModel"),
                   "internet_security": node.get("internetSecurityConfiguration")})
    if include_posture:
        posture = client().execute(device_q.POSTURE_DEVICE, {"deviceID": device_id})["data"]["devicePosture"] or {}
        detail["posture"] = {k: v for k, v in posture.items() if v is not None}
    return {k: v for k, v in detail.items() if v is not None}


# ----------------------------------------------------------------------------
# Policies, Service Accounts, DNS filtering, Gateways
# ----------------------------------------------------------------------------


@tool()
def list_security_policies() -> dict[str, Any]:
    """List Security Policies (the tenant default and any Resource policies)."""
    items = [
        {"id": p["id"], "name": p["name"], "type": p["policyType"], "updated_at": p["updatedAt"]}
        for p in _all_nodes(policy_q.LIST_POLICIES, "securityPolicies")
    ]
    return _page(items, MAX_LIMIT)


@tool()
def get_security_policy(policy: str) -> dict[str, Any]:
    """One Security Policy (ID or exact name) and the Groups it is applied to."""
    node = _one(policy_q.SHOW_POLICY, "securityPolicy", _resolve(POLICY, policy))
    problems = _complete([node], "securityPolicy", policy_q.POLICY_CONTINUATIONS)
    return _with_warnings(
        {
            "id": node["id"],
            "name": node["name"],
            "type": node["policyType"],
            "created_at": node["createdAt"],
            "updated_at": node["updatedAt"],
            "groups": _edges(node.get("groups")),
        },
        problems,
    )


def _service_accounts() -> tuple[list[dict], list[str]]:
    edges, _, _ = fetch_connection(client(), key_q.LIST_KEYS, {}, ["serviceAccounts"])
    nodes = [edge["node"] for edge in edges if edge.get("node")]
    return nodes, _complete(nodes, "serviceAccount", key_q.KEYS_CONTINUATIONS)


@tool()
def list_service_accounts(name_contains: str | None = None, limit: int = DEFAULT_LIMIT) -> dict[str, Any]:
    """List Service Accounts and their keys (name, status, created, expiry, revoked). Key secrets are never returned."""
    nodes, problems = _service_accounts()
    items = [
        {"id": a["id"], "name": a["name"], "keys": _edges(a.get("keys"))}
        for a in nodes
        if _matches(a["name"], name_contains)
    ]
    return _with_warnings(_page(items, limit), problems)


@tool()
def list_expiring_keys(within_days: int = 30, include_expired: bool = False) -> dict[str, Any]:
    """Service Account keys that are still active and expire within `within_days` days (keys with no expiry are
    skipped). With include_expired, keys whose expiry has already passed are included too."""
    now = datetime.now(timezone.utc)
    horizon = now + timedelta(days=within_days)
    nodes, problems = _service_accounts()
    items = []
    for account in nodes:
        for key in _edges(account.get("keys")):
            if key.get("revokedAt") or not key.get("expiresAt"):
                continue
            expires = datetime.fromisoformat(key["expiresAt"].replace("Z", "+00:00"))
            if expires <= horizon and (include_expired or expires > now):
                items.append(
                    {
                        "service_account": account["name"],
                        "key_id": key["id"],
                        "key_name": key["name"],
                        "status": key["status"],
                        "expires_at": key["expiresAt"],
                        "days_left": (expires - now).days,
                    }
                )
    items.sort(key=lambda k: k["expires_at"])
    return _with_warnings(_page(items, MAX_LIMIT), problems)


@tool()
def list_dns_filtering_profiles() -> dict[str, Any]:
    """List DNS filtering (Internet Security) profiles in priority order."""
    profiles = client().execute(dns_q.LIST_DNS_PROFILES)["data"]["dnsFilteringProfiles"] or []
    return _page(sorted(profiles, key=lambda p: p.get("priority") or 0), MAX_LIMIT)


@tool()
def get_dns_filtering_profile(profile: str) -> dict[str, Any]:
    """One DNS filtering profile (ID or exact name): fallback method, allowed/denied domains and assigned Groups."""
    profile_id = profile
    if not looks_like_id(profile):
        profiles = client().execute(dns_q.LIST_DNS_PROFILES)["data"]["dnsFilteringProfiles"] or []
        matches = [p["id"] for p in profiles if p["name"] == profile]
        if len(matches) != 1:
            raise ValueError(f"'{profile}' matches {len(matches)} DNS filtering profiles; pass the ID instead.")
        profile_id = matches[0]
    node = _one(dns_q.SHOW_DNS_PROFILE, "dnsFilteringProfile", profile_id)
    problems = _complete([node], "dnsFilteringProfile", dns_q.DNS_PROFILE_CONTINUATIONS)
    node["groups"] = _edges(node.get("groups"))
    return _with_warnings(node, problems)


@tool()
def list_gateways() -> dict[str, Any]:
    """List Gateways (Identity Firewall / privileged access) with their Remote Network and Certificate Authorities."""
    return _page(_all_nodes(gateway_q.LIST_GATEWAYS, "gateways"), MAX_LIMIT)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
