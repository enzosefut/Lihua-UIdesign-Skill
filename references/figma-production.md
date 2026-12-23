# 用 ImageGen 原稿制作可编辑 Figma

用于 V1.2 正式基准、状态、候选及每次正式返修。执行者调用工具，主代理在任务目录归档、审图和签审。使用 [单屏调用](image-actions.md) 的同一个 `RUN`，不拆分用户确认。选前示意仍只做无附图的 ImageGen 调用。

## 核对目标

初始化时指定制作文件和页，或在第一次正式 `start` 前绑定。按本次任务已有授权使用指定文件。用户允许新建文件时按官方 `figma-create-new-file` 操作。缺目标先完成需求清单与查询，确实无法确定写入位置时再询问。每次创建或恢复都核对目标文件与页面 ID。已有资料与源库只读，任务不得指向源库文件。

```sh
python3 scripts/figma_actions.py bind "$TASK" "$FILE_KEY" "$PAGE_ID"
```

只用官方 MCP。已知文件后按工具要求建立任务会话并保留返回的 sessionId。每次 `use_figma` 前加载官方 `figma-use`，写可见内容时同时加载 `figma-generate-design`，按实际技能在 skillNames 登记。组件复用看本轮 [Figma 查询](figma-lookup.md) 和制作文件可用库。文件 key、已发布的库 key、组件集 key、变体 key 和节点 ID 分别使用，禁止按同名替换。

## 反馈副本上的局部修订

用户看稿后提出一批调整，先执行[整页迭代](page-revision.md)的来源核对、复制和登记，再绑定目标。用新版任务列出要改的屏和受影响的派生状态；未改画板留在完整副本里做全页验收。需要维护同一基准时纳入本轮逐屏核对。合并不同任务目录的同页来源，避免分组重复复制。

本轮仍 `open`、双查询、准备改动与保护项、`start`、阶段 `check`。只是 Figma 局部改动或单件素材变化，沿用所见稿的已审整屏设计时，用以下命令代替新一轮整屏调用和 `finish`。传入原归档的绝对路径。命令核对所见画板、原签审、原始 PNG 和真实调用，不得把新计划写成曾执行的新调用。重做整屏设计才走正常 ImageGen 流程。

```sh
python3 -B scripts/image_actions.py reuse-art "$TASK" "$RUN" "$PREVIOUS_TASK/runs/$OLD_RUN/run.json"
```

在登记的副本画板上执行 `intent` 和 `frame`，返回 `edit_registered_frame` 时只改该节点范围。`read_only_base` 仅执行只读复查。状态仍对照同版基准并先 `recheck`，不再重复克隆。每份回执加当前 `run.page_source` 原值，状态用 `base_reference` 记 `context.base_frame`，省略 `copied_from`。后文新建画板和克隆基准仅适用于首次制作。

## 实看原稿并记录设计意图

先按[本轮约束](component-constraints.md)查看选件摘要。主代理和派修代理使用同一快照，实际改动限本版计划。登记 `intent` 时自动写入已冻结的 `constraint_sha256`，不得另指定一套规则。

`finish` 归档 ImageGen 原图。先查原稿是否能解决本屏任务、是否符合原型隔离与保护项。主代理判断构图不可用时，用五项真实观察、问题及 `reject_art: true` 执行原有 `review` 判退，该记录只能失败。可修正的组件尺寸偏差写入调整项。用本轮当前选图哈希，获准的尺寸处理须已完成。意图须在第一次 Figma 写入前冻结。

```json
{
  "image_sha256": "<本轮实看原稿的 SHA-256>",
  "highlights": "读者能同时看到标题、完整第一段和朗读入口",
  "relationships": "保留文稿首行位置，底部主动作与正文分开",
  "adjustments": "文稿恢复真实文字样式，保持左对齐和阅读空间",
  "protect": {
    "composition": "示范在导航下方，文稿在中上部，底部集中录音",
    "hierarchy": "两行诗句先进入视线，指导语次于文稿",
    "layout": "示范与诗句分别靠左，段间有明显停顿",
    "controls": "操作圆钮居中，麦克风清楚可辨，保持真实例比例",
    "finish": "橙色入口带轻柔外投影，文字不叠投影",
    "assets": "纯文字练习，没有额外装饰插画",
    "highlights": "提示气泡朝向录音按钮，关系明确"
  },
  "adaptations": [
    {"location":"文稿","basis":"主库文稿样式 24/34","treatment":"保持两行和左侧起读位置，调整外围间距"}
  ],
  "assets": []
}
```

