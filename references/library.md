# App 页面图库的初始化与检索

制作页面基准图和状态图时，逐屏选择符合业务和规范的参考。制作候选方案时，按本屏任务选择贴近的 App 页面和关键操作对应的组件实图，保留可辨认的 App 特征。

- App 页面图库优先用本次指定的 `--root`，其次用本机已绑定的目录。未绑定时默认查找 `~/Documents/梨花 app 图库`。目录不可用时说明原因，不切换到其他来源。
- 本文的 `--root` 指页面截图目录，通常包含 `_taxonomy/` 和各版本页面截图。含 `catalog.json`、`data/` 和 `references/` 的设计系统目录用于[组件切图库查询](figma-lookup.md)，不要交给 `gallery.py`。
- 新页面逻辑设计基准为 375 × 812 pt。

用户可为当前任务指定目录和尺寸。查询组件或同步组件切图库时，按[两套图库的分工](lookup.md)处理。

## 本地图库初始化

用户只需提供 App 页面图库在网盘同步后的文件夹路径或本机 `file://` 链接。Agent 在技能目录执行[页面图库工具](../scripts/gallery.py)。把用户提供的原始路径作为一个参数传入，保留空格。命令中的 `GALLERY` 指该目录。按目的选择命令。

| 场景 | 命令 |
| --- | --- |
| 只检查安装或目录，保持原配置 | `python3 -B scripts/gallery.py check --root "$GALLERY"` |
| 首次使用、搬家或重新建立本机索引 | `python3 -B scripts/gallery.py init --root "$GALLERY"` |
| 仅本次需求使用，保留原默认图库 | `python3 -B scripts/gallery.py init --root "$GALLERY" --no-bind` |
| 新需求开始或恢复制作，核对本机索引 | `python3 -B scripts/gallery.py status` |
| 网盘同步了新内容，刷新本机索引 | `python3 -B scripts/gallery.py refresh` |

1. `status` 返回 `uninitialized` 时，用实际目录执行 `init`。`stale` 表示索引、文件列表或图片属性变化，等网盘同步结束后执行 `refresh`，再重新查询。已有索引会复用未变化图片的校验结果。临时目录在后续检查、刷新、预查和正式查询都加 `--root "$GALLERY"`。只检查技能安装时另用 `python3 -B "$HOME/.codex/skills/lihua-design-system/scripts/lihua_catalog.py" verify` 检查设计系统。
2. 检查 `usable_pages`、`assets`、`missing`、`invalid` 和 `unindexed`。初始化成功后按下节命令预查，打开一张实际候选原图核对可读性，简要报告可用数量和异常。缺失、格式不符、尚未分类的图片不能用于正式选图。若恰好缺用户点名的页面，说明具体路径和原因，保留该屏待处理。仅检查或初始化不启动工作流。
3. 本机路径及各目录的检索索引存放在 `~/.codex/skill-data/lihua-ui-design-precision-image/gallery/`，独立于技能仓库、需求目录和网盘。失败时保留原配置。不要在共享图库运行脚本、改写索引、删除图片或把个人配置提交到 Git。

## 实际索引布局

App 页面图库的索引位于 `_taxonomy/`，也支持索引与版本目录同级的导出。索引中的 `pngRoot` 可能指向分享者的电脑，一律以接收者指定的本地根目录为准。

- `modules-catalog.json` 保存模块路由、计数及短标签映射。
- `lihua-module-taxonomy.md` 保存分类原则、同义词和检索建议。
- `by-module/{module-id}.json` 是主模块分片。
- `page-index.slim.json` 供跨模块兜底检索。
- `page-index.json` 保存主次模块、UI 形态、关键词、子分类和素材排除规则。初始化优先根据完整索引生成本机检索数据，核对瘦索引与分片。派生索引缺失或过期时只在本地重建，异常项见 `rebuilt_locally`。

首次初始化缺完整索引时，按瘦索引或目录与分片建立简化索引，说明 `mode` 及缺失的关键词能力。完整索引损坏或刷新时意外丢失，不以旧分片替代。全部索引缺失时请同步 `_taxonomy`，不要靠文件名猜业务模块。只同步了新图片时，`--all --include-unindexed` 可预查文件名，等相应索引同步后再正式选图。

紧凑页面字段为 `f`（可含多层子目录）、`n`（页面名）、`p`（主模块短标签）、`s`（次模块数组）、`u`（UI 形态数组）。保留 `{f}/{n}.png` 作为页面截图 ID。同名跨版本页面分开核对，不按名称或图像摘要合并。

