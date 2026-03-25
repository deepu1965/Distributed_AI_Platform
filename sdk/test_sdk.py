"""
T1 — SDK self-test (no Kafka needed)
Run: python sdk/test_sdk.py
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sdk.platform_sdk import AgentApp, AgentNotFoundError, ToolNotFoundError, AgentExecutionError

app = AgentApp()

# ── Register a tool ───────────────────────────
@app.tool("search", description="Simulated web search")
def search_tool(query):
    return f"[Search results for '{query}']"

@app.tool("summarize")
def summarize_tool(text):
    return f"[Summary]: {text[:60]}..."

# ── Register agents ───────────────────────────
@app.agent("planner", description="Plans by searching and summarizing")
class PlannerAgent:
    def run(self, input_data):
        search    = app.get_tool("search")
        summarize = app.get_tool("summarize")
        result    = search(input_data)
        return summarize(result)

@app.agent("echo")
class EchoAgent:
    def run(self, input_data):
        return f"Echo: {input_data}"

@app.agent("bad_agent")
class BadAgent:
    def run(self, input_data):
        raise ValueError("Intentional error for testing")

# ── Tests ─────────────────────────────────────
print("\n" + "="*50)
print("  T1 SDK Test Suite")
print("="*50)

passed = 0
failed = 0

def test(label, fn):
    global passed, failed
    try:
        fn()
        print(f"  PASS  {label}")
        passed += 1
    except Exception as e:
        print(f"  FAIL  {label}: {e}")
        failed += 1


def assert_eq(a, b):
    assert a == b, f"{a!r} != {b!r}"

# 1. Basic list
test("list_agents returns registered names",
     lambda: assert_eq(set(app.list_agents()), {"planner","echo","bad_agent"}))

test("list_tools returns registered names",
     lambda: assert_eq(set(app.list_tools()), {"search","summarize"}))

# 2. get_agent / get_tool happy path
test("get_agent returns instance",
     lambda: assert_eq(app.get_agent("echo") is not None, True))

test("get_tool returns callable",
     lambda: assert_eq(callable(app.get_tool("search")), True))

# 3. get_agent miss returns None (backward compat)
test("get_agent miss → None",
     lambda: assert_eq(app.get_agent("nonexistent"), None))

# 4. run_agent success
def test_run_agent():
    r = app.run_agent("echo", "hello world")
    assert r["status"] == "done", f"status={r['status']}"
    assert "hello world" in r["output"], r["output"]
    assert isinstance(r["elapsed_s"], float)

test("run_agent returns correct result dict", test_run_agent)

# 5. run_agent missing → AgentNotFoundError
def test_run_agent_missing():
    try:
        app.run_agent("ghost", "x")
        raise AssertionError("Should have raised AgentNotFoundError")
    except AgentNotFoundError:
        pass

test("run_agent missing agent raises AgentNotFoundError", test_run_agent_missing)

# 6. run_agent bad agent → AgentExecutionError
def test_run_agent_bad():
    try:
        app.run_agent("bad_agent", "x")
        raise AssertionError("Should have raised AgentExecutionError")
    except AgentExecutionError:
        pass

test("run_agent propagates exception as AgentExecutionError", test_run_agent_bad)

# 7. run_tool success
def test_run_tool():
    out = app.run_tool("search", "kafka")
    assert "kafka" in out.lower(), out

test("run_tool executes correctly", test_run_tool)

# 8. run_tool missing → ToolNotFoundError
def test_run_tool_missing():
    try:
        app.run_tool("ghost_tool", "x")
        raise AssertionError("Should have raised ToolNotFoundError")
    except ToolNotFoundError:
        pass

test("run_tool missing tool raises ToolNotFoundError", test_run_tool_missing)

# 9. describe()
def test_describe():
    d = app.describe()
    assert "agents" in d and "tools" in d
    assert "planner" in d["agents"]
    assert "search"  in d["tools"]
    assert d["agents"]["planner"]["description"] == "Plans by searching and summarizing"

test("describe() returns full metadata snapshot", test_describe)

# 10. decorator enforces run() method
def test_bad_class():
    try:
        @app.agent("no_run")
        class NoRunClass:
            pass
        raise AssertionError("Should have raised TypeError")
    except TypeError:
        pass

test("@agent decorator rejects class without run()", test_bad_class)

# ── Summary ───────────────────────────────────
print(f"\n{'='*50}")
print(f"  Results: {passed} passed, {failed} failed")
print(f"{'='*50}\n")
sys.exit(0 if failed == 0 else 1)