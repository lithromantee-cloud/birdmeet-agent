import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class FieldAssistant(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "birds.csv"
        self.path.write_text("id,nameZh,size,color,body_pattern\na,示例甲,2,白色,黄嘴\nb,示例乙,2,白色,红嘴\n", encoding="utf-8")

    def cli(self, *args, text="", code=0):
        result = subprocess.run([sys.executable, "-m", "birdmeet", "--data", str(self.path), *args],
                                input=text, capture_output=True, text=True)
        self.assertEqual(result.returncode, code, result.stderr)
        return result.stdout + result.stderr

    def test_follow_up_and_reset(self):
        original = self.path.read_bytes()
        out = self.cli(text="麻雀大小，白色\n黄嘴\n/new\n看不清\n/quit\n")
        self.assertIn("更接近", out)
        self.assertIn("1. 示例甲", out.split("看不清也可以。")[1])
        self.assertIn("暂无候选", out)
        self.assertEqual(original, self.path.read_bytes())

    def test_one_mark(self):
        out = self.cli("黄嘴")
        self.assertIn("1. 示例甲", out)
        self.assertNotIn("示例乙", out)

    def test_duplicate(self):
        with self.path.open("a", encoding="utf-8") as file:
            file.write("a,示例丙,3,灰色,白嘴\n")
        self.assertIn("编号重复", self.cli("黄嘴", code=2))

    def test_index_without_extras(self):
        self.path = self.path.parent
        (self.path / "bird_index.json").write_text(
            '{"birds":{"x":{"nameZh":"示例"}},"size":{"2":["x"]}}', encoding="utf-8")
        self.assertIn("1. 示例", self.cli("麻雀大小"))

    def test_inspiration(self):
        from birdmeet import catalog
        from birdmeet.assistant import inspiration
        data = catalog.load(self.path)
        self.assertTrue(inspiration(None)["tip"])
        card = inspiration(data, 1)
        self.assertIn("示例", card["question"])
        expected = "红嘴" if "示例乙" in card["question"] else "黄嘴"
        self.assertEqual(expected, card["choices"][card["answer"]])

    def test_reference_boundary(self):
        from birdmeet.assistant import references
        root = self.path.parent
        (root / "湿地.md").write_text("浅水", encoding="utf-8")
        (root / "隐私.md").symlink_to(self.path)
        self.assertEqual(references("湿地和隐私", root), [{"source": "湿地.md", "excerpt": "浅水"}])
        self.assertEqual(references("湿地", None), [])

    def test_mcp(self):
        import asyncio
        try:
            from mcp import ClientSession, StdioServerParameters
            from mcp.client.stdio import stdio_client
        except ImportError:
            self.skipTest("optional MCP SDK missing")

        async def check():
            params = StdioServerParameters(command=sys.executable,
                args=["-m", "birdmeet", "--mcp", "--data", str(self.path), "--library", str(self.path.parent)])
            async with stdio_client(params) as streams, ClientSession(*streams) as client:
                await client.initialize()
                self.assertEqual({t.name for t in (await client.list_tools()).tools},
                                 {"identify_bird", "bird_reference", "bird_inspiration"})
                response = await client.call_tool("identify_bird", {"observation": "黄嘴"})
                self.assertIn("示例甲", response.content[0].text)
                for name, args in [("bird_inspiration", {"number": 1}), ("bird_reference", {"topic": "湿地"})]:
                    self.assertFalse((await client.call_tool(name, args)).isError)
        asyncio.run(asyncio.wait_for(check(), 20))
