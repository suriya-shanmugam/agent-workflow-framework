"""
agent.py — LangGraph DevOps agent using Gemini.

Graph structure:
  START
    └─► load_context          (read platform_context.md)
          └─► plan_tasks      (Gemini: produce ordered task list)
                └─► execute_loop
                      ├─► [SAFE]     run_tool → store_result
                      ├─► [MEDIUM+]  hitl_gate → approved → run_tool → store_result
                      │                        └► rejected → skip / replan
                      └─► [done]     synthesize_report
                                        └─► END
"""

import json
import os
import re
from pathlib import Path
from typing import Annotated, Any, Optional
from typing_extensions import TypedDict

from langgraph.graph import StateGraph, START, END
from langgraph.graph.message import add_messages
from langchain_google_genai import ChatGoogleGenerativeAI

import tools as tool_lib
from tools import TOOL_REGISTRY, get_effective_criticality, dispatch_tool
import hitl as hitl_lib
from hitl import request_approval, ApprovalDecision, ApprovalRequest


# ─────────────────────────────────────────────
# State
# ─────────────────────────────────────────────

class Task(TypedDict):
    id: str
    description: str
    tool_name: str
    params: dict
    criticality: str          # resolved effective criticality
    criticality_note: str
    reasoning: str
    consequence_if_rejected: str
    depends_on: list[str]
    status: str               # pending | approved | rejected | done | skipped


class AgentState(TypedDict):
    # Inputs
    alert: dict               # raw Grafana alert payload
    platform_context: str     # content of platform_context.md

    # Planning
    tasks: list[Task]
    current_task_index: int

    # Execution tracking
    results: dict[str, Any]   # task_id → tool output
    diagnostic_summary: str   # built up as SAFE tasks complete

    # Output
    final_report: str


# ─────────────────────────────────────────────
# LLM setup
# ─────────────────────────────────────────────

def make_llm() -> ChatGoogleGenerativeAI:
    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        raise EnvironmentError(
            "Set GEMINI_API_KEY or GOOGLE_API_KEY environment variable."
        )
    return ChatGoogleGenerativeAI(
        model="gemini-2.5-flash",
        google_api_key=api_key,
        temperature=0,
    )


# ─────────────────────────────────────────────
# Node: load_context
# ─────────────────────────────────────────────

def load_context(state: AgentState) -> AgentState:
    ctx_path = Path(__file__).parent / "platform_context.md"
    state["platform_context"] = ctx_path.read_text()
    print(f"\n[context] Loaded platform_context.md ({len(state['platform_context'])} chars)")
    return state


# ─────────────────────────────────────────────
# Node: plan_tasks
# ─────────────────────────────────────────────

PLANNER_PROMPT = """
You are a senior DevOps engineer AI. You will receive:
1. A Grafana alert describing an incident.
2. Platform context (environment details, available tools, criticality rules).

Your job: produce a prioritised, ordered list of tasks to diagnose and resolve the incident.

RULES:
- Always start with OBSERVE tasks (SAFE tools) before proposing any REMEDIATE tasks.
- Only use tools listed in the Platform Context tool registry.
- For each task, provide a clear 'reasoning' explaining WHY you're doing it.
- Assign criticality by looking up the tool's criticality in the platform context.
- If the namespace is 'payments' or 'gateway', bump MEDIUM → HIGH.
- Prefer minimum blast radius: delete_pod before restart_deployment before rollback.

Return ONLY a JSON array. No markdown, no explanation outside the JSON.
Each element must have exactly these fields:
{{
  "id": "t1",
  "description": "short human-readable description",
  "tool_name": "exact_tool_name",
  "params": {{"param1": "value1"}},
  "criticality": "SAFE|MEDIUM|HIGH|CRITICAL",
  "criticality_note": "brief note on why this criticality",
  "reasoning": "why this task is needed",
  "consequence_if_rejected": "what happens if human says no",
  "depends_on": []
}}

Available tools:
{tool_list}

Platform Context:
{platform_context}

Alert:
{alert}
"""


