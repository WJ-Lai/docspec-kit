# 在资料设计时逐处批准改动

先把原稿和完整候选稿放在获准使用的本地目录。评审人要能同时看到任务范围、产品依据和设计说明。遇到缺失事实、规范冲突或范围争议，先解决待决项。只拿到候选稿时，程序无法判断这些前提是否满足。

## 1　生成评审目录

以下示例在工具根目录运行，`../work` 是已构建的工作区，`../case` 放本次资料。把“用户指南”换成所选范文的完整键。通过 `--prompt` 关联的任务在设计、评审和导出时须使用相同模板。只有未关联的人工稿且全部为通用规则时可以省略 `--template`。

- 原文模式在下列命令中统一把 `../work` 换为 `../work/quick`。读全部正式规范和一份范文，不自动检查风格，评审时逐份核对。
- 完整工作区默认按已核准的提炼结果写。若需模型阅读原文，只有 design 另加 `--read-originals`，后续仍传 `../work`。保留原工作区至导出，任务会关联原始材料及核准包。不会自行换成较短材料。
- 使用独立写作 Skill 时在包根目录执行，将 `python3 docspec.py` 换成 `python3 scripts/docspec.py`，将工作区参数 `../work` 换成 `.`。没有完整原文时不能选 `--read-originals`。

**使用模型答复**时，先生成任务。只把 `task.txt` 给获准的模型或助手，按提示要求把答复保存为 `../case/answer.json`。核对答复确实对应这次任务，再运行后两条命令。

```sh
python3 docspec.py design ../work --template 用户指南 --task "新增容量上限一行，其余内容不变" --original ../case/original.md --facts ../case/facts.md --out ../case/task.txt
python3 docspec.py unpack ../case/answer.json ../case/draft-01 --prompt ../case/task.txt
python3 docspec.py review ../work ../case/original.md ../case/draft-01/candidate.md ../case/review-01 --template 用户指南
```

- 在本地保留 `task.txt.task.json`、任务原件、原稿、产品依据和整个草稿目录。相对路径关系须保持不变。XML 任务在 `unpack` 时加 `--format xml`，生成的候选稿名为 `candidate.xml`。
- 先读 `design.md`。有待决事项时只生成 `incomplete.txt` 供讨论，程序会拒绝评审。补齐依据后，用新文件名和目录重新设计。不要手改 `draft.json` 或把待决稿改名送审。
- `--prompt` 把任务、原稿、产品依据、模板、格式和写作包版本与设计说明和候选稿关联。评审和导出各核对一次。若省略，程序只能核对拆分时的设计说明、格式和候选稿，评审人须另行核对任务与依据。

### 存量 XML 只改指定行

假设第 13 行是允许追加的位置。请先核对实际行号，所有行号按原稿计算，CR、LF、CRLF 各算一次换行。以下三步中只有模型写答复时需要读取 `task.txt`。以原文模式为例。

```sh
python3 docspec.py design ../work/quick --template 用户指南 --original ../case/original.xml --facts ../case/facts.md --task "只在表体末尾新增一个档位" --table-row-after 13 --edits-only --out ../case/task.txt
```

让内部模型按任务提示生成答复。增行时的虚构示意如下，实际文字和列序由原表、产品依据和确认的规范决定。

```json
{
  "design": "第 13 行后增加一行。保留两列，范文多出的示例列不适用于本表。",
  "edits": [{"line":13,"text":"        <row><entry>基础档</entry><entry>容量上限为 8 GB。</entry></row>"}],
  "risks": [],
  "pending": []
}
```

```sh
python3 docspec.py unpack ../case/answer.json ../case/draft --format xml --prompt ../case/task.txt
python3 docspec.py review ../work/quick ../case/original.xml ../case/draft/candidate.xml ../case/review --template 用户指南
```

- `--table-row-after N` 只允许在指定的完整表格行后追加一行，沿用列数。适用于首尾竖线完整的简单 Markdown 表格，或独占行、同宽、无合并的常见 XML 表格。不会替作者改列名、补图片路径或验证列含义。复杂表格请在完整副本中单独处理，交人和平台检查。
- `--keep-row-indent` 仅可与 XML 的 `--table-row-after N` 一起用。若该手册要求新增行沿用指定行的缩进，则在 design 或未关联任务的 review 启用。对比两行开标签前的空格与制表符，多行元素也取开标签。不会调整旧行或单元格内部缩进。
- `--insert-after N` 只插入整行。新增多行时按顺序写多项，`line` 都为同一锚点 N。文首为 0。`--allow-lines 5,8-9` 只允许对相应原稿行做等行替换，每个行号最多一次。三种限制互斥，未确认的行号请勿猜测。
- `--keep-xml-structure` 对原有 XML 比较元素标记、属性和注释等。保护结构时不能再添加表格行。新增整篇、授权范围不明确或需要重新分行时使用全文模式，人工复核范围。
- 仅当已有原稿并已明确一个行限制时选用 `--edits-only`。它会保留未改处的字节，要求答复为 `edits` 数组，禁止多写 `candidate`。每项 `text` 包含缩进与全部行内标记，不带换行符或 BOM。无改动返回空数组。未决时 `pending` 写原因且 `edits` 为空。拆分必须用关联的 `--prompt`。全文模式使用 `candidate`。
- 只改动行模式会在拆分时拒绝越界或错列。全文候选稿仍可在评审页查看和拒绝越界块。所有情况仍需核对许可行内的事实与措辞。原材料过长时 `design --max-chars 12000` 可按完整字符数控制预算。超出后拆分任务或重新选择材料，程序不自行截断。

