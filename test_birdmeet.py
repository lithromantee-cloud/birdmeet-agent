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
        self.assertEqual(inspiration(None)["choices"], [])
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

    def test_radius_month_and_candidates(self):
        import sqlite3
        from contextlib import closing
        from birdmeet import catalog
        from birdmeet.assistant import identify
        from birdmeet.location import nearby
        path = self.path.with_suffix(".sqlite")
        with closing(sqlite3.connect(path)) as db:
            db.execute("CREATE TABLE observations(bird_id TEXT,latitude REAL,longitude REAL,month INTEGER)")
            db.executemany("INSERT INTO observations VALUES(?,?,?,?)", [
                ("a", 0, -179.99, 5), ("a", 0, 179.99, 5),
                ("b", 0, 179.99, 4), ("b", 0, 178, 5)])
            db.commit()
        original = path.read_bytes()
        area = dict(lat=0, lon=179.99, month=5, radius=5)
        counts = nearby(path, area)
        self.assertEqual(counts, {"a": 2})
        self.assertEqual(original, path.read_bytes())
        with self.assertRaises(ValueError):
            nearby(path, dict(area, month=13))
        data = catalog.load(self.path)
        before, _ = identify("白色，麻雀大小", *data, {})
        after, _ = identify("白色，麻雀大小", *data, {}, counts=counts)
        self.assertEqual(before, [s.split("  · 附近")[0] for s in after])
        self.assertIn("附近同月 2 条", "".join(after))

    def test_model_request_scope(self):
        import json
        from unittest.mock import patch
        from birdmeet.web import remote_summary
        with patch("birdmeet.web.http.client.HTTPSConnection") as factory, \
                patch.dict("os.environ", {"BIRDMEET_MODEL_KEY": ""}):
            client = factory.return_value
            response = client.getresponse.return_value
            response.status = 200
            response.read.return_value = b'{"choices":[{"message":{"content":"ok"}}]}'
            docs = [{"source": "示例.md", "excerpt": "演示片段"}]
            answer = remote_summary("https://example.org/v1/chat/completions", "demo", "示例", docs)
            self.assertEqual(answer, "ok")
            sent = json.loads(client.request.call_args.args[2])
            self.assertEqual(json.loads(sent["messages"][1]["content"]),
                             {"question": "示例", "sources": docs})
            response.status = 302
            with self.assertRaises(ValueError):
                remote_summary("https://example.org/v1/chat/completions", "demo", "示例", docs)

    def test_desktop_demo(self):
        from build_demo import build
        dest = self.path.parent / "trial"
        build(dest)
        html = (dest / "index.html").read_text()
        self.assertNotIn("data-page=", html)
        self.assertLess(html.index('id="observe"'), html.index('id="question"'))
        self.assertIn("刷新即清空", html)
        self.assertIn("demo.js?v=", html)
        self.assertIn("style.css?v=", html)
        for file in ("index.html", "demo.js", "style.css", "NOTICE.txt"):
            self.assertEqual((dest / file).read_bytes(), (Path("docs") / file).read_bytes())
