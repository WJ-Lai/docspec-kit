# 离线重放两次 XML 资料设计

在软件根目录执行。仅使用虚构的雾谷云材料和留存的答复，不需要网络、内网账号或大模型服务。

```sh
python3 examples/xml/replay.py ../xml-demo
```

打开 `../xml-demo/index.html`。一次重放只写入一个新目录，已有目录会被拒绝。所有正文改动均待你审批。

1. 比较两份增行稿。第 13 行后增加一行，原稿第 5 行的 `2GB` 仍在旧文中。范文是三列，原稿为两列。看两组是否在设计里说清这个差异。试着拒绝，或者导出审批单。
2. 比较两份新写实践。核对操作权限、时间、两个上限和预检分支。预检可通过不表示封卷已成功。
3. 打开独立正误例的报告。此次验证保留当时的提案。`WG02` 漏掉一个数量，`WG11` 的禁词只留下人工要求。不能把这两项算通过。

如果只想导出第一组增行稿，把自己下载的审批单放到 `../xml-demo/decisions.approved.json`，在软件根目录执行以下命令。每份审批单只适用于对应版本。原文组使用 `../xml-demo/quick`，提炼包组使用 `../xml-demo/pack/docspec-writing`，后者的评审目录为 `runs/row/pack/review`。

```sh
python3 docspec.py apply ../xml-demo/quick ../xml-demo/runs/row/quick/original.xml ../xml-demo/runs/row/quick/review ../xml-demo/row-approved.xml --template guide --decisions ../xml-demo/decisions.approved.json
```

## 档案

- `standards/` 和 `templates/` 是四份规范和两份范文。`tasks.json` 只含两个任务及依据。`test.json` 和 `rubric.json` 分别记录独立正误例与正文核对条件。
- `answers.json` 保存三次会话分别处理两份材料的提炼答复，以及四次独立会话的写作答复。初次提炼时第 2 份 JSON 漏转义一个英文双引号，模型仅补了一个反斜杠才可汇总。重放使用补正后的版本。没有据正误例重写答案。答复档案和任务提示均核对摘要。
- 两位同系列模型在看不到组名的情况下，对增行各核对 6 项、新写各核对 7 项，均判通过。没有真人审稿或退稿率证据。两种方案的新增表行逐字一致。两个任务不足以说明写作包更有效。

要重测自己的模型，请另建空工作区，只复制 `standards/`、`templates/` 到其 `input/`，用 [构建说明](../../docs/build.md) 完整提炼。评分材料和答复不得一同交给写作模型。
