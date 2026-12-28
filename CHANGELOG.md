# 梨花 UI 设计技能修改日志

## 未发布

### 2026-12-28 · 修复 README 封面加载

在 `README.md` 直接引用同尺寸的渐进式 JPEG 预览 `assets/cover.jpg`，减少加载体积和跳转。点击预览可打开 PNG 原图。标题和 Jinglin 署名独立于图片显示。已核对两份图片尺寸及预览文件的解码结果。

### 2026-12-28 · 更新 GitHub 首页封面

在 `README.md` 顶部使用署名 Jinglin 的[梨花 UI 设计技能封面](assets/lihua-ui-design-skill-cover.png)，以梨花橙和曲线锚点呈现从整屏设计到可编辑界面的流程。核对了相对路径、PNG 完整性和原图一致性。技能版本与执行流程保持不变。

## 1.2.1 · 2026-12-28

本版增加 App 页面图库的本机初始化和增量刷新。组件切图库仍由梨花设计系统维护。正式制作继续分别查询两套图库，保留各自的选图、归档和审核记录。调用名、安装目录和旧任务记录保持不变。

### 2026-12-28 · 明确两套图库的分工

- 在 [安装说明](README.md#两套图库怎么用)和[正式查询说明](references/lookup.md)区分来源、目录、更新操作、查询记录与选图归档。刷新 App 页面图库只更新本机索引，组件切图库仅按明确要求通过设计系统同步。
- 统一技能入口、选择器、操作说明、命令帮助和新审图对照中的图库名称，保留原始审核记录的校验方式。涉及 `SKILL.md`、`README.md`、`agents/openai.yaml`、`references/{lookup,library,figma-lookup,image-actions,imagegen-inputs,quality-gates,visual-board,visual-review}.md`、`references/steps/{refine,extend,explore}.md` 和 `scripts/{gallery,search_library,lookup,figma_lookup,image_actions,visual_board}.py`。
- Git 仓库保留 7 个测试文件，供维护者验证工作流。供同事安装的 UI 设计 ZIP 仅包含技能运行文件和文档。核对版本、技能格式、说明链接和两类查询命令，原有 70 项测试、仓库外 26 项图库专项检查和 17 项 V1.2 流程检查通过。

### 2026-12-28 · 本机图库初始化和检索记录

- 为使用不同网盘目录的同事增加[本机初始化](references/library.md#本地图库初始化)、只读检查、临时目录和增量刷新。在个人目录建立检索索引，保留共享图库原件与分类。按实际文件路径、格式和标签筛选，统一预查与正式检索。保留现有默认目录设置，用户指定路径优先。
- 新版查询保留同轮过往回执，归档选中的 PNG，核对原图和归档摘要，并使原路径仍能用于原型排除与影响追踪。旧回执按原格式复核。涉及 `README.md`、`SKILL.md`、`references/library.md` 和 `scripts/{gallery,search_library,lookup,image_actions,prototype_sources,delivery}.py`。
- 通过原有 70 项、旧流程兼容 116 项、V1.2 流程 17 项和仓库外图库专项 26 项检查。在仓库外模拟同步目录、索引损坏和选图变更，复核 57 份历史回执并重放 17 组检索条件。未修改共享图库、历史需求或 Figma，未连接网盘服务或实际生图。

### 2026-12-28 · 补充设计系统公开仓库和安装入口

- 在 `SKILL.md` 和 [README.md](README.md#安装) 补充[梨花 App 设计系统仓库](https://github.com/enzosefut/lihua-design-system)。列出两个 Skill 的下载链接和安装目录，方便同事从 GitHub 获取配套版本。App 图库继续通过团队网盘单独同步。
- 实际下载设计系统 ZIP，解压后 825 个文件与本地一致，400 张组件切图、14 条规则校验通过。UI 技能格式、安装链接、作者署名及原有 70 项测试通过。

### 2026-12-28 · 团队安装与 Jinglin 署名

- 新增 [README.md](README.md)，在 `SKILL.md` 中标注作者 Jinglin。说明团队须另备梨花 App 设计系统 Skill 和 App 图库，列出安装方法、设计示例和资料使用范围。保留 OJO 原许可，不为整套技能新增公开许可。
- 在 `references/library.md` 说明如何核对网盘同步后的本地路径及图片，并在同一需求中沿用该目录。`scripts/search_library.py` 的默认路径改用当前用户主目录，与正式检索一致，避免依赖作者电脑的路径。
- 技能格式、文档链接、署名、400 张组件切图校验及原有 70 项测试通过。仓库外使用含中文和空格的路径验证本地链接解码后的预查、正式查询和不同用户的默认目录。未连接实际网盘服务，未修改配套设计系统或 Figma 画布。

## 1.2.0 · 2026-12-23

[改造方案](V1.2.0-技能改造方案.md)在原版五阶段、十动作中加强动作 6–8。沿用原调用名、授权、原型隔离、双查询、反馈记录和交付方式。新混合任务使用 `visual_schema=1`，旧任务沿用原有证据。

- **组件先行。** 继续执行 [14 条已确认规则](../lihua-design-system/constraints.md)。实际节点回读增加父层变换、可见实例、逐段样式和变量核对，疑似覆盖与无法自动确认的绑定交主审逐项复核。严禁以还原度豁免固定尺寸、缩放或母版保护。
- **独审和返修。** 冻结设计关系，生成逐屏同宽对照，核对独立会话实际打开本版 PNG 后的结论。分别检查原稿还原、图库复用、版面疏密、必要文字和同组影响。P0/P1 未解禁止放行。分流 Figma 纠偏、单件素材更换与整屏重做，保留旧稿、实际调用和前后对照。任务内生成可打开的审核报告。
- **反馈版本。** 复制上一版完整 Page 并递增版名。核对源页、目标画板位置、未改部分的结构及 PNG、跳转和组件来源。仅改状态的基准可只读复核。纯 Figma 修改可关联原签审实图，不消耗新的整屏生成。
- **涉及文件。** `SKILL.md`、`agents/openai.yaml`、两个版本方案、`references/{visual-review,visual-board,page-revision,component-constraints,figma-audit,figma-production,design-quality,quality-gates,workflow,routing,intake,library,feedback,delivery,image-actions,imagegen-inputs,screen-checklist}.md`、`references/general-ui-design/before-generation.md`、`references/steps/*.md`、`scripts/{workflow,route_manifest,image_actions,figma_actions,figma_audit,component_geometry,component_protection,visual_board,visual_review,page_revision,delivery}.py` 和 `scripts/{figma_audit,figma_frame,page_revision}.js`。
- **验证。** 原有 70 项、旧任务兼容性 116 项、新版流程 17 项、组件专项 18 项通过。仓库外回放 23 屏 31 次导出，43 份历史组件审计逐字段一致。用独立会话复看跟读、测评、报告。明确指定图库复用后拦下弹窗结构偏差。报告留白紧凑只记入观察，仍需主审判断。Figma 只读遍历测试 Page 的 1449 个节点，回读两张真实画板。离线将 48 px 改成 44 px 验证阻断。整页复制与返修写入使用模拟，未向线上写入或重新生成整屏，尚未用独立新需求完整跑通线上制作。

## 1.1.1 · 2026-12-23

本版完善 V1.1 的组件一致性检查，接入指定梨花组件库、全量本地切图和 14 条已确认规则。需要配套的 [梨花设计系统](../lihua-design-system/SKILL.md)。调用名和原有任务目录保持不变。

### 2026-12-23 · 组件约束进入 V1.1 制作和签审

- 使用[已确认的 14 条规则](../lihua-design-system/constraints.md)和本轮真实组件。按[逐屏约束流程](references/component-constraints.md)读取固定属性、可调整范围及父组件已有覆盖。选图时返回规则摘要，正式生图前核实实例计划和适用条件，按轮冻结。保留原有五阶段、十项动作、双查询、方向示意隔离、许可、反馈、返修与交付。
- 按真实组件 key、变体及所在槽位检查尺寸、缩放、布局、文字区段、样式与变量。条件调整按变体或指定实例定位。结构违规阻断，内容、裁切和业务状态由主代理在原签审里逐项记录。画板纠偏保留原记录，复用与交付时按当轮快照复算。已开始的旧轮次兼容旧证据。
- 涉及 `SKILL.md`、`V1.1-技能改造方案.md`、`references/{component-constraints,delivery,figma-audit,figma-lookup,figma-production,image-actions}.md`、`scripts/{component_contract,component_geometry,component_checks,lookup,image_actions,figma_actions,figma_audit,stage_checks,delivery}.py` 和 `scripts/{figma_lookup,figma_audit}.js`。本批依赖配套梨花设计系统的规则、推导脚本及嵌套来源数据。
- 原有 70 项和仓库外 116 项检查通过。按实际源库只读数据检查 6 个代表性组件，400 个变体的节点树在仓库外模拟回读，含可见占位图标的 31 个示例均被拦截，其他 369 个结构检查通过。旧的仅含外框的本地模拟样本缺少必要证据，已用完整回读结构复测，保留缺项拦截用例。实际制作写入、跨文件实例适配和整屏生图未在本次维护中运行。

### 2026-12-23 · 接入指定梨花组件库和全量本地切图

- 新任务默认使用[梨花组件库](https://www.figma.com/design/05gUNwjkjMts6RdEfBaWs8/?node-id=0-1)。每轮用 MCP 核对实际变体、尺寸和文字槽，优先选用由用户定期更新的同源本地切图，减少重复导出。独立保留当轮 App 图库检索、实看、输入顺序、角色、签审和反馈流程。
- 组件按源文件、组件组、变体 key、状态和逻辑尺寸匹配。本轮保留原图副本、来源快照和摘要，后续更新本地库不影响混合轮次的归档。支持复杂组件分批读回、追踪本地切图的使用范围及复核原有导出凭证。隐藏文案留在节点记录中，提示词和可见文字复核只取当前展示的文字。
- 涉及 `SKILL.md`、`V1.1-技能改造方案.md`、`references/{routing,library,figma-lookup,imagegen-inputs,delivery}.md`、`scripts/{lookup,figma_lookup,figma_actions,figma_audit,image_actions,delivery}.py`、`scripts/figma_lookup.js`。本地取图依赖相邻的 [lihua-design-system](../lihua-design-system/SKILL.md) 及其索引读取脚本。
- 通过原有 70 项回归、仓库外 35 项检查及 12 项使用本地切图的模拟流程。实测 Figma 只读查询、图文卡片分批合并、真实 App 图库检索和生图前门禁。两项技能格式与本地链接核验通过。本次未执行真实生图或写入 Figma。

## 1.1.0 · 2026-12-22

- 按 [V1.1 改造方案](V1.1-技能改造方案.md) 在原安装目录升级。保留十项动作、五阶段、原型隔离、两次真实查询、真实用户决定、返修分工和旧任务接续。新需求使用 `init --hybrid`。更新 `SKILL.md`、`agents/openai.yaml`、`references/steps/`、制作、审核、路由及交付说明。
- 每轮从指定源库取用变体与原图，保留 ImageGen 整屏视觉设计，按真实组件在 Figma 独立画板制作并回读。对照原稿亮点和最终导出稿，拦截错误实例及大号按钮高度偏差，保留宽度适配。按同版画板延展状态并在终审复核。新增 `scripts/figma_*.py`、`scripts/figma_*.js`、`references/figma-*.md`，更新 `scripts/{lookup,image_actions,workflow,prototype_sources,stage_checks,delivery}.py`。
- 通过 `scripts/{approval_source,feedback,workflow}.py` 与 `references/feedback.md` 在每次需求目录记录人类反馈、来源、处理和核验。授权单独核实。原始反馈不进入交付包。
- 原有 70 项回归和仓库外 35 项新增检查通过。官方源库只读核实了组件查询和嵌套节点快照。通过技能格式、链接检查与起稿脚本本地模拟。未执行真实 ImageGen 生图、跨文件 Figma 写入及整套视觉验收。

### 本批已完成的调用名调整

2026-12-11 · 将技能目录和调用名从 `lihua-ui-design-precision-v7-image` 改为 `lihua-ui-design-precision-image`，使名称独立于内部迭代编号。调用时使用新名字，已有任务继续使用原任务目录。涉及 `SKILL.md`、`agents/openai.yaml` 和 `references/{routing,workflow}.md`。已验证新名字能接续更名前创建的任务，70 项自动测试通过。

## 1.0.0 · 2026-12-11

首个发布版基于内部第 7 次迭代。可以从梨花 App 需求文档生成并审核全部页面和状态，再按需为指定页面探索其他方案。

本次在 `SKILL.md` 加入发布版本和维护方法，在 `agents/openai.yaml` 显示发布版本，并在技能根目录用 Git 管理版本。目录名和调用名沿用 `lihua-ui-design-precision-v7-image`，已有任务可继续接续。`.gitignore` 排除系统文件和 Python 缓存。首版标签为 `v1.0.0`，70 项现有自动测试通过。

## 首次发布前的内部迭代

### 2026-12-08 · lihua-ui-design-precision-v7-image、general-ui-design · B 主流程与按页 A 探索

- 新增独立的 v7 与「通用 UI 设计」。v7 先按需求逐页出 B 基准与状态，当前有效 B 成图按计划屏号去重过半后，用户可选择已展示页面做局部 A。保留原 B，选定候选后只重做目标页 B 及依赖状态。记录用户的实际决定，区分制作许可、样板认可、阶段展示与交付。
- 将需求清单、两次真实查询、生成前设计、输入组织、单屏调用、整页审核、按需修订、依赖查询和打包分开实现。每次 B 基准、B 状态及其修订、正式 A 必须留下本次的两份查询记录；所有候选和修订均需逐屏设计及实图评审。通用技能内整理 OJO 的布局、排字和审图方法，具体规范由调用项目提供。
- 涉及 `lihua-ui-design-precision-v7-image/{SKILL.md,agents/openai.yaml,references/,scripts/,tests/}` 与 `general-ui-design/{SKILL.md,agents/openai.yaml}`。保留原版技能和任务，单独建立 v7 的清单、证据与交付路径。
- 验证：两份技能通过 quick_validate，新的本地 Codex app server 已列出 v7 和通用技能。安装目录 35 项回归通过；模拟调用覆盖只走 B、指定单页 A 后回 B 及部分重做、逐屏授权、双查询、修订和交付。用本机真实组件库与图库跑到生图前，核对两份本轮凭证及实图输入。此轮未执行真实 ImageGen，未进行真实出图的视觉验收。

### 2026-12-08 · lihua-ui-design-precision-v7-image · 将通用 UI 设计收回 v7 内部

按用户确认的组织方式，通用 UI 设计作为 v7 的内部文件包随 v7 分发。原顶层 general-ui-design 技能入口及其 agents/openai.yaml 已撤下。OJO 的逐屏布局、排字及整页评审方法分别放在 lihua-ui-design-precision-v7-image/references/general-ui-design/{before-generation,after-generation}.md。v7 的 SKILL.md 和 references/image-actions.md 按调用阶段直接读取对应文件。

已核对两处入口的本地链接，v7 通过技能格式校验及 35 项回归测试；刷新 Codex 技能清单后仍可发现 v7，通用 UI 设计不再单列。

### 2026-12-08 · lihua-ui-design-precision-v7-image · 对齐十项动作的源文件索引

在 lihua-ui-design-precision-v7-image/SKILL.md 对齐已确认的 1–10 号共用动作，补充方法与实现入口。需求拆解列为动作 1，单次生图的开单移到动作 2 前单独说明，方便按序号审查。已验证十项编号、主文件全部本地链接及技能格式。

### 2026-12-08 · lihua-ui-design-precision-v7-image · 对齐 v6 的工作流入口和维护结构

- 按用户要求沿用 v6 的文件组织和操作习惯。在 v7 根目录恢复实际参与路由的 `workflow.yaml` 与指向本库共享修改记录的 `CHANGELOG.md`。恢复 `references/steps/{refine,present,extend,explore,deliver}.md` 和 `references/{workflow,library,imagegen-inputs,design-quality,quality-gates,screen-checklist}.md`。v7 的 `lookup.md` 作为原链接的导航，组件规范引用已有设计系统，图库检索在 `library.md` 维护。
- `scripts/{workflow,route_manifest,stage_checks}.py` 依据当前范围、用户决定、每屏证据及包件计算下一步，支持只读 next、status 输出 workflow-status.yaml、check / complete。工作流仍从 B 开始，A 仍须用户点名。v6 的只读图库预查 `scripts/search_library.py` 和用户决定来源读取继续沿用，不能代替 v7 本轮两份正式查询凭证。
- `scripts/{image_actions,delivery,delivery_package}.py` 接续原有的中断恢复、获准尺寸处理与原图留存、阶段检查、最终签审及包件核验；明确缩减交付屏范围时保留历史版本。所有正式 B 基准、状态、返修及正式 A 仍逐轮实际查组件与图库，使用 v7 内置通用 UI 设计，按已核实的提示词与实图调用 ImageGen 后才做审图和修订。
- 验证：在已安装目录运行 tests/ 的 50 项自动测试全部通过，quick_validate 及本地文档链接检查通过。另用真实梨花组件目录和 App 图库核验了 B 默认入口、状态文件、缺图库查询阻断和双查询后生成真实调用参数。此轮未实际调用 ImageGen。

### 2026-12-08 · lihua-ui-design-precision-v7-image · 全量页面制作与指定页面的方案探索

- 根据用户纠正，将入口、分步说明、配置、命令、状态、生成提示词和展示画布中的阶段简称改为实际动作。全部计划内的页面基准图和状态图产出并完成主代理审图后，用户可对已经看过的页面点名探索；保留或选用候选的决定独立于制作完成、整套终审与交付。已制作但被用户指出需要改进的页面可参与探索。
- 涉及本技能 SKILL.md、agents/openai.yaml、workflow.yaml、references/、scripts/{workflow,route_manifest,image_actions,stage_checks,delivery}.py 和 tests/ 中对应的回归。新任务记录使用完整语义，原有决定、历史查询凭证、已生成图片和历史提示词按原证据接续。各次正式生图的双查询、通用 UI 设计与实图复审继续执行。
- 安装目录通过技能格式校验、54 项自动测试和 140 个本地链接与锚点检查。另从修改前版本的模拟任务接续已选候选，核对原始凭证和交付包版本可回查。此轮未实际调用 ImageGen。

### 2026-12-08 · lihua-ui-design-precision-v7-image · 明确需求文档入口与出图方式

更新本技能 SKILL.md 的描述和出图步骤、agents/openai.yaml 的技能选择器文案，以及 references/imagegen-inputs.md 和 references/image-actions.md 的调用说明。用户提供梨花 App 产品需求文档后，先依规范生成并逐屏审核全部页面基准图与状态图；用户点名后再为指定页探索候选方案。所有生成和修图均经 imagegen 技能，包括纯文字方向示意。已验证技能格式、选择器元数据及相关文档链接，安装目录 54 项回归测试通过。本次为描述和调用说明更新，未调用 ImageGen。

### 2026-12-08 · lihua-ui-design-precision-v7-image · 统一技能自称与版本标注

根据用户反馈，技能正文和任务提示统一使用「梨花 UI 设计技能」「本技能」或直接说明动作；选择器以括号单列版本，安装与调用标识、任务格式、锁文件和版本迁移保留必要的版本号。涉及本技能 SKILL.md、agents/openai.yaml、references/{workflow,delivery,image-actions,general-ui-design/before-generation}.md、scripts/{shared,stage_checks,workflow}.py 和 tests/test_integration.py 中的名称、提示或说明。已核对内部自称、调用名、迁移锚点和本地文件引用，技能格式校验及 54 项回归测试通过。

### 2026-12-08 · lihua-ui-design-precision-v7-image · 内置 OJO 的布局、排字与审图方法

对照已取得的 OJO-Design-Skills-main 原包中 app-ui-ux-best-practices 的设计主文、visual-tokens.md 和 design-audit.md，将适合移动端整屏设计的做法改写进本技能 references/general-ui-design/{before-generation,after-generation}.md；在同包 sources/ojo-app-ui.md 附对应原文选段与完整 MIT 声明。用户无需额外安装 OJO。排版数值和组件变体来自项目当轮查询；逐屏设计与审图继续使用既有字段。已隔离复制内部文件包核验全部链接、设计与审图字段，逐段比对 8 处原文和许可。技能格式校验及 54 项回归通过，本次未实际生图。

### 2026-12-08 · lihua-ui-design-precision-v7-image · 补充手机布局与排版技巧

依用户要求，继续核对 OJO 原包的 App UI/UX 与编辑式设计方法，在本技能 references/general-ui-design/layout-and-typography.md 中整理 12 个适用场景、具体排法与实图检查点。涵盖任务首屏、目录与结果页、对比布局、状态占位、中英混排、动态数字、文字层级、窄屏重排及内容封面构图。由 before-generation.md 和 after-generation.md 按本屏需要引用，并在 sources/ojo-app-ui.md 补充对应原文。沿用项目实际组件与文字规格和原有逐屏流程。隔离验证了 4 份内置文档的 7 个相对链接、12 条技巧及 25 段原文的一致性；技能格式校验和 54 项回归测试通过。本次修改为设计资料更新，未实际生图。

### 2026-12-08 · lihua-ui-design-precision-v7-image · 需求原型仅供理解，不进入生图输入

按用户要求，在技能描述、SKILL.md 开头、需求拆解与 references/ 中的输入、通用设计、审图及派修说明明确：原型仅说明功能、操作状态和区域的大致位置，理解后转为文字；全部 ImageGen 调用排除原型、文档截图、原型拼板与已知衍生图，核对会话实际附图。移除了将用户原型纳入布局参考及 extra_inputs 的旧指引。scripts/{workflow,prototype_sources,image_actions}.py 登记可取得的原型及已知衍生文件的路径与哈希，核对外部底稿、额外素材和拼板成员的来源，沿已有调用追踪受影响的页面；历史文件保留，干净页面照常使用。新增 tests/test_prototype_sources.py，扩充 tests/test_image_actions.py。安装目录 70 项自动测试、技能格式及 163 个相对链接和锚点通过。外部未登记的变形及隐式上下文仍须实际调用者核验，本次未调用 ImageGen。

### 2026-12-08 · lihua-ui-design-precision-v7-image · 深读 OJO 的结构、排字与编辑案例

根据用户对归纳深度的反馈，扩充 references/general-ui-design/layout-and-typography.md 与 references/general-ui-design/sources/ojo-app-ui.md。保留原 12 个场景，补入版式选择与切换条件、长文和图组、控件与浮层、候选设计的四种切入点，以及朗读、练习选择、回忆录的逐屏推演。对原包示例图 02–08 的结构逐图核对，在来源篇分别标明原文、图像观察与梨花适配，保留 MIT 许可。已与本地原包逐段核对 53 段原文及行号；检查技能内 181 个文件链接与锚点、技能格式和 70 项回归测试。本次为设计资料更新，未调用 ImageGen。

### 2026-12-11 · 修改日志随技能包保存

将技能根目录的 `CHANGELOG.md` 改为独立的 Markdown 文件，收录共享日志中与 v7 有关的 11 条历史记录。今后按 `SKILL.md` 的维护说明在此追加。已逐条核对历史原文，并验证单独复制技能包后可以从 `SKILL.md` 打开本日志。
