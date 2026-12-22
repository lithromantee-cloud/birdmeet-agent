"""Generate a self-contained, network-free Pages trial from synthetic observations."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from birdmeet import catalog
from birdmeet.assistant import identify, inspiration


def samples():
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "birds.csv"
        path.write_text("id,nameZh,size,color,body_pattern\n"
                        "a,示例甲,2,白色,黄嘴\nb,示例乙,2,白色,红嘴\n", encoding="utf-8")
        data = catalog.load(path)
        cards = [inspiration(data, n) for n in range(6)]
        results = {}
        for clue in ("没看清", "黄嘴", "红嘴"):
            lines, question = identify("麻雀大小，白色" + ("，" + clue if clue != "没看清" else ""), *data, {})
            results[clue] = dict(lines=lines, question=question)
        return {"cards": cards, "results": results}


def build(dest):
    root = Path(__file__).parent
    ui = root / "birdmeet/ui"
    dest.mkdir(exist_ok=True)
    html = (ui / "index.html").read_text()
    html = html.replace('href="/style.css"', 'href="style.css"').replace(
        '<script defer src="/ui.js"></script>', '''<meta name="referrer" content="no-referrer">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'self'; style-src 'self'; form-action 'none'; base-uri 'none'">
<script defer src="demo.js"></script>''')
    html = html.replace('<button data-page="library">资料</button>', '')
    html = html.replace('<main>', '''<main>
<div class="line"><small>静态体验 · 全部鸟种与地点均为虚构示例</small>
<a href="https://github.com/lithromantee-cloud/birdmeet-agent">获取完整版 ↗</a></div>''')
    html = html[:html.index('<section id="observe"')] + (root / "demo/observe.html").read_text() + html[html.index('<section id="notes"'):]
    html = html.replace("仅保存在当前浏览器和端口下。清除网站数据前，请先导出手记。", "试用手记只存在当前页面，刷新即清空。请勿填写真实敏感信息。").replace("保存到本机", "暂存到本页")
    html = html.replace("看到一只鸟？描述一下它的样子", "试试用地点和嘴色区分两只鸟")
    html = html.replace("非商业许可", '<a href="NOTICE.txt">非商业许可</a>')
    js = (ui / "ui.js").read_text()
    # Reuse the quiz and journal interactions only. No local server client or persistent storage.
    js = js[:js.index('async function api')] + js[js.index('function report'):]
    js = js[:js.index('let area =')] + js[js.index('function notes()'):]
    js = js[:js.index('let state =')].replace('localStorage.', 'memory.').replace('$("clue").focus()', '$("mark").focus()')
    js += '\nconst examples = ' + json.dumps(samples(), ensure_ascii=False) + ';\n'
    js += (root / "demo/trial.js").read_text()
    assert all(term not in js for term in ('fetch(', 'localStorage', 'sessionStorage', 'XMLHttpRequest'))
    (dest / "index.html").write_text(html)
    (dest / "demo.js").write_text(js)
    (dest / "style.css").write_text((ui / "style.css").read_text() + "\na{color:#245840} select{font:inherit;color:inherit;padding:8px;background:#fffef9;border:1px solid #d5d9c9;border-radius:8px;width:100%}\n")
    (dest / "NOTICE.txt").write_text((root / "NOTICE").read_text() + "\n" + (root / "LICENSE").read_text())
    (dest / ".nojekyll").touch()


if __name__ == "__main__":
    build(Path("docs"))
