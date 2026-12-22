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
