# 根据反馈修订整个 Figma Page

为人类反馈新建任务目录，在初始化清单写 `"page_revision": true`。主代理按[反馈记录](feedback.md)登记原话，列出要改的屏、同类屏及判断理由。沿用已批准制作文件。每轮用 Figma 原生 `PageNode.clone()` 复制上一版整个 Page，再修改副本中的对应画板。一个 Page 内不同任务组的交付合并登记，保留同一份副本。默认从实际源 Page 名生成「原名 · 第二版」「原名 · 第三版」，省去已有的末尾版本。需要指定确切页名时，在 `spec.json` 增加 `"page_name": "指定的完整页名"`，后续轮次仍继续递增。

仅改已有状态时，清单保留同页基准。在 `same_kind` 对基准写 `change:false` 和理由，不列入 `affected`。只读基准仍完成双查询、`start`（`changes:[]`）、`reuse-art` 和 `intent`，起稿脚本返回 `read_only_base`。不执行写入，直接用副本实际读回和同版导出进行 `capture`，附原样的 `page_source`。复核与原版 PNG 一致后照常独审、签审，用于对应状态首图。不能虚构制作操作。若确实需要改基准，先重新核实范围。

准备 `spec.json`。上一轮由同一 Page 上多组任务交付时，逐组填写任务目录及已提交的版本 ID。用户在签审版本展示后、交付前反馈时，该组填写 `{"task":"/absolute/task/reading","presentation":"实际展示定位"}`。系统核对已登记展示、实际签审运行和 PNG，同时复制 Page 上其他画板。不同组使用相同屏号时，在相应来源中填 `"aliases": {"原屏号": "本轮唯一屏号"}`。连续修订应选最新 Page 的已交付版本，上一轮未改的画板沿用已核验的新位置。

```json
{
  "sources": [
    {"task": "/absolute/task/reading", "delivery": "交付版本ID"},
    {"task": "/absolute/task/recording", "delivery": "交付版本ID"}
  ],
  "affected": {"reading-empty": "把操作按钮移到文稿下方"},
  "same_kind": {
    "reading-empty": {"change": true, "reason": "本轮明确点名的空状态"},
    "reading-filled": {"change": false, "reason": "有文稿时入口已经在文稿下方"}
  }
}
```

```sh
python3 scripts/page_revision.py prepare "$TASK" "$TASK/spec.json"
python3 scripts/page_revision.py read-script "$TASK" "$SOURCE_PAGE" > "$TASK/read-source.js"
```

用[官方 Figma MCP](figma-production.md#核对目标)执行生成脚本，使用实际制作文件的 key。对每个 `next_offset` 以 `read-script … --offset "$OFFSET"` 生成下一段，保存实际结果和定位。脚本直接遍历实际节点（含隐藏子层），留存结构、组件来源、连线和关键外观字段的变更校验值。单屏约束仍用完整节点和绑定数据核对。一次分页采集期间暂停修改。用 `boards` 列出需要导出的实际 Frame ID，这包含已交付画板和 Page 上其他顶层画板，包括放在 Section 或组中的画板。保持上一轮输出设定，使用官方工具下载 PNG；可在一次 `download_assets` 调用中批量下载。

```sh
python3 scripts/page_revision.py boards "$TASK" "$SOURCE_PAGE" "$TASK/source.json"
python3 scripts/page_revision.py clone-script "$TASK" "$TASK/source.json" > "$TASK/clone-page.js"
```

`source.json` 的结构如下。使用原样工具输出和实际文件路径，脚本负责解析节点、检查覆盖和比较哈希。

```json
{
  "reads": [
    {"tool":"use_figma","call_reference":{"chat":"实际会话","call_id":"实际读取"},"result":{}}
  ],
  "exports": {
    "10:20": {
      "tool":"download_assets","call_reference":{"chat":"实际会话","call_id":"实际导出"},
      "file_key":"实际制作文件","page_id":"1:2","frame_id":"10:20",
      "path":"/absolute/captured.png","sha256":"实际PNG的SHA-256"
    }
  }
}
```

用官方 `use_figma` 执行 `clone-page.js`。脚本在动作前核对文件 key、源库隔离、源 Page、已知页面清单和源页结构清单。写入返回的副本键与独立回读一致时，才能登记。遇到超时，先看原调用和实际页面。用同一代码重试时，本轮标记和实际副本页名都一致时，仅返回 `existing`。已有同名 Page 或曾写入的副本改名时，先核对页面身份。这时在复制回执中同时登记 `original_attempt.call_reference`。无法确证副本身份时先处理现场。原页面的本地主组件留在原位。范围外、来源可核实的独立主组件，原生复制后须成为引用原主组件的实例，逐项比对真实 ID、key、层级和外观。涉及本地主组件内部修改、组件集或来源无法核实时先停住，严禁写母版。梨花库实例也须核对真实来源。

在任何屏幕编辑之前，用 `read-script` 独立回读 `COPY_PAGE`。副本首次导出列表使用 `boards "$TASK" "$COPY_PAGE" "$TASK/target.json" --source "$TASK/source.json"`。整理 `registration.json`，顶层的 `source` 与 `target` 分别是完整的 Page 回读和导出回执。`clone` 包含 `tool: "use_figma"`、`call_reference` 和原样 `result`。通过登记后再绑定制作目标。

```sh
python3 scripts/page_revision.py register "$TASK" "$TASK/registration.json"
python3 scripts/figma_actions.py bind "$TASK" "$FILE_KEY" "$COPY_PAGE"
```

在对应 Frame 内按批准的范围制作。终审核对根 Frame 的实际 x/y 和所属容器，长页可按需求调整高度和内部图层。沿用本轮单屏设计和签审。已有状态在 Page 副本中的对应状态画板内修订，继续核对本页当前已审基准及首张状态输入。[制作与登记](figma-production.md)

明确得到人类原地修改指示时，可在 `spec.json` 写入 `"mode":"in_place"` 和 `authorization`，内含用户完整原话 `quote`、真实消息 `event` 和明确涵盖该 Page 的核实结果 `observation`。主代理核对原话语义，脚本重验消息来源。登记时只填 `source`，绑定获准的原 Page。这个选择只决定在哪个 Page 实施，制作及终审继续使用各自的许可。

## 终审

各受影响屏签审后重新回读并导出整个目标 Page。复制模式再独立回读原 Page 和其画板；原地模式只回读目标。保存至 `final-page.json`，顶层 `target` 是新回读，复制模式另填 `source`。所有回读都需新调用。

```sh
python3 scripts/page_revision.py recheck "$TASK" "$TASK/final-page.json"
```

把通过结果的 `page_revision_check` 放入本版交付报告。脚本检查受影响屏的最后签审、范围外画板 PNG 和结构、原页及目标页全量画板覆盖、原型连线和调用复用。副本首次比较时以父子关系和子层顺序对应变化后的节点 ID；终审继续对照副本实际节点和原页。若 PNG 有差异，先核对同尺度、同方式导出，再检查画布。全 Page 核验和逐屏实看、组件审计及最终签审各有证据。记录及 PNG 归档在任务的 `page-revision/`。
