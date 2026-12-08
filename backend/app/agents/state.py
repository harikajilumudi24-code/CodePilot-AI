from __future__ import annotations

from typing import Any, Literal, TypedDict

HARD_MAX_DEBUG_ITERATIONS = 3


class AgentWorkflowState(TypedDict):
    run_id: str
    project_id: str
    runtime: str
    user_prompt: str
    project_description: str | None
    entrypoint: str
    execution_config: dict[str, Any]
    plan: dict[str, Any] | None
    tasks: list[dict[str, Any]]
    workspace_files: dict[str, str]
    tests_generated: bool
    failure_source: Literal["app_run", "pytest"] | None
    latest_app_execution: dict[str, Any] | None
    latest_test_execution: dict[str, Any] | None
    test_summary: dict[str, Any] | None
    debug_iteration: int
    max_debug_iterations: int
    current_stage: str
    final_status: str
    error_summary: str | None
    token_usage: dict[str, Any]


def create_initial_token_usage() -> dict[str, Any]:
    return {
        "by_agent": {},
        "total": {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "calls": 0,
        },
    }


def accumulate_token_usage(
    current: dict[str, Any],
    *,
    agent_name: str,
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    total_tokens: int,
) -> dict[str, Any]:
    by_agent = dict(current.get("by_agent") or {})
    prev_agent = dict(
        by_agent.get(agent_name)
        or {
            "model": model,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "calls": 0,
        }
    )
    prev_agent["model"] = model
    prev_agent["prompt_tokens"] += prompt_tokens
    prev_agent["completion_tokens"] += completion_tokens
    prev_agent["total_tokens"] += total_tokens
    prev_agent["calls"] += 1
    by_agent[agent_name] = prev_agent

    prev_total = dict(
        current.get("total")
        or {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "calls": 0,
        }
    )
    prev_total["prompt_tokens"] += prompt_tokens
    prev_total["completion_tokens"] += completion_tokens
    prev_total["total_tokens"] += total_tokens
    prev_total["calls"] += 1

    return {
        "by_agent": by_agent,
        "total": prev_total,
    }
