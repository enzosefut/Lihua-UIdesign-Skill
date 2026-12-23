# 全量页面制作与指定页面的方案探索

按[需求清单](intake.md)列全要交付的页面、状态和逐字文案。逐页制作页面基准图，再以本页基准图制作清单内的同页状态图。全部页面基准图和状态图都有当前有效的主代理审核结果后，如用户点名，可为指定页面探索其他设计方案。用户没有提出探索时，完成终审后直接交付整套图。

样板展示、样板确认和状态制作许可分别登记。同一条用户回复可以覆盖多项决定，按原意记录。展示和选择都以用户实际看到的版本为准。步骤入口、检查及恢复方法见[工作流格式](workflow.md)。

## 初始化

新任务使用 `init --hybrid`，确认返回 `visual_schema=1`。收到用户对已看稿的修改意见时，用同一需求下的新轮次目录和顶层 `"page_revision":true,"figma":{}`，执行[整页复制与绑定](page-revision.md)，不要先新建空白 Page。初始化前已有主动意见时按[任务起点](feedback.md#需求起点)一并核实。顶层 `figma` 可先用空对象，已知目标时填 `{"file_key":"实际制作文件key","page_id":"实际页面ID"}`。指定其他组件库需同时填 `library_file_key`，默认使用[梨花组件库](https://www.figma.com/design/05gUNwjkjMts6RdEfBaWs8/?node-id=0-1)，本地切图必须与指定源库匹配。使用原始 ID，如 `0:1`。只读源库与制作文件分开。[绑定目标和制作](figma-production.md#核对目标)。

把清单存为任务目录下的 `prd-screens.json`。每个屏号都填写实际要上屏的逐字文案。没有文案时写 `"copy": []`。用可选的 `protected` 补充必须保留的关系。顶层 `prototype_images` 登记能取得的独立本地原型图片和已知衍生图的路径，用于生图输入排查。嵌在需求中且没有独立本地文件的原型照常用于理解需求。

用可选的 `source` 给基准屏指定现有 PNG 底稿，并用 `source_kind` 标明真实 App 截图 `app_screenshot` 或既有已确认设计 `approved_design`。底稿可用绝对路径或相对任务目录的路径。初始底稿及每次已审核成图都按 SHA-256 核对。来源限制见[需求原型的使用边界](imagegen-inputs.md#需求原型只用于理解需求)。

```json
{
  "prd": "课后练习需求及原型",
  "figma": {},
  "prototype_images": ["/absolute/prd/prototype.png"],
  "pages": [
    {"id": "课程", "base": "S01", "screens": ["S01", "S02"]},
    {"id": "练习", "base": "S03", "screens": ["S03"]}
  ],
  "screens": {
    "S01": {
      "copy": ["今日课程", "开始学习"],
      "protected": ["保留返回入口"],
      "source": "/absolute/app/current-course.png",
      "source_kind": "app_screenshot"
    },
    "S02": {"copy": ["今日课程", "学习完成", "查看回放"], "protected": ["保持页头的位置"]},
    "S03": {"copy": ["课后练习", "开始练习"]}
  }
}
```

```sh
SKILL="$HOME/.codex/skills/lihua-ui-design-precision-image"
TASK=/absolute/path/to/task
ROUTE="$SKILL/scripts/workflow.py"
python3 "$ROUTE" init "$TASK" --hybrid --family '课后练习' --manifest "$TASK/prd-screens.json"
python3 "$ROUTE" status "$TASK"
```

首次初始化会绑定实际 Codex 聊天。在独立终端运行且没有活动聊天时，给 `init` 加 `--chat-id`，传完整的原聊天 UUID，原始本地聊天记录需可读。所有命令都接受任务目录或其中的 `workflow.json`。重新打开任务时直接运行 `status`，沿用已绑定的任务与记录。

用户在新聊天明确要求接着做同一个任务时，在新聊天用原话登记接续。之后的新决定从这次聊天核对，历史决定继续回查原来的消息。

```sh
python3 "$ROUTE" resume "$TASK" --quote '继续之前的课后练习任务'
```

## 需求变了

对已展示版本的人工返修，先走[整页复制与复核](page-revision.md)。同一未展示制作轮次内的清单更正按下面的 `amend` 处理。

保存完整的新清单，用 `amend` 记录改动及出处。沿用已存在的页面和屏号。只改一张状态图的文案时，撤下该状态的旧图。增加状态时登记新屏号，补该屏的制作许可。用户明确撤下屏或整页时，从新版清单移除对应项，并在原命令后加 `--quote '完整原话'` 或 `--quote-stdin` 登记实际要求。保留页面沿用本页原有基准屏号，留用的屏仍归原页面。撤下的图、方案探索记录和许可留在历史。后来加回某屏时按新范围重新出图，状态屏加回时核对新范围的实际制作许可。改基准图文案、保护项或参考图时，撤下这个基准及依赖它的同页状态图。旧 PNG 留存，无关页面可继续按现有成图与许可推进。

```sh
python3 "$ROUTE" amend "$TASK" --manifest "$TASK/prd-screens-v2.json" \
  --reference '本聊天中修改课程文案并增加状态的消息位置'
python3 "$ROUTE" status "$TASK"
```

做新版页面基准图时，优先编辑本页上一次有效的已审 PNG。用户明确换了底稿时，在新版清单填写新的 `source` 和 `source_kind`。只改逐字文案时，已经选中的有效候选方案可用于新版页面基准图，旧基准图仍可供对照。误用需求原型时按[误用后的恢复](imagegen-inputs.md#误用原型后的恢复)重做。

## 全量页面制作

按[逐屏生图与修图](image-actions.md)生成并审核各页的页面基准图，然后以本页审核通过的基准图为编辑目标制作各状态图。每次生成使用唯一的 run ID，每张图由主代理实看整页后登记。下面的 run ID 对应已经登记且审核通过的实际成图。

按用户安排把页面基准图作为样板展示，随后登记实际展示出处。若在收到回复后补登记，可通过 `--shown-at` 填实际展示时刻，使用带时区的 RFC3339 时间，例如 `2026-12-08T15:30:00+08:00`。

```sh
python3 "$ROUTE" present "$TASK" sample --run 课程基准1 --run 练习基准1 \
  --reference '本聊天中发送这两张样板图的消息位置'
```

若用户实际回复“这两张样板可以，课程的学习完成也继续做”，分别记录样板确认与状态制作许可。仅给制作许可时记录 `authorize-states` 即可。样板明确被否定时用 `reject-sample` 加对应 `--run` 登记这份回复。

```sh
python3 "$ROUTE" decide "$TASK" confirm-sample --run 课程基准1 --run 练习基准1 \
  --quote '这两张样板可以，课程的学习完成也继续做'
python3 "$ROUTE" decide "$TASK" authorize-states --run 课程基准1 --screen S02 \
  --quote '这两张样板可以，课程的学习完成也继续做'
```

用户在任务里明确说整套先做完再看时，可以直接登记该许可。覆盖全部计划状态用 `--all-states`，仅授权部分状态就逐个传 `--screen`。仍须先有本页已审核的基准图，再做本页状态图。这个许可覆盖原任务里明确指定的状态，也可用于同一状态随基准图更新后的重做。

```sh
python3 "$ROUTE" decide "$TASK" authorize-production --all-states \
  --quote '课程和练习的整套图你都先做完，最后一起给我看'
```

每条 `--quote` 换成用户完整原话。多行、重复原话或跨聊天引用见[用户确认来源](workflow.md#用户确认来源)。

常规的 `authorize-states` 只适用于回复覆盖的样板版本。更换基准图后，展示新版并登记适用状态的制作许可。原先覆盖同一范围的 `authorize-production` 可以沿用。

## 指定页面的方案探索

清单内每张页面基准图和状态图都已产出并通过主代理审核，才能开启探索。示例清单的 S01、S02、S03 均须有当前的过审图。可先把完整画布给用户看，由用户点名想比较不同方案的页面。已主审的成图计入全量页面制作进度，即使用户对设计不满意。方案探索可在用户认可整套设计和正式交付之前进行。

运行 `status` 核对 `production_progress.all_reviewed` 和目标页的 `exploration_available`。`production_progress.reviewed` 和 `production_progress.total` 分别显示已审屏数和清单总屏数。目标页还要已有一张用户实际看过的当前过审图，可以是页面基准图或状态图。样板展示也算。根据用户点名的实际回复逐页登记，保留允许变化的范围。

以下假设三张图均已审并展示过，用户只想在课程页比较两个设计方案。先登记实际展示，再登记用户的探索决定。

```sh
python3 "$ROUTE" present "$TASK" screens --run 课程基准1 --run 课程完成1 --run 练习基准1 \
  --reference '本聊天中实际发送这三张过审图的消息位置'
python3 "$ROUTE" decide "$TASK" explore-page --page 课程 --run 课程基准1 \
  --brief '探索课程内容与主要操作的安排，保留原入口和业务状态' \
  --quote '课程这一页单独给我试两个方案'
```

按[方案探索步骤](steps/explore.md)逐个生成本页的 `candidate`，由主代理分别实看审核。用户实际看过正式候选方案后，登记所见版本和实际选择。

```sh
python3 "$ROUTE" present "$TASK" candidate --run 课程方案1 --run 课程方案2 \
  --reference '本聊天中展示这两张过审候选方案的消息位置'
python3 "$ROUTE" decide "$TASK" select-design --page 课程 --run 课程方案2 \
  --quote '课程用方案二'
```

选定后以原屏号 S01 新开课程页的 `base` 调用。本轮上下文带上课程页当前基准图和用户选中的候选方案。主代理审核新基准图通过后，以新版 S01 重做本页依赖旧基准图的状态 S02。未被指定探索的练习页继续使用自己的过审图。原基准图、候选方案和用户决定都保存在同一任务中。照原范围核对已有状态制作许可，有新版审美确认时以实际展示和用户回复为准。

用户要求探索后，在用户决定保留当前设计，或选定候选方案且新版页面基准图与关联状态图均已制作并通过审核后，再正式交付整套图。用户可在新版基准图过审前明确保留当前设计，已审候选方案仍可回看。

```sh
python3 "$ROUTE" decide "$TASK" keep-current --page 课程 \
  --quote '课程还是保留现在的设计'
python3 "$ROUTE" status "$TASK"
```

## 交付前查看

`status` 列出每页的已审图、过期状态、制作许可、实际展示和样板决定。该页有进行中的方案探索时，`exploration` 列出本页的探索记录与候选方案。正式打包读取清单内完整且有效的页面基准图和状态图，按清单顺序交付。收到样板否定、仍待决定的探索或依赖旧基准图的状态图时，先处理相关页面后再交付。新旧成图的路径与哈希均可从任务记录追溯。
