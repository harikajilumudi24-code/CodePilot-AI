from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph

from app.agents.nodes import (
    AgentRuntimeContext,
    build_nodes,
    route_after_app_execution,
    route_after_tests,
)
from app.agents.state import AgentWorkflowState


def build_agent_graph(ctx: AgentRuntimeContext) -> Any:
    """Compile the Phase 3 LangGraph multi-agent orchestration StateGraph."""
    nodes = build_nodes(ctx)
    builder = StateGraph(AgentWorkflowState)

    for name, fn in nodes.items():
        builder.add_node(name, fn)

    builder.add_edge(START, "planner")
    builder.add_edge("planner", "developer")
    builder.add_edge("developer", "execute_app")

    builder.add_conditional_edges(
        "execute_app",
        route_after_app_execution,
        {
            "generate_tests": "generate_tests",
            "execute_tests": "execute_tests",
            "debugger": "debugger",
            "finalize": "finalize",
        },
    )

    builder.add_edge("generate_tests", "execute_tests")
    builder.add_conditional_edges(
        "execute_tests",
        route_after_tests,
        {
            "debugger": "debugger",
            "finalize": "finalize",
        },
    )

    builder.add_edge("debugger", "execute_app")
    builder.add_edge("finalize", END)

    return builder.compile()
