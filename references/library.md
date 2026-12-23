# 正式制作的项目配置与图库检索

制作页面基准图和状态图时，逐屏选择符合业务和规范的参考。制作候选方案时，按本屏任务选择贴近的 App 页面和关键操作对应的组件实图，保留可辨认的 App 特征。

- 默认图库根目录为 `/Users/zhangjinglin/Documents/梨花需求处理/APP UI图库`。
- 默认组件库用[梨花设计系统](../../lihua-design-system/SKILL.md)定位及读取。[Figma 源库](https://www.figma.com/design/05gUNwjkjMts6RdEfBaWs8/?node-id=0-1)
- 新页面逻辑设计基准为 375 × 812 pt。

以上项目配置可由用户本次指定的路径、组件链接和尺寸覆盖。每次任务读取当前资源。组件和文字的具体查询见[组件规范](imagegen-inputs.md#组件规范)。

用户或业务明确要求沿用某一现有控件时，在当轮 `start` 设计计划填写 `"reuse_gallery":{"本轮实际选中的图库 ID":"要复用的具体部位和状态"}`。精确到需要沿用的关系，在[独立审核](visual-review.md)中逐项检查。仅参考色彩或气质的图片不作强制复用，不能把用户要求复用的弹窗降成颜色参考。

## 实际索引布局

读取图库 `README.md`。默认图库的索引位于 `_taxonomy/`，README 中的相对路径省略了这一层。

- `modules-catalog.json` 保存模块路由、pngRoot、短标签映射。
- `lihua-module-taxonomy.md` 保存分类原则、同义词和检索建议。
- `by-module/{module-id}.json` 是主模块分片。
- `page-index.slim.json` 供跨模块兜底检索。
- `page-index.json` 供完整审计。日常检索按相关分片或瘦索引读取。

紧凑页面字段为 `f`（版本目录）、`n`（页面名）、`p`（主模块短标签）、`s`（次模块短标签数组）、`u`（UI 形态数组）。缺失标签视为空。路径按 `{pngRoot}/{f}/{n}.png` 拼接，以磁盘实际文件为准。分类文档中的 `/workspace/...` 是历史示例。用户提供的导出可用 `--root /绝对路径`，保留版本子目录、PNG 和对应索引。索引与版本子目录同级的导出也可直接读取。

## 检索方式

1. 从需求提取业务对象、目标和端形态，读取目录选一个主模块和必要的相关模块，用分类文档同义词扩展关键词。
2. 只读取相关分片。先查同功能同状态，再查同功能其他状态或其他模块中的同类控件。需要预查时，以下命令从技能目录执行。

```bash
python3 scripts/search_library.py --module ai --query 回忆录 文稿 --limit 12
python3 scripts/search_library.py --module ai-create --ui 弹窗 --limit 12
python3 scripts/search_library.py --all --query 章节 内容 --limit 15
```

预查的 `--query` 为任一关键词命中，结果按命中数排序。`--ui`、`--secondary` 是额外过滤条件，`--module` 接受目录短标签或完整模块 ID。默认跳过资产；专门查资产或纯组件时，预查可显式加 `--include-assets`。输出附真实路径和存在性。零结果时放宽过滤、使用同义词、搜索相关模块和 misc，最后用 `--all` 查全库瘦索引。索引可能漏标，必要时用 `rg --files` 对磁盘文件名补查。

3. 打开候选实际看图。优先用户指定的适用现状截图，再看同功能、同状态和近版本页面。版本文件夹只提供来源线索，按需要另行核实上线状态。
4. 按本屏任务挑参考，写明为什么适用以及具体取用部分。例如只取导航与标题层级。新页面从真实页面提取必须沿用的结构，内容区的构图、疏密与留白按本页任务处理。局部修改遵守底稿保护范围，状态编辑按本页基准保护范围外。组件外观以对应真实变体为准，截图和规范冲突时按[参考冲突处理](imagegen-inputs.md#页面基准图与状态图的参考输入)。

## 正式生图的当轮图库查询

每次制作页面基准图、状态图、正式候选方案或返修时，都用现有 `RUN` 实际查 App 图库，并另做[组件查询](imagegen-inputs.md#组件规范)。预查结果可用于定位关键词与模块，正式选图来自当轮查询。以下 **TASK** 是任务目录，**RUN** 是 [open](image-actions.md#开始调用) 返回的轮次 ID。

```bash
python3 scripts/lookup.py gallery "$TASK" "$RUN" \
  --module learn --term '强化练习' --term '作业总评' --limit 20
# 打开候选原图，换为本轮真实候选 ID 和用途
python3 scripts/lookup.py select "$TASK" "$RUN" gallery \
  --choose '9月V2/作业总评-引导继续强化练习.png' '参照作业做完后给出后续行动的页面结构和主操作层级'
```

可追加 `--ui 弹窗` 或 `--secondary home` 筛选，以 `--all` 代替 `--module` 查全库瘦索引。已看过适用原图并确认 ID 时，可在查询命令直接附 `--choose ID '用途'`。多选重复 `--choose`，再次 `select` 按本次完整列表更新选图。查询与选择写入 `runs/$RUN/gallery.json`，保留筛选词、来源索引与哈希、候选和已选原图的哈希与用途。相同原图可以在另一轮重查并选用。

查询靠索引和关键词匹配，适用性由主代理打开真实 PNG 判断。图库保持原目录结构和只读使用。
