class AgentApp:
    def __init__(self):
        self.agents = {}
        self.tools = {}

    def agent(self, name):
        """Register a class as a named agent."""
        def decorator(cls):
            self.agents[name] = cls()
            print(f"[SDK] Agent registered: '{name}'")
            return cls
        return decorator

    def tool(self, name):
        """Register a function as a named tool."""
        def decorator(func):
            self.tools[name] = func
            print(f"[SDK] Tool registered: '{name}'")
            return func
        return decorator

    def get_agent(self, name):
        agent = self.agents.get(name)
        if not agent:
            print(f"[SDK] WARNING: agent '{name}' not found. Registered: {list(self.agents.keys())}")
        return agent

    def get_tool(self, name):
        tool = self.tools.get(name)
        if not tool:
            print(f"[SDK] WARNING: tool '{name}' not found. Registered: {list(self.tools.keys())}")
        return tool

    def list_agents(self):
        return list(self.agents.keys())

    def list_tools(self):
        return list(self.tools.keys())
