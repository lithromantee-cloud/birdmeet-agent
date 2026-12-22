"""Read-only local tools for MCP clients."""
from .assistant import identify, inspiration, references


def run(data, context, library):
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError:
        raise SystemExit('Install the optional MCP dependency with pip install "mcp>=1.12,<2"')
    server = FastMCP("BirdMeet")

    @server.tool()
    def identify_bird(observation: str) -> dict:
        """根据自备名录筛选候选。传入同一只鸟的完整观察，排位不代表确认。"""
        lines, question = identify(observation, *data, context)
        return {"candidates": lines, "question": question}

    @server.tool()
    def bird_inspiration(number: int = 0) -> dict:
        """提供观察练习和提示。先展示题目和选项，作答后再解释答案，编号从零开始。"""
        return inspiration(data, number)

    if library:
        @server.tool()
        def bird_reference(topic: str) -> list[dict]:
            """查询用户指定资料目录内与主题同名的 Markdown 摘录。"""
            return references(topic, library)

    server.run(transport="stdio")
