import argparse
import os
import sys

from .kafka_app_runtime import KafkaAppRuntime

class AgentApp:
    def __init__(self):
        self.agents = {}
        self.tools = {}
        self.verbose = os.environ.get("SDK_VERBOSE", "0").strip().lower() in {"1", "true", "yes", "on"}

    def _log(self, message: str):
        if self.verbose:
            print(message, file=sys.stderr)

    def run_cli(self):
        """Execute agent based on CLI arguments."""
        parser = argparse.ArgumentParser(description="Agent App CLI")
        parser.add_argument("--agent", default="planner", help="Agent name to run (default: planner)")
        parser.add_argument("--input", nargs="*", help="Input data for the agent")
        parser.add_argument("--list-agents", action="store_true", help="List available agents and exit")
        args = parser.parse_args()

        if args.list_agents:
            print("\n".join(self.list_agents()))
            return

        input_data = " ".join(args.input or []).strip()
        if not input_data:
            parser.error("the following arguments are required: --input")

        requested_agent_name = (args.agent or "").strip() or "planner"

        agent = self.get_agent(requested_agent_name)
        selected_agent_name = requested_agent_name

        if not agent and self.agents:
            fallback_name = "planner" if "planner" in self.agents else next(iter(self.agents))
            agent = self.agents.get(fallback_name)
            selected_agent_name = fallback_name
            print(
                f"[SDK] WARNING: agent '{requested_agent_name}' not found; using '{fallback_name}'",
                file=sys.stderr,
            )

        if not agent:
            print(
                f"ERROR: agent '{requested_agent_name}' not found. Registered: {list(self.agents.keys())}",
                file=sys.stderr,
            )
            sys.exit(1)

        self._log(f"[SDK] Running agent: '{selected_agent_name}'")
        result = agent.run(input_data)
        print(result)

    def agent(self, name):
        """Register a class as a named agent."""
        def decorator(cls):
            self.agents[name] = cls()
            self._log(f"[SDK] Agent registered: '{name}'")
            return cls
        return decorator

    def tool(self, name):
        """Register a function as a named tool."""
        def decorator(func):
            self.tools[name] = func
            self._log(f"[SDK] Tool registered: '{name}'")
            return func
        return decorator

    def get_agent(self, name):
        agent = self.agents.get(name)
        if not agent:
            self._log(f"[SDK] WARNING: agent '{name}' not found. Registered: {list(self.agents.keys())}")
        return agent

    def get_tool(self, name):
        tool = self.tools.get(name)
        if not tool:
            self._log(f"[SDK] WARNING: tool '{name}' not found. Registered: {list(self.tools.keys())}")
        return tool

    def list_agents(self):
        return list(self.agents.keys())

    def list_tools(self):
        return list(self.tools.keys())

    def create_kafka_runtime(self, app_id: str) -> KafkaAppRuntime:
        return KafkaAppRuntime.from_env(app_id)
