"""Generate a self-contained, network-free Pages trial from synthetic observations."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from birdmeet import catalog
from birdmeet.assistant import identify


def samples():
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "birds.csv"
        path.write_text("id,nameZh,size,color,body_pattern\n"
                        "a,示例甲,2,白色,黄嘴\nb,示例乙,2,白色,红嘴\n", encoding="utf-8")
        data = catalog.load(path)
        results = {}
        for clue in ("没看清", "黄嘴", "红嘴"):
            lines, question = identify("麻雀大小，白色" + ("，" + clue if clue != "没看清" else ""), *data, {})
            results[clue] = dict(lines=lines, question=question)
        return {"results": results}


def build(dest):
    root = Path(__file__).parent
    ui = root / "birdmeet/ui"
    dest.mkdir(exist_ok=True)
    html = (ui / "index.html").read_text()
    html = html.replace('href="/style.css"', 'href="style.css"').replace(
        '<script defer src="/ui.js"></script>', '''<meta name="referrer" content="no-referrer">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'self'; style-src 'self'; form-action 'none'; base-uri 'none'">
<script defer src="demo.js"></script>''')
    html = html.replace('<script defer src="/photos.js"></script>', '').replace('<script defer src="/practice.js"></script>', '')
    html = html.replace('<main>',  '''<main>
<div class="line"><small>静态体验 · 识鸟使用虚构样本，灵感由你填写的资料生成</small>
<a href="https://github.com/lithromantee-cloud/birdmeet-agent">获取完整版 ↗</a></div>''')
    html = html[:html.index('<section id="photos"')] + (root / "demo/observe.html").read_text() + html[html.index('<details id="notes"'):]
    html = html.replace("记录保存在当前浏览器。下方时间为保存时间，观察日期请写在正文里。", "试用记录只存在当前页面，刷新即清空。请勿填写真实敏感信息。").replace("保存到本机", "暂存到本页")
    html = html.replace("非商业许可", '<a href="NOTICE.txt">非商业许可</a>')
    html = html.replace('<section id="observe">', '<section id="observe"><p><a href="https://github.com/lithromantee-cloud/birdmeet-agent/releases/tag/v0.6.0">下载本地版和鸟遇识图模型，批量整理照片 ↗</a></p>')
    html = html.replace('<input type="checkbox" id="byPhoto" checked>', '<input type="checkbox" id="byPhoto" disabled>')
    js = (ui / "ui.js").read_text()
    # Reuse personal practice and journal interactions only. No local server client or persistent storage.
    js = js[:js.index('async function api')] + js[js.index('function report'):]
    js = js[:js.index('let area =')] + js[js.index('function notes()'):]
    js = js[:js.index('let state =')].replace('localStorage.', 'memory.')
    js += (ui / "practice.js").read_text()
    js += '\nconst examples = ' + json.dumps(samples(), ensure_ascii=False) + ';\n'
    js += (root / "demo/trial.js").read_text()
    assert all(term not in js for term in ('fetch(', 'localStorage', 'sessionStorage', 'XMLHttpRequest'))
    (dest / "demo.js").write_text(js)
    (dest / "style.css").write_text((ui / "style.css").read_text() + "\na{color:#245840}\n")
    for asset in ("demo.js", "style.css"):
        version = hashlib.sha256((dest / asset).read_bytes()).hexdigest()[:12]
        html = html.replace(f'"{asset}"', f'"{asset}?v={version}"')
    (dest / "index.html").write_text(html)
    (dest / "NOTICE.txt").write_text((root / "NOTICE").read_text() + "\n" + (root / "LICENSE").read_text())
    (dest / ".nojekyll").touch()


if __name__ == "__main__":
    build(Path("docs"))
