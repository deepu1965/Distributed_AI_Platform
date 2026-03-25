# app/main.py
# TEAM 5 OWNS THIS FILE
# ─────────────────────────────────────────────
# This is the DEMO APPLICATION judges will see.
# It uses the SDK to define agents + tools.
# The worker imports this file and calls run().
# ─────────────────────────────────────────────

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sdk.platform_sdk import AgentApp

app = AgentApp()

# ── Tools ────────────────────────────────────

@app.tool("search")
def search_tool(query):
    # Simulated search — replace with real API if time allows
    return f"[Search results for '{query}': Found 3 relevant articles on distributed AI systems.]"

@app.tool("summarize")
def summarize_tool(text):
    return f"[Summary]: {text[:80]}..."

# ── Agents ───────────────────────────────────

@app.agent("planner")
class PlannerAgent:
    """Plans a task by searching and summarizing."""
    def run(self, input_data):
        search = app.get_tool("search")
        summarize = app.get_tool("summarize")

        search_result = search(input_data)
        summary = summarize(search_result)
        return f"Plan for '{input_data}':\n  {summary}"

@app.agent("researcher")
class ResearcherAgent:
    """Deep research agent — searches and returns raw results."""
    def run(self, input_data):
        search = app.get_tool("search")
        return search(input_data)

@app.agent("responder")
class ResponderAgent:
    """Simple echo agent for testing."""
    def run(self, input_data):
        return f"Processed by responder: {input_data}"

# ── Entry point (called by worker) ───────────

def run(input_data):
    """Default entry point — uses planner agent."""
    agent = app.get_agent("planner")
    return agent.run(input_data)
