# platform_sdk.py
# TEAM 1 OWNS THIS FILE
# ─────────────────────────────────────────────
# Usage:
#   from sdk.platform_sdk import AgentApp
#   app = AgentApp()
#
#   @app.agent("planner")
#   class PlannerAgent:
#       def run(self, input_data):
#           return f"Plan for: {input_data}"
#
#   @app.tool("search")
#   def search_tool(query):
#       return f"Results for: {query}"
# ─────────────────────────────────────────────

import time
import traceback
import functools


class AgentNotFoundError(Exception):
    """Raised when a requested agent is not registered."""
    pass


class ToolNotFoundError(Exception):
    """Raised when a requested tool is not registered."""
    pass


class AgentExecutionError(Exception):
    """Raised when an agent's run() method throws an exception."""
    pass


class AgentApp:
    """
    Central registry and execution hub for the distributed agent platform.

    Agents  → classes with a .run(input_data) method
    Tools   → plain functions callable by name
    """

    def __init__(self):
        self.agents: dict = {}       # name → agent instance
        self.tools: dict  = {}       # name → callable
        self._agent_meta: dict = {}  # name → metadata dict
        self._tool_meta: dict  = {}  # name → metadata dict

    # ── Decorators ────────────────────────────────────────────────────

    def agent(self, name: str, description: str = ""):
        """
        Class decorator — registers a class as a named agent.

        Usage:
            @app.agent("planner", description="Plans tasks end-to-end")
            class PlannerAgent:
                def run(self, input_data):
                    ...
        """
        def decorator(cls):
            if not hasattr(cls, "run") or not callable(getattr(cls, "run")):
                raise TypeError(
                    f"[SDK] Agent class '{cls.__name__}' must define a run(self, input_data) method."
                )
            instance = cls()
            self.agents[name] = instance
            self._agent_meta[name] = {
                "class": cls.__name__,
                "description": description or (cls.__doc__ or "").strip(),
                "registered_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            }
            print(f"[SDK] Agent registered : '{name}' ({cls.__name__})")
            return cls
        return decorator

    def tool(self, name: str, description: str = ""):
        """
        Function decorator — registers a function as a named tool.

        Usage:
            @app.tool("search", description="Web search tool")
            def search_tool(query):
                ...
        """
        def decorator(func):
            if not callable(func):
                raise TypeError(f"[SDK] Tool '{name}' must be a callable.")

            @functools.wraps(func)
            def wrapper(*args, **kwargs):
                return func(*args, **kwargs)

            self.tools[name] = wrapper
            self._tool_meta[name] = {
                "function": func.__name__,
                "description": description or (func.__doc__ or "").strip(),
                "registered_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            }
            print(f"[SDK] Tool registered  : '{name}' ({func.__name__})")
            return func
        return decorator

    # ── Lookups ───────────────────────────────────────────────────────

    def get_agent(self, name: str):
        """
        Return the registered agent instance for *name*.
        Prints a warning and returns None if not found
        (so existing worker fallback logic keeps working).
        """
        agent = self.agents.get(name)
        if agent is None:
            print(
                f"[SDK] WARNING: agent '{name}' not found. "
                f"Registered: {self.list_agents()}"
            )
        return agent

    def get_tool(self, name: str):
        """
        Return the registered tool callable for *name*.
        Prints a warning and returns None if not found.
        """
        tool = self.tools.get(name)
        if tool is None:
            print(
                f"[SDK] WARNING: tool '{name}' not found. "
                f"Registered: {self.list_tools()}"
            )
        return tool

    def list_agents(self) -> list:
        """Return a list of all registered agent names."""
        return list(self.agents.keys())

    def list_tools(self) -> list:
        """Return a list of all registered tool names."""
        return list(self.tools.keys())

    # ── Execution helpers ─────────────────────────────────────────────

    def run_agent(self, agent_name: str, input_data: str) -> dict:
        """
        Look up an agent by name and call .run(input_data).

        Returns a result dict:
            {
                "status":    "done" | "error",
                "output":    <string>,
                "agent":     <agent_name>,
                "elapsed_s": <float>
            }

        Raises AgentNotFoundError if the agent is not registered.
        """
        agent = self.agents.get(agent_name)
        if agent is None:
            raise AgentNotFoundError(
                f"Agent '{agent_name}' is not registered. "
                f"Available: {self.list_agents()}"
            )

        start = time.time()
        try:
            output = agent.run(input_data)
            elapsed = round(time.time() - start, 4)
            return {
                "status":    "done",
                "output":    str(output),
                "agent":     agent_name,
                "elapsed_s": elapsed,
            }
        except Exception as exc:
            elapsed = round(time.time() - start, 4)
            tb = traceback.format_exc()
            raise AgentExecutionError(
                f"Agent '{agent_name}' raised an error: {exc}\n{tb}"
            ) from exc

    def run_tool(self, tool_name: str, *args, **kwargs):
        """
        Call a registered tool by name with arbitrary arguments.

        Raises ToolNotFoundError if the tool is not registered.
        """
        tool = self.tools.get(tool_name)
        if tool is None:
            raise ToolNotFoundError(
                f"Tool '{tool_name}' is not registered. "
                f"Available: {self.list_tools()}"
            )
        return tool(*args, **kwargs)

    # ── Introspection ─────────────────────────────────────────────────

    def describe(self) -> dict:
        """
        Return a full registry snapshot — useful for debugging and
        for the judge demo (print what is registered).
        """
        return {
            "agents": {
                name: self._agent_meta.get(name, {})
                for name in self.agents
            },
            "tools": {
                name: self._tool_meta.get(name, {})
                for name in self.tools
            },
        }

    def __repr__(self) -> str:
        return (
            f"<AgentApp agents={self.list_agents()} tools={self.list_tools()}>"
        )  