独立素材每项填 `source`、绝对 `path`、`sha256`、`usage`。说明原文件、实际生成调用或授权提取方法及裁切范围。已有素材优先，新增插画、复杂纹理等需要单独出图时沿用 ImageGen，独立记录真实提示词、输入和结果。单件素材不得夹带邻近文字、按钮或完整页面。组件自带素材记在源组件查询和实例回读中。可替换位图仍按位图说明。

```sh
python3 scripts/figma_actions.py intent "$TASK" "$RUN" "$TASK/intent.json"
```

## 画板制作

核实目标页面和意图后，可用下方命令把本轮目标写入[独立起稿脚本](../scripts/figma_frame.js)，再由本轮执行者通过 `use_figma` 运行返回的代码。这个命令只在本地准备代码。状态必须先为本次已开轮的状态回读基准，调用 `recheck` 时传基准的轮次 ID。同一画板若有重名，脚本返回待核实的节点，先查原始写入回执再继续。脚本只创建新画板或复制本页已审基准，其余布局和实例按本轮方案由官方 MCP 继续完成，全部写入都须登记。

```sh
python3 scripts/figma_actions.py frame "$TASK" "$RUN" > "$TASK/runs/$RUN/frame.js"
```

1. 读取本轮 `run.json` 中的 `target`、`context`、`design`、`inputs` 和 `lookup`。同一 run 的执行者按 `actor` 区分主代理和返修子代理。子代理只写分配给它的新画板，向主代理交回真实工具定位、意图对应关系和全部结果。涉及同一目标文件的写入串行处理。
2. 目标页先查已有节点和空位。单屏单版独立 Frame，建议名称含页号、屏号、轮次短码。状态必须先对现行基准做下方的回读，再以 `context.base_frame` 在原目标文件复制新画板，使用与首张输入 PNG 同版的结构。禁止直接改基准。候选、选案应用、局部改版按既定底稿和保护项核对，已选候选在 `direction_frame`。旧状态只用来定位问题。已有来源仅有 PNG 时重新搭建其可见结构，按原保护范围对照。
3. 按本屏需要读目标文件可用库和已发布资产，核对源 key。以真实变体 key 导入组件并创建实例。目标文件已有真实同源实例时可核对其 `getMainComponentAsync()` 再复制。导入受限时查权限、含图片的嵌套实例及源库版本。仍缺实例则保留问题，不用重绘、解绑、截图或同名异库冒充。查验文字实际字体，加载后替换，优先使用公开属性。保留已有变量和文字样式绑定。只改本轮新画板及其内容，禁止修改用户旧稿、共享母版和变量。
4. 使用原生文字、自动布局、真实控件与独立素材。拼接允许改动的业务区域，调整外围空间来保住关键尺寸。关闭所有整页对照层后再导出。原图只用于对照，不得覆盖或垫在交付画板中。依据 `logical_size` 制作，未填取 375 × 812。长页面显式给实际逻辑高度。使用 `required_size` 时另查最终 PNG 像素。
5. 按实际写入操作记回执，保留调用中执行的代码和结果定位，包含新增和改动节点 ID。每次超时先复查该次返回和目标节点；确认已写入的部分原地接续，禁止盲目再复制。无法核实的残件记明位置与原因，放弃该轮并保留原记录。输入和设计意图未变且未签审时，可在同一工作画板纠正制作偏差。每一次新的核验都写新快照。

## 登记实际画板

V1.2 读回脚本的目标配置必须带 `component_guard: true`，包括后续每次终审、基准及状态复读。使用 [节点读回](figma-audit.md) 的脚本回读、合并完整节点，再用官方 `download_assets` 导出同版 PNG。若使用 `get_screenshot`，需隔离目标、核实未被预览上限缩小。所有调用对应同一制作文件，分批写入和分页读取按时间逐条记录。下载保存实际字节，勿把临时链接当作归档。用以下格式整理回执，替换全部示例值。

```json
{
  "run_id": "<当前 RUN>",
  "actor": "main",
  "intent_sha256": "<intent 命令返回值>",
  "file_key": "<制作文件>",
  "page_id": "0:1",
  "frame_id": "12:34",
  "calls": [
    {"operation":"write","tool":"use_figma","file_key":"<制作文件>","call_reference":{"chat":"<会话>","call_id":"<实际写入>"},"summary":"新建本版画板并放入已选实例","node_ids":["12:34","12:35"]},
    {"operation":"read","tool":"use_figma","file_key":"<制作文件>","frame_id":"12:34","call_reference":{"chat":"<会话>","call_id":"<实际回读>"}},
    {"operation":"export","tool":"download_assets","file_key":"<制作文件>","frame_id":"12:34","call_reference":{"chat":"<会话>","call_id":"<实际导出>"}}
  ],
  "snapshot": "<替换为合并后的完整 JSON 对象>",
  "output": {"path":"/absolute/new-export.png","size":[375,812],"sha256":"<实际导出哈希>"}
}
```

