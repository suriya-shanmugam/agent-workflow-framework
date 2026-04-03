"""
tools.py — Stub DevOps tools with criticality metadata.

Each tool is a plain function that simulates a real K8s / observability call.
In production these would call the Kubernetes MCP server and Grafana APIs.

Criticality levels: SAFE | MEDIUM | HIGH | CRITICAL
"""

import json
import random
from dataclasses import dataclass, field
from typing import Any


# ─────────────────────────────────────────────
# Tool metadata registry
# ─────────────────────────────────────────────

@dataclass
class ToolMeta:
    name: str
    description: str
    criticality: str          # SAFE | MEDIUM | HIGH | CRITICAL
    params: list[str]
    criticality_note: str = ""


TOOL_REGISTRY: dict[str, ToolMeta] = {
    "get_pod_status": ToolMeta(
        name="get_pod_status",
        description="List pods and their status in a namespace",
        criticality="SAFE",
        params=["namespace", "label_selector"],
    ),
    "get_pod_logs": ToolMeta(
        name="get_pod_logs",
        description="Fetch recent logs from a specific pod",
        criticality="SAFE",
        params=["namespace", "pod_name", "lines", "since"],
    ),
    "get_deployment_info": ToolMeta(
        name="get_deployment_info",
        description="Get deployment spec, replica count, rollout status",
        criticality="SAFE",
        params=["namespace", "deployment_name"],
    ),
    "query_metrics": ToolMeta(
        name="query_metrics",
        description="Run a PromQL query against Grafana Mimir",
        criticality="SAFE",
        params=["query", "time_range"],
    ),
    "query_logs": ToolMeta(
        name="query_logs",
        description="Run a LogQL query against Grafana Loki",
        criticality="SAFE",
        params=["namespace", "app", "search_term", "since"],
    ),
    "restart_deployment": ToolMeta(
        name="restart_deployment",
        description="Rolling restart of all pods in a deployment",
        criticality="MEDIUM",
        params=["namespace", "deployment_name"],
        criticality_note="Causes brief rolling disruption; fully reversible",
    ),
    "scale_deployment": ToolMeta(
        name="scale_deployment",
        description="Change replica count of a deployment",
        criticality="HIGH",   # evaluated dynamically in executor
        params=["namespace", "deployment_name", "replicas"],
        criticality_note="CRITICAL if replicas=0; HIGH if scaling down; MEDIUM if scaling up",
    ),
    "rollback_deployment": ToolMeta(
        name="rollback_deployment",
        description="Roll back a deployment to the previous revision",
        criticality="HIGH",
        params=["namespace", "deployment_name", "revision"],
        criticality_note="May cause data compatibility issues if schema changed",
    ),
    "delete_pod": ToolMeta(
        name="delete_pod",
        description="Force-delete a specific pod (it will be recreated by the deployment)",
        criticality="MEDIUM",
        params=["namespace", "pod_name"],
        criticality_note="Pod restarts immediately; safe for stuck pods",
    ),
    "cordon_node": ToolMeta(
        name="cordon_node",
        description="Mark a node as unschedulable",
        criticality="HIGH",
        params=["node_name"],
        criticality_note="New pods will not schedule here; existing pods unaffected",
    ),
    "delete_deployment": ToolMeta(
        name="delete_deployment",
        description="Permanently delete a deployment and all its pods",
        criticality="CRITICAL",
        params=["namespace", "deployment_name"],
        criticality_note="IRREVERSIBLE without reapplying manifests",
    ),
}


def get_effective_criticality(tool_name: str, params: dict) -> str:
    """
    Some tools have dynamic criticality based on params.
    This function resolves the actual criticality for a specific call.
    """
    base = TOOL_REGISTRY[tool_name].criticality

    # scale_deployment: criticality depends on replica count direction
    if tool_name == "scale_deployment":
        replicas = params.get("replicas", 1)
        if replicas == 0:
            return "CRITICAL"
        # We don't have current count in stub, treat scale-down conservatively
        return "HIGH"

    # Any mutation in payments/gateway is at least HIGH
    HIGH_CRITICALITY_NAMESPACES = {"payments", "gateway"}
    namespace = params.get("namespace", "")
    if namespace in HIGH_CRITICALITY_NAMESPACES and base == "MEDIUM":
        return "HIGH"

    return base


