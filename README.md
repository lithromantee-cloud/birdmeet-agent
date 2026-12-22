# BirdMeet Agent · 鸟遇个人观鸟助手

**© 2026 蜂鸟自然 · 仅限非商业使用** · [CC BY-NC 4.0](LICENSE)

把你熟悉的鸟种和特征整理成一张表，用中文描述刚看到的鸟。助手会从表中列出最多五个候选，标出支持或冲突的观察线索。如果候选之间有可观察的区别，它会追问一个问题。

**离线运行 · Python 3.10+ · 仅用标准库 · 自备数据**

保留 BirdMeet 的 R1 召回、R1.5 中文解析与重排、R2/R3 追问控制器。仓库只包含代码、通用中文特征词表和虚构测试样本。没有物种数据库、分布记录、照片、模型权重或线上服务。程序不联网，不保存对话。敏感观察请使用交互模式，避免写入终端命令历史。

## 用两条虚构记录试试

下载并解压仓库，或运行以下命令。

```sh
git clone https://github.com/lithromantee-cloud/birdmeet-agent.git
cd birdmeet-agent
python3 -m unittest -v
```

把下面三行另存为 UTF-8 文件 `birds.csv`，放在仓库的上一级目录。示例甲、乙仅用来演示鉴别过程。

```csv
id,nameZh,size,color,body_pattern
a,示例甲,2,白色,黄嘴
b,示例乙,2,白色,红嘴
```

```sh
python3 -m birdmeet --data ../birds.csv
```

1. 输入「麻雀大小，白色」，两条记录都会出现。助手会问嘴色更接近红还是黄。
2. 输入「黄嘴」，示例甲排到第一。每次补充都会合并前面的描述重新计算。
3. 输入 `/new` 清空线索，换一只鸟。输入 `/quit` 退出。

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

## 范围

本版提供文字辅助识鸟。未包含原 App、云端网关、知识库问答、图片识别或观察记录同步。请把个人数据放在仓库外。提交问题时请用虚构样本替换真实地点和记录。

## 许可与署名

© 2026 蜂鸟自然。除另有说明外，BirdMeet Agent 的代码、文档及随附特征词表采用 [知识共享署名—非商业性使用 4.0 国际许可协议](https://creativecommons.org/licenses/by-nc/4.0/deed.zh-hans)（[许可全文](LICENSE)）。本许可不涵盖用户自行导入的数据。

可为非商业目的复制、分享和修改。分享原版或修改版时，请署名「蜂鸟自然」，保留项目和许可链接，标明所做的修改。未经另行授权，不得用于商业目的。

署名示例（请按实际情况填写修改说明）

> [BirdMeet Agent](https://github.com/lithromantee-cloud/birdmeet-agent) © 2026 蜂鸟自然，采用 [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/)。未作修改。
