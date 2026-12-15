# 按学院模板版式出 Word：版式规格与交付方案

> 适用对象：北京大学工学院本科毕业论文《面向复杂工程任务的多智能体工作流系统设计与优化研究》的 Word（.docx）交付。
> 依据：学院 LaTeX 模板 PKU_COE_Thss（README、main.tex、setting.tex、setc.tex、bib.tex、chap/*.tex、PKU_COE_Thesis.bst、main.pdf 逐页渲染与量测），学院网站 2026-10-30 抓取结果，以及一个可运行的 python-docx 样例（format-demo.py → format-demo.docx → LibreOffice 预览 PDF），并与 main.pdf 做了逐项量测对比。
> 单位约定：bp = PDF 点（1/72 英寸）；Word 的“磅”与 bp 相同；TeX 的 pt 比 bp 小 0.4%，可忽略。

---

## 0. 结论摘要

1. **以哪个为准**：工学院官网目前没有可下载的论文格式文件（README 里的链接已 404；新栏目“4. 北京大学本科毕业论文模板（2026更新版）”页面正文为空、无附件）。官网能核实的硬性要求只有：中期报告不少于 10 页（A4、小四、不超过 1.5 倍行距）、查重重复率 10% 以内才能答辩、终稿的原创性声明页要本人**及导师**签字后插到**论文最后一页**再上传。版式细节因此以学院 LaTeX 模板为准，README 说明该模板“已有多人使用并通过了教务审核”。
2. **Word 版式核心参数**：A4；页边距上 25、下 25、左 25、右 20 mm；页眉距边界 13 mm，页脚距边界 15 mm。正文用宋体／Times New Roman 小四号，行距固定值 20 磅，首行缩进 2 字符，段后 9.4 磅（模板加载了 parskip 宏包，所以段落之间有约 0.5 行的距离）。章标题写成“第一章　引言”，黑体三号加粗居中；节和小节标题都用宋体、不加粗，字号分别为三号和四号。正文部分的页眉是论文题目，黑体五号，下面有一条 0.5 磅的线；页脚是“第 X 页”，黑体五号。前置部分不加页眉页脚。正文从第 1 页开始编页码；从参考文献起不再加页眉，页码接着往下编。图题写成“图 2.1. ”放在图下方，表题写成“表 2.1. ”放在表上方，都是小四号；表格用三线表；公式编号为“(2.1)”，右对齐；引用标注为上标“[n]”。
3. **参考文献要按 bst 的实际输出来写**。我用 pybtex 直接运行学院的 bst 得到了排版结果，格式是“作者姓, 名缩写., … and 末位作者 (年). 题名（句首大写）. *刊名*, 卷(期), 起–止页.”，**按第一作者姓氏的字母顺序排列编号**，并且列出**全部作者**。这种格式不是 GB/T 7714，两者的差异见 2.9 节。注意：refs.md 里的文献目前是 GB/T 写法，而且只写到前三位作者加 et al.，要转换格式就得先补全作者列表。
4. **交付方案**：章节内容用 Markdown 写，作为唯一的源文件，由构建脚本生成 .docx。pandoc 只负责两件事：解析 Markdown，把 LaTeX 公式转成 OMML。版式全部由 python-docx 控制；参考文献由 pybtex 执行学院 bst 生成。预览环节用 LibreOffice 的 UNO 接口更新目录、导出 PDF，再和模板做量测对比。最终页码以作者在 Word 里“更新域”之后的结果为准。
5. **样例的对齐情况**：比较了 30 多个量测项（版心、行距、缩进、页眉、页眉线、页脚、各级标题位置、摘要关键词置底、目录、三线表、声明页等），大多数偏差在 ±1.5 bp 以内，最大的一项是“章标题到首段”，偏差 −3 bp。还对不上的主要有三处：一是沙箱里没有宋体，预览中正文显示成无衬线体；二是 Word 做不出模板目录里那种稀疏的“· · ·”引导符；三是 LaTeX 的标题间距会和前后段距取较大值，而 Word 是把两者相加。
6. **本机不能编译 LaTeX**：系统里没有 xelatex、latexmk、pdflatex、bibtex，按要求也没有安装 TeX Live。

---

## 1. 依据与权威性核查

### 1.1 学院 LaTeX 模板（PKU_COE_Thss）

| 文件 | 与版式相关的要点 |
|---|---|
| README.md | 模板于 2023 年更新，声称“已有多人使用并通过了教务审核”。**模板不含封面**，要求“用学院给的模版的封面生成 PDF 后放到第一页”。教务要求的黑体、宋体、楷体指 Word 中的 SimHei、SimSun、KaiTi（main.tex 注释写着“教务要求黑体必须是SimHei”）。全角标点自动转半角是**可选设置**。 |
| main.tex | 文档类为 `ctexbook`，选项 `oneside,a4,12pt`（单面，所以章首不强制落在奇数页）。`\baselineskip=20pt`。各部分顺序：版权声明、摘要、目录、正文、参考文献、附录、致谢、声明。目录页使用 `\pagenumbering{gobble}`；正文从 `\setcounter{page}{1}` 开始编页码。fancyhdr 设置：页眉居中写题目（`\wuhao\sf`），页眉线 0.5pt；页脚居中写“第\thepage 页”（`\sf\wuhao`）。另有 `\nocite{*}`。 |
| setting.tex | geometry 参数：A4，left 25mm、right 20mm、top 25mm、bottom 25mm，headheight 2cm，headsep 7mm，footskip 7mm。其中 `textwidth=138mm`、`textheight=215mm` 会被页边距覆盖，实测版心为 165 × 247 mm。宏包 parskip 使段间距约为 9.4pt；`\parindent=2em`。章标题格式：`\sanhao\sf\bfseries\centering`，标签“第\,\chinese{chapter}\,章”，与题目之间空 1em，段前 24pt、段后 18pt。节标题 `\normalfont\sanhao`，小节标题 `\normalfont\sihao`，编号与题目之间都空 1em。目录样式由 titlecontents 设置。参考文献用 `\upcite` 上标。列表符号为北大红。代码使用 listings。文末有全角转半角设置（可选）。 |
| setc.tex | 图、表标签分别为“图”“表”，`labelsep=period`。目录标题为“目\quad 录”，小二号无衬线体。cref 中的名称：式、图、表。 |
| bib.tex | 从参考文献起去掉页眉文字和页眉线；“参考文献”以章的级别加入目录。 |
| chap/abstract.tex | “摘\quad 要”“ABSTRACT”为 18pt、加粗、无衬线体。关键词用 `figure[b]` 放在**页面底部**。英文摘要 `\parindent=0`，即不缩进。 |
| chap/copyright.tex、declaration.tex、appendix.tex、thanks.tex | 依次是版权声明（18pt 黑体加粗）；“北京大学学位论文原创性声明和使用授权说明”（`\chapter*`，进入目录）；“附录A”（`\chapter*`，加入目录的那一行被注释掉了）；“致谢”（`\chapter*`，进入目录）。 |
| PKU_COE_Thesis.bst | 由 merlin.mbs 生成，主要选项为 `nm-rev, dt-beg, yr-par, xmth, thtit-a, volp-com, ppx, and-xcom, em-it` 等。条目**按作者姓氏字母排序**后编号；**没有 url、doi 字段**；**不截断作者**（全部列出）。 |
| main.pdf | **这是 2022-03-06 编译的旧版**（PDF 元数据显示如此），和当前源码有三处不一致：①参考文献是旧格式“Chenyue Xie, … and Chao Ma. Title. *Journal*, 99(5):053113, 2019.”，而现在的 thesis.bib 和 bst 已经不同；②KEY WORDS 外面多了一对方括号；③参考文献之后各页的页脚是纯数字，当前源码会输出“第 X 页”。量测版式时以 main.pdf 为准，**有冲突时以当前源码为准**。 |

### 1.2 学院官网核查（2026-10-30）

- README 给出的链接 `https://www.coe.pku.edu.cn/jxzs/bksjy/cyxz/xscyxz/bylw/index.htm` 打不开：WebFetch 报 client_error，curl 返回 **404**。网站已经改版，首页本身可以访问（返回 200）。
- 新栏目路径为“教育教学 → 本科生教育 → 常用下载 → 毕业论文”（`https://www.coe.pku.edu.cn/undergraduates/changyong_tutor.html`）。其中列出：
  - “4. 北京大学本科毕业论文模板（2026更新版）”（`/undergraduates/changyong_tutor/10830.html`）：**页面正文为空，没有附件链接**，静态 HTML 的 `article-cont` 元素是空的。
  - “1. 2023级本科毕业论文时间安排”（`/undergraduates/changyong_tutor/10832.html`）。这一页有可以核实的要求：
    - 《中期报告》“至少包含文献调研，篇幅不少于10页（A4，小四字体大小，不超过1.5倍行距）”；
    - 查重“重复率在10%之内允许答辩，每人有2次检测机会”（Gemini 对话里说的“<15%”在官网上找不到依据）；
    - 论文提交：“原创性声明页需本人及导师签字（手签扫描或电子签）后，自行插入到论文最后一页再上传”，纸质签字版交教务办公室；
    - 页面上的日期和星期对应关系看起来沿用了往年模板，具体时间请以教务通知为准。
- 搜索引擎索引到的旧附件（`/Uploads/Bdgxy/Collection/File/2021/09/28/*.doc|pdf`）已全部 404。
- **旁证**：经济学院网站发布的《本科生毕业论文》Word 模板（2025-10，`econ.pku.edu.cn/docs/2025-10/b1e8d744….docx`）和本模板同源，版权声明、原创性声明、授权说明的文字逐字相同。它给出了 Word 端的字体要求：正文宋体小四号、西文 Times New Roman、1.5 倍行距；摘要、目录标题用黑体三号；图表标题宋体五号。它的引用格式（作者—年份、文献按姓氏音序排列）和章节编号（“（一）”“1、”）是经济学院定制的，**不适用于工学院**，这里只作参考。

### 1.3 冲突与取舍

| 项目 | 工学院 LaTeX 模板 | 其他来源 | 取舍 |
|---|---|---|---|
| 正文行距 | 固定值 20pt | 经济学院 Word 模板 1.5 倍；学院对中期报告要求“不超过 1.5 倍” | **固定值 20 磅**。12pt 宋体在 Word 里的 1.5 倍约为 23pt，20 磅不超过上限，满足官网要求 |
| 摘要、目录标题字号 | 18pt（小二） | 经济学院模板为黑体三号 16pt | **小二 18pt**，按模板 |
| 图表题字号 | 小四 12pt（和正文同号，已实测） | 经济学院模板为五号 | **小四**，按模板；如导师要求可整体改为五号 |
| 英文摘要首行缩进 | 不缩进（`\parindent=0em`） | 经济学院模板首段缩进 2 字符 | **不缩进**，按模板 |
| 附录是否进目录 | 不进（加入目录的那行被注释掉） | 经济学院模板的目录里有“附录 A” | **建议进目录**（待确认事项 1） |
| 声明页签名 | 只有“论文作者签名” | 官网通知要求本人**及导师**签字 | **建议在每处“论文作者签名”下加一行“导师签名：”**，或直接使用教务下发的声明页扫描件（待确认事项 2） |
| 参考文献格式 | bst：作者—年份前置，按字母序编号 | Gemini 曾说“GB/T 7714”（没有出处）；经济学院示例与 bst 风格一致 | **按 bst 输出**；构建脚本保留切换到 GB/T 7714 的开关（待确认事项 3） |
| 封面 | 模板不含封面 | 学院 2026 版模板页面无附件 | 需向教务办或导师索取学院 Word 封面（待确认事项 4） |
| 标点 | 可选：句号改为“．”，逗号、分号、冒号改为半角 | 经济学院模板使用中文全角标点 | **默认保留全角标点**；半角作为可选开关（2.11） |

---

## 2. Word 版式规格（逐项）

### 2.1 页面

| 项 | 值 | 来源/说明 |
|---|---|---|
| 纸张 | A4 210×297 mm，纵向，单面 | `a4paper`、`oneside` |
| 页边距 | 上 2.5 cm、下 2.5 cm、左 2.5 cm、右 2.0 cm，装订线 0 | geometry 设置；实测版心左右边界为 70.9 和 538.6 bp，即 25.0 和 190.0 mm |
| 版心 | 165 × 247 mm | geometry 里的 textwidth=138 和 textheight=215 被页边距覆盖，不起作用 |
| 页眉距边界 | **1.3 cm** | headsep=7mm 表示页眉基线在版心顶上方 7mm（距页顶 18mm）。Word 从页顶量到页眉段落顶部，1.3cm 时页眉文字墨迹与模板相差不到 1bp |
| 页脚距边界 | **1.5 cm** | footskip=7mm 表示页脚基线在版心末行基线下方 7mm。Word 从页底量到页脚段落底部，1.5cm 时墨迹与模板相差不到 1bp |
| 文档网格 | 无网格；段落取消“如果定义了文档网格，则对齐到网格” | 否则固定值行距会被网格吸附 |
| 中文版式选项 | 允许标点挤压（compressPunctuation）；“按中文习惯控制首尾字符”开启；中文与西文、数字之间自动加空格（autoSpaceDE/DN，Word 默认开启） | 对应 xeCJK 的中西文自动间距，模板 PDF 中“用到了 bm 包”两侧都有空隙 |

### 2.2 字体与字号对照

| LaTeX | Word 中文 | Word 西文 |
|---|---|---|
| 正文（rm） | 宋体（SimSun） | Times New Roman |
| `\sf`（无衬线） | 黑体（SimHei） | Arial |
| `\tt`（代码） | 黑体或宋体 | Courier New 或 Consolas |
| 数学 | — | Cambria Math（Word 默认，与 LaTeX 的 CM 字体字形不同） |

字号对照：小二 = 18 磅，三号 = 16，四号 = 14，小四 = 12，五号 = 10.5。

### 2.3 正文段落（样式名“论文正文”）

- 宋体/Times New Roman，小四（12 磅），两端对齐。
- **行距固定值 20 磅**：main.tex 设 `\baselineskip=20pt`，实测基线间距 19.9–20.0bp。
- **首行缩进 2 字符**：写为 `firstLineChars=200`，同时写 `firstLine=480` twips 作兜底。实测缩进起点为 95.0bp，即左边界再往右 24bp。
- **段前 0，段后 9.4 磅**：parskip 宏包把段间距设为 0.5×18.85pt。实测相邻两段的基线距为 29.3bp，即 20 加 9.3。这是本模板和多数中文 Word 模板最明显的不同之处。
- 孤行控制开启。
- 由它派生的“论文正文无缩进”样式（用于英文摘要、公式后的续行等）必须**显式写 `firstLineChars=0`**，否则会继承父样式的 2 字符缩进。

### 2.4 标题层级

| 级别 | Word 样式 | 格式 | 段前/段后（Word 中已校准的值） | 说明 |
|---|---|---|---|---|
| 章 | 标题 1（Heading 1，大纲 1 级） | “第一章　引言”：黑体三号（16）**加粗**、居中；“第”“一”字后各加约 2.7 磅字距（对应 `第\,一\,章`）；“章”与题目之间空一个全角空格（1em） | 段前 21.5、段后 24 磅，行距固定 24，段前分页 | 源码中段前 24pt、段后 18pt，加上 parskip 及 `\vspace{-30pt}` 等。Word 的数值按实测墨迹位置反推得到。十一章以上写作“第十一章” |
| 节 | 标题 2 | “2.1　文字段落”：**宋体三号，不加粗**，左对齐，不缩进 | 段前 28、段后 17.5，行距固定 24 | `\normalfont\sanhao`，编号与题目空 1em |
| 小节 | 标题 3 | “2.1.1　有序列表”：**宋体四号，不加粗** | 段前 18、段后 5，行距固定 20 | `\normalfont\sihao` |
| 第四级 | 不使用 | — | — | 模板中 book 类的 secnumdepth 为 2，第四级既不编号也不进目录。确有需要时，用加粗的段首标题代替 |
| 无编号章 | 标题 1（不编号） | “参考文献”“附录 A”“致谢”“北京大学学位论文原创性声明和使用授权说明” | 与章相同 | `\chapter*`，进目录 |
| 前置标题 | 独立样式“前置标题”（**无大纲级别，不进目录**） | “版权声明”“摘　要”“ABSTRACT”“目　录”：小二（18）黑体或 Arial 加粗、居中；“摘要”“目录”两字之间空一个全角空格 | 段后 19 磅（摘要、ABSTRACT 页为 27–29 磅），行距固定 20，段前分页 | abstract.tex 比 copyright.tex 多一个 `\vspace{10pt}` |

编号的实现方式见 4.2 节。

### 2.5 分节、页眉页脚与页码

| 分节 | 内容 | 页眉 | 页脚 | 页码 |
|---|---|---|---|---|
| 第 0 节（可选） | 封面（使用学院 Word 封面） | 无 | 无 | 不计 |
| 第 1 节 | 版权声明 → 摘要 → ABSTRACT → 目录（每项另起一页） | 无 | 无 | **不显示页码** |
| 第 2 节 | 正文：第一章 … 最后一章 | **论文题目**，黑体五号，居中，段落下框线 0.5 磅（`sz=4`，与文字间距 1 磅）；章首页同样显示页眉 | “第 X 页”：黑体五号，居中，X 为 PAGE 域，“第”和“页”两侧各留一个空格 | **从 1 开始**（`pgNumType start=1`） |
| 第 3 节 | 参考文献 → 附录 → 致谢 → 原创性声明和使用授权说明（各自另起一页） | **无**（与上一节断开链接，内容留空，也不画线） | 与正文相同 | **接着上一节编号**（不能带 start） |

- 页眉在 main.pdf 中实测：文字墨迹 38.0–47.5bp，页眉线 51.0bp，线长等于版心宽。页脚墨迹 789.0–798.5bp。
- 模板为单面，不区分奇偶页，章首页也不需要落在右页。

### 2.6 前置部分

**顺序**：（封面）→ 版权声明 → 摘要 → ABSTRACT → 目录 → 正文。前置部分的页面都没有页眉、页脚和页码。

- **版权声明**：标题见 2.4 节；正文就是模板里的那一段固定文字，用“论文正文”样式。
- **摘要**：标题“摘　要”。正文为小四宋体，首行缩进 2 字符。
  **关键词放在页面底部**，对应模板中的 `figure[b]`：首行缩进 2 字符，“关键词：”加粗，词之间用“，”分隔。实测关键词行墨迹上沿在 765.5bp，略低于版心底边 771bp。Word 里用段落图文框实现（`framePr`，相对页面 y=760 磅）。经济学院模板建议关键词 3–5 个。
- **ABSTRACT**：标题为 Arial（黑体）18 磅加粗。正文为 Times New Roman 小四，**首行不缩进**，两端对齐。
  **KEY WORDS 也放在页面底部**：“KEY WORDS:”加粗，不缩进，关键词之间用“逗号＋全角空格”分隔，对应源码中的 `,\quad`。
- **目录**：标题“目　录”，小二黑体，居中，标题和第一个条目之间的距离很大（实测墨迹间距约 75bp）。目录页不显示页码。
  - 第 1 级（章、参考文献、附录、致谢、声明）：样式 TOC 1，**黑体小四加粗**，左缩进 0，引导符用“中间点”，页码也是加粗黑体。条目间距 23bp，其中段前 3 磅。
  - 第 2 级：样式 TOC 2，宋体小四，左缩进 18 磅（实测编号位置 89.5bp），引导符用句点。条目间距 20bp。
  - 第 3 级：样式 TOC 3，左缩进 45 磅（实测 117bp）。
  - 编号和题目之间是一个全角空格，因为 TOC 域照搬标题文字。
  - 使用 TOC 域 `TOC \o "1-3" \h \z \u`，只收录大纲级别 1–3 的标题。

### 2.7 图、表、公式、代码、列表、脚注

- **图**：图片单独成段、居中。这一段的行距必须设为“单倍”或“最小值”，**不能用固定值**，否则图片会被裁掉。勾选“与下段同页”。
  **图题放在图下方，居中，小四宋体**，格式为“图 2.1. 题名。”。“图”和编号之间空一格，编号后面是一个句点再加一个空格（`labelsep=period`），标签不加粗。模板示例的题名末尾带句号，全文要么都带、要么都不带。
  图按章编号；附录里的图编为“图 A.1”。子图用无框表格排版，每张子图下方写“(a) 子图题”，字号五号（模板为 footnotesize）。
  正文里引用写作“图 2.1”。
- **表**：**表题放在表上方，居中，小四**，格式为“表 2.1. 题名。”，勾选“与下段同页”。
  表格用**三线表**：顶线和底线 1 磅（booktabs 的 0.08em 约为 0.96pt），栏目线 0.5 磅（0.05em 约为 0.6pt），**没有竖线**，也没有其他横线。
  表内文字小四（与模板一致），表格居中，列宽按内容确定（对应 LaTeX tabular 的自适应列宽）。实测表题到顶线 14bp，行距 22.5bp。
  正文里引用写作“表 2.1”。
- **公式**：公式居中，编号“(2.1)”紧贴右边界，按章编号，附录里编为“(A.1)”。
  Word 实现：用一个段落，设一个居中制表位（82.5 mm）和一个右对齐制表位（165 mm），内容依次为制表符、OMML 行内公式、制表符、“(2.1)”。段落行距用**“最小值 20 磅”**，以免公式被裁切。参照 LaTeX 显示公式的上下间距，段前 24 磅、段后 8 磅。
  正文里引用写作“式 (2.1)”（cref 的名称就是“式”）。
- **代码**：对应模板的 listings 设置，等宽字体 10 磅、单线外框、左侧行号、左右各缩进约 2em、行距约 15 磅。Word 中用一个单元格的表格加外框来实现。语法着色（关键字蓝、注释绿）可以不做；论文里的配置片段建议用黑白。
- **列表**：
  - 有序列表用“1.”，无序列表一级为“•”，二级“–”，三级“◇”。模板把这些符号设成**北大红** RGB(140,0,0)，这是**可选**的，打印稿建议用黑色。
  - 符号在 15 磅处，正文在 30 磅处（即左缩进 30、悬挂 15）。
  - 各项之间段后 9.4 磅（实测项距 29.3bp）。
- **脚注**：模板用符号编号（*、†、‡、§…），并且**每页重新计数**。Word 中对应 `footnotePr numFmt=chicago`、`numRestart=eachPage`。python-docx 没有脚注接口，要自己添加 footnotes.xml 部件。建议论文里尽量少用脚注。

### 2.8 引用标注

- 正文引用为**上标**“[n]”，对应模板的 `\upcite`，在 Word 中设为字符格式“上标”。模板里 `\textsuperscript` 嵌套了两层，实际字号只有约 6pt；Word 用单层上标即可，约 8pt。
- 引用多篇时用“[1, 3]”，连续编号可以写成“[2-4]”（模板没有演示，全文统一一种写法即可）。
- 编号来自参考文献表的顺序。bst 按字母排序，所以**正文中第一次出现的编号不一定是 1**，这是模板 bst 本来的行为（见 2.9 节）。
- 模板 PDF 中引用和交叉引用的链接显示为北大红；Word 打印稿用黑色。

### 2.9 参考文献

**标题和版式**：“参考文献”按无编号章的格式。各条目用“[n]”加制表符开头，悬挂缩进约 24 磅（够放下两位数编号），小四号，行距固定值 20 磅，条目之间段后约 4 磅，两端对齐（实测 main.pdf 的续行缩进为 18.3bp，当时只有一位数编号）。只列出正文引用过的文献（模板里的 `\nocite{*}` 会把 bib 里的所有条目都列进来，Word 版不要这样做）。

**用 bst 实际得到的输出**：在沙箱里用 pybtex 0.26.1 的 BibTeX 解释器运行 PKU_COE_Thesis.bst，结果如下。为方便阅读，已经把 `\textit{}` 显示为 *斜体*、`--` 显示为 en dash、`~` 显示为空格。

- 期刊（@article）：
  `Liu, N. F., Lin, K., Hewitt, J., Paranjape, A., Bevilacqua, M., Petroni, F. and Liang, P. (2024). Lost in the middle: How language models use long contexts. *Transactions of the Association for Computational Linguistics*, 12, 157–173.`
- 会议（@inproceedings）：
  `Yao, S., Zhao, J., Yu, D., Du, N., Shafran, I., Narasimhan, K. and Cao, Y. (2023). ReAct: Synergizing reasoning and acting in language models. In *International Conference on Learning Representations (ICLR)*.`
  带页码和出版者的会议条目：`Kwon, W., Li, Z., …, Zhang, H. and Stoica, I. (2023). Efficient memory management for large language model serving with PagedAttention. In *Proceedings of the 29th Symposium on Operating Systems Principles (SOSP)*, 611–626, ACM.`
- arXiv 预印本有两种写法：
  - 写成 @misc 并用 `howpublished`：`Packer, C., Wooders, S., Lin, K., Fang, V., Patil, S. G., Stoica, I. and Gonzalez, J. E. (2023), MemGPT: Towards LLMs as operating systems. arXiv preprint arXiv:2310.08560.` 注意 misc 类型的年份后面是**逗号**，这是 bst 的特性。
  - 写成 @article，令 `journal={arXiv preprint arXiv:2310.08560}`：`… (2023). MemGPT: Towards LLMs as operating systems. *arXiv preprint arXiv:2310.08560*.`
  - **建议统一用 @article 写法**，这样年份后面的标点和其他条目一致。
- 网页（@misc）：
  `LangChain (2026), LangGraph. https://github.com/langchain-ai/langgraph, 访问日期: 2026-10-30.`
  bst **没有 url 字段**，网址只能写进 `howpublished` 或 `note`。
- 中文期刊：bst 原样输出为 `赵俊华, 文福拴, 黄建伟 et al. (2024). 基于大语言模型的电力系统通用人工智能展望：理论与应用. *电力系统自动化*, 48(6), 13–28.`
  Word 版建议改成“…, 黄建伟, 等 (2024)”，刊名不用斜体，因为中文用斜体是伪斜体，很难看。

**bst 的规则**：

- 作者一律写成“姓, 名首字母.”，**全部列出**，最后一位前面用“and”，不加逗号。
- 年份放在作者后的括号里，后面跟句点（misc 类型例外，是逗号）。
- 题名转成句首大写。专有名词和缩写在 bib 里要用 `{}` 保护，否则会被改成小写。例如 `AutoGen: Enabling Next-Gen LLM …` 在没有保护时输出为 `Autogen: Enabling next-gen llm …`。
- 刊名和会议名用斜体。
- 页码不加“pp.”，起止页之间用 en dash。
- 不输出 DOI 和 URL 字段。
- 排序依据依次为第一作者姓、年份、题名，按字母顺序。中文条目按 Unicode 码位排在英文之后，**不是按拼音排**；如果有多条中文文献，需要在 Word 里手工按拼音调整顺序。

**与 GB/T 7714—2015（顺序编码制）的主要差别**：

| 项 | 学院 bst | GB/T 7714 |
|---|---|---|
| 编号顺序 | 按作者字母顺序 | 按正文中第一次引用的先后 |
| 作者 | 全部作者；“Liu, N. F.”式，带句点和逗号；最后一位前用“and” | 列出前 3 位后加“, et al.”或“, 等”；写成“Liu N F”，不带句点 |
| 年份位置 | 紧跟作者，放在括号里 | 放在出版项里，如“期刊, 2024, 12: 157-173” |
| 文献类型标识 | 无 | 必须有：[J]、[C]、[M]、[D]、[EB/OL] 等 |
| 会议论文 | “In *会议名*, 页码, 出版者.” | “[C]//会议名. 出版地: 出版者, 年: 页码.” |
| 斜体 | 刊名、会议名用斜体 | 不用斜体 |
| 卷期页 | “12, 157–173”或“48(6), 13–28” | “2024, 48(6): 13-28” |
| 电子资源 | 只能借 howpublished 或 note 写，没有统一格式 | “[EB/OL]. (更新日期)[引用日期]. URL.”，并建议附 DOI |

**结论**：学院官网没有给出参考文献格式要求，所以**按学院 bst 的输出格式写**（经济学院 Word 模板的示例格式“Roth, A. E. (1984). … *Journal*, 92(6), 991-1016.”与之一致，可作旁证）。refs.md（R1–R49）和 N1–N26 现在是 GB/T 写法，而且只有前三位作者，所以**转换前要先从 DBLP、arXiv 或出版方页面补全作者列表、会议全称和页码**。构建脚本会把文献存成 BibTeX，排版统一交给 bst；以后如果导师要求改用 GB/T 7714，只需切换一个开关。

### 2.10 附录、致谢、原创性声明和使用授权说明

- **附录**：标题写作“附录 A”，按无编号章的格式。源码里是“附录A”，中英文之间的空隙由 xeCJK 自动添加。
  附录里的节编为“A.1”，图、表、式分别编为“图 A.1”“表 A.1”“(A.1)”。模板本身没有定义附录内部的编号，这里按通行做法处理。
  附录是否进目录见待确认事项 1，建议进。
- **致谢**：标题为“致谢”，两字中间不加空格（与源码一致），进目录。正文用“论文正文”样式。
- **北京大学学位论文原创性声明和使用授权说明**：
  - 位置：放在**全文最后一页**，官网通知对此有明确要求。
  - 大标题按无编号章的格式，进目录，标题后间距较小（对应源码的 `\vspace{-20pt}`）。
  - 小标题“原创性声明”“学位论文使用授权说明”：宋体四号**加粗**，居中。
  - 正文文字照抄模板。
  - 签名区：“论文作者签名：”和“日期：　　年　　月　　日”两行，**左缩进 297 磅**，对应 270pt 加上 2em 首行缩进，实测起点 367.7bp。
  - 两个声明之间留出约 90 磅的空白。授权说明有三条，项目符号同 2.7 节的列表。
  - 按通知要求，建议补上“导师签名”一行。交稿时用签好字的扫描页替换这一页。
- **封面**：模板里没有封面。需要另外拿到学院的 Word 封面，放在第 0 节，不加页眉页脚，也不计页码。

### 2.11 全角标点转半角（可选）

setting.tex 末尾把四个全角符号重新定义了：“。”变成“．”（全角实心点 U+FF0E，**不是**半角句点），“，”“；”“：”分别变成半角的“,”“;”“:”。xeCJK 会在这些半角符号后面自动加空隙，main.pdf 里“单位和个人, 未经”就是这样。
README 写明这一项**可以去掉**，学校的 Word 模板也使用中文全角标点，所以 Word 版**默认保留全角标点**。如果想和模板 PDF 完全一样，可以在构建时打开开关 `--halfwidth-punct`，它会按上面的规则替换，并在半角符号后补一个空格。这个开关已经在样例中实现，并在 /tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad/repos/work/format-demo-halfwidth.docx 上验证过。

---

## 3. 本机环境检查

| 项 | 结果 |
|---|---|
| LaTeX | 没有 `xelatex`、`latexmk`、`pdflatex`、`lualatex`、`bibtex`，按要求未安装 TeX Live，所以**无法编译模板** |
| 文档工具 | pandoc 3.1.3；LibreOffice 24.2.7（soffice，带 Python UNO）；poppler（pdftoppm、pdftotext、pdffonts）；python-docx 1.2.0；Pillow；lxml |
| 为本任务补装的组件 | ① 用 pip 的 `--target` 把 **pybtex 0.26.1** 装到 /tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad/pylib（不改动系统 Python），用来执行学院 bst。② 用 apt 安装了 **libreoffice-math 24.2.7**（系统包）：不装的话 LibreOffice 预览中 OMML 公式显示为空白。Word 本身能原生显示 OMML，不需要这个包 |
| 字体 | 中文字体只有文泉驿正黑（无衬线），**没有宋体**。模板目录自带 simhei.ttf，通过一个私有的 fontconfig 配置（/tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad/tools/fonts.conf）用于黑体预览，没有安装到系统。Times New Roman、Arial、Courier New 分别用度量兼容的 Liberation Serif、Sans、Mono 代替。想从 GitHub 下载 Noto Serif SC 时被代理以 403 拒绝，没有绕行 |
| Microsoft Word | 沙箱里没有，**无法在真实 Word 中打开验证** |

---

## 4. Word 交付技术方案

### 4.1 总体流程

```
chapters/*.md（作者只改这里）  front.yaml（题目、摘要、关键词）  refs.bib（全作者）  figures/
        │                                │                                    │
        ├─ pandoc -t json：解析成 AST（标题、段落、列表、表格、图片、数学、[@key] 引用、{#fig:x} 标签）
        ├─ 编号：章、节、小节，图、表、式按章编号；把 @fig:x、@tbl:x、@eq:x 换成“图 2.1”“表 2.1”“式 (2.1)”
        ├─ 文献：收集被引用的键 → pybtex 执行学院 bst → bbl → 转成 Word 文字；正文 [@k] 换成上标 [n]
        ├─ 公式：LaTeX → OMML（pandoc 一次批量转换后，取出各个 m:oMath）
        └─ python-docx 生成：样式表、3 个分节、页眉页脚、TOC 域、标题、正文、图、三线表、公式、代码、参考文献、声明
                │
        thesis.docx（交付物；settings 中 updateFields=true，Word 打开时会提示更新域）
                │
        LibreOffice UNO：更新目录 → 导出 preview.pdf → pdftoppm → 与 main.pdf 做墨迹量测回归（仅用于检查）
```

**为什么不直接用 pandoc 的 docx 输出加 reference.docx**：pandoc 的 docx 写出器做不到下面几件事——三段分节且各节页眉页脚不同、前置部分不编页码、“第一章”式章号、按章编号的图表题、三线表、按 bst 排序的上标引用、关键词置于页底。如果用 pandoc 输出再拿 python-docx 后处理，几乎每一项都得重写一遍。所以只让 pandoc 做解析和公式转换，版式全部交给 python-docx。

另一种做法是 pandoc 加 Lua 过滤器加 reference.docx，再用 python-docx 后处理。这样起步快，但边界情况更难控制，不推荐。

### 4.2 各项实现要点（均已在 format-demo.py 中实现，除非另有说明）

| 需求 | 实现方式 | 踩过的坑 |
|---|---|---|
| 字体 | 在样式的 `w:rFonts` 上写 ascii、hAnsi、cs 和 eastAsia 四个属性，**并删掉 asciiTheme 等主题属性**（否则主题字体会覆盖设置）；docDefaults 也要同样处理；`lang eastAsia=zh-CN`；`themeFontLang` 改为 zh-CN | python-docx 的默认模板里，标题样式带着蓝色和主题字体，必须清掉 |
| 首行缩进 2 字符 | `w:ind firstLineChars=200 firstLine=480` | 派生样式要显式写 `firstLineChars=0` |
| 段落属性顺序 | pPr、tblPr、tcPr、sectPr 的子元素都按 schema 顺序插入（脚本里有 `insert_ordered` 函数） | Word 对元素顺序很严格，顺序错了会提示“无法读取的内容” |
| 分节与页码 | `doc.add_section(NEW_PAGE)`；正文节的 sectPr 里插入 `pgNumType start=1`；页眉页脚通过 `is_linked_to_previous=False` 断开 | **`add_section` 会把上一节的 pgNumType 一起复制过来**，后置节必须删掉它，否则页码会从 1 重新开始（样例第一版就出了这个问题） |
| 页眉线 | 页眉段落的下框线 `w:pBdr/w:bottom sz=4 space=1` | — |
| 页码 | 页脚依次写“第 ”、PAGE 复杂域、“ 页” | — |
| 目录 | 复杂域 `TOC \o "1-3" \h \z \u`；样式 `toc 1`、`toc 2`、`toc 3` 自定义（含制表位和引导符）；settings 中写 `w:updateFields=true`（插在 compat 之前） | 生成的 docx 里目录只有占位文字，要在 Word 里更新后才有页码。预览 PDF 用 LibreOffice UNO 的 `DocumentIndexes.update()` 生成 |
| 章节编号 | **推荐**：构建脚本算好编号，以静态文本写入，例如“第一章　引言”“2.1　文字段落”。因为 Markdown 是唯一源文件，每次修改都重新生成，静态编号最稳妥，目录也会照搬。**另一种做法**是用 Word 原生多级列表：第 1 级 `numFmt=chineseCounting`、`lvlText="第%1章"`，第 2、3 级加 `w:isLgl`（正规形式编号），显示为“2.1”“2.1.1”。**已实测 LibreOffice 24.2 能正确显示**“第二章 / 2.1 / 2.1.1”（/tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad/repos/work/islgl_test.py）。如果作者打算最后在 Word 里改结构，就用这种做法 | 用原生章号“第二章”时，Word 题注的“包含章节号”会取到“二”，而不是阿拉伯数字。需要另用 `SEQ` 域做章计数器（`{SEQ 章 \h}` 和 `{SEQ 章 \c}`），这一点尚未实测 |
| 图、表、式按章编号 | 构建时计算，以静态文本写入；交叉引用也在构建时解析 | 也可以写成带缓存结果的 SEQ 域，但 LibreOffice 和 Word 对 `\s` 重置的处理不一致，不推荐 |
| 三线表 | `tblBorders`：top 和 bottom 为 single、sz=8；left、right、insideH、insideV 为 nil。表头行每个单元格加 `tcBorders/bottom sz=4` | **gridCol 也要写宽度**，LibreOffice 按 gridCol 排版；只写 tcW 的话表格会被拉满整个版心 |
| 公式 | 先用 pandoc 把 `$…$` 转成 OMML，取出 `m:oMath`，插到段落的两个制表符之间；段落用“最小值”行距 | 预览要装 LibreOffice Math 才能显示 |
| 上标引用 | `run.font.superscript = True` | — |
| 关键词置底 | 段落的图文框属性：`w:framePr w=9354 vAnchor=page y=15200 hAnchor=margin xAlign=left` | **图文框锚定在它后面的那个段落上**。如果关键词段放在摘要正文之后，LibreOffice 会把它排到下一页（样例第一版就是这样），所以要把关键词段写在摘要标题之后、正文之前 |
| 图片 | 图片单独一段，行距“单倍”，勾选“与下段同页” | 固定行距会把图片裁掉 |
| 参考文献 | pybtex 执行 bst 得到 bbl，再做转换：`\textit` 转斜体，`--` 转 en dash，`~` 转空格，去掉花括号，`\url{}` 转普通文本，中文条目的“et al.”转“等”且不用斜体 | 长网址在两端对齐时会把字距拉得很开，可以在网址里插零宽空格，或把这类条目改为左对齐 |
| 代码框 | 单格表格加 0.5 磅外框，缩进 24 磅；等宽 10 磅；行号后接制表符 | — |
| 脚注 | **未实现**：python-docx 1.2.0 没有脚注接口（已检查 `Document.footnotes` 不存在） | 需要手工添加 footnotes.xml 部件和关系，或者不用脚注 |
| 半角标点 | 构建时替换，开关为 `--halfwidth-punct` | — |

### 4.3 已知限制

1. **字形**：沙箱里没有宋体，预览中的正文用文泉驿正黑代替，看起来像黑体；在真实 Word 里会是宋体。中文字符在两种字体中都是 1em 宽，西文用度量兼容字体，行距又是固定值，所以**断行和每页行数基本一致**。
2. **页数**：LibreOffice 和 Word 在断行（行首行尾禁则、两端对齐）、图文框定位、表格分页、公式高度上有差异，加上 Word 用宋体实排，预览 PDF 的页数可能**与 Word 相差几页甚至个别章节分页不同**。**最终页码和目录页码以作者在 Word 中“更新整个目录”后的结果为准**，导出 PDF 之前必须更新一次。
3. **间距模型**：LaTeX 的 `\addvspace` 和 titlesec 会让标题前后间距与段间距取较大值，Word 则把段前和段后相加。已按典型情形（章→首段、章→节、正文→节、列表→小节）校准，个别组合会有 2–4bp 的偏差。
4. **目录引导符**：模板章级条目用的是稀疏的“· · ·”，Word 只有密排的“中间点”和“句点”引导符。模板章级条目还向左突出了 3pt，样例没有做这个负缩进。
5. **公式外观**：Word 用 Cambria Math，LaTeX 用 Computer Modern，两者字形不同；编号和位置能对齐。
6. **上标字号**：模板嵌套了两层上标，约 6pt；Word 单层上标约 8pt。
7. **参考文献无法对照**：本机没有 BibTeX，用 pybtex 解释 bst 代替；main.pdf 里的参考文献是旧格式，不能拿来对照。pybtex 是 BibTeX 语言的独立实现，结果和真实 bibtex 在少数边界情况（如特殊字符的排序）上可能不同。
8. **无法用 Word 实测**：沙箱里没有 Microsoft Word。作者第一次在 Word 中打开时请检查以下几点：
   - 弹出“更新域”提示时选“是”；
   - 目录页码是否正确；
   - 摘要关键词是否在页面底部；
   - 页眉线和页码是否正确；
   - 三线表和公式是否正常显示；
   - 样式窗格里的字体是否为宋体和 Times New Roman。

---

## 5. 样例：format-demo.py → format-demo.docx

**运行方法**：

```
python3 /tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad/repos/format-demo.py [--halfwidth-punct]
FONTCONFIG_FILE=/tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad/tools/fonts.conf \
  python3 /tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad/tools/lo_export.py format-demo.docx format-demo.pdf
```

**生成的文件**：

- format-demo.docx：11 页，含 3 个分节，参考文献 6 条，用 pybtex 和学院 bst 生成；
- format-demo.pdf：LibreOffice 预览，已更新目录；
- demopng/：逐页 PNG、全部页面拼图，以及模板与样例的并排对比图 `compare_tplXX_demoYY.png`。

**样例内容**：

- 前置部分：版权声明，摘要（关键词置底），ABSTRACT（KEY WORDS 置底），目录（TOC 域）；
- 第一章：带上标引用的正文；
- 第二章：节和小节，有序和无序列表，图和图题，三线表和表题，两个 OMML 公式及其编号，代码框；
- 后置部分：参考文献、附录 A、致谢、声明页。
- 正文全部是占位文字，**没有任何实验数据**。

**量测对比**：两份 PDF 都渲染为 144dpi 灰度图，按行统计墨迹的上下沿。单位为 bp，从页面顶端算起。

| 量测项 | 模板 main.pdf | 样例 | 差 | 结论 |
|---|---|---|---|---|
| 版心左/右墨迹边界 | 71.0 / 538.0 | 71.0 / 538.0 | 0 | 对齐 |
| 正文基线间距 | 19.9–20.0 | 20.0 | 0 | 对齐 |
| 首行缩进起点 | 95.0 | 95.0 | 0 | 对齐 |
| 页眉文字 | 38.0–47.5 | 38.5–48.0 | +0.5 | 对齐 |
| 页眉线 | 51.0 | 50.0 | −1.0 | 基本对齐 |
| 页脚“第 X 页” | 789.0–798.5 | 788.5–798.0 | −0.5 | 对齐 |
| 前置标题（版权声明） | 70.5 | 72.0 | +1.5 | 基本对齐 |
| 版权声明正文首行 | 115.0 | 115.5 | +0.5 | 对齐 |
| 摘要正文首行 / 关键词行 | 125.5 / 765.5 | 125.5 / 765.5 | 0 / 0 | 对齐 |
| ABSTRACT 正文首行 / KEY WORDS 行 | 124.0 / 765.5 | 125.0 / 767.5 | +1 / +2 | 基本对齐 |
| 目录标题 / 第一个条目 | 87.0 / 179.0 | 88.5 / 179.0 | +1.5 / 0 | 对齐 |
| 目录章级条目间距 / 节级条目间距 | 23 / 20 | 23 / 20 | 0 | 对齐 |
| 目录 2.1 和 2.1.1 的编号位置 | 89.5 / 117.0 | 89.5 / 116.5 | 0 / −0.5 | 对齐 |
| 章标题 | 98.0–112.5 | 98.0–113.5 | 0 | 对齐 |
| 章标题后的首段 | 149.0 | 146.0 | −3.0 | 有小偏差（见 4.3 第 3 条） |
| 章标题后的节标题 2.1 | 150.5 | 150.0 | −0.5 | 对齐 |
| 节标题后的正文 | 192.5 | 191.5 | −1.0 | 对齐 |
| 正文末行到小节标题的空隙 / 列表到节标题的空隙 | 23 / 36 | 23.5 / 36 | +0.5 / 0 | 对齐 |
| 列表项间距 | 29.3 | 29.5 | +0.2 | 对齐 |
| 表题到顶线 / 表格行距 | 14 / 22.5 | 14 / 22.0 | 0 / −0.5 | 对齐 |
| 声明页：小标题 / 正文 / 签名 / 授权说明标题 | 132 / 173 / 292 / 434 | 130 / 173 / 292 / 433 | ≤2 | 对齐 |
| 声明页签名行起点 x | 368.0 | 368.0 | 0 | 对齐 |
| 章标题“第 一 章”的字距 | 墨迹 255.0–354.0 | 254.5–354.0 | 0 | 对齐 |

**已经对齐的方面**：页面几何、页眉页脚及页眉线、分节和页码规则（前置部分不编页码，正文从 1 开始，后置部分接续）、各级标题的字体、字号、对齐和位置、正文行距、缩进和段间距、摘要和关键词置底、目录层级与缩进、图题和表题的格式与位置、三线表、公式右侧编号、列表、声明页布局。

**还有差距的方面**：

- 预览中的正文字形（沙箱没有宋体）；
- 目录引导符的样式；
- 章标题到首段偏 3bp；
- 表格列宽：样例固定为 30mm，正式版应按内容设定；
- 公式的字形；
- 上标的字号；
- 脚注没有实现；
- 参考文献没能与真实 LaTeX 编译结果逐字比对；
- 后置部分的页脚：样例按当前源码输出“第 X 页”，main.pdf 是旧版本，显示纯数字。

---

## 6. 需要作者、导师或教务确认的事项

1. 附录是否进目录：LaTeX 模板里不进，经济学院 Word 模板里进，**建议进**。
2. 声明页是否增加“导师签名”一行：官网通知要求本人和导师都签字，**建议增加**，或者直接使用教务给的声明页扫描件。
3. 参考文献用学院 bst 格式（默认）还是 GB/T 7714 顺序编码制。无论用哪种，都要先补全作者列表。
4. 学院 Word 封面 2026 版去哪里拿：官网页面没有附件，需要向教务办或导师索取。
5. 图表题字号：模板是小四，学校通行做法是五号。默认按模板用小四。
6. 全角转半角标点：默认关闭，按需打开。
7. 列表符号是否用北大红：默认按模板用红色，打印稿可以改成黑色。

---

## 附：本任务产生的文件

- 规格（本文）：/tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad/repos/format-spec.md
- 样例脚本：/tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad/repos/format-demo.py
- 样例 Word：/tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad/repos/format-demo.docx
- 预览 PDF：/tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad/repos/format-demo.pdf
- 对比图：/tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad/repos/demopng/（`compare_tpl*_demo*.png`、`montage_all.png`）；模板逐页图：/tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad/repos/tplpng/
- 半角标点样例：/tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad/repos/work/format-demo-halfwidth.docx；isLgl 测试：/tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad/repos/work/islgl_test.py 和 islgl.pdf
- 工具：/tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad/tools/（`fonts.conf` 是预览用的字体映射，`lo_export.py` 用于 UNO 更新目录并导出 PDF，`ink_bands.py` 和 `bbox_lines.py` 用于版式量测）
- bst 试验：/tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad/bsttest/（sample.bib，以及 pybtex 生成的 main.bbl）
- 下载的旁证材料（不可信数据，单独存放）：/tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad/dl_coe/（学院页面 HTML），/tmp/claude-0/-home-user-manyselves/061d8772-777e-53de-8617-4f45c6b0b1b8/scratchpad/dl_econ/（经济学院 Word 模板）
