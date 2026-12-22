# 本轮从 Figma 读取梨花组件

每个正式基准、状态、候选和修订轮各自查询。沿用任务指定的 `workflow.json` 中 `figma.library_file_key`。仅按此次需要读取候选和导出选中变体。原有本地索引可辅助定位节点，混合任务凭证使用实际 Figma 读回。App 图库仍用原命令，独立实看并登记。

1. 查本轮所需组件的准确节点 ID。可按选定库查 Figma 组件，或从同一源库的既有索引找定位线索。同名变体必须核对库和款式。用官方 Figma MCP 建立或复用本次任务会话，按开发技能要求读取源库。
2. 将 [只读查询脚本](../scripts/figma_lookup.js) 顶部 `request` 填成本轮 `run_id`、源库 `file_key` 和当前查询的 `node_ids`，实际调用源库 `use_figma`。给复杂组件缩小单次查询范围，分批保留完整返回。表单返回内有组件 ID、源 key、组件族、变体、逻辑宽高、布局、字号与变量绑定。样式或变量解析为 `null` 时标注缺口。只读返回不证明项目文件已可导入该实例。
3. 按本轮场景选择源节点，每个选中节点用官方 `download_assets` 在该源库导出原始 PNG，核对格式、尺寸和局部外观。实际打开原图，说明本屏用途。默认 `use: "instance"`，正式画板须用对应的组件实例。仅用于视觉参考时明确填 `use: "reference"` 和理由。记录真实导出调用、源文件 key、组件节点 ID 和原始文件 SHA-256。

准备下面这样的 JSON。每条 `lookups[].result` 复制本轮真实 MCP 返回的完整数据。保留可定位会话及实际调用的 `chat`、`call_id`。工具另有结果定位时也一并记录。示例中的标记需替换为真实值。

```json
{
  "lookups": [
    {
      "file_key": "GnNgslwynLHcG55RRlDcmw",
      "call_reference": {"chat": "<查询所在会话>", "call_id": "<实际读取调用>"},
      "result": "<用实际 use_figma 返回的对象替换整个字符串>"
    }
  ],
  "selected": [
    {
      "id": "36:301",
      "use": "instance",
      "reason": "本屏主操作采用 Large 强调按钮",
      "export": {
        "file_key": "GnNgslwynLHcG55RRlDcmw",
        "node_id": "36:301",
        "path": "/absolute/real-tool-export.png",
        "sha256": "<实际 PNG 哈希>",
        "call_reference": {"chat": "<导出所在会话>", "call_id": "<实际导出调用>"}
      }
    }
  ]
}
```

```sh
shasum -a 256 "/absolute/real-tool-export.png"
python3 scripts/lookup.py figma-design-system "$TASK" "$RUN" --receipt "$TASK/本轮Figma查询.json"
```

命令将实际选图原样归档到本轮 `component-references/`，把结果、用途、原图尺寸和哈希写到 `ds.json`。准备阶段可更新本轮选图，用新的完整清单重新登记。正式开始后身份和证据固定。仍需完成同轮图库查询才进入 `start`。实际生图使用 `start` 核定的归档图路径。

脚本校对本轮身份、源库、节点、记录结构及 PNG 摘要。主代理对照工具记录，核实传入的文件、读取结果、导出节点和实际图片，确认用的是指定库。MCP 未返回当前文件 key 时从实际请求核对。旧查询或其他轮次的调用凭证不能补当前轮。发现源变体或其规范已更新，按原流程检查受影响范围，为仍在准备的轮次重查。进入正式制作后按原规则开新版。