首次制作状态另加 `copied_from`，原样填入本轮 `context.base_frame`，主代理核对实际复制调用的文件、来源和目标。返修按本轮执行者填写 `worker`。上传独立素材时记录本轮画板中的实际承载节点及上传调用。本轮创建后又删除的节点需在顶层 `removed_nodes` 逐项填写 `id`、`frame_id`、`reason`、`created_by` 和 `removed_by`，后两项分别指向本批创建和删除该节点的写入调用定位对象。制作过程中的失败、临时导入或中断定位另存回执的 `operation_history`，包含节点、处置和原始证据。主代理核实未影响其他画板。对于未完成操作，随时在本轮目录保存工作日志以便恢复。

```sh
python3 scripts/figma_actions.py capture "$TASK" "$RUN" "$TASK/capture.json"
```

`capture` 顺序保存 `figma-001/`、`figma-002/` 等，包含 `figma-calls.json`、`figma-nodes.json`、`component-audit.json` 和 `figma.png`。规范检查失败时保留记录并返回非零退出码。根据问题在同一轮纠偏并重新回读、导出和登记，或记录问题后按原流程判退。重试同一份已登记回执不得再写一次画板。技术纠偏不能换创意、来源、屏号或已签审版本。

## 同一次主审

先走[同宽对照、独审、返修和决定](visual-review.md)。没有 `pass` 决定不能通过原签审。局部修正在同一轮用新回执附 `repair_of`，涉及素材另附 `repair_assets`。P0/P1 必须逐条复核。组件检查失败先修复，或按实际问题判退，不编造独审。

回看实际工具记录和图片，先实看原稿，后实看同宽导出稿。对照亮点、阅读顺序、主次、图文比例和裁切。组件尺寸冲突服从源库和明确约束，注明重排后的效果。状态还要比基准，修订还要比旧版。审计提示逐项核实，不得将问题搁置后写通过。主代理在原五项整页观察、变化、保护项与问题之外，补充以下字段，交给原 `image_actions.py review`。其中 `image_sha256` 对应最终导出，原有 `call_reference` 仍指 ImageGen 实际调用。

```json
{
  "visual_decision_sha256": "<decide 输出的决定摘要>",
  "art_sha256": "<run.art.sha256>",
  "figma_receipt_sha256": "<最后一次 capture 的 receipt_sha256>",
  "figma_checks": {
    "visual_match": {"pass":true,"observation":"<对照原稿和落地稿后的具体观察>"},
    "editability": {"pass":true,"observation":"<核实原生文字、独立素材、实例和图层可见性的实际结果>"},
    "source_verified": {"pass":true,"observation":"<核实调用、库、变体、样式绑定、规范差异与警示的实际结果>"}
  }
}
```

对最后一版 `component-audit.json` 中的 `manual_checks` 逐项给出[实际观察](component-constraints.md#落地与复核)，把 `constraint_review` 合并到上面的报告。缺项、仅写通过或改用另一版本均不可签审。视觉损失、来源不可核实、组件硬约束失败均不可通过。判退时记录具体问题。签审结果不可覆盖。状态、基准正式返修的两类实际制作操作均交子代理，本轮收件、意图和复审仍由主代理完成。候选及其修订由主代理负责。

## 展示、复用与终审回读

恢复任务、复用母版画板、展示前发现外部变动或准备终审时，重新读取实际画板并用与签审时相同的方式导出。准备新回执，保留 `run_id`、三个目标标识、全新 `snapshot`、`output` 及只含新回读和新导出的 `calls`，不要重复旧调用。

```sh
python3 scripts/figma_actions.py recheck "$TASK" "$RUN" "$TASK/recheck.json"
```

若原画板确已删除、移页、清空或不可读取，用同一命令登记失败回执。填原目标标识、`run_id`、实际读取的 `calls`、具体 `observation` 和 `failure`（`not_found`、`wrong_page`、`empty` 或 `unreadable`），无须伪造快照或导出。

脚本对比结构和 PNG 哈希。不同则标记过期，禁止沿用。先核对采集范围、导出方式和源稿是否确实变化。若证据恢复一致可重新核查，实际修改按原有流程开新版。终审将每个正式屏最新成功回读的 `id` 写入 [交付报告](delivery.md) 的 `figma_checks`。主代理最终只读核对，确认交付链接、实际显示和签审版本一致。脚本不会自行连接 Figma，也无法仅凭回执判断调用是否真实。