**人工直接提供候选稿**时，改用下面的命令。独立候选稿放在草稿目录之外，评审页会标明未关联的材料。

```sh
python3 docspec.py review ../work ../case/original.md ../case/candidate.md ../case/review-01 --template 用户指南
```

- 输入须为 UTF-8 普通文件。新写文档用空文件作原稿。原稿或候选稿的扩展名为 `.xml`、`.dita`、`.ditamap` 时按 XML 评审，其他按 Markdown 处理。也可显式指定 `--format xml` 或 `--format md`。
- 评审目录必须尚不存在。原稿、候选稿和评审目录在导出前都保留在原位置。该目录包含正文和检查结果，应和原材料同等保管。
- 打开 `review.html` 即可离线查看。每一项显示位置、完整原文与拟稿。空侧表示插入或删除。展开“查看空格与换行”可核对 JSON 字符串中的制表符、换行、末尾空格、零宽字符与文字方向控制符。结合 `changes.diff` 看相邻上下文。
- 每个连续变更块共用一个决定。若只有部分文字可接受，请重新拟稿。模型答复重新拆分到新目录，人工稿可调整候选副本，然后重新评审。压成一行的 XML 和整篇新稿可能只有一个块。零差异时不会额外生成建议。

## 2　由人选择

先看新增问题，再决定各处是批准还是拒绝。新增错误会阻止含该错误的结果导出。拒绝对应改动后可以重试。历史问题独立列出，无需为了本次导出一并修复。若有人工核对项，同一来源行可能合并展示，展开后可看每条要求、例外和引文。没有适用规则时会显示覆盖缺口。局部提醒都要结合原值核实。核对所选内容后再勾选页面底部的确认框。改选会清除确认状态。

选择只保留在本页。关闭前点“导出审批单”，把下载的 `decisions.approved.json` 放入示例中的 `../case`。浏览器无需联网，也不会自动改写工作区。

不使用浏览器时，阅读 `review.md`，直接编辑评审目录中的 `decisions.json`。保留原有版本和编号，把每个 `pending` 改成 `approve` 或 `reject`。只在已有 `manual_checked` 字段时，核对完毕后将它设为布尔值 `true`。下例仅示意字段，勿粘贴示例编号代替实际编号。

```json
{
  "review_id": "本次评审的完整摘要",
  "decisions": {
    "C001-537ae22577": "approve",
    "C002-91ff155f64": "reject"
  },
  "manual_checked": true
}
```

## 3　导出新副本

```sh
python3 docspec.py apply ../work ../case/original.md ../case/review-01 ../case/approved.md --template 用户指南 --decisions ../case/decisions.approved.json
```

直接填写了 `decisions.json` 时，省略 `--decisions` 及其路径。`--template` 必须和生成评审目录时一致，即使两个模板使用相同规则也不能换用。输出文件必须尚不存在。

上面的原文模式 XML 示例应改用这一条。

```sh
python3 docspec.py apply ../work/quick ../case/original.xml ../case/review ../case/approved.xml --template 用户指南 --decisions ../case/decisions.approved.json
```

程序核对原稿、候选文件、`candidate.txt` 快照、整份编译后的写作包、关联材料、`changes.json` 清单和展示文件。即使适用规则没有变化，换版范文也会使旧审批失效。缺项、重复键、过期版本或不明编号均会阻止导出。程序只把批准块的确切文字放回原稿相应位置，保留未改处的字节和换行，不调用模型。之后重新检查组合结果，避免只批准半对 XML 标签或半个代码块。未通过时，根据报错改选，或重新拟稿并评审。

## 验证边界

- Markdown 检查顶层代码围栏，不覆盖所有扩展语法。XML 检查良构性，拒绝 DTD。已有文档的元素结构或属性改变时，会要求人工核对标识符、引用、复用和条件。程序无法验证外部引用是否可达、所有表格关系、产品事实或真实发布效果。
- 版本记录用于防止误用旧文件，无法证明答复来自哪一次模型调用、认证批准人身份或判断正文是否超出业务授权。单独复制出的纯文本也不携带原任务的状态。只使用可信工具在本地生成的记录和评审目录。审批文件交接、权限和留痕按所在环境的流程处理。
- 最终副本仍应在授权平台预览和验证。这里没有连接 IDP、发起合入或发布。
- 软件升级可能改变检查和评审页面。用生成审批单时的同一版本导出，或在新版重新评审。
- 部分批准若使相邻行合并，或原本结构未变的 XML 出现新的元素和属性变化，会停止导出。请以希望保留的组合重新拟稿、核对和批准。在导出前仍须复查跨块引用和 ID 的唯一性。
