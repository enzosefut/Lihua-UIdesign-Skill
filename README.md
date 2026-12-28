# 梨花 UI 设计技能

**技能作者　Jinglin** · [版本记录](CHANGELOG.md)

在 Codex 中根据需求设计梨花 App 页面，交付可编辑的 Figma 稿。ImageGen 负责整屏视觉设计，Figma MCP 使用梨花组件库里的真实组件制作页面。每屏都要核对组件属性、对照原稿审图，并在交付前修复发现的问题。

## 安装

从 GitHub 安装 **UI 设计 Skill** 和 **梨花 App 设计系统 Skill**，再从团队网盘同步 **App 图库**。设计系统提供组件约束、样式、变量和全量组件切图，App 图库提供现有页面截图。

### 1. 安装两个 Skill

| 公开仓库 | 下载 | 安装文件夹名 |
| --- | --- | --- |
| [梨花 UI 设计](https://github.com/enzosefut/Lihua-UIdesign-Skill) | [下载 UI 设计 ZIP](https://github.com/enzosefut/Lihua-UIdesign-Skill/archive/refs/heads/main.zip) | `lihua-ui-design-precision-image` |
| [梨花 App 设计系统](https://github.com/enzosefut/lihua-design-system) | [下载设计系统 ZIP](https://github.com/enzosefut/lihua-design-system/archive/refs/heads/main.zip) | `lihua-design-system` |

解压两个 ZIP，把各自包含 `SKILL.md` 的文件夹改成表中的名称，再完整放入 `~/.codex/skills/`。两个文件夹应当并列，路径如下。

```text
~/.codex/skills/
├── lihua-ui-design-precision-image/SKILL.md
└── lihua-design-system/SKILL.md
```

### 2. 同步并初始化 App 图库

把团队网盘里的梨花 App 图库同步到电脑，确保 `_taxonomy` 和各版本的页面截图已下载。**把同时包含它们的文件夹路径或本机 `file://` 链接发给 Agent 即可。** 图库可以留在任意同步位置。网盘网页分享链接无法用于本地检索。

可直接复制下面这句话，替换其中的路径。

```text
使用 $lihua-ui-design-precision-image 初始化我的本地图库「/Users/我的用户名/团队网盘/梨花 app 图库」。
请检查能用的页面数量，报告缺图或格式异常，并打开一张页面验证。
```

初始化成功后，Agent 会记住这台电脑上的位置，后续需求可以直接用。索引保存在个人目录，团队网盘里的文件保持原样。网盘更新后可以说“刷新本地图库”，换位置时把新路径发给 Agent 重新初始化。只想临时使用某份图库时，请说明“仅本次使用”。

详见[图库初始化、检索与记录](references/library.md#本地图库初始化)。

### 环境和权限

- 使用支持 ImageGen、官方 Figma MCP、图片查看和独立子代理的 Codex 环境。审核需要读取本机 Codex 会话记录。
- 确认能读取团队的梨花组件库，并能编辑本次需求的 Figma 制作文件。两份文件分开，组件库只读。
- 建议使用 Python 3.10 或更高版本，并安装 Pillow，用于生成同宽审图对照。

## 开始设计

在本次需求的工作目录打开 Codex，附上需求文档，把下面的占位内容换成实际制作文件链接。

```text
使用 $lihua-ui-design-precision-image，根据附件设计跟读练习页。
请在 <Figma 制作文件链接> 中制作，先给我看默认状态。
我确认后，再做录音中和提交完成两个状态。
```

如果只改现有页面，附上当前页面截图或已确认的设计稿，说明要改和要保留的区域。需求原型只用于理解功能和大致位置。收到审稿意见后，技能默认复制上一版 Figma Page，在副本上修改。

**组件约束优先。** 例如，选用的大按钮固定高 48 px，即使 ImageGen 原稿看起来只有 44 px，也要保留 48 px，改用外围间距和布局来适配。

## 查看结果

- 正式交付包含可编辑 Figma 画板链接、同版 PNG、可缩放的 HTML 总览、ZIP 和制作依据。
- 在本次需求目录打开 `视觉审核/审核报告.html`，可查看 ImageGen 原稿与 Figma 导出图的同宽对照、审核意见和返修结果。
- 人工反馈保存在本次需求目录的 `feedback.jsonl`。反馈原话和内部审核报告均不放入交付包。

详见[技能流程](SKILL.md)、[审核与返修](references/visual-review.md)、[整页改稿](references/page-revision.md)和[交付说明](references/delivery.md)。

## 署名与使用范围

本技能由 Jinglin 设计与开发。团队内部转交时请保留作者署名和第三方许可声明。技能代码、文档及后续改进的权属与复用范围，以适用法律和有效书面约定为准。本 README 不授予整套技能的公开许可。

梨花 App 的品牌、组件库、组件切图、页面图库、需求及设计稿按公司规定和相应授权使用。请通过公司认可的渠道向获授权的同事提供资料，勿将内部资料、需求目录或反馈记录上传至公开仓库。

本技能引用的 [OJO 设计资料](references/general-ui-design/sources/ojo-app-ui.md#授权)由 touchine-ojo 提供，沿用原 MIT 许可。该许可适用于对应的第三方内容。
