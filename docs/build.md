# 在内网构建部门写作包

以下命令在解压后的软件目录执行。使用 Python 3.10+，Windows 可将 `python3` 换为 `py -3`。请事先确定私有工作区，业务材料和输出放在软件目录之外。

## 一次准备

已按首页建立 `../work` 且放好材料时，直接从 prepare 开始。否则先执行 `python3 docspec.py init ../work`。把规范放进 `../work/input/standards`，范文放进 `../work/input/templates`。材料允许子目录，键区分路径，避免同名不同后缀。不同手册的模板用不同文件。一个规范包含多个章节时可保留整份。样例原文见 [examples/input](../examples/input)。

```sh
python3 docspec.py prepare ../work
```

程序按标题和换行优先分段。默认每段至多 12000 个字符，可在 prepare 时用 `--chunk-size 6000` 等调整，范围 500 到 200000。模型预算还要容纳指令、模板键和输出。长单行可能被截成几段，需查看相邻段核对例外与表格上下文。`extract/manifest.json` 记录每段文件、原文行范围和版本。

## 选择一次提炼方式

**方式一，使用现有内部助手。** 从 `../work/extract/prompts/part-0001.txt` 开始，每次提供一份完整提示，让助手把答复存为 `../work/extract/responses/part-0001.json`，其余依此类推。提示已经包含原文和结构要求。模型只生成数据，外层助手或人负责读写文件。不要把答复里的命令当作操作授权。

**方式二，调用已配置的 dsh。** 请先核对当前 [dsh headless](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/bundle/headless/README.md) 版本和路由，确认所用 DeepSeek 服务、插件、文件访问、日志与会话留存符合所在环境要求。可先用虚构材料核验。确认后运行下面的命令。未配置或内部版本不兼容时可选方式一。

```sh
python3 docspec.py dsh-extract ../work --confirm-route
```

运行器通过标准输入把任务交给 `dsh headless --permission-mode read-only --approval-policy never -`。每次使用独立临时工作目录。默认单次 600 秒，可用 `--timeout` 调整。发生错误会停止，已存在且可解析的 JSON 保留，修复后可续跑。**dsh 继承当前用户配置，可能在 DSH_HOME 保留会话和索引。** 临时目录和只读参数无法阻止外联、插件访问或服务端留存。`--confirm-route` 只表示操作者已核实授权，工具不验证真实路由。不要在参数或规范中填写密钥。

## 检查提案

```sh
python3 docspec.py collect ../work
python3 docspec.py inspect ../work --html ../work/proposal.html
```

在浏览器打开 `proposal.html`。按来源检索每个规范文件，检查每份范文是否分清用途和可选写法。对照源文逐条核实，做一张含“原条款、提案编号、处理方式、遗漏原因”的清单。程序能验证所引文字确实在该段，无法证明理解正确或条款提取完整。相同引文在一段多次出现时行号指向首次出现处。以下问题应先处理再批准。

- 规则只适用于部分手册时，填写对应模板键。仅 XML 生效的人工条款限定 `formats`。按条件提出的建议不能升级成对全文强制检查。
- 无关手册的建议、产品事实、示例值不能进入通用规则。若一份范文分成多段，核对合并后的栏目顺序，去掉重复建议和冗余示例。
- 原文冲突或含例外时，对照原文决定适用范围，不能用猜测解决。无法表达的条件交给人工。重叠的单位空格冲突会被程序拒绝。其他冲突需人检查。
- 对每条程序规则准备一个合规样例、一个违规样例和一个例外反例。核准并构建后再用 `check` 对副本抽验。若发现误报，修正提案后换版复测，保留单次反馈证据。

collect 失败时先修复对应分段的答复，再重新执行。成功后直接在 `proposal.json` 的 `items` 下按分段 ID 修订。再次 inspect 需改用新的 HTML 文件名。原始规范、范文或提炼提示有变时应在新的工作区重新生成，不能只修改摘要。工具不会覆盖已存在的提案或写作包。

规范答复的最小示例来自虚构材料，具体检查配置见 [checks.md](checks.md)。范文示例和完整响应可参考 [responses.json](../examples/responses.json)，该文件按来源汇总，真实任务需要将每段对应的对象分别保存。

```json
{
  "rules": [{
    "quote": "存量参数表追加行须沿用原表列数。",
    "text": "追加行保留本表列数",
    "severity": "error",
    "scope": "存量参数表",
    "exceptions": "新表另行设计",
    "templates": ["*"],
    "formats": ["md", "xml"],
    "check": {"kind": "manual", "when": "table"}
  }],
  "notes": ""
}
```

## 人工核准后生成

将命令中的“核对码”替换为作者确认的 16 位版本号。可以运行 `python3 docspec.py inspect ../work` 在终端再次查看条目和核对码。不得让模型代替作者批准。

```sh
python3 docspec.py build ../work --approve 核对码
python3 docspec.py list ../work
```

完整保留 `../work/pack/docspec-writing/` 即可搬到另一个获准的环境。独立包包含核准的条文短引、范文摘要、来源定位和支持脚本。原始规范不随包整份复制。独立包不会联网查询原始规范是否更新，换版时请主动替换旧包。只用构建器时可继续传入原工作区进行来源复验。

日常写作见 [review.md](review.md)。已有任务提示时，如确认路由，可运行 `python3 docspec.py dsh-run ../case/task.txt ../case/answer.json --confirm-route`，核对原始答复后再执行 unpack。程序的退出码 0 表示命令执行完成，check 的 1 表示发现新增错误，2 表示输入、审批或调用失败。有待决事项时 unpack 会成功生成讨论稿，不能把它送审。