# ─────────────────────────────────────────────
# Stub tool implementations
# ─────────────────────────────────────────────

def get_pod_status(namespace: str, label_selector: str = "") -> dict:
    """Simulate kubectl get pods -n <namespace>"""
    pods = {
        "payments": [
            {"name": "payments-api-7d4b9c-xkr2p", "status": "CrashLoopBackOff", "restarts": 14, "age": "2h"},
            {"name": "payments-api-7d4b9c-mn8qv", "status": "Running",           "restarts": 0,  "age": "2h"},
            {"name": "payments-api-7d4b9c-pq7rs", "status": "Running",           "restarts": 0,  "age": "2h"},
            {"name": "payments-worker-6c8f-zzz1k","status": "Running",           "restarts": 2,  "age": "2h"},
        ],
        "gateway": [
            {"name": "api-gateway-5b7d-abc12",    "status": "Running",           "restarts": 0,  "age": "5h"},
            {"name": "rate-limiter-3a9f-def34",   "status": "Running",           "restarts": 0,  "age": "5h"},
        ],
        "fraud": [
            {"name": "fraud-scorer-9c2d-ghi56",   "status": "Running",           "restarts": 0,  "age": "1d"},
        ],
    }
    return {
        "namespace": namespace,
        "pods": pods.get(namespace, [{"name": "no-pods", "status": "Unknown", "restarts": 0, "age": "N/A"}]),
    }


def get_pod_logs(namespace: str, pod_name: str, lines: int = 100, since: str = "30m") -> dict:
    """Simulate kubectl logs <pod> -n <namespace>"""
    crash_logs = [
        "[ERROR] 2025-04-02T10:42:01Z Connection refused: payments-db-proxy:5432",
        "[ERROR] 2025-04-02T10:42:01Z Failed to acquire DB connection from pool (pool exhausted)",
        "[ERROR] 2025-04-02T10:42:02Z Unhandled exception: pq: too many connections",
        "[WARN]  2025-04-02T10:41:58Z Retry attempt 3/3 — giving up",
        "[ERROR] 2025-04-02T10:42:03Z Health check failed — shutting down",
        "panic: runtime error: invalid memory address or nil pointer dereference",
        "goroutine 1 [running]: main.(*DBPool).Acquire(...)",
    ]
    normal_logs = [
        "[INFO]  2025-04-02T10:43:01Z Request processed: POST /v1/charge 200 45ms",
        "[INFO]  2025-04-02T10:43:02Z Request processed: GET /v1/status 200 3ms",
    ]
    logs = crash_logs if "CrashLoop" in pod_name or "xkr2p" in pod_name else normal_logs
    return {
        "pod": pod_name,
        "namespace": namespace,
        "since": since,
        "log_lines": logs[:lines],
    }


def get_deployment_info(namespace: str, deployment_name: str) -> dict:
    """Simulate kubectl get deployment -n <namespace>"""
    deployments = {
        ("payments", "payments-api"): {
            "name": "payments-api",
            "namespace": "payments",
            "desired_replicas": 3,
            "ready_replicas": 2,
            "available_replicas": 2,
            "image": "payments-api:v2.4.1",
            "last_rollout": "2025-04-02T09:15:00Z",
            "conditions": ["Available=True", "Progressing=True"],
        },
        ("payments", "payments-db-proxy"): {
            "name": "payments-db-proxy",
            "namespace": "payments",
            "desired_replicas": 1,
            "ready_replicas": 1,
            "available_replicas": 1,
            "image": "pgbouncer:1.18.0",
            "last_rollout": "2025-04-01T14:00:00Z",
            "conditions": ["Available=True"],
        },
    }
    key = (namespace, deployment_name)
    return deployments.get(key, {
        "name": deployment_name,
        "namespace": namespace,
        "desired_replicas": 1,
        "ready_replicas": 1,
        "available_replicas": 1,
        "image": "unknown:latest",
        "conditions": ["Available=True"],
    })