## 检索方式

1. 从需求提取业务对象、目标和端形态，读取目录选一个主模块和必要的相关模块，用分类文档同义词扩展关键词。
2. 先按模块查同功能同状态，再查其他状态或其他模块中的同类控件。只打开需要的候选，不把全量索引放进上下文。需要预查时，以下命令从技能目录执行。

```bash
python3 scripts/search_library.py --module ai --query 回忆录 文稿 --limit 12
python3 scripts/search_library.py --module ai-create --ui 弹窗 --limit 12
python3 scripts/search_library.py --all --query 章节 内容 --limit 15
```

预查和正式检索共用匹配方式。对页面名、UI 形态和完整索引中的关键词、子分类匹配，任一词命中即可，完整匹配比包含匹配权重高。`--ui`、`--secondary` 是额外过滤条件，`--module` 接受短标签或完整模块 ID。默认跳过素材，专门查素材时仅预查可以加 `--include-assets`。即使检索到单个按钮或图标，页面图库的素材也不能替代组件切图库的变体和 Figma 核对。零结果时放宽过滤、尝试同义词和相关模块，最后用 `--all` 跨模块查询。

3. 打开候选实际看图。优先用户指定的适用现状截图，再看同功能、同状态和近版本页面。版本文件夹只提供来源线索，按需要另行核实上线状态。
4. 按本屏任务挑参考，写明为什么适用以及具体取用部分。例如只取导航与标题层级。新页面从真实页面提取必须沿用的结构，内容区的构图、疏密与留白按本页任务处理。局部修改遵守底稿保护范围，状态编辑按本页基准保护范围外。组件外观以对应真实变体为准，截图和规范冲突时按[参考冲突处理](imagegen-inputs.md#页面基准图与状态图的参考输入)。

## 正式生图的当轮图库查询

每次制作页面基准图、状态图、正式候选方案或返修时，都用现有 `RUN` 实际查 App 页面图库，并另做[设计系统与组件切图库查询](imagegen-inputs.md#组件规范)。预查结果可用于定位关键词与模块，正式选图来自当轮查询。以下 **TASK** 是任务目录，**RUN** 是 [open](image-actions.md#开始调用) 返回的轮次 ID。

```bash
python3 scripts/lookup.py gallery "$TASK" "$RUN" \
  --module learn --term '强化练习' --term '作业总评' --limit 20
# 打开候选原图，换为本轮真实候选 ID 和用途
python3 scripts/lookup.py select "$TASK" "$RUN" gallery \
  --choose '9月V2/作业总评-引导继续强化练习.png' '参照作业做完后给出后续行动的页面结构和主操作层级'
```

可追加 `--ui 弹窗` 或 `--secondary home` 筛选，以 `--all` 代替 `--module` 跨模块查询。已看过适用原图并确认 ID 时，可在查询命令直接附 `--choose ID '用途'`。多选重复 `--choose`，再次 `select` 按本次完整列表更新选图。查询与选择写入 `runs/$RUN/gallery.json`，保留筛选词、来源索引与哈希、候选和已选原图的哈希与用途。相同原图可以在另一轮重查并选用。

用户或业务明确要求沿用某一现有控件时，在当轮 `start` 设计计划填写 `"reuse_gallery":{"本轮实际选中的图库 ID":"要复用的具体部位和状态"}`。在[独立审核](visual-review.md)中逐项检查。仅参考色彩或气质的图片不作强制复用，不能把用户要求复用的弹窗降成颜色参考。

## 检索记录与原图

App 页面图库初始化后，新轮次将此前被重查或重选替换的回执保留在 `runs/$RUN/gallery-history/`。只有本轮当前的 `gallery.json` 参与制作门禁。初始化、预查和历史记录都不能作为新轮次的正式回执。

选定后把原始 PNG 原样保存到 `runs/$RUN/gallery-inputs/`。`selected[].source_path` 指向网盘本地原图，`selected[].path` 指向本轮归档。开始制作前会核对索引、候选、选中原图与归档摘要。若已变化，刷新后在该轮重新查图和选图。开始后，实际生图和同宽审图使用冻结的归档。原始回执和归档被改动仍需拦截。

旧轮沿用原有查询格式和记录的原路径，不批量改写或补造回执。已归档输入和另行指定的编辑底稿分别核验。图库路径变化不会把旧轮的外部底稿自动迁移到新位置。
