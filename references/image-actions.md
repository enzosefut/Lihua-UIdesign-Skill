# 逐屏生图与审图

每次生成先开一个新轮次。每张页面基准图、状态图、正式候选方案、选前示意及各自修订都有自己的 `run_id` 和原图。每轮的查库、设计决定、提示词、输入顺序及哈希、工具调用和审图都存于这轮目录。

## 开始调用

正式轮次先看[组件约束与计划字段](component-constraints.md)，在原逐屏计划按需列出允许的 `component_adjustments` 和真实 `viewport_size`。核对 `start` 返回的 `constraint_sha256`、提示词与本轮图片。不得改动冻结文件或用旧查询替代。

V1.2 正式轮次在 `start` 前[绑定已授权的目标](figma-production.md#核对目标)，在 `finish` 后按[制作与回读](figma-production.md)完成同轮 Figma 画板，再签审。仅选前示意和旧任务直接审 ImageGen 成图。计划可以另填 `logical_size` 指定 Figma 逻辑尺寸，默认 `[375,812]`。多次使用同一变体时填 `expected_instances`，例如 `[{"key":"实际变体key","count":3}]`，按本轮真实计划核实数量。

用页号和屏号开启实际制作的轮次。需要用户许可的状态或方案探索，先登记对应决定。示例中 `TASK` 是包含 `workflow.json` 的绝对目录，`SCRIPTS` 是本技能 `scripts/` 目录的绝对路径。

```sh
python3 "$SCRIPTS/image_actions.py" open "$TASK" base P01 S01
RUN='<open 返回的 id>'
```

图像类型为页面基准图 `base`、状态图 `state`、正式候选方案 `candidate`、选前示意 `preview`。制作前三种图和各自的修订时，都用本轮 ID 跑[组件规范与组件切图库查询](imagegen-inputs.md#组件规范)和[App 页面图库查询](library.md#正式生图的当轮图库查询)，按各自方法打开候选参考图、登记选图与用途。选前示意使用纯文字。

调用前按[通用 UI 设计 · 逐屏设计](general-ui-design/before-generation.md)决定用户任务、读屏顺序、布局、排字和主要动作。可用 `format` 写目标逻辑尺寸与画布要求。对局部编辑和状态把能改什么、哪些内容要保护写到具体位置。清单中的保护项要逐条出现在 `preserve`，逐字文案自动从该屏清单读取。只有用户要求严格像素尺寸时才填 `required_size`，以 `[宽, 高]` 表示。该字段核对最终选图的实际像素尺寸。

```json
{
  "task": "从两个练习方向中选择一项并开始练习",
  "layout": "先读页标题，再读两组左对齐的按钮选项。底部主动作贴近安全区。选项说明与标题同轴以便快速比较。",
  "typography": "选项标题的字重高于说明，说明按语意换行。底部主按钮文字使用查到的真实文字槽样式。",
  "primary_action": "底部按钮开始已选练习，选项本身只更新选择",
  "preserve": ["状态栏与底部安全区"],
  "changes": ["两项练习方向新增清晰的选中反馈"]
}
```

可在 `extra_inputs` 加可独立核实的参考或业务素材。每项记录绝对 `path`、可回查的 `source`、本屏 `reason` 及 `source_kind`。来源类型包括 `app_screenshot`（真实 App 截图）、`approved_design`（既有已确认设计）、`business_asset`（业务原素材）、`design_system`（设计系统原素材）和 `reference_board`（辅助参考板）。本任务 `runs/` 内的成图使用流程指定的引用。

`reference_board` 还须用非空 `sources` 列出每张成员原图，例如 `[{"path": "/absolute/app/course.png", "source_kind": "app_screenshot"}]`。成员填写绝对路径及前四种类型之一，必要时补 `source`。参考板可拼多张可核实的原图，成员应是直接原图。只有 `reference_board` 使用 `sources`。

```sh
python3 "$SCRIPTS/image_actions.py" start "$TASK" "$RUN" "$TASK/design.json"
```

通过 [imagegen 技能](../../.system/imagegen/SKILL.md)，按 `start` 返回的 `imagegen_args.prompt` 和有序参考路径实际出图。方向示意使用无附图的调用上下文。主代理和子代理都按[实图输入规则](imagegen-inputs.md#实际喂图)核对路径和调用上下文。

页面基准图和状态图的首版由主代理准备、调用、审图。需修订时将旧 run ID 传给 `open --revise`。主代理作设计决定、查库并执行 `start`，负责修订页面基准图或状态图的子代理实际执行这一轮调用并交回凭证，主代理复审。正式候选方案由主代理自行修订和复审。

## 领取原图

实际调用结束后，从工具界面或会话记录取可回查的调用定位，记录实际发送的提示词、图片顺序和哈希，以及工具返回的原始 PNG。工具调用和结果分开落在日志时，可在 `call_reference.result_id` 记录后者。用工具给出的路径或原始返回内容保存独立 PNG，保留原始像素。工具返回的 PNG 由脚本按字节复制到 `runs/<run_id>/raw.png`。[尺寸与处理依据](imagegen-inputs.md#尺寸迭代与资产)

```json
{
  "tool": "image_gen",
  "actor": "main",
  "call_reference": {
    "chat": "<工具实际调用所在会话的 ID 或可定位链接>",
    "call_id": "<可回查的 ImageGen 调用 ID>"
  },
  "prompt": "<从实际工具调用读取的完整提示词>",
  "inputs": [
    {"path": "/absolute/gallery-page.png", "sha256": "<实际第 1 张图的哈希>"},
    {"path": "/absolute/component.png", "sha256": "<实际第 2 张图的哈希>"}
  ],
  "output": {
    "path": "/absolute/imagegen-returned.png",
    "size": [851, 1847],
    "sha256": "<实际原图的哈希>"
  }
}
```

```sh
python3 "$SCRIPTS/image_actions.py" finish "$TASK" "$RUN" "$TASK/call.json"
```

子代理执行修图时，`actor` 为 `worker`。如果用户明确授权使用 imagegen 技能配套的 CLI，记对应的 `tool` 值 `image_gen_cli`，并在 `cli_approval` 记下明确许可和位置。对于纯文字示意，`inputs` 为空数组。调用凭证来自实际工具记录，`start` 内容只代表计划。脚本校验两者相符，主代理回查工具记录验证其来源。

## 登记尺寸处理

得到用户实际授权且确需裁切或缩放时，由主代理在 `finish` 后、最终图过审前登记。以归档的 `raw.png` 为源，另存真实处理后的 PNG，保留完整原图。

```json
{
  "source": "runs/<run_id>/raw.png",
  "output": "resized.png",
  "operations": "等比放大至用户要求的尺寸",
  "tool_reference": "实际尺寸处理调用或命令的位置",
  "scope_basis": "允许本次尺寸处理的用户原话及消息定位"
}
```

```sh
python3 "$SCRIPTS/image_actions.py" process "$TASK" "$RUN" "$TASK/processing.json"
```

路径可相对任务目录或用绝对路径。脚本保留原图哈希与尺寸以及处理后的选图。主代理用处理后的实际 PNG 和哈希审图，确认比例、内容完整性与目标尺寸。后续状态使用本页当前已审基准图。

## 整页审核

新混合任务正式稿必须先[准备对照、独审并形成决定](visual-review.md)。除下面的共同字段外，同次回执附 `visual_decision_sha256` 和[结构及组件观察](figma-production.md#同一次主审)。人工反馈仅改已审画板时可[复用原稿](figma-production.md#反馈副本上的局部修订)。

下例为共同字段。混合正式稿必须另加[原稿与画板审核字段](figma-production.md#同一次主审)。`image_sha256` 指本轮最终 Figma 导出稿。已启用混合制作时，`process` 只在登记设计意图前用于获准的原稿尺寸处理。

主代理按[通用 UI 设计 · 整页评审](general-ui-design/after-generation.md)打开本轮实际选图并实看。编辑状态时同尺度打开第一张编辑基准。修订时一并打开待修旧图。检查整页之后，逐字对清单文案，逐项对本轮变化和保护项。审核结论保存本轮选图哈希和实际调用定位。下例的 `changes`、`protected` 键与 `start` 时对应的逐项文字一致。

```json
{
  "reviewer": "main",
  "image_sha256": "<当前选图的 SHA-256>",
  "call_reference": {
    "chat": "<工具实际调用所在会话的 ID 或可定位链接>",
    "call_id": "<可回查的 ImageGen 调用 ID>"
  },
  "checks": {
    "focus": {"pass": true, "observation": "先看到练习方向的标题，底部橙色按钮落在最后一步"},
    "readability": {"pass": true, "observation": "选项说明独立换行，逐字核对三处清单文案均准确"},
    "layout": {"pass": true, "observation": "两条选项标题及说明左缘各自对齐，底部留有安全区"},
    "components": {"pass": true, "observation": "底部主按钮采用库中可用态的橙色圆角变体"},
    "consistency": {"pass": true, "observation": "顶栏沿用现有页面的返回与居中标题，列表采用同一字重"}
  },
  "changes": {
    "两项练习方向新增清晰的选中反馈": {"pass": true, "observation": "第一项显示已选，第二项维持默认态"}
  },
  "protected": {
    "状态栏与底部安全区": {"pass": true, "observation": "与同尺度基准比对，顶部状态栏及按钮下方留白未变"}
  },
  "issues": []
}
```

```sh
python3 "$SCRIPTS/image_actions.py" review "$TASK" "$RUN" "$TASK/review.json"
```

发现文字错误、组件不符、状态超出范围或保护项改变时，将对应检查记为不通过并在 `issues` 写清部位和影响。旧图和旧意见会保留，修图另开 run。通过审核后由脚本自动登记。选前示意实际看过后可带“方向示意 · 非正式页面”标注供讨论。

## 中断与恢复

尚未调用、工具失败或调用与计划不符时，用 `abandon "$TASK" "$RUN" '具体原因'` 关闭这一轮，再开新 run。工具已经返回并能回查时，继续为同一 run 登记真实结果。重复执行同一份 `finish` 或 `review` 可恢复中断，无需再次生图。遇到参考图或页面授权改变时，保留已有证据，按新范围开新 run。
