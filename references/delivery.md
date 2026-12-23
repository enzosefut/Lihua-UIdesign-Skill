# 成图展示、变更和交付

在本技能目录执行下列命令，TASK 为任务目录。每次展示或交付都生成独立的版本目录，保留之前的版本。

| 动作 | 命令 |
|---|---|
| 用画布展示目前已审的页面基准图和状态图 | `python3 scripts/delivery.py show "$TASK"` |
| 找到当前使用某个原图的屏，含经本页基准图间接引用的状态图 | `python3 scripts/delivery.py impact "$TASK" "/绝对路径/样书正面.png"` |
| 核对清单覆盖并打包正式成图 | `python3 scripts/delivery.py build "$TASK"` |
| 签署已打开的最终文件 | `python3 scripts/delivery.py verify "$TASK" 版本 --review final-review.json` |
| 实际提交后登记 | `python3 scripts/delivery.py submitted "$TASK" 版本 --reference "实际交付消息定位"` |

**展示当前成图。** `show` 返回目录、屏号和 run ID。打开其中的总画布，按用户安排展示已有过审图或完整成图。依据真实的展示消息，用[样板或成图展示命令](routing.md#全量页面制作)登记用户看到的具体版本。全量页面制作完成后，用户可以对实际看过的页面[点名探索其他设计方案](routing.md#指定页面的方案探索)。

新正式轮次的制作依据记录 `constraint_sha256`。签审、复用和交付时校验同版规则文件、节点和审计记录，按冻结规则重算。主代理还须在原终审中核对每屏新读回和导出，不能因本地结构检查通过省略实看。

**追踪变更。** V1.1 的 `impact` 还接受制作依据里的画板完整 URL 或 `component:变体key`，也能追踪本轮本地切图的原始路径、独立素材与 ImageGen 原稿。图库更新后仍按正式轮次归档的 PNG 复核。 `impact` 顺着已登记的输入图引用查到当前页面基准图和状态图。同一份素材如果恰好被多处实际使用，逐个列出对应页和屏号。设计系统 ID、字体目标和需求文字的语义影响需结合逐屏清单、各次查询记录、提示词和实际图片确认。变更页面基准图时，用 `workflow.py status` 核对受影响的状态图。

**混合任务的正式交付。** 画布与制作依据附同版 Figma 链接，主代理实际核对每屏画板及可编辑范围，在交付消息中提供对应源稿链接。制作用的 ImageGen 原稿与历史画板留在轮次记录中。原始人类反馈留在需求文件夹，勿放入交付包。用 [recheck](figma-production.md#展示复用与终审回读) 分别回读每个正式画板。把下方报告中的 `figma_checks` 填为这些回读的 `id`。原版纯图片任务省略该字段。

**终审。** `build` 核对清单中全部当前页面基准图和状态图，写入 PNG、按页分组且可缩放的 HTML、ZIP 和制作依据。候选方案与旧版本留在制作历史。打开本版 PNG、画布和 ZIP，核对屏号、逐字文案、交互意图、保护项、跨状态一致性、显示及文件内容。有限定交付格式的真实用户请求时，build 支持 `--omit canvas` 或 `--omit zip`（可并用）和 `--quote-file 原话.txt`。默认交付完整格式。

V1.2 新任务由 `show` 和 `build` 同步更新[本地审核报告](visual-board.md)。`group_review` 按清单中页面组 ID 覆盖本次终审的每个屏，记录共用控件、状态变化、同类问题及未改范围。人工修改轮按[整页复核](page-revision.md)另加 `page_revision_check`。不把反馈原话、独审会话或内部审核报告放入 ZIP。

主代理填写本版 `final-review.json`，版本取自 build 返回，签审报告保留在已打包文件之外。用实际观察替换示例。

```json
{
  "version": "本次版本",
  "result": "pass",
  "issues": [],
  "screens": {"S01": "本屏实际观察", "S02": "与基准并排后查到的实际变化及保留项"},
  "figma_checks": {"S01": "S01 终审回读 ID", "S02": "S02 终审回读 ID"},
  "group_review": {
    "实际页面组 ID": {"runs":{"S01":"本版 S01 的 run ID","S02":"本版 S02 的 run ID"},"observation":"基准与未识别状态的主操作对齐，提示居中，文稿未漂移"}
  },
  "canvas": "实际打开后对分类、缩放、图像引用的观察",
  "zip": "实际打开后核对文件、当前版本和屏数的结果"
}
```

verify 通过表示可交付。若最终回复即首次提交，保持可提交即可；已有真实消息定位再执行 submitted。
