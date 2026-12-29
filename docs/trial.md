# 在核准前试跑

**已收到独立写作包**时，跳过下面的构建器演示和修改提案步骤，在包根目录执行 `python3 scripts/docspec.py trial . --cases ../case/tests.json --out ../case/试跑1`。也可只扫描拟稿，使用 `python3 scripts/docspec.py trial . --template 用户指南 --original ../case/original.xml --candidate ../case/candidate.xml --out ../case/试跑2`。请换成实际模板键。独立包没有 preview、原始工作区或提案编辑命令。

同一条规范可能要求“数字和计量单位之间有空隙”，同时又要求配置原值照录。先看检查器实际会给作者看什么，再决定该不该启用提醒。

## 不用自己的材料也能试

在软件目录运行，路径含空格时请加引号。

```sh
python3 docspec.py preview ../try-docspec
```

打开 `../try-docspec/index.html`。里面的固定虚构目标是给两列参数表增加一行。核对页列出规范出处和自动检查的范围，试跑页分别展示三项成功和一个漏报，另有两份不应被打扰的合规稿。演示中英文单位只配置了 GB 和 MB，`2TB` 不会触发提醒。批准页对新增表行和越界润色分别给出原文和拟稿。

想确认漏报能否修好，可以**在新目录**重做一个虚构练习。先用 `init` 建新工作区，再复制虚构演示的 input，执行 `prepare` 后仅复制演示的 `extract/responses/*.json` 到新工作区同名目录。运行 `collect` 后，把 `proposal.json` 对应规则的 `check.probe.units` 改为 `["GB","MB","TB"]`，保留已提炼的范围和依据，另行核对 scope 是否也要更新。用原先的 tests.json 复跑，预期从三对变成四对都通过。改过的题只说明回归已修复，下一轮可靠性应另取例子。

## 扫描自己的提案

完成 `collect` 后即可运行。WORK 代表原始工作区目录，程序会核对来源、提示清单、提案及随附样例。若要复核已经发出的独立包，将 WORK 换成包目录。原文模式尚未提炼规则，不能用它做这项测量。

```sh
python3 docspec.py trial ../work --template 用户指南 --original ../case/original.xml --candidate ../case/candidate.xml --out ../case/试跑1
```

查看输出目录中的 `trial.html`。每类列出来源、例外和具体位置，历史项、人工项单独显示。`trial.json` 保留清单和位置。没有原稿可省去 `--original`，整篇将按新增处理。没有公认的正确答案，报告只展示提示，不能计算误报率或合格率。试跑不会修改提案、批准或合入任何文档。

## 用另一组有答案的正误例

独立准备不在提炼输入中的实际场景或虚构场景。最好先让不知道工具结果的人写出原稿、错误稿、合规稿和目标，并标出必须保留的例外。示例可放进 `../case/tests.json`。请将模板键改为真实存在的名称。

```json
{
  "cases": [
    {
      "id": "数值与代码同句",
      "template": "用户指南",
      "format": "md",
      "kind": "unit_gap",
      "before": "旧值为 3GB。",
      "bad": "旧值为 3GB。\n本次容量 16GB，示例 `size=16GB`。",
      "good": "旧值为 3GB。\n本次容量 16 GB，示例 `size=16GB`。",
      "target": "本次容量 16GB"
    },
    {
      "id": "图题句号",
      "template": "用户指南",
      "format": "xml",
      "kind": "caption_end",
      "before": "",
      "bad": "<topic><fig><title>实例连接示意。</title></fig></topic>",
      "good": "<topic><fig><title>实例连接示意</title></fig></topic>",
      "target": "。"
    }
  ]
}
```

```sh
python3 docspec.py trial ../work --cases ../case/tests.json --out ../case/试跑2
```

- `format` 只能为 md 或 xml。`kind` 为 [检查方式](checks.md)中的具体类型，例如 unit_gap、quantity_group、heading_end、caption_end、xml_attr、forbid。manual 本身没有自动位置，不能测成通过。指定的类型在这篇手册和格式中未启用会显示未覆盖。
- `xml_children`、`xml_required` 的 `target` 填可独立解析的完整父元素，限 160 字符。示例是 `<fig><image href="demo.png" alt="首页"/></fig>`。合规稿必须保留父元素的名称和属性，目标前后原始文字及行尾逐字相同。不能把提炼时的错误片段换个外层标签再当独立试题。复杂或过长的父元素用整稿试扫，再由人核对。
- `before` 仅在没有原稿时留空。`bad` 和 `good` 是完整稿，二者只允许一个局部差异。XML 均须良构且不含 DTD。`target` 为错误稿内不超过 160 字符的唯一原文片段，应完整覆盖命中，可向两侧补足最少的定位上下文。XML 属性题用完整开始标签。跨标签拆开的数字、字符引用和多位置组合修订不能可靠地用原文单段计分，应拆题或人工判定。
- 自动通过要求错误稿在标注位置只新增一次相符提示，合规稿没有新增提醒，历史问题类型与值一致。数量分组、单位空隙和时刻须与该检查器的具体建议相符。其他类型需核对改动限于对应片段，且由人确认参考答案成立。本工具不能自动证明语义等价。需要先判定是否为原值的情形不记通过。
- 编译例子只检验配置可用。去除首尾空白、统一换行后重复使用其中的坏稿，或同批同模板同格式同类型重复坏稿，均不得再次得分。近似改写仍可能是同源材料，需要人检查。零误报不能说明没有漏报。
- 退出码 0 表示运行完成且给定的独立例子符合预期。只扫描无答案稿时，完成也返回 0。有例子未通过、合规稿出现新提醒或所选类别未启用时返回 1，并保留报告。输入不合法、来源变化或输出已存在返回 2。要用新增硬错误阻止流程，请运行 `check` 和 `apply`。

## 专门测量误报

在同一 JSON 的 `cases` 旁添加 `controls`，也可只用下面的结构，运行同一条 `trial --cases` 命令。`before` 为原稿，整篇新建时填空字符串。`good` 需有变化，`why` 说明为什么合规。`kind` 标出期望启用的检查类别。

```json
{
  "controls": [
    {
      "id": "机器值",
      "template": "用户指南",
      "format": "xml",
      "kind": "unit_gap",
      "before": "",
      "good": "<p>策略标识符为 <code>limit-8GB</code>。</p>",
      "why": "标识符需照录，不得在 8 和 GB 之间添加空格。"
    }
  ]
}
```

分别看有新增提醒的合规稿篇数、总提醒处数和没有启用同类检查的篇数。任何新提醒都计作打扰，历史问题另列。启用了同类检查也可能漏掉某个单位或某一处文本。只给合规稿不能得出漏报率。对照稿请独立准备，不要重复提炼样例、另一题的合规稿或同批题号。

每次修订提案后重新生成核对页，按新版本确认。建议记录试跑集、规则和手册版本、每类误报、漏报、人工核对负担。同一类问题反复出现时再扩大检查范围。
