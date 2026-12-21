# Copyright (c) Twingate Inc. and others
# SPDX-License-Identifier: Apache-2.0

"""Call every tool against a real tenant and print one line per call. Read-only, like the server.

    TGCLI_SESSION=<test tenant session> .venv/bin/python scripts/live_check.py

Run it before each release. Output shows counts and timings, not tenant data, so it is safe to paste into a PR.
"""

from __future__ import annotations

import json
import sys
import time

from twingate_mcp import server as s

failures = 0


def run(name, fn, *args, **kwargs):
    global failures
    started = time.time()
    try:
        result = fn(*args, **kwargs)
    except Exception as exc:  # noqa: BLE001 - report every failure, keep going
        failures += 1
        print(f"FAIL {name}: {type(exc).__name__}: {exc}"[:300])
        return None
    shape = {k: (f"[{len(v)}]" if isinstance(v, list) else v) for k, v in result.items() if k in ("total", "truncated", "warnings")}
    print(f"OK   {name} ({time.time() - started:.1f}s) {json.dumps(shape)}")
    return result


def first(result):
    return (result or {}).get("items", [None])[0] if (result or {}).get("items") else None


net = first(run("list_remote_networks", s.list_remote_networks))
if net:
    run("get_remote_network", s.get_remote_network, net["name"])
run("list_connectors", s.list_connectors)
run("connector_health_summary", s.connector_health_summary)

resources = run("list_resources", s.list_resources)
if resources and resources["items"]:
    r = max(resources["items"], key=lambda x: x["access_count"])
    run("get_resource (name)", s.get_resource, r["name"])
    run("get_resource (id)", s.get_resource, r["id"])
    run("who_can_access", s.who_can_access, r["name"])
    for t in sorted({x["type"] for x in resources["items"]}):
        run(f"list_resources type={t}", s.list_resources, resource_type=t)
    run("list_resources routing_mode=BYPASS_TWINGATE", s.list_resources, routing_mode="BYPASS_TWINGATE")

group = first(run("list_groups", s.list_groups))
if group:
    run("get_group", s.get_group, group["name"])
for t in ("MANUAL", "SYNCED", "SYSTEM"):
    run(f"list_groups type={t}", s.list_groups, group_type=t)

user = first(run("list_users", s.list_users))
if user:
    run("get_user (email)", s.get_user, user["email"])
    run("user_access", s.user_access, user["email"])

device = first(run("list_devices", s.list_devices))
if device:
    run("list_devices is_trusted=False", s.list_devices, is_trusted=False)
    run("get_device", s.get_device, device["id"])

policy = first(run("list_security_policies", s.list_security_policies))
if policy:
    run("get_security_policy", s.get_security_policy, policy["name"])
run("list_service_accounts", s.list_service_accounts)
run("list_expiring_keys", s.list_expiring_keys, 365, True)
profile = first(run("list_dns_filtering_profiles", s.list_dns_filtering_profiles))
if profile:
    run("get_dns_filtering_profile", s.get_dns_filtering_profile, profile["name"])
run("list_gateways", s.list_gateways)

print(f"\n{failures} failure(s)")
sys.exit(1 if failures else 0)
