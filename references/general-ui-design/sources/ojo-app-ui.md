# OJO 的 App 布局、排版与审图方法

本文件保存本地原包 OJO-Design-Skills-main 中 App UI/UX 与编辑式设计两个模块涉及布局、排字和静态审图的英文选段。日常制作直接使用上一级的中文方法；其中的字体、尺寸和组件状态以项目本轮查到的规范为准。

下文分三种证据：引用块是本地原包的英文原文；“案例观察”记录示例图里实际可见的排法；“梨花用法”是对应的手机端适配。原包里的网站尺寸、视觉风格和流程指令只作来源背景。制作时按[手机界面的布局与排版技巧](../layout-and-typography.md)和当前需求执行。

查阅：[手机结构](#导航容器与手机单列) · [字阶与间距](#字阶间距和语意完整) · [状态与静态证据](#表面控件与静态审图) · [原图 02–08](#七张案例图的读法) · [原规则的适用范围](#如何取舍原包的规则)。

## 设计意图和风格依据

来源文件 `skills/app-ui-ux-best-practices/SKILL.md`，原包行号 14–16、26–34。

> **Intentionality:** Nothing is arbitrary. Every color, shadow, radius, and spacing value must serve a clear purpose within the chosen visual direction.
>
> **Surprise within coherence:** The interface should feel familiar enough to use without friction, yet surprising enough to be memorable. Avoid generic patterns while maintaining usability.

> Before exploring directions, derive the product's **register** from evidence — the product's subject matter, audience, brand voice, cultural context, and goal. Classify internally along five observable dials:
>
> | Dial | Poles | Observable in |
> |---|---|---|
> | `Energy` | quiet ↔ loud | saturation budget, contrast, element collision |
> | `Finish` | raw ↔ polished | edge treatment, texture noise, alignment strictness |
> | `Density` | sparse ↔ dense | whitespace scale, layering, grid discipline |
> | `Weight` | light ↔ heavy | font weight, color-block area, shadow hardness |
> | `Seriousness` | playful ↔ solemn | corner radius, illustration language, motion amplitude |

## 内容分组与疏密

来源文件 `skills/app-ui-ux-best-practices/SKILL.md`，原包行号 338、348。

> **Modular Construction**: Organize functional blocks into distinct modules. Column-based layouts for visual balance.

> Whichever tier applies, rhythm must be deliberate: dense means controlled collision with clear reading order, not accidental clutter; sparse means active whitespace, not emptiness.

## 文字层级

来源文件 `skills/app-ui-ux-best-practices/references/visual-tokens.md`，原包行号 150–154、166–169。

> **Hierarchy Through Variation:**
> - Vary both weight AND letter-spacing to create hierarchy with personality
> - Display/headlines: tighter letter-spacing
> - Body: normal letter-spacing
> - Captions/labels: slightly wider letter-spacing

> **Hierarchy Discipline:**
> - Maximum 3 distinct typographic styles above the fold (EXEMPT: Editorial/Magazine layouts may mix multiple typefaces intentionally for artistic contrast)
> - If you need a 4th style in standard UI, reconsider the information architecture
> - LLMs tend to add extra label layers that break hierarchy -- resist this

## 主次操作与数字对齐

来源文件 `skills/app-ui-ux-best-practices/references/design-audit.md`，原包行号 70–73、124–126。

> - [ ] Primary CTA buttons use the primary accent color
> - [ ] Primary buttons are most visually prominent interactive element
> - [ ] Secondary buttons are visually subordinate to primary
> - [ ] Button hierarchy is immediately clear

> - [ ] Prices, metrics, and data align vertically
> - [ ] Monospace NOT used for all numbers (only code/technical)
> - [ ] Financial data right-aligned with aligned decimals

## 手机布局与排版的补充依据

以下是[手机界面的布局与排版技巧](../layout-and-typography.md)使用的原文。文中的原始网站示例用于溯源；中文方法按手机屏幕、当前产品规范和需求原文转译。

### 手机布局模式与加载反馈

来源文件 `skills/app-ui-ux-best-practices/references/component-recipe.md`，原包行号 390–391、393、118。

> | **List + Detail** | Master list → pushed detail | Browsing, inbox, catalog (pairs with the Stack shell) | Canonical mobile drill-in |
> | **Hub Tile-Grid** | Entry tiles launching sub-flows | Launcher/home of multi-feature apps (pairs with the Hub shell) | 2-col tile grid + safe area |

> Respect the Mobile Exemption: pure single-column stacks are natural on phone — elevate them with typography and vertical rhythm rather than forcing bento/asymmetry.

> Replace button text with spinner, or show spinner alongside text.

### 双侧比较、混排、占位与报错

来源文件 `skills/app-ui-ux-best-practices/references/anti-patterns.md`，原包行号 243、692、707、651、726。

> Attempting to align text symmetrically (e.g., `[Name] [Avatar] VS [Avatar] [Name]`) often fails if the left-side name is long.

> | **Waterfall misuse** | Structured data in masonry | Use grid for comparisons |

> | **Improper CJK** | Chinese/English weight mismatch | Match visual weight |

> | **Loading** | Skeleton matching content layout |

> | **Silent errors** | Red border only, no explanation | Text explanation + fix suggestion |

### 变化数字与字阶

来源文件 `skills/app-ui-ux-best-practices/references/visual-tokens.md`，原包行号 163–164、173。

> **Numeric Data:**
> - Use `tabular-nums` (font-variant-numeric: tabular-nums) for all numeric data, tables, and dashboards

> Different products need different typographic intensity. Select a mode based on the visual direction — a Compact utility app is a first-class choice, NOT a watered-down Editorial one.

### 任务首屏、文字焦点与图文位置

来源文件 `skills/app-ui-ux-best-practices/references/hero-enrichment.md`，原包行号 28–29、62、93、124。

> 1. **Is the user already inside a product surface?** (post-login dashboard, app home, settings, any utility view)
>    → **Tier 0.** No hero. Start with the working surface. Stop.

> - Whitespace is doing work. The headline is anchored asymmetrically (off-center, with a clear empty quadrant) OR fills the frame edge-to-edge with a deliberate left-rag.

> - Image and type are composed, not stacked. Common compositions: image-left / type-right (60/40), image-fullbleed / type-overlaid (with a contrast strategy), image-as-bg / type-anchored-corner.

> - A baseline grid that the elements snap to — visible or implied. A consistent vertical rhythm.

### 移动端图文重排

来源文件 `skills/pixel-paper-editorial/references/web-design.md`，原包行号 53。

> Desktop layouts may be asymmetric; mobile layouts should restore a clear reading order. Collapse grids as content requires, preserve image proportions, and let headlines wrap naturally. Avoid fixed-height text cards that clip content. Touch targets should be at least about 44px.

### 封面层序和窄屏取舍

来源文件 `skills/pixel-paper-editorial/references/collage-hero.md`，原包行号 44。

> On mobile, reflow the subject, headline, and CTA into a clear reading sequence. Reduce sticker count or size before reducing text readability. Do not clip faces, products, action labels, or important headline letters. Use natural dimensions and responsive constraints rather than scaling the entire poster.

同文件第 36 行摘句。

> Controls must not be covered by decorative layers.

## 导航容器与手机单列

**先辨认用户怎样到达下一步。** OJO 把导航壳与页内版式分开。TabBar 表示同级目的地，Stack 表示逐级进入，Hub 用入口发起不同流程，Single-view 围绕一项工作提供局部操作，Feed 适合逐个浏览条目。进入课程再选章节，是层级关系；录音中的计时和取消，是当前任务中的操作。两者需要不同的操作位置。

来源文件 `skills/app-ui-ux-best-practices/SKILL.md`，原包行号 194、196。

> **Navigation shell selection (mobile/app — CRITICAL)**: when the platform is mobile/app, each direction must declare its **navigation shell** — `TabBar` (3-5 peer destinations) / `Stack` (drill-in) / `Hub` (launcher of tiles) / `Single-view` (one focused surface + sheets) / `Feed` (full-screen gesture cards) — coherent with its Layout Vibe and the product's real flow. Do NOT default every app to a bottom TabBar; a 5-tab bar is earned only by 3-5 genuinely peer destinations. See `write-mobile` "Navigation Shell Decision" for the implementation recipes. Across the 2-3 proposed directions the shell SHOULD vary where the product reasonably supports it.

> **Mobile/App Structural Lens (APP/Mobile)**: alongside the navigation shell, decide which moments carry visual expression and which routine controls should stay quiet — keep concrete evidence such as player controls, feed rhythm, canvas edge tools, catalog comparison, or tactile media surfaces if the concept depends on them. This is a design lens, not a mandatory output schema: mention only compact, user-useful hints in Layout, Pages, or Motion. Do not print internal UI-language taxonomies, four-pillar schemas, fixed field names, or long implementation contracts.

**再看每个容器说明什么。** 原包把卡片定义为分组、分隔和层级，又在状态表里按是否可点击、是否做校验分别给条件。检查一排卡片时，先找共同的比较字段；如果总结果、分项、操作全被同款卡片并列，视觉权重就掩盖了业务关系。适用的梨花方案是“结果领读，分项沿同一列往下看”。

来源文件 `skills/app-ui-ux-best-practices/references/component-recipe.md`，原包行号 218–220、224–230。

> Base structural element for grouping content.
>
> **Purpose:** Content grouping, visual separation, hierarchy

> - Hover: optional (if clickable)
> - Focus: if interactive
> - Active: if clickable
> - Disabled: if conditional rendering
> - Loading: if content loads dynamically
> - Error: if validation applies
> - Success: if validation applies

**原文有两个不同的观察尺度。** 整站风格审计期待编辑页有非线性段落，移动端模式库明确接受窄屏单列。梨花阅读和填写页取单列的可读性；若局部内容需要表达，先在一个可改的区段试图文关系，再检查回到正文后的读序。指定页面探索时，两版可以各有合理的阅读顺序；实际的导航入口和业务步骤只在已确认范围内调整。

来源文件 `skills/app-ui-ux-best-practices/references/design-audit.md`，原包行号 269–271。

>   - `EDITORIAL` — MUST use at least one non-linear section (Bento Grid, asymmetric columns, overlapping elements, or editorial rhythm). Pure flex-column = FAIL.
>   - `UTILITY` — linear layout allowed, but MUST be elevated through typography, deliberate spacing rhythm, or considered micro-interactions (in the declared register's vocabulary). Visually bland linear = FAIL.
>   - `HYBRID` — MUST contain at least one heterogeneous layout zone (e.g. featured hero or bento section) AND at least one clean linear section. A layout that is entirely one mode = FAIL.

## 字阶、间距和语意完整

**字阶先解释职责。** OJO 分为紧凑、编辑式和强展示三种文字强度；它另列的字号区间有具体媒介前提。梨花可让录音页的正文稳、成果页的一个结果更突出、章节封面的篇名成为主图形，但仍复用查到的正文、标题和控件文字角色。看见首屏样式过多时，先问是否重复起了几层标题，再谈降字号。

来源文件 `skills/app-ui-ux-best-practices/references/design-audit.md`，原包行号 119–120、125–126。

> - [ ] NO: Overheading + Heading + Subheading + Label + Body + Caption (unless explicitly designing an Editorial/Magazine layout)
> - [ ] Clear hierarchy without excessive variation

> - [ ] Monospace NOT used for all numbers (only code/technical)
> - [ ] Financial data right-aligned with aligned decimals

**宏观间距和微观间距解决两类问题。** 原文一处使用 8pt 栅格，一处允许 4px 或 8px 基准，还有紧凑与宽松的分段。这里保留“视觉间距来自一套尺度、组内和跨组分开调”的做法。设计系统已有的内边距、手机安全区和中文行高是当前项目的取值依据。

来源文件 `skills/app-ui-ux-best-practices/references/visual-tokens.md`，原包行号 185、200。

> Choose a base unit of **4px** or **8px**, then define multiplier scale.

> **Macro Whitespace (Section Separation) — take from the `Density` dial:** Sparse register 64-120px between major sections; Standard 32-64px; Dense/poster register 8-32px with intentional overlaps and edge-to-edge bleeds allowed. Do not apply the sparse value as a universal default.

**内容变长时先保住决策信息。** OJO 用对称布局说明可变文字会挤压中轴，网站示例给出了截断解法；同一原包的小屏编辑案例要求标题自然换行、卡片随内容增高。可截断的辅助列表项沿用真实组件；关键选项差异、价格单位和用户指定的原文，应先试换行、扩大可用宽度或上下重排。中英文混排沿用语种和文字角色的真实规范，按肉眼的轻重和基线复核。

来源文件 `skills/app-ui-ux-best-practices/references/anti-patterns.md`，原包行号 245、704–707。

> - ✅ **Good**: `grid grid-cols-[1fr_auto_1fr]` with `truncate` on text columns.

> | **Thin on dark** | Light weight on dark backgrounds | Regular or higher |
> | **Low contrast** | Gray (#999) on white | Minimum 4.5:1 ratio |
> | **Mixed systems** | Different fonts for same purpose | Unified type scale |
> | **Improper CJK** | Chinese/English weight mismatch | Match visual weight |

## 表面、控件与静态审图

**背景、内容和前景分别表达层级。** 原包在材质章节用不同层级的投影举例，也列出只用描边的平面处理。对已有产品的表单和底部弹层，先查底色、表面、字段和蒙层的现成样式，再判断哪块需要边界、哪块需要浮起。材质示例属于品牌探索，其光影参数不会成为每张梨花页面的默认值。

来源文件 `skills/app-ui-ux-best-practices/references/material-metaphor.md`，原包行号 195、201–204。

> | **Border Only** | Outline definition, no elevation | Flat aesthetics, line art, technical precision | border border-gray-200 |

> **Example System (Paper + Library):**
> - Level 0 (Background): No shadow, base color
> - Level 1 (Content Cards): shadow-sm (0 1px 2px rgba(0,0,0,0.05))
> - Level 2 (Floating Modals): shadow-lg (0 10px 15px rgba(0,0,0,0.1))

**当前选项、主要动作、错误提示是三个不同信号。** OJO 的主按钮承担主要动作，导航需要当前态与其他项可分辨。两个控件都用品牌色，也可用真实变体中的文字轻重、底形、指示条或图标区分。原包建议在灰度下判断可辨识度；梨花把它用作疑难页面的诊断方法。测文字对比时选文字真实覆盖的区域，不能用图片平均底色代替。

来源文件 `skills/app-ui-ux-best-practices/references/component-recipe.md`，原包行号 248–250、332、623–629。

> Main call-to-action button.
>
> **Purpose:** Primary user action, highest visual weight

> - Clear active/current state distinction

> - Don't rely on color alone for state indication
>
> **Implementation:**
> - Use contrast checker tools
> - Test with grayscale filter
> - Add icons or text labels alongside color indicators
> - Provide alternative cues (borders, icons, text)

来源文件 `skills/app-ui-ux-best-practices/references/design-audit.md`，原包行号 113–114。

> - [ ] Secondary text has >= 4.5:1 contrast (don't rely on lower standards)
> - [ ] Text on colored backgrounds meets contrast requirements

**字段与图标也占版面。** 原文将字段边界、内部空间、标签关联并列，图标章节要求控制整组线条粗细。梨花实图可检查输入文字起点、后置图标槽、标签基线和错误说明归属。项目已有的选中/未选变体可能确实改变填充或字重，按实际变体复核。

来源文件 `skills/app-ui-ux-best-practices/references/component-recipe.md`，原包行号 305–306、309、346–348。

> - Clear visual boundary (border)
> - Sufficient internal padding

> - Label association

> Loading: (typically N/A)
> Error: (typically N/A)
> Success: (typically N/A)

来源文件 `skills/app-ui-ux-best-practices/references/icon-guidelines.md`，原包行号 11。

> | **Stroke Weight** | Consistent across all icons | 1.5px or 2px — pick one |

**静态图能验证到哪一步。** OJO 的动效章节把反馈解释为让用户知道“已经收到操作”。状态图可检查加载反馈是否出现、是否让邻位内容意外移动；交互是否真的发生、用时多少、是否支持屏幕阅读器，要从真实交互或实现中核验。按需求清单审实际存在的状态，八种组件状态是检查覆盖的线索。

来源文件 `skills/app-ui-ux-best-practices/references/motion-system.md`，原包行号 12、20。

> Confirms user's action was received.

> **Test:** Does this animation tell the user "we received your input"?

## 候选设计的四种出发点

OJO 列出材质隐喻、角色原型、具体情景和文化视觉语言四种做法，强调选择要由品牌、内容及受众支撑。这里的“角色原型”指人物角色，例如指导者或讲述者，与产品需求中的界面原型含义不同。

来源文件 `skills/app-ui-ux-best-practices/SKILL.md`，原包行号 234、238–243。

> Pick ONE methodology that fits the brand from Step 2's feeling keywords. Material Metaphor is one well-documented path; it is NOT the only valid Innovation Track approach. Treat the choice of methodology as itself a design decision driven by the brand, not a default.

> - **Material Metaphor** — translate brand feeling into a physical material + environmental setting, then derive visual physics (lighting / depth / edge treatment) from those choices. Best fit: products where tactile premium feel is a core differentiator. **Read `references/material-metaphor.md` for the complete methodology.**
> - **Archetype-driven** — anchor the design to a character archetype (the Magician, the Outlaw, the Caregiver, the Explorer, etc.) and let archetype semantics drive color / typography / motion choices. Best fit: lifestyle, branded entertainment, products with strong narrative voice.
> - **Narrative-driven** — design around one concrete scene the user is imagined to occupy (e.g., "a late-night kitchen on a rainy weekday"). Visual properties resolve from the scene's light, sound, materials, and emotional register. Best fit: emotional-utility products (journaling, recovery, mindfulness).
> - **Cultural-semiotic** — root the visual language in a specific movement or cultural reference (Bauhaus, Japanese minimalism, Memphis, brutalist editorial, etc.) and translate its grammar into the product. Best fit: products targeting culturally literate audiences where the reference is the differentiator.
>
> Other methodologies are acceptable when grounded in research. The four above are starting templates, not an exhaustive menu.

**梨花用法。** 这四种方法供用户点名页的候选构思。用一个可见结果说明它解决了什么，例如“把已有导师语音放在读稿前，会更早看到指导，同时首屏少露一段稿”。主代理把它写入原有设计字段并做成候选。原包的字体采购、网站材质、技术实现与额外选风格环节留在其原始场景。

## 七张案例图的读法

本节实看本地原包 `skills/pixel-paper-editorial/assets/references/02.png` 至 `08.png`，再核对其说明。原图是一组编辑式海报；下面的观察只用于理解排版关系。所有手机例子均为梨花适配。

来源文件 `skills/pixel-paper-editorial/references/design-system.md`，原包行号 5、72–73、95。

> Values below are estimates from the original eight static images, not exact parameters from source design files. Coordinates use a top-left origin on a 1242×1660 canvas. These poster measurements are not website CSS dimensions.

> - Text usually precedes images. Comparisons use two or three equal-height images with attached captions. A desktop/phone comparison may allocate roughly two-thirds and one-third of the width.
> - A poster page accommodates about three short text groups, or one or two groups plus imagery. Add pages rather than shrinking body text below a readable scale.

> Check that dots do not become text noise, white labels contrast with colored tabs, stickers do not cover content, images preserve proportions, captions remain clear, and no isolated lines remain at the bottom. Keep alignment and component sizing consistent across related pages. For websites, apply the current skill's pixel-style requirements and web-scale typography instead of these poster measurements.

| 原图 | 案例观察 | 梨花用法与检查 |
|---|---|---|
| 02 概览 | 六个步骤用等尺寸入口呈现，序号、短标题和要点各占稳定位置。 | 先辨认这一组是否真是同级入口；手机端按最长真实标题决定列数。识别位置稳定优先于保留海报列数。 |
| 03 文字详情 | 正文共用左边线。加重的组名、问题列表、普通段落和段内强调承担不同层级。 | 长教程按已有语义组安排段距。读者从一段跳到下一段时，应容易找到对应的小标题；不为每段额外造标签。 |
| 04 三张例图 | 先给观察方法，再展示三张并列例图，短图注各自贴着图。 | 让段落先说清要看什么。图组跟着该段，窄屏换行时每张图连同自己的图注一起移动。 |
| 05 同题比较 | 三张方向图使用相近展示尺度，各自的短图注落在同一条阅读线上。 | 用户比较同题候选时，保持业务文案、素材条件和观察尺度可比，先说清需要比较的决定。 |
| 06 单幅流程图 | 一幅大图内多块界面由箭头与注释相连，节点关系属于图的内容。 | 想说明流程关系时先保留总览。手机宽度下看不清的局部，可在范围允许时另行放大，同时保留回看整体的线索。 |
| 07 两幅异形图 | 同一行里两图高度接近、宽度不同，各图紧邻自己的说明。 | 素材比例不同且信息同级时可等高展示。若正文要求看清细节，改上下排，留住两幅图的比例与对应图注。 |
| 08 宽图与竖图 | 横向预览和手机外形的竖向预览并列，两者留在解释它们的段落和下一主题之间。 | 展示不同形态或全貌与细节时允许面积不同，先保留关键观察对象，再排下一主题。原包估算的宽度比仅描述该海报。 |

跨页对照时，02 的章节次序和后续各页的识别位置形成连续性；03–08 的正文则随题目换成纯文、并列例图、整幅图和宽窄图组。应用到手机，页面基准固定导航与必要操作，内容区按这一次需要解释的问题排。

## 如何取舍原包的规则

| 原包情境 | 在本技能里的取法 |
|---|---|
| OJO 用风格强度、表面质感、疏密、视觉重量和表达语气解释设计选择，也对不同方向的差异提出要求。 | 看需求服务谁、真实内容和品牌现状能支持什么；只记录影响本屏的决定。例如“让朗读文稿起读更早”，落实为首屏分组和文稿起点。用户点名探索时再比较其他排法。 |
| 原包给出首页视觉强度、品牌色面积、字号和间距示例，编辑式海报也记录了估算尺寸。 | 抽取主次和比例关系，回到目标手机宽度验证。梨花字号、间距、字体、颜色和组件以当轮实际查询为准；只有测过才写数值结论。 |
| 原包的网页工作流涉及 CSS、字体获取、交互与动效验收，像素纸编辑模块有鲜明的视觉语言。 | 取其图文和阅读组织方法。现有业务先做完整设计与审图，附图只用本轮允许的来源。需求原型限于提取业务和大致位置；本节海报观察不构成 ImageGen 的参考图输入。 |


与原文有关的范围：`skills/app-ui-ux-best-practices/SKILL.md` 24–40、188–196、332–348；`references/visual-tokens.md` 135–169、183–202（在该模块下）；`skills/pixel-paper-editorial/references/design-system.md` 1–5、39–45、66–73。

## 授权

```text
MIT License

Copyright (c) 2026 touchine-ojo

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
