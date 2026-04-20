class BaseTool:
    name = "base_tool"

    def run(self, *args, **kwargs):
        raise NotImplementedError("Tool must implement run()")
