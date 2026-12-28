# 同宽对照与视觉审核报告

主代理按每次 Figma 捕获准备独立复核。独审打开该版 `visual-board.png` 实看整屏，也可在 `visual-board.html` 调整缩放、打开独立原图或核对图片摘要。每列按目标画板逻辑宽度等比例缩放，长页保留完整高度。左侧是 ImageGen 原稿，右侧是本次 Figma 导出。其后按实际来源列出状态底稿、本页旧稿、前次导出、返修前旧版和本轮选定的 App 页面图库原图。

对照只读取 PNG 和本轮冻结记录，沿用需求原型与选前示意的排除规则。生成 PNG 需要本地已启用 Pillow 的 Python 3。可直接打开 PNG，也可把任务目录保留在一起以查看 HTML，外部参考图随对照 HTML 嵌入。

## 接口

- `build(task, run)` 针对 `run['captures'][-1]` 生成 `runs/<id>/figma-NNN/visual-board.png`、`visual-board.html` 和 `visual-board.json`。已生成时校验归档并返回原清单。
- `verify(task, run)` 只读复核来源、尺寸和生成文件，返回同一清单。回看旧版时传入包含从首版到目标版的 `captures`。
- 清单含任务内相对位置和各文件 SHA-256。独审记录保存清单的 `fingerprint` 到 `board_fingerprint`，主审决定通过 `review_sha256` 关联实际独审文件。

## 查看全部屏幕

```sh
python3 -B scripts/visual_board.py report "$TASK"
```

独审收件、主审决定、阶段展示及组包时自动刷新，也可按上述命令随时刷新。打开任务目录的 `视觉审核/审核报告.html`。报告按屏列出各版对照、逐条意见、处理结果及当前签审状态。统计使用对照指纹吻合的独审记录和摘要吻合的主审决定。组件审计失败和缺失证据逐版显示。报告只呈现审核摘要，反馈原话继续留在任务记录里。
