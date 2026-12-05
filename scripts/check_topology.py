"""Reject accidental public ports and shared application networks."""

import json
import sys

NETWORKS = {
    "payment-api": {"payment_data", "payment_monitor"},
    "payment-db": {"payment_data"},
    "payment-migrate": {"payment_data"},
    "payment-provider": {"payment_data"},
    "payment-worker": {"payment_data"},
    "ai-api": {"ai_data", "ai_monitor"},
    "ai-db": {"ai_data"},
    "ai-initialize": {"ai_data"},
    "ai-migrate": {"ai_data"},
    "ai-redis": {"ai_data"},
    "dashboard": {"payment_monitor", "ai_monitor", "dashboard_ingress"},
}


def verify(config):
    if set(config["services"]) != set(NETWORKS):
        raise ValueError("Unexpected topology services")
    for name, service in config["services"].items():
        if service.get("network_mode") or set(service["networks"]) != NETWORKS[name]:
            raise ValueError(f"{name} has unexpected networks")
        ports = service.get("ports", [])
        if name == "dashboard":
            if len(ports) != 1 or ports[0].get("host_ip") != "127.0.0.1":
                raise ValueError("Dashboard must have exactly one loopback-published port")
        elif ports:
            raise ValueError(f"{name} must not publish host ports")
    for service in ("payment", "ai"):
        for role in ("data", "monitor"):
            if not config["networks"][f"{service}_{role}"].get("internal"):
                raise ValueError(f"{service} {role} network is not internal")


if __name__ == "__main__":
    verify(json.load(sys.stdin))
    print("Validated separate staging networks and loopback-only dashboard.")
