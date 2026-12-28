# 组件切图库与 App 页面图库

每次生成页面基准图、状态图、正式候选或返修版，都要用同一个轮次 ID 分别查询两套图库。打开选中的原图，写清本屏借鉴什么。任一正式查询缺失，不能启动本轮生图。

| 核对项 | 组件切图库 | App 页面图库 |
| --- | --- | --- |
| 谁维护 | [梨花设计系统](https://github.com/enzosefut/lihua-design-system) | 团队网盘提供页面，UI 设计技能维护本机索引 |
| 查什么 | 组件变体与状态外观，结合设计系统规则和真实 Figma 节点核对尺寸及绑定 | 现有页面的布局、信息层级、操作位置和交互状态 |
| 如何辨认目录 | 设计系统根目录含 `catalog.json`、`data/`、`references/` | 同步目录含各版本页面截图和 `_taxonomy/` 或同级页面索引 |
| 正式查询 | [核对源库并登记](figma-lookup.md) · `lookup.py figma-design-system` | [按轮检索](library.md#正式生图的当轮图库查询) · `lookup.py gallery` |
| 当轮记录 | `ds.json` | `gallery.json` |
| 本轮原图 | `component-references/` | 初始化后保存在 `gallery-inputs/` |
| 如何更新 | 仅在用户明确要求时按[设计系统更新流程](https://github.com/enzosefut/lihua-design-system/blob/main/refresh.md)同步 | 网盘完成同步后按[页面图库初始化说明](library.md#本地图库初始化)刷新本机索引 |

两个查询的 `--root` 分别指向表中各自的目录。不要共用同一个路径。记录和原图都保存在 `runs/<轮次 ID>/` 下。初始化、预查和其他轮次的记录不能替代本轮正式查询。

页面截图与组件规范冲突时，保留所选组件的固定属性，通过调整外围布局还原页面意图。用户指定的改版底稿和需求原型另按[参考输入规则](imagegen-inputs.md)处理。
