# 在资料设计时逐处批准改动

先把原稿和完整候选稿放在获准使用的本地目录。评审人要能同时看到任务范围、产品依据和设计说明。遇到缺失事实、规范冲突或范围争议，先解决待决项。只拿到候选稿时，程序无法判断这些前提是否满足。

## 1　生成评审目录

以下示例在工具根目录运行，`../work` 是已构建的工作区，`../case` 放本次资料。把“用户指南”换成所选范文的完整键。仅使用通用规则时可以省略 `--template`。如果使用独立写作 Skill，可在 Skill 根目录执行，将 `python3 docspec.py` 换成 `python3 scripts/docspec.py`，将工作区参数 `../work` 换成 `.`。

**使用模型答复**时，先生成任务。只把 `task.txt` 给获准的模型或助手，按提示要求把答复保存为 `../case/answer.json`。核对答复确实对应这次任务，再运行后两条命令。

```sh
python3 docspec.py design ../work --template 用户指南 --task "新增容量上限一行，其余内容不变" --original ../case/original.md --facts ../case/facts.md --out ../case/task.txt
python3 docspec.py unpack ../case/answer.json ../case/draft-01 --prompt ../case/task.txt
python3 docspec.py review ../work ../case/original.md ../case/draft-01/candidate.md ../case/review-01 --template 用户指南
```

- 在本地保留 `task.txt.task.json`、任务原件、原稿、产品依据和整个草稿目录。相对路径关系须保持不变。XML 任务在 `unpack` 时加 `--format xml`，生成的候选稿名为 `candidate.xml`。
- 先读 `design.md`。有待决事项时只生成 `incomplete.txt` 供讨论，程序会拒绝评审。补齐依据后，用新文件名和目录重新设计。不要手改 `draft.json` 或把待决稿改名送审。
- `--prompt` 把任务、原稿、产品依据、模板、格式和写作包版本与设计说明和候选稿关联。评审和导出各核对一次。若省略，程序只能核对拆分时的设计说明、格式和候选稿，评审人须另行核对任务与依据。

**人工直接提供候选稿**时，改用下面的命令。独立候选稿放在草稿目录之外，评审页会标明未关联的材料。

```sh
python3 docspec.py review ../work ../case/original.md ../case/candidate.md ../case/review-01 --template 用户指南
```

- 输入须为 UTF-8 普通文件。新写文档用空文件作原稿。原稿或候选稿的扩展名为 `.xml`、`.dita`、`.ditamap` 时按 XML 评审，其他按 Markdown 处理。也可显式指定 `--format xml` 或 `--format md`。
- 评审目录必须尚不存在。原稿、候选稿和评审目录在导出前都保留在原位置。该目录包含正文和检查结果，应和原材料同等保管。
- 打开 `review.html` 即可离线查看。每一项显示位置、完整原文与拟稿。空侧表示插入或删除。展开“查看空格与换行”可核对 JSON 字符串中的制表符、换行、末尾空格、零宽字符与文字方向控制符。结合 `changes.diff` 看相邻上下文。
- 每个连续变更块共用一个决定。若只有部分文字可接受，请重新拟稿。模型答复重新拆分到新目录，人工稿可调整候选副本，然后重新评审。压成一行的 XML 和整篇新稿可能只有一个块。零差异时不会额外生成建议。

## 2　由人选择

先看新增问题，再决定各处是批准还是拒绝。新增错误会阻止含该错误的结果导出。拒绝对应改动后可以重试。历史问题独立列出，无需为了本次导出一并修复。若有人工核对项，逐条核对所选内容，再勾选页面底部的确认框。改选会清除确认状态。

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

程序核对原稿、候选文件、`candidate.txt` 快照、整份编译后的写作包、关联材料、`changes.json` 清单和展示文件。即使适用规则没有变化，换版范文也会使旧审批失效。缺项、重复键、过期版本或不明编号均会阻止导出。程序只把批准块的确切文字放回原稿相应位置，保留未改处的字节和换行，不调用模型。之后重新检查组合结果，避免只批准半对 XML 标签或半个代码块。未通过时，根据报错改选，或重新拟稿并评审。

## 验证边界

- Markdown 检查顶层代码围栏，不覆盖所有扩展语法。XML 检查良构性，拒绝 DTD。已有文档的元素结构或属性改变时，会要求人工核对标识符、引用、复用和条件。程序无法验证外部引用是否可达、所有表格关系、产品事实或真实发布效果。
- 版本记录用于防止误用旧文件，无法证明答复来自哪一次模型调用、认证批准人身份或判断正文是否超出业务授权。单独复制出的纯文本也不携带原任务的状态。只使用可信工具在本地生成的记录和评审目录。审批文件交接、权限和留痕按所在环境的流程处理。
- 最终副本仍应在授权平台预览和验证。这里没有连接 IDP、发起合入或发布。
