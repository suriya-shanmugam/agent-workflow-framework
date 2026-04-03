# DevOps Agent — Kubernetes Incident Resolver
### Human-in-the-Loop Prototype with LangGraph + Gemini

---

## Architecture

```
Grafana Alert (webhook)
        │
        ▼
┌─────────────────────────────────────────────────────┐
│  LangGraph Agent                                    │
│                                                     │
│  1. load_context   ← platform_context.md            │
│         │                                           │
│  2. plan_tasks     ← Gemini generates task list     │
│         │            Criticality engine overrides   │
│         │                                           │
│  3. execute_loop   (per task)                       │
│       ├── SAFE     → run tool immediately           │
│       ├── MEDIUM   → HITL gate → run or skip        │
│       ├── HIGH     → HITL gate → run or skip        │
│       └── CRITICAL → HITL gate → run or skip        │
│                                                     │
│  4. synthesize     ← Gemini writes incident report  │
└─────────────────────────────────────────────────────┘
```

## File Structure

```
devops-agent/
├── platform_context.md   # Agent's knowledge base — edit this to configure
│                         # namespaces, tool registry, criticality rules
├── tools.py              # Stub tools (replace with real MCP calls)
├── hitl.py               # Human approval handler (CLI; swap for Slack/PD)
├── agent.py              # LangGraph graph + Gemini planner
├── main.py               # Entry point — simulates a Grafana alert
└── requirements.txt
```

## Setup

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Set Gemini API key (get one at aistudio.google.com)
export GEMINI_API_KEY=your_key_here

# 3. Run
python main.py
```

## How HITL works

When the agent proposes a non-SAFE task, it **pauses** and prints:

```
══════════════════════════════════════════════════
  ⚠  HUMAN APPROVAL REQUIRED
  Criticality: HIGH
══════════════════════════════════════════════════

Task ID:    t4
Tool:       restart_deployment
Params:     {"namespace": "payments", "deployment_name": "payments-api"}

Note: Causes brief rolling disruption; fully reversible

Why the agent wants to do this:
  Pod xkr2p is in CrashLoopBackOff due to DB connection exhaustion.
  Restarting will clear zombie connections.

Diagnostic context so far:
  [t1] get_pod_status: 1 pod CrashLoopBackOff, 14 restarts
  [t2] get_pod_logs:   DB pool exhausted errors
  [t3] query_metrics:  CPU at 100% on failing pod

Consequence if rejected:
  The crashing pod will continue to consume connections and restart.

Options:
  [a] Approve — run as-is
  [m] Modify  — change params before running
  [r] Reject  — skip this task

Your decision [a/m/r]:
```

You can:
- **Approve** — runs the tool as-is
- **Modify** — enter modified JSON params (e.g. change replica count) then runs
- **Reject** — skips the task; agent continues with remaining tasks

## Criticality Rules (from platform_context.md)

| Level    | Tools                                          | Auto-run? |
|----------|------------------------------------------------|-----------|
| SAFE     | get_pod_status, get_pod_logs, query_*          | Yes       |
| MEDIUM   | restart_deployment, delete_pod                 | No        |
| HIGH     | scale_deployment↓, rollback_deployment, cordon | No        |
| CRITICAL | scale to 0, delete_deployment                  | No        |

**Key rule:** MEDIUM tools in `payments`/`gateway` namespaces are automatically
elevated to HIGH. The LLM cannot lower criticality below what the rules engine assigns.

## Extending for production

| Component      | Change                                              |
|----------------|-----------------------------------------------------|
| `tools.py`     | Replace stubs with real K8s MCP / kubectl calls     |
| `hitl.py`      | Swap CLI for Slack blocks / PagerDuty webhook       |
| `platform_context.md` | Update namespaces, services, tool registry  |
| `main.py`      | Wire to real Grafana webhook receiver               |
| Model          | Change `gemini-2.5-flash` in `agent.py` to any model|
