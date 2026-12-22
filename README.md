<a href="https://bmrecog.top/download"><img src="assets/birdmeet.svg" width="100%" alt="BirdMeet 鸟遇 · 点击下载鸟遇 App"></a>

<h2 align="center"><a href="https://bmrecog.top/download">下载鸟遇 App ↗</a></h2>
<p align="center">Android　·　iOS　｜　蜂鸟自然</p>

# BirdMeet Agent · 电脑端个人观鸟助手

在电脑上选中这次观鸟的照片文件夹。先核对鸟名，再按日期、地点或鸟种归档。下一次复习时，灵感会从你亲自拍过、确认过的照片里出题。

**[下载电脑端 v0.7.0 · 含识图模型](https://github.com/lithromantee-cloud/birdmeet-agent/releases/download/v0.7.0/BirdMeet-0.7.0-with-model.zip)**　·　[网页试用](https://lithromantee-cloud.github.io/birdmeet-agent/?v=0.7.0)　·　[更新日志](https://github.com/lithromantee-cloud/birdmeet-agent/releases)　·　[非商业许可](#许可与署名)

| 想做什么 | 电脑端怎么用 |
| :--- | :--- |
| **从一批照片中认鸟** | 选择照片或文件夹，本机模型给出最多五个候选。可用自备 YOLO 自动框鸟，用个人区域名录缩小范围。 |
| **整理原片** | 确认鸟名后，按鸟种、日期或地点新建副本。原图保持不变。 |
| **用自己的记录练习** | 从已确认的照片、拍摄月份、地点和周边记录出题，答完可查看依据。 |

> **网页试用**使用虚构样本和你当页填写的线索，刷新即清空。照片识别请使用电脑端，需要 Python，下载包约 98 MB，不附带数据库。

## 安装桌面照片版

下载 [程序与鸟遇模型合并包](https://github.com/lithromantee-cloud/birdmeet-agent/releases/download/v0.7.0/BirdMeet-0.7.0-with-model.zip)，解压后进入含 README 的目录。已有源码时可单独下载[模型包](https://github.com/lithromantee-cloud/birdmeet-agent/releases/download/v0.6.0/birdmeet-dino-v7.zip)，把解压的 birdmeet-dino 文件夹放到源码根目录。推荐 Python 3.11 或 3.12，使用 CPU。

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-photo.txt
python -m birdmeet --web --vision ./birdmeet-dino
```

Windows 使用 `py -m venv .venv` 和 `.venv\Scripts\activate.bat` 激活 cmd 环境。打开 [本机网页](http://127.0.0.1:8765)。可附加 `--data ../birds.csv --observations ../observations.sqlite --library ../field-guide`。只安装 Pillow 并省略 --vision 时可手动标注。

## 照片识别与整理

<details>
<summary><strong>配置 YOLO、接入区域名录、批量处理照片</strong></summary>

## 自动选框与区域重排

两个选项可单独使用。默认对原图居中分类，在全球范围取前五。合并包包含鸟遇 DINOv2 和类别标签，不含 YOLO 权重、区域库或个人照片。

### 让模型先找鸟

准备可信的 COCO 80 类检测 ONNX，使用原始输出 [1,84,N]、类别 14 为鸟。已验证 YOLO11n 动态尺寸导出。先在鸟遇环境安装 `python -m pip install opencv-python-headless`。如果已有 ONNX，直接给启动命令追加 `--yolo ../yolo11n.onnx`。

如需从已有的 yolo11n.pt 转换，请在权重目录用独立环境执行以下命令。请先核对 [Ultralytics 许可](https://www.ultralytics.com/license) 和 [导出说明](https://docs.ultralytics.com/modes/export/)。第三方权重及导出件遵循其自身条款。

```sh
python -m pip install ultralytics onnx
yolo export model=yolo11n.pt format=onnx imgsz=640 dynamic=True simplify=False opset=17 device=cpu
```

长边超过 640 像素时自动选置信度最高的一只鸟，同分取首框。阈值 0.25，按类去重的 IoU 阈值 0.7，最多 300 框。沿用原服务的颜色通道顺序。方框边长增加 15%，越界裁断后补黑边，再送入分类器。黄框标的是取图范围，检测置信度只表示是否检测到鸟。未检出时不给物种候选，可关闭自动选框再导入。较小图片直接分类。

### 接入自己的区域表

在项目外创建 UTF-8 的 regions.csv。以下仅示意列格式，实际使用请提供完整名录。

```csv
country,subregion,scientific_name
示例区,北区,Anas platyrhynchos
示例区,北区,Sitta europaea
示例区,南区,Anas platyrhynchos
```

country 可用国家或自定一级区域。subregion 列可省略。也支持原版结构的自备 JSON，species 为学名数组，continents 下每个 countries 项用 en 命名，其 subs 项含 en 和 sp（学名数组的零基索引）。使用以下命令回到鸟遇环境运行。

```sh
python -m birdmeet --web --vision ./birdmeet-dino --yolo ../yolo11n.onnx --regions ../regions.csv
python -m birdmeet.album ../photos ../sorted --vision ./birdmeet-dino --yolo ../yolo11n.onnx --regions ../regions.csv --country 示例区 --subregion 北区
```

网页先选区域再导入，设置按批次保留。命令行批处理指定区域表时需选一级区域，省略分区会合并该区域所有记录。学名去重后与 labels.txt 精确匹配，页面显示匹配数与总数。区域未匹配任何类别时不能使用。先从全部 10,868 类中排除名录外物种，再按原始得分取前五，不足五种按实际数量展示。名录不完整可能排除正确答案。展开全球前五进行对照，必要时切回全球重试。

选区不触发 GPS、地图或联网查询。导出清单包含选区、全球候选和选框信息，请保存在本机。选框坐标为处理 EXIF 方向后的原图像素，顺序为左、上、右、下。归档仍复制未裁切原片。

## 从照片到复盘

1. 选择单张、多张或文件夹。支持 JPEG、PNG、WebP，单张不超过 48 MiB、8000 万像素。每张依次送到本机 Python 进程。可暂停队列、继续、筛选待核对项和重试失败项。暂停会等当前图片完成。缩略图保留在页面内，大批量建议分批或使用命令行。
2. 点选前五个候选之一，或手动输入鸟名，再点“确认鸟名”。即使没有鸟也可能返回候选，拿不准时请留空。学名与名录 sciName 精确匹配时优先显示 nameZh。默认按短边保留 87.5% 居中裁切，可用 `--crop 0.70` 调整。小鸟或边缘主体建议先准备主体裁切副本。
3. 日期来自 EXIF DateTimeOriginal，也可以手填。地点可写“家附近”等别名。只有提前勾选 GPS 并接入观察库时，才用原图坐标和原拍摄月份在本机查周边记录。修改日期或别名不会改写原始查询。照片、坐标不会发送给地图或聊天模型。
4. 导出 JSON 清单，刷新后可先导入清单再选择原图。按文件内容匹配，重新计算候选，恢复确认鸟名、日期、地点别名。清单含文件名、内容摘要和标注，请自行保管。复盘记录另存于当前浏览器。照片队列和未导出的标注刷新即失效。
5. 桌面 Chrome 或 Edge 可点“整理副本”选择输出位置。每次新建独立文件夹，可选鸟种/日期、日期/鸟种或地点/鸟种。未确认归为待核对，失败项不复制。原图及副本保留 EXIF，分享前请检查定位。浏览器不支持目录写入时请用下方命令。

### 批量命令

```sh
python -m birdmeet.album ../photos ../sorted --vision ./birdmeet-dino
python -m birdmeet.album ../photos ../sorted --review ../birdmeet-review.json --order species
```

第一条批量预测，所有未确认照片会复制到待核对文件夹。第二条按已核对的清单整理。也能合用 --vision 和 --review。输出位置须在输入目录外，每次单独生成一个批次和 review.json（含失败项）。请预留原图副本空间。order 可填 species、date、place。仅以清单的 confirmed 字段作为确认依据。

</details>

<details>
<summary><strong>设置灵感的出题来源与本地反馈</strong></summary>

## 灵感读什么

出题先勾选数据源。没有固定题库，也不会把模型预测、聊天回答或缺记录当作鸟类事实。

| 来源 | 如何接入 | 出题依据 |
| --- | --- | --- |
| 照片与确认标签 | 至少确认两种不同的鸟 | 看照片回忆自己的标注。作答时暂时隐藏照片列表 |
| 日期与地点 | EXIF 或手填两种不同的月份、地点别名 | 回想具体照片的月份或地点 |
| 周边记录 | 接入 SQLite，手选观察地和月份或在选择照片前允许读取 GPS | 比较同一半径、同月两种鸟的记录数，平局不比较 |
| 个人名录 | --data CSV 或索引目录 | 对照名录实际标注的主色、局部标记、外形或动作 |
| 自填观察 | 每行填写「鸟名 &#124; 地点别名 &#124; 月份 &#124; 鉴别要点」，至少两行，可留空后三项但保留分隔符 | 用不同鸟名与实际记录的特征配对，或回忆记录月份和地点。冲突信息跳过 |

每道题显示来源，作答后显示依据。勾选范围内资料不足会提示补充。个人 Markdown 资料仅供主动检索，不会被自动扫描出题。公开试用的自填资料只在页面内处理，请避免填写敏感信息。

## 反馈和公开数据调参

本地网页默认关闭统计。勾选后仅在当前页面按照片内容去重，比较已确认名称与候选名称。导出的汇总只有模型版本、裁切参数、确认数量、首位匹配数、前五匹配数和其他数量。名称按字符串比较，异名与手填译名可能计入其他。关闭选项或刷新即清空，不自动上传或训练。

公开数据评估和用户纠错分离。准备 CSV，表头为 `path,scientific_name,license,split`。每行指向授权已核对的本地 CC0 图片，学名与 labels.txt 一致。预先将不同观察分到 val、test，防止同一连拍跨组。程序校验许可字段和文件级重复，不能代替来源核查。

```sh
python -m birdmeet.calibrate ./birdmeet-dino ../public.csv
```

按验证集首位命中数选择裁切比例，平局比较前五命中数。在留出组对照默认值，只输出汇总，不改权重。见[模型卡及小样本结果](MODEL.md)。

</details>

## 个人数据与扩展

<details>
<summary><strong>使用文字线索识鸟，创建 CSV 名录或接入索引</strong></summary>

## 纯文字模式（Python 3.10+，仅需标准库）

下载并解压仓库，在包含 README 的目录运行最后一条命令。使用 Git 时可运行以下三行。

```sh
git clone https://github.com/lithromantee-cloud/birdmeet-agent.git
cd birdmeet-agent
python3 -m birdmeet --web
```

打开 [本机网页](http://127.0.0.1:8765)，按 Ctrl+C 停止服务。端口被占用时可加 `--port 8766`，以终端显示的地址为准。

- **复盘一次观察**是主入口。粘贴笔记后点击“核对候选”。在同一个输入框里修正或补充线索，再次核对。点击“换一只”清空线索和地点。没有名录时仍可整理原文。
- **整理复盘**会生成可编辑草稿，分列观察原文、待核实候选及追问。保存前请自行补充观察日期与结论。点击“保存到本机”才会写入当前浏览器的本地存储，旧版手记仍可在原地址和端口下找回。数据未加密，清理网站数据前请先导出 Markdown。
- **补充资料**按启动参数显示。配置观察库后可选当时的地点与月份，配置资料目录后可展开个人资料。检索按完整文件名匹配本地 Markdown，例如“湿地有什么观察要点”可匹配 `湿地.md`。只查指定目录顶层，最多显示三个文件，每个摘录前 1200 字。

## 用两条虚构记录试试

把下面三行另存为 UTF-8 文件 `birds.csv`，放在仓库的上一级目录。示例甲、乙仅用来演示鉴别过程。

```csv
id,nameZh,size,color,body_pattern
a,示例甲,2,白色,黄嘴
b,示例乙,2,白色,红嘴
```

```sh
# 网页模式（如已启动服务，先按 Ctrl+C）
python3 -m birdmeet --web --data ../birds.csv

# 或使用终端对话
python3 -m birdmeet --data ../birds.csv
```

1. 输入「麻雀大小，白色」，两条记录都会出现。助手会问嘴色更接近红还是黄。
2. 网页中将原文补充为「麻雀大小，白色，黄嘴」后重新核对。终端模式只需追加「黄嘴」。示例甲排到第一。
3. 在终端模式输入 `/new` 清空线索，换一只鸟。输入 `/quit` 退出。

也可以单次查询，或查看全部标准特征词。

```sh
python3 -m birdmeet --data ../birds.csv "麻雀大小，白色，黄嘴"
python3 -m birdmeet --fields
```

## 整理自己的名录

一行一个鸟种，使用有权使用的资料。建议先录入常去地点的易混种。缺失的特征留空，多个值用半角竖线分隔。表中用标准词，提问时可以用口语。

| CSV 列 | 填法 |
| --- | --- |
| id、nameZh | 必填，分别为唯一编号和中文名。尽量使用不同的中文名，同名或括号标注的色型可能被合并 |
| sciName、familyZh | 可选，学名和科名 |
| size | 单个数字 1–7，依次约为比麻雀小、麻雀、乌鸫、鸽子、乌鸦、鸭、大雁大小 |
| color、body_pattern | 主色和局部标记，如 `黑色\|白色`、`白眼圈` |
| feature、plumage | 外形和羽纹，如有冠羽、纵纹 |
| sighting_major、sighting_minor | 环境和停留位置，如人工绿地区、树木中上层 |
| action、group、diurnal | 动作、集群和活动时段，如攀爬树干、成对、昼行 |

CSV 适配器会在内存中生成索引。只给名字无法按外观检索。名录漏掉真实鸟种时，排第一的候选也可能是错的。请结合照片、图鉴和更多观察核实。每轮描述一只鸟，回答追问时尽量说完整特征，例如「黄嘴」。

## 已有 BirdMeet 格式索引

```sh
python3 -m birdmeet --data ~/my-bird-index --province 北京 --month 5 "公园里，麻雀大小，黑白色"
```

目录中需要 `bird_index.json`，顶层 `birds` 按字符串编号保存鸟种对象（含 `nameZh`），其余特征列为「标准值 → 编号数组」的倒排索引。以下是最小结构。

```json
{"birds":{"a":{"nameZh":"示例甲"}},"size":{"2":["a"]},"color":{"白色":["a"]}}
```

同一目录可另放匹配版本的 `contrast_index.json`（对比信息）、`spoken_postings.json`（口述特征召回，需匹配索引摘要）、`family_name_map.json` 和 `ecological_group_definitions.json`（类群解析）。缺少这些文件会限制相应能力。省份和月份只适用于带分布信息的目录索引。普通 CSV 请省略这两个参数。

</details>

<details>
<summary><strong>接入观察数据库、地图、个人资料和大模型</strong></summary>

## 按地点和月份查看附近鸟种

可在本地网页的「观鸟灵感 → 核对观察地与月份」输入 WGS84 经纬度，选月份和半径（最多 200 公里），点击「查看附近记录」。启动参数示例：

```sh
python3 -m birdmeet --web --data ../birds.csv --observations ../observations.sqlite --geocode
```

- 可选的 `--geocode` 启用 [Open-Meteo 地名查询](https://open-meteo.com/en/docs/geocoding-api)（GeoNames 数据）。只有点击查询时才将输入的地名发给该服务。选择同名地点时请检查省市和坐标。城市中心无法代表具体观鸟点。省略该参数即可手填坐标，不需要联网。
- `--observations` 指向自备的 SQLite 文件，程序只读。每行代表一次观察，bird_id 对应名录 id，月份取观察当地月份。请预先去重，并将坐标统一为十进制度。参考表结构如下。

```sql
CREATE TABLE observations (
    bird_id TEXT NOT NULL,
    latitude REAL NOT NULL CHECK(latitude BETWEEN -90 AND 90),
    longitude REAL NOT NULL CHECK(longitude BETWEEN -180 AND 180),
    month INTEGER NOT NULL CHECK(month BETWEEN 1 AND 12)
);
CREATE INDEX observations_by_month ON observations(month, latitude);
```

查询按球面距离汇总历年同月记录，仅列出名录内鸟种，按记录条数展示前 30 种。随后筛选候选时，匹配的鸟种会附加附近记录数。这里保留原引擎排序，观测频次受采样影响，不能当作出现概率或排除证据。只有地图接口时只提供坐标，无法推断鸟种。仓库不包含真实观察库。

## 可选的个人资料与模型

```sh
python3 -m birdmeet --web --data ../birds.csv --library ../field-guide
```

请只指定愿意在本机展示的资料目录。网页只监听 127.0.0.1，无账号验证，同机其他进程也可能访问。默认仅展示原文。需要模型整理时，先启动本机 Ollama，在上述命令后加 `--model 本机模型名`，展开“查阅个人资料”并勾选整理选项。只有命中资料时才会将问题与匹配摘录交给本机 11434 端口，请使用本地模型。模型回答须对照原文核实。

### 远程模型

本地网页也可连接兼容 Chat Completions 的 HTTPS 服务。在启动环境中用密钥管理工具设置 `BIRDMEET_MODEL_KEY`，不要写入代码、网址或命令行参数。下方域名和模型名请替换为供应商提供的实际值。

```sh
python3 -m birdmeet --web --library ../field-guide --model your-model --model-url https://example.org/v1/chat/completions
```

仅当有匹配资料且勾选整理选项时，服务端才向界面标明的域名发送本次问题、匹配文件名和摘录。可能产生供应商费用。请只使用可信服务和允许分享的资料。请勿在共享电脑配置付费接口，本地服务没有账号验证。模型不参与候选排名。若 Python 未配置信任证书，可在虚拟环境中安装 `certifi`，程序不会关闭 HTTPS 证书校验。

</details>

<details>
<summary><strong>配置 MCP、Skill 和静态试用页</strong></summary>

## 可选的 MCP 与 Skill

在独立虚拟环境中安装 MCP 依赖。网页和命令行无须此步骤。

```sh
python3 -m pip install "mcp>=1.12,<2"
python3 -m unittest -v
```

在支持 stdio 的 MCP 客户端中新增以下服务，替换为自己的绝对路径。没有资料目录时删除最后两个参数。使用支持 cwd 的客户端，或让客户端从项目根目录启动命令。

```json
{
  "mcpServers": {
    "birdmeet": {
      "command": "/path/to/venv/bin/python",
      "cwd": "/path/to/birdmeet-agent",
      "args": ["-m", "birdmeet", "--mcp", "--data", "/path/to/birds.csv", "--library", "/path/to/field-guide"]
    }
  }
}
```

工具均为只读。identify_bird 返回候选与追问，bird_inspiration 返回练习和提示，配置资料目录后还提供 bird_reference。工具输出会交给调用方，使用云端客户端前请确认愿意分享相关资料，避免输入敏感地点。

将 [skills/birdmeet](skills/birdmeet/SKILL.md) 整个目录复制到支持 Agent Skills 的客户端技能目录（例如 Codex 的 `~/.codex/skills/birdmeet`），保留已有同名配置。启用后可以说“用 $birdmeet 给我一道观察题”。没有 MCP 时，Skill 也可根据已知的仓库和名录路径调用命令行。

## 更新试用页

在仓库根目录运行 `python3 build_demo.py` 可从虚构示例重新生成 docs。GitHub Pages 发布 main 分支的 docs 目录，请勿把个人文件放入该目录。

</details>

## 范围

本版支持本机照片分类、批量归档和个人观察复盘。不附带物种数据库、照片库、实时鸟讯或云端同步。请把个人数据放在仓库外。提交问题时请用虚构样本替换真实地点和记录。

## 许可与署名

© 2026 蜂鸟自然。软件自 v0.4.1 起按下列范围授权。独立模型包请另见 [MODEL.md](MODEL.md)，DINOv2 原有部分保留 Apache-2.0。

| 内容 | 适用许可 |
| --- | --- |
| 软件代码、网页、测试、MCP 服务和 Skill 集成 | [PolyForm Noncommercial 1.0.0](LICENSE) |
| 本 README 和 [中文特征词表](birdmeet/contracts/r15_ontology_v1.json) | [CC BY-NC 4.0](LICENSES/CC-BY-NC-4.0.txt) |

**软件使用。** 个人非商业观鸟、学习和研究可以使用、修改和分享软件。PolyForm 还明确允许慈善组织、教育机构、公共研究机构、公共安全或卫生组织、环保组织和政府机构使用，不限资金来源或资助所带来的义务。超出许可范围的商业用途须另行取得蜂鸟自然授权。

**软件分发。** 分发软件的任何部分或修改版时，请同时提供[许可全文](LICENSE)或[官方许可链接](https://polyformproject.org/licenses/noncommercial/1.0.0)，并原样保留 [NOTICE](NOTICE) 中的署名行。

```text
Required Notice: Copyright © 2026 蜂鸟自然 · BirdMeet Agent (https://github.com/lithromantee-cloud/birdmeet-agent)
```

**文档与词表。** 仅限非商业使用。分享时请署名「蜂鸟自然」，保留项目链接和 [CC BY-NC 4.0 许可链接](https://creativecommons.org/licenses/by-nc/4.0/)，注明修改情况。

用户导入的数据和第三方依赖不在上述授权范围内。此前已依 CC BY-NC 4.0 授予的权利继续有效，历史版本请查阅对应版本的许可说明。
