# Platform Context — DevOps Agent Knowledge Base

## Overview
This file is the agent's authoritative reference for the platform environment.
The agent MUST read this before planning any tasks for an incident.

---

## Kubernetes Environment

### Cluster
- **Cluster name**: `prod-k8s-cluster`
- **Cloud provider**: AWS EKS
- **Region**: us-east-1

### Namespaces & Workloads

| Namespace     | Purpose                        | Criticality |
|---------------|--------------------------------|-------------|
| `payments`    | Payment processing services    | HIGH        |
| `gateway`     | API gateway, ingress            | HIGH        |
| `fraud`       | Fraud detection ML services    | MEDIUM      |
| `monitoring`  | Prometheus, Grafana, alerting  | MEDIUM      |
| `staging`     | Pre-prod environment           | LOW         |

### Key Services per Namespace

**payments**
- `payments-api` — core payment API, 3 replicas
- `payments-worker` — async job processor, 2 replicas
- `payments-db-proxy` — PgBouncer connection pooler, 1 replica

**gateway**
- `api-gateway` — Kong gateway, 2 replicas
- `rate-limiter` — Redis-backed rate limiter, 1 replica

**fraud**
- `fraud-scorer` — ML inference service, 2 replicas
- `fraud-rules-engine` — rules evaluator, 1 replica

---

## Observability Stack

### Logs — Grafana Loki
- Query via LogQL
- Default time range: last 30 minutes
- Log levels: ERROR, WARN, INFO, DEBUG

### Metrics — Grafana Mimir / Prometheus
- Query via PromQL
- Key metrics: `container_cpu_usage_seconds_total`, `container_memory_usage_bytes`,
  `http_requests_total`, `http_request_duration_seconds`

### Traces — Grafana Tempo
- Distributed tracing via OpenTelemetry
- Search by `service.name`, `http.status_code`, `error=true`

---

## Available Tools & Criticality Classification

The agent selects tools from this list ONLY. Each tool has a criticality level
that determines whether human approval is required before execution.

### Criticality Levels
| Level      | Meaning                                           | Requires Human Approval |
|------------|---------------------------------------------------|------------------------|
| `SAFE`     | Read-only, zero side effects                      | No — auto-execute      |
| `MEDIUM`   | Bounded mutation, reversible                      | Yes — soft approval    |
| `HIGH`     | Broad impact or slow to reverse                   | Yes — required         |
| `CRITICAL` | Irreversible or potential full-service outage     | Yes — required + reason|

---

### Tool Registry

#### Observation Tools (SAFE)

**`get_pod_status`**
- Description: List pods and their status in a namespace
- Params: `namespace` (required), `label_selector` (optional)
- Criticality: SAFE
- Example use: Check if pods are Running/CrashLoopBackOff/Pending

**`get_pod_logs`**
- Description: Fetch recent logs from a pod
- Params: `namespace`, `pod_name`, `lines` (default 100), `since` (e.g. "30m")
- Criticality: SAFE
- Example use: Find error messages, stack traces

**`get_deployment_info`**
- Description: Get deployment spec, replica count, rollout status
- Params: `namespace`, `deployment_name`
- Criticality: SAFE

**`query_metrics`**
- Description: Run a PromQL query against Grafana Mimir
- Params: `query` (PromQL string), `time_range` (default "30m")
- Criticality: SAFE
- Example use: Check CPU/memory/error rate trends

**`query_logs`**
- Description: Run a LogQL query against Grafana Loki
- Params: `namespace`, `app`, `search_term`, `since` (default "30m")
- Criticality: SAFE

**`describe_node`**
- Description: Get node resource usage and conditions
- Params: `node_name`
- Criticality: SAFE

---

#### Remediation Tools

**`restart_deployment`**
- Description: Rolling restart of all pods in a deployment (kubectl rollout restart)
- Params: `namespace`, `deployment_name`
- Criticality: MEDIUM
- Notes: Causes brief rolling disruption; fully reversible via rollback

**`scale_deployment`**
- Description: Change replica count of a deployment
- Params: `namespace`, `deployment_name`, `replicas` (int)
- Criticality:
  - MEDIUM if scaling up (replicas > current)
  - HIGH if scaling down (replicas < current)
  - CRITICAL if replicas = 0 (full outage)
- Notes: Scaling to 0 in a production namespace is always CRITICAL

**`rollback_deployment`**
- Description: Roll back a deployment to the previous revision
- Params: `namespace`, `deployment_name`, `revision` (optional, default = previous)
- Criticality: HIGH
- Notes: May cause data compatibility issues if schema changed

**`cordon_node`**
- Description: Mark a node as unschedulable (no new pods)
- Params: `node_name`
- Criticality: HIGH
- Notes: Existing pods unaffected; new pods will not schedule here

**`delete_pod`**
- Description: Force-delete a specific pod (it will be recreated by the deployment)
- Params: `namespace`, `pod_name`
- Criticality: MEDIUM
- Notes: Pod will restart; useful for stuck/zombie pods

**`delete_deployment`**
- Description: Permanently delete a deployment and all its pods
- Params: `namespace`, `deployment_name`
- Criticality: CRITICAL
- Notes: IRREVERSIBLE without reapplying manifests. Avoid unless explicitly instructed.

---

## Agent Behavior Rules

1. **Always OBSERVE before REMEDIATE.** Never propose a fix without first gathering logs,
   pod status, and metrics to understand the root cause.

2. **Namespace awareness.** The `payments` and `gateway` namespaces are HIGH criticality.
   Any mutation in these namespaces should be treated as at least HIGH, regardless of tool base level.

3. **Escalate on ambiguity.** If root cause is unclear after observation, summarize findings
   and ask the human for direction rather than guessing at a fix.

4. **Minimum blast radius.** Always prefer the most targeted remediation. Prefer `delete_pod`
   over `restart_deployment`; prefer `restart_deployment` over `rollback_deployment`.

5. **Never delete_deployment in production.** This tool is only appropriate in `staging`.

6. **Timeout handling.** If a human approval times out (no response in 5 minutes),
   do NOT auto-proceed. Mark the task as pending and surface it in the final summary.
