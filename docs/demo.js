"use strict";
const $ = id => document.getElementById(id);
const tabs = [...document.querySelectorAll("nav button")];
function show(page) {
  tabs.forEach(b => {
    const active = b.dataset.page === page;
    b.classList.toggle("active", active);
    $(b.dataset.page).hidden = !active;
  });
  $("error").textContent = "";
}
tabs.forEach(b => b.onclick = () => show(b.dataset.page));
show("inspire");

function report(err) {
  $("error").textContent = err.message || "无法连接，请检查服务。";
}
function record(target, text) {
  const node = document.createElement("div");
  node.className = "record";
  node.textContent = text;
  $(target).append(node);
}
let current, tip = false, picked = null, seq = 0;
function render() {
  const q = current;
  $("number").textContent = tip ? "野外练习" : "观察题  /  " + String(seq + 1).padStart(2, "0");
  $("question").textContent = tip ? q.tip : q.question;
  $("source").textContent = tip ? "蜂鸟自然 · 观鸟提示" : q.source;
  $("switch").textContent = tip ? "回到观察题 ↩" : "观鸟提示 ↗";
  $("choices").replaceChildren();
  $("feedback").textContent = "";
  $("later").hidden = tip || picked !== null;
  $("next").textContent = tip ? "换个提示 →" : picked === null ? "换一题 →" : "继续答题 →";
  if (tip) return;
  q.choices.forEach((v, i) => {
    const b = document.createElement("button");
    b.textContent = (i ? "B　" : "A　") + v;
    b.onclick = () => {
      picked = i;
      try {
        if (memory.getItem("bm.later") === String(seq)) memory.removeItem("bm.later");
      } catch(e) { report(e); }
      render();
    };
    if (picked !== null) {
      b.disabled = true;
      b.className = i === q.answer ? "right" : "wrong";
    }
    $("choices").append(b);
  });
  if (picked !== null) $("feedback").textContent =
    (picked === q.answer ? "答对了！" : "参考答案为 " + (q.answer ? "B" : "A") + "。") + q.why;
}
async function load(number) {
  $("next").disabled = true;
  try {
    current = await api("inspire", {number});
    seq = number;
    picked = null;
    render();
  } catch(e) { report(e); } finally { $("next").disabled = false; }
}
$("switch").onclick = () => { if (current) { tip = !tip; render(); } };
$("next").onclick = () => load(seq + 1);
$("later").onclick = () => {
  try {
    memory.setItem("bm.later", String(seq));
    show("observe");
    $("error").textContent = "已保留本题，回到灵感即可继续。";
  } catch(e) { report(e); }
};
$("start").onclick = () => { show("observe"); $("mark").focus(); };
function notes() { return JSON.parse(memory.getItem("bm.notes") || "[]"); }
function list() {
  $("records").replaceChildren();
  notes().forEach(n => record("records", n.date + "\n" + n.text));
  $("download").disabled = !notes().length;
}
$("save").onsubmit = e => {
  e.preventDefault();
  const text = $("note").value.trim();
  if (!text) return;
  try {
    memory.setItem("bm.notes", JSON.stringify([{date:new Date().toLocaleString(), text}, ...notes()]));
    $("note").value = "";
    list();
  } catch(e) { report(e); }
};
$("download").onclick = () => {
  const md = notes().map(n => "## " + n.date + "\n\n" + n.text).join("\n\n");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([md], {type:"text/markdown"}));
  a.download = "birdmeet-notes.md";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
};

const examples = {"cards": [{"question": "逆光里只看清鸟的轮廓，先记什么？", "choices": ["尾巴的形状和相对长度", "背部羽毛的精确色调"], "answer": 0, "why": "逆光下颜色容易失真，轮廓更容易看清。", "tip": "找一处能看见天空的树梢，等鸟转身时看尾端是平的、圆的还是分叉的。", "source": "蜂鸟自然 · 观察技巧"}, {"question": "你的名录给「示例乙」标注了哪项特征？", "choices": ["红嘴", "黄嘴"], "answer": 0, "why": "名录中记录了「红嘴」。未标注的特征不能据此排除。", "tip": "下次遇见示例乙，试着记录你在什么角度能看清「红嘴」。", "source": "我的名录 · 局部标记"}, {"question": "没看清翅膀上的花纹，怎么写？", "choices": ["翅斑没看清", "没有翅斑"], "answer": 0, "why": "没看到和确认不存在是不同的证据。", "tip": "等鸟自然展开翅膀，比较停栖和飞行时能看到哪些斑纹。", "source": "蜂鸟自然 · 观察技巧"}, {"question": "你的名录给「示例甲」标注了哪项特征？", "choices": ["红嘴", "黄嘴"], "answer": 1, "why": "名录中记录了「黄嘴」。未标注的特征不能据此排除。", "tip": "下次遇见示例甲，试着记录你在什么角度能看清「黄嘴」。", "source": "我的名录 · 局部标记"}, {"question": "两只鸟在枝头交替出现，怎么记录？", "choices": ["把所有斑纹写在一起", "盯住其中一只，分开描述"], "answer": 1, "why": "混合两只鸟的线索，可能拼出一只不存在的鸟。", "tip": "选一只鸟跟看十秒，记下它落脚的位置和移动方式。", "source": "蜂鸟自然 · 观察技巧"}, {"question": "你的名录给「示例乙」标注了哪项特征？", "choices": ["红嘴", "黄嘴"], "answer": 0, "why": "名录中记录了「红嘴」。未标注的特征不能据此排除。", "tip": "下次遇见示例乙，试着记录你在什么角度能看清「红嘴」。", "source": "我的名录 · 局部标记"}], "results": {"没看清": {"lines": ["1. 示例乙  支持「麻雀大小、白色」", "2. 示例甲  支持「麻雀大小、白色」"], "question": "能看清局部斑纹或颜色吗？更接近“红嘴”还是“黄嘴”？看不清也可以。"}, "黄嘴": {"lines": ["1. 示例甲  支持「麻雀大小、白色、黄嘴」", "2. 示例乙  支持「麻雀大小、白色」"], "question": ""}, "红嘴": {"lines": ["1. 示例乙  支持「麻雀大小、白色、红嘴」", "2. 示例甲  支持「麻雀大小、白色」"], "question": ""}}};
const memory = {
  values: new Map(),
  getItem(key) { return this.values.get(key) ?? null; },
  setItem(key, value) { this.values.set(key, value); },
  removeItem(key) { this.values.delete(key); }
};
async function api(path, body) {
  if (path === "inspire") return examples.cards[body.number % examples.cards.length];
  throw Error("演示仅支持预设观察");
}
function preview() {
  const counts = [[6, 1], [0, 4], [2, 5], [3, 0]][$("spot").selectedIndex * 2 + $("season").selectedIndex];
  const result = examples.results[$("mark").value];
  $("trialResult").replaceChildren();
  record("trialResult", "附近同月记录（模拟）\n示例甲 · " + counts[0] + " 条　示例乙 · " + counts[1] + " 条");
  record("trialResult", ["识鸟候选 · 待核实", ...result.lines, result.question].filter(Boolean).join("\n"));
}
for (const id of ["spot", "season", "mark"]) $(id).onchange = preview;
$("draft").onclick = () => {
  const text = ["演示观察", $("spot").value, $("season").value, "麻雀大小，白色，嘴色：" + $("mark").value].join(" · ");
  $("note").value = [$("note").value, text].filter(Boolean).join("\n");
  show("notes");
};
$("status").textContent = "网页试用";
preview();
list();
load(0);
