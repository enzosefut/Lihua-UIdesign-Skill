# 本轮核对 Figma 组件与组件切图库

每个基准、状态、正式候选和修订轮，都要重新读取组件属性和检索 [App 页面图库](library.md#正式生图的当轮图库查询)。按任务的 `figma.library_file_key` 读取源库，新建任务默认使用[梨花组件库](https://www.figma.com/design/05gUNwjkjMts6RdEfBaWs8/?node-id=0-1)。普通需求只读[组件切图库](../../lihua-design-system/SKILL.md)。可以跨轮选同一张图，每轮要保留独立的查询、实看和用途记录。

## 选取和核对

1. 凭场景、操作层级、款式和状态查找本地组件。按准确的组件和变体核对，多个库可能使用相同节点编号。打开 `imagegenInput` 的原图，结合组件说明和本轮需求选图。没有独立可见内容的内部构件，用 `parentReferenceId` 定位上层组件，另查该上层组件的真实 ID。
2. 加载官方 Figma 技能，建立或复用本次任务会话。在[只读查询脚本](../scripts/figma_lookup.js)的 `request` 填入本轮 `run_id`、源库 `file_key` 和准确的 `node_ids`，在该源文件实际调用 `use_figma`。核对真实文件、组件组、变体 key、逻辑宽高、布局、文字槽、样式和变量绑定。若工具未返回当前文件 key，核对实际 MCP 请求。同时保留隐藏文字和被覆盖的槽位。生图提示及可见文案审计只用当前显示的文字，隐藏层宽度不作为按钮高度或宽度依据。样式、变量解析缺失时标注具体字段。源库可读不代表目标文件可导入实例。
3. 查询太大时减少一批的节点数。单个复杂组件从 `part: 0` 开始。返回 `component_part` 时，将 `part` 改为 `next_part` 的值继续读同一节点，直到返回 `null`。在 `lookups` 中连续、按序保留各次调用的完整结果。登记时自动合并。漏批、顺序错误或内容变化时重新读取该组件。
4. 核实选图和本轮组件的外观、状态与用途一致。逻辑尺寸来自实际组件，PNG 可能包含阴影或像素取整。文件、节点、组件 key、组件组、变体属性和逻辑尺寸由脚本比对。颜色或文字样式可能单独更新，主代理还要对照真实绑定和实图。缺图或不一致时按下方办法处理。

```sh
python3 -B ../lihua-design-system/scripts/lihua_catalog.py find 'Button 按钮' 'size=large' 'style=level 1,' 'state=default'
```

## 按轮归档

下面的 `result` 要替换为实际 MCP 返回对象。保留可定位到真实调用的 `chat` 和 `call_id`。每个选中变体只写一次。默认 `instance` 要求画板有对应真实实例。仅供外观参照时填写 `reference`，说明实际用途。

```json
{
  "lookups": [
    {
      "file_key": "05gUNwjkjMts6RdEfBaWs8",
      "call_reference": {"chat": "<本轮会话>", "call_id": "<查询调用>"},
      "result": "<替换成完整的 use_figma 返回对象>"
    }
  ],
  "selected": [
    {"id": "36:301", "use": "instance", "reason": "本屏主操作采用一级 Large 按钮，高度保持 48 px，宽度按容器调整"}
  ]
}
```

```sh
python3 -B scripts/lookup.py figma-design-system "$TASK" "$RUN" --receipt "$TASK/本轮Figma查询.json"
```

默认使用梨花设计系统的组件切图库。`figma-design-system --root` 只接受同一 Figma 源库的完整设计系统快照目录，目录内应有 `catalog.json`、`data/` 和 `references/`。不要传入单独的切图子目录或 App 页面图库的网盘路径。不要手填 `local_reference`。登记后在本轮 `ds.json` 核对查询、用途、逻辑尺寸、快照日期、来源路径和文件摘要。脚本将选图原样归档到 `component-references/`。`ds.json` 的 `constraint_basis` 同时返回固定属性、条件、规则编号和来源摘要。按[组件约束](component-constraints.md)核对本轮允许变化的字段。准备期可重新登记完整清单。完成本轮 App 页面图库查询和选图后，使用 `start` 给出的有序原图路径作为实际 ImageGen 输入。

## 缺图或源库已变更

确认当前变体和可用上层组件，优先选用符合本轮需求的同源原图。如果仍缺少有效切图，可用官方 `download_assets` 对该源节点单独导出至任务目录。实看并核实文件、节点和 PNG 原始字节，用 `shasum -a 256` 计算摘要。只为这一项在 `selected` 的对象内增加下列 `export` 字段，保留实际调用位置。不得使用本地旧图冒充临时导出。

```json
{
  "id": "36:301",
  "use": "instance",
  "reason": "当前变体已更新，采用同节点本轮导出图",
  "export": {
    "file_key": "05gUNwjkjMts6RdEfBaWs8",
    "node_id": "36:301",
    "path": "/absolute/real-tool-export.png",
    "sha256": "<实际 PNG 摘要>",
    "call_reference": {"chat": "<本轮会话>", "call_id": "<实际导出调用>"}
  }
}
```

普通需求只读组件切图库。只有用户明确要求同步组件切图库时才按[全量更新说明](../../lihua-design-system/refresh.md)执行。已开始的混合轮次按当轮实际归档复核，兼容原来的逐项导出记录。新版规范影响现有稿件时查明[关联范围](delivery.md)，按原流程另开新版，不覆盖已审输入和决定。