def plan_tasks(state: AgentState) -> AgentState:
    llm = make_llm()

    tool_list = "\n".join(
        f"- {name}: {meta.description} (base criticality: {meta.criticality})"
        for name, meta in TOOL_REGISTRY.items()
    )

    prompt = PLANNER_PROMPT.format(
        tool_list=tool_list,
        platform_context=state["platform_context"],
        alert=json.dumps(state["alert"], indent=2),
    )

    print("\n[planner] Asking Gemini to plan tasks...")
    response = llm.invoke(prompt)
    raw = response.content.strip()

    # Strip markdown code fences if present
    raw = re.sub(r"^```(?:json)?\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)

    try:
        task_dicts = json.loads(raw)
    except json.JSONDecodeError as e:
        print(f"[planner] JSON parse error: {e}\nRaw:\n{raw}")
        raise

    # Resolve effective criticality (deterministic override — LLM cannot lower it)
    tasks: list[Task] = []
    for t in task_dicts:
        effective = get_effective_criticality(t["tool_name"], t["params"])
        # Never let LLM downgrade criticality below what rules say
        level_order = {"SAFE": 0, "MEDIUM": 1, "HIGH": 2, "CRITICAL": 3}
        llm_level = t.get("criticality", "MEDIUM")
        resolved = (
            effective
            if level_order.get(effective, 1) >= level_order.get(llm_level, 1)
            else llm_level
        )
        tasks.append({**t, "criticality": resolved, "status": "pending"})

    state["tasks"] = tasks
    state["current_task_index"] = 0
    state["results"] = {}
    state["diagnostic_summary"] = ""

    print(f"[planner] {len(tasks)} tasks planned:")
    for t in tasks:
        icon = "🔒" if t["criticality"] in ("HIGH", "CRITICAL") else "✅"
        print(f"  {icon} [{t['criticality']:8}] {t['id']}: {t['description']}")

    return state


# ─────────────────────────────────────────────
# Node: execute_next_task
# ─────────────────────────────────────────────

def execute_next_task(state: AgentState) -> AgentState:
    idx = state["current_task_index"]
    task = state["tasks"][idx]

    print(f"\n[executor] Task {task['id']}: {task['description']}")
    print(f"           Tool: {task['tool_name']} | Criticality: {task['criticality']}")

    # Check dependency resolution
    for dep_id in task.get("depends_on", []):
        dep_task = next((t for t in state["tasks"] if t["id"] == dep_id), None)
        if dep_task and dep_task.get("status") not in ("done", "skipped"):
            print(f"[executor] Dependency {dep_id} not yet resolved — skipping {task['id']}")
            task["status"] = "skipped"
            state["current_task_index"] += 1
            return state

    needs_approval = task["criticality"] in ("MEDIUM", "HIGH", "CRITICAL")

    if needs_approval:
        # Build approval request
        meta = TOOL_REGISTRY.get(task["tool_name"])
        req = ApprovalRequest(
            task_id=task["id"],
            tool_name=task["tool_name"],
            params=task["params"],
            criticality=task["criticality"],
            criticality_note=task.get("criticality_note", meta.criticality_note if meta else ""),
            reasoning=task["reasoning"],
            diagnostic_summary=state["diagnostic_summary"] or "(No observations yet)",
            consequence_if_rejected=task.get("consequence_if_rejected", "Task will be skipped."),
        )

        response = request_approval(req)

        if response.decision == ApprovalDecision.APPROVE:
            task["status"] = "approved"
        elif response.decision == ApprovalDecision.MODIFY:
            task["params"] = response.modified_params
            task["status"] = "approved"
        else:
            task["status"] = "rejected"
            state["results"][task["id"]] = {
                "skipped": True,
                "reason": response.rejection_reason,
            }
            state["current_task_index"] += 1
            return state
    else:
        task["status"] = "approved"

    # Run tool
    print(f"[executor] Running {task['tool_name']}({task['params']})...")
    result = dispatch_tool(task["tool_name"], task["params"])
    state["results"][task["id"]] = result
    task["status"] = "done"

    # Update diagnostic summary with SAFE task findings
    if task["criticality"] == "SAFE":
        state["diagnostic_summary"] += (
            f"\n[{task['id']}] {task['description']}: "
            f"{json.dumps(result, indent=2)[:400]}..."
        )

    state["current_task_index"] += 1
    return state


# ─────────────────────────────────────────────
# Node: synthesize_report
# ─────────────────────────────────────────────

REPORT_PROMPT = """
You are a senior DevOps engineer. An incident just occurred and the AI agent has
completed diagnosis and remediation. Produce a concise incident report.

Alert:
{alert}

Tasks executed:
{tasks_summary}

Tool results:
{results}

Write a structured report with:
1. Incident summary (2-3 sentences)
2. Root cause analysis
3. Actions taken (approved/rejected by human)
4. Current status
5. Recommendations to prevent recurrence
"""


def synthesize_report(state: AgentState) -> AgentState:
    llm = make_llm()

    tasks_summary = "\n".join(
        f"[{t['status'].upper()}] {t['id']} ({t['criticality']}): {t['description']}"
        for t in state["tasks"]
    )
    results_text = json.dumps(state["results"], indent=2)[:3000]

    prompt = REPORT_PROMPT.format(
        alert=json.dumps(state["alert"], indent=2),
        tasks_summary=tasks_summary,
        results=results_text,
    )

    print("\n[reporter] Generating incident report...")
    response = llm.invoke(prompt)
    state["final_report"] = response.content
    return state


# ─────────────────────────────────────────────
# Routing
# ─────────────────────────────────────────────

def should_continue(state: AgentState) -> str:
    idx = state["current_task_index"]
    if idx >= len(state["tasks"]):
        return "done"
    return "continue"


# ─────────────────────────────────────────────
# Build graph
# ─────────────────────────────────────────────

def build_graph() -> StateGraph:
    g = StateGraph(AgentState)

    g.add_node("load_context",    load_context)
    g.add_node("plan_tasks",      plan_tasks)
    g.add_node("execute_task",    execute_next_task)
    g.add_node("synthesize",      synthesize_report)

    g.add_edge(START,            "load_context")
    g.add_edge("load_context",   "plan_tasks")
    g.add_edge("plan_tasks",     "execute_task")

    g.add_conditional_edges(
        "execute_task",
        should_continue,
        {
            "continue": "execute_task",
            "done":     "synthesize",
        },
    )
    g.add_edge("synthesize", END)

    return g.compile()