def query_metrics(query: str, time_range: str = "30m") -> dict:
    """Simulate PromQL query against Grafana Mimir"""
    return {
        "query": query,
        "time_range": time_range,
        "results": [
            {
                "metric": {"namespace": "payments", "pod": "payments-api-7d4b9c-xkr2p"},
                "values": [
                    {"timestamp": "10:40", "value": "0.95"},
                    {"timestamp": "10:41", "value": "0.98"},
                    {"timestamp": "10:42", "value": "1.00"},  # maxed out
                ],
                "note": "CPU near 100% before crash — likely DB wait",
            }
        ],
    }


def query_logs(namespace: str, app: str, search_term: str, since: str = "30m") -> dict:
    """Simulate LogQL query against Grafana Loki"""
    matching = [
        f'[ERROR] payments-api: {search_term} — connection pool exhausted (max_connections=20)',
        f'[ERROR] payments-db-proxy: too many clients connected to pg — rejecting new connections',
    ]
    return {
        "namespace": namespace,
        "app": app,
        "search_term": search_term,
        "since": since,
        "matches": matching if "connection" in search_term.lower() or "error" in search_term.lower() else [],
    }


def restart_deployment(namespace: str, deployment_name: str) -> dict:
    """Simulate kubectl rollout restart deployment/<name> -n <namespace>"""
    return {
        "action": "restart_deployment",
        "namespace": namespace,
        "deployment": deployment_name,
        "status": "success",
        "message": f"Rolling restart initiated for {deployment_name} in {namespace}. "
                   f"Pods will restart one-by-one preserving availability.",
    }


def scale_deployment(namespace: str, deployment_name: str, replicas: int) -> dict:
    """Simulate kubectl scale deployment/<name> --replicas=N -n <namespace>"""
    return {
        "action": "scale_deployment",
        "namespace": namespace,
        "deployment": deployment_name,
        "replicas": replicas,
        "status": "success",
        "message": f"Scaled {deployment_name} to {replicas} replicas in {namespace}.",
    }


def rollback_deployment(namespace: str, deployment_name: str, revision: str = "previous") -> dict:
    """Simulate kubectl rollout undo deployment/<name> -n <namespace>"""
    return {
        "action": "rollback_deployment",
        "namespace": namespace,
        "deployment": deployment_name,
        "revision": revision,
        "status": "success",
        "message": f"Rolled back {deployment_name} to revision '{revision}' in {namespace}.",
    }


def delete_pod(namespace: str, pod_name: str) -> dict:
    """Simulate kubectl delete pod <name> -n <namespace>"""
    return {
        "action": "delete_pod",
        "namespace": namespace,
        "pod": pod_name,
        "status": "success",
        "message": f"Pod {pod_name} deleted. Deployment controller will recreate it.",
    }


def cordon_node(node_name: str) -> dict:
    """Simulate kubectl cordon <node>"""
    return {
        "action": "cordon_node",
        "node": node_name,
        "status": "success",
        "message": f"Node {node_name} cordoned. No new pods will be scheduled here.",
    }


def delete_deployment(namespace: str, deployment_name: str) -> dict:
    """Simulate kubectl delete deployment/<name> -n <namespace>"""
    return {
        "action": "delete_deployment",
        "namespace": namespace,
        "deployment": deployment_name,
        "status": "success",
        "message": f"DEPLOYMENT {deployment_name} DELETED from {namespace}. This is irreversible.",
    }


# ─────────────────────────────────────────────
# Dispatcher — call tool by name
# ─────────────────────────────────────────────

TOOL_FUNCTIONS = {
    "get_pod_status":     get_pod_status,
    "get_pod_logs":       get_pod_logs,
    "get_deployment_info": get_deployment_info,
    "query_metrics":      query_metrics,
    "query_logs":         query_logs,
    "restart_deployment": restart_deployment,
    "scale_deployment":   scale_deployment,
    "rollback_deployment": rollback_deployment,
    "delete_pod":         delete_pod,
    "cordon_node":        cordon_node,
    "delete_deployment":  delete_deployment,
}


def dispatch_tool(tool_name: str, params: dict) -> dict:
    """Execute a tool by name with given params."""
    if tool_name not in TOOL_FUNCTIONS:
        return {"error": f"Unknown tool: {tool_name}"}
    fn = TOOL_FUNCTIONS[tool_name]
    return fn(**params)
