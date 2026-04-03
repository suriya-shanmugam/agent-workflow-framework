"""
main.py — Entry point. Simulates receiving a Grafana alert and runs the DevOps agent.

Usage:
    export GEMINI_API_KEY=your_key_here
    python main.py

    # or pipe auto-approvals for testing:
    echo -e "a\na\na" | python main.py
"""

import json
import sys
from agent import build_graph, AgentState

# ─────────────────────────────────────────────
# Simulated Grafana alert payload
# (in production this arrives via webhook)
# ─────────────────────────────────────────────

SAMPLE_ALERT = {
    "alertname": "PaymentsAPIHighErrorRate",
    "severity": "critical",
    "namespace": "payments",
    "service": "payments-api",
    "summary": "payments-api error rate > 20% for 5 minutes",
    "description": (
        "The payments-api service is returning HTTP 5xx errors at a rate above 20%. "
        "At least one pod appears to be in CrashLoopBackOff. "
        "This is impacting payment processing."
    ),
    "labels": {
        "team": "platform",
        "environment": "production",
        "runbook": "https://wiki.internal/runbooks/payments-api",
    },
    "fired_at": "2025-04-02T10:43:00Z",
    "grafana_url": "https://grafana.internal/d/payments-overview",
}


# ─────────────────────────────────────────────
# Colours
# ─────────────────────────────────────────────

BOLD  = "\033[1m"
RED   = "\033[91m"
GREEN = "\033[92m"
CYAN  = "\033[96m"
DIM   = "\033[2m"
RESET = "\033[0m"


def print_banner():
    print()
    print(f"{BOLD}{'═' * 70}{RESET}")
    print(f"{BOLD}   DevOps Agent — Kubernetes Incident Resolver{RESET}")
    print(f"{BOLD}   Human-in-the-Loop HITL Prototype{RESET}")
    print(f"{BOLD}{'═' * 70}{RESET}")


def print_alert(alert: dict):
    print(f"\n{RED}{BOLD}🚨 INCOMING ALERT{RESET}")
    print(f"   Name      : {alert['alertname']}")
    print(f"   Severity  : {alert['severity'].upper()}")
    print(f"   Namespace : {alert['namespace']}")
    print(f"   Service   : {alert['service']}")
    print(f"   Summary   : {alert['summary']}")
    print(f"   Fired at  : {alert['fired_at']}")


def print_report(report: str):
    print(f"\n{BOLD}{'═' * 70}{RESET}")
    print(f"{BOLD}  INCIDENT REPORT{RESET}")
    print(f"{BOLD}{'═' * 70}{RESET}")
    print(report)
    print(f"{BOLD}{'═' * 70}{RESET}\n")


# ─────────────────────────────────────────────
# Main
# ─────────────────────────────────────────────

def main():
    print_banner()
    print_alert(SAMPLE_ALERT)

    print(f"\n{DIM}Building LangGraph agent...{RESET}")
    graph = build_graph()

    initial_state: AgentState = {
        "alert": SAMPLE_ALERT,
        "platform_context": "",   # filled by load_context node
        "tasks": [],
        "current_task_index": 0,
        "results": {},
        "diagnostic_summary": "",
        "final_report": "",
    }

    print(f"\n{CYAN}{BOLD}Starting agent...{RESET}\n")

    try:
        final_state = graph.invoke(initial_state)
    except KeyboardInterrupt:
        print(f"\n{RED}Agent interrupted by user.{RESET}")
        sys.exit(1)

    print_report(final_state["final_report"])

    # Print task audit trail
    print(f"{BOLD}Task Audit Trail:{RESET}")
    for task in final_state["tasks"]:
        status_colour = {
            "done":     GREEN,
            "approved": GREEN,
            "rejected": RED,
            "skipped":  DIM,
            "pending":  CYAN,
        }.get(task["status"], RESET)

        icon = {"done": "✓", "rejected": "✗", "skipped": "○"}.get(task["status"], "?")
        print(
            f"  {status_colour}{icon} [{task['criticality']:8}] "
            f"{task['id']}: {task['description']} "
            f"→ {task['status'].upper()}{RESET}"
        )


if __name__ == "__main__":
    main()
