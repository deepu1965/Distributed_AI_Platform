from system.sdk.platform_sdk import AgentApp

__all__ = ["AgentApp"]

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