"""
hitl.py — Human-in-the-loop approval handler.

Presents the human with a pending task, its criticality, the diagnostic context
gathered so far, and waits for: approve / reject / modify.

Designed as a pluggable interface — swap the CLI implementation for
Slack / PagerDuty / web webhook without changing the agent.
"""

import json
from dataclasses import dataclass
from typing import Optional
from enum import Enum


class ApprovalDecision(str, Enum):
    APPROVE = "approve"
    REJECT  = "reject"
    MODIFY  = "modify"


@dataclass
class ApprovalRequest:
    task_id: str
    tool_name: str
    params: dict
    criticality: str
    criticality_note: str
    reasoning: str           # why the agent wants to do this
    diagnostic_summary: str  # what the agent found so far
    consequence_if_rejected: str


@dataclass
class ApprovalResponse:
    decision: ApprovalDecision
    modified_params: Optional[dict] = None   # only set if decision == MODIFY
    rejection_reason: Optional[str] = None   # only set if decision == REJECT


# ─────────────────────────────────────────────
# ANSI colours for terminal output
# ─────────────────────────────────────────────

RESET  = "\033[0m"
BOLD   = "\033[1m"
RED    = "\033[91m"
YELLOW = "\033[93m"
CYAN   = "\033[96m"
GREEN  = "\033[92m"
DIM    = "\033[2m"


def _criticality_colour(level: str) -> str:
    return {
        "CRITICAL": RED,
        "HIGH":     YELLOW,
        "MEDIUM":   CYAN,
        "SAFE":     GREEN,
    }.get(level, RESET)


# ─────────────────────────────────────────────
# CLI approval interface
# ─────────────────────────────────────────────

def request_approval(req: ApprovalRequest) -> ApprovalResponse:
    """
    Print an approval prompt to the terminal and block until the human responds.
    Returns an ApprovalResponse.
    """
    colour = _criticality_colour(req.criticality)

    print()
    print("=" * 70)
    print(f"{colour}{BOLD}  ⚠  HUMAN APPROVAL REQUIRED{RESET}")
    print(f"{colour}{BOLD}  Criticality: {req.criticality}{RESET}")
    print("=" * 70)

    print(f"\n{BOLD}Task ID:{RESET}    {req.task_id}")
    print(f"{BOLD}Tool:{RESET}       {req.tool_name}")
    print(f"{BOLD}Params:{RESET}     {json.dumps(req.params, indent=2)}")

    if req.criticality_note:
        print(f"\n{YELLOW}{BOLD}Note:{RESET} {req.criticality_note}")

    print(f"\n{BOLD}Why the agent wants to do this:{RESET}")
    print(f"  {req.reasoning}")

    print(f"\n{BOLD}Diagnostic context so far:{RESET}")
    for line in req.diagnostic_summary.strip().split("\n"):
        print(f"  {DIM}{line}{RESET}")

    print(f"\n{BOLD}Consequence if rejected:{RESET}")
    print(f"  {req.consequence_if_rejected}")

    print()
    print(f"{BOLD}Options:{RESET}")
    print(f"  {GREEN}[a]{RESET} Approve — run as-is")
    print(f"  {YELLOW}[m]{RESET} Modify  — change params before running")
    print(f"  {RED}[r]{RESET} Reject  — skip this task")
    print()

    while True:
        try:
            choice = input("Your decision [a/m/r]: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print(f"\n{RED}Input interrupted — rejecting task for safety.{RESET}")
            return ApprovalResponse(
                decision=ApprovalDecision.REJECT,
                rejection_reason="Input interrupted",
            )

        if choice == "a":
            print(f"{GREEN}✓ Approved.{RESET}")
            return ApprovalResponse(decision=ApprovalDecision.APPROVE)

        elif choice == "r":
            try:
                reason = input("Rejection reason (optional): ").strip()
            except (EOFError, KeyboardInterrupt):
                reason = "No reason given"
            print(f"{RED}✗ Rejected.{RESET}")
            return ApprovalResponse(
                decision=ApprovalDecision.REJECT,
                rejection_reason=reason or "No reason given",
            )

        elif choice == "m":
            print(f"\nCurrent params: {json.dumps(req.params, indent=2)}")
            print("Enter modified params as JSON (press Enter to keep original):")
            try:
                raw = input("> ").strip()
            except (EOFError, KeyboardInterrupt):
                print("No input — keeping original params.")
                return ApprovalResponse(decision=ApprovalDecision.APPROVE)

            if not raw:
                return ApprovalResponse(decision=ApprovalDecision.APPROVE)
            try:
                modified = json.loads(raw)
                print(f"{CYAN}✓ Modified params accepted.{RESET}")
                return ApprovalResponse(
                    decision=ApprovalDecision.MODIFY,
                    modified_params=modified,
                )
            except json.JSONDecodeError as e:
                print(f"{RED}Invalid JSON: {e}. Try again.{RESET}")
        else:
            print("Please enter 'a', 'm', or 'r'.")
