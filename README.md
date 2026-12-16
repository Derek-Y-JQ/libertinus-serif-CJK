# Libertinus Serif CJK & Libertinus Serif Hybrid

面向 **Libertinus Serif**（及 **Libertinus Math**）深度调校的**完整六字形（3 字重 × 正斜体）泛中日韩（Pan-CJK）书宋与人文楷体家族**。

全系基于 **SIL Open Font License 1.1** 开源协议构建：
- **正体（Regular / Semibold / Bold）**：衍生自 Adobe 思源宋体可变母版（Source Han Serif VF），经光学字重校准、密度自适应横画增温、二次贝塞尔圆角顿角柔化及基线重心对齐，完整覆盖 **65,535** 个泛中日韩字形及五地区 `locl`（简 `ZHS`、台繁 `ZHT`、港繁 `ZHH`、日 `JAN`、韩 `KOR`）自动字形切换。
- **斜体（Italic / Semibold Italic / Bold Italic）**：遵循中文学术与书籍排版规范，将斜体样式槽位映射为**正姿人文楷书**（衍生自霞鹜文楷 `LXGW WenKai` Light / Regular / Medium 三母版并经轮廓法向增温与基线对齐），完整覆盖全部 20,992 基本汉字、6,592 扩展 A、日文假名及 11,172 韩文音节，与 `Libertinus Serif Italic` 手写斜体在定理陈述、文献引述与强调文本中浑然一体。

![XeLaTeX 学术论文与六字形混排样张](specimens/academic_specimen.png)

![字形微观笔形改造与六字形对比](specimens/comparison_sheet.png)

---

## 一、六字形调校参数矩阵（1000 UPM）

| 样式（Style） | CSS 字重 / 样式 | 上游开源母版（SIL OFL 1.1） | 核心几何调校参数 | 字面缩放 / 基线偏移 | 垂直行高锁定 |
| :--- | :---: | :--- | :--- | :---: | :---: |
| **Regular** | `400 normal` | Source Han Serif VF | `wght=435`, 横画增温 `2.10`, 圆角 `12.0 / 3.2` | `91.5%` / `-28` | `894 / -246 / 0` |
| **Italic** | `400 italic` | LXGW WenKai Light | 法向增温 `+2.15u`（正姿人文书卷楷体） | `95.5%` / `-6` | `894 / -246 / 0` |
| **Semibold** | `600 normal` | Source Han Serif VF | `wght=605`, 横画增温 `2.70`, 圆角 `11.5 / 2.9` | `91.5%` / `-28` | `894 / -246 / 0` |
| **SemiboldItalic** | `600 italic` | LXGW WenKai Regular | 法向增温 `+2.25u`（中黑人文楷体） | `95.5%` / `-6` | `894 / -246 / 0` |
| **Bold** | `700 normal` | Source Han Serif VF | `wght=685`, 横画增温 `3.20`, 圆角 `11.0 / 2.6` | `91.5%` / `-28` | `894 / -246 / 0` |
| **BoldItalic** | `700 italic` | LXGW WenKai Medium | 法向增温 `+1.40u`（粗楷斜体强调） | `95.5%` / `-6` | `894 / -246 / 0` |

---

## 二、仓库结构与双形态产物

```text
libertinus-cjk-serif/
├── .github/workflows/release.yml   # GitHub Actions 自动编译与发布 Release 压缩包工作流
├── OFL.txt                         # SIL Open Font License 1.1 许可证全文
├── pyproject.toml                  # uv / Python 构建依赖声明
├── scripts/
│   ├── fetch_sources.py            # 一键拉取上游 SIL OFL 1.1 原始母版至 sources/
│   ├── morphology.py               # 书宋横画密度自适应增温、二次贝塞尔圆角顿角与基线变换
│   ├── kai_italic.py               # 楷体三字重向量化法向增温与字面基线校准
│   ├── merge_hybrid.py             # 上游 Libertinus OTF 无损转 TTF 并与 CJK 合成为单文件家族
│   ├── naming.py                   # 六字形 OpenType RIBBI / Typographic 命名与垂直度量锁定
│   ├── calibrate.py                # 版面灰度与横竖粗度定量扫描工具
│   └── build_all.py                # 多进程并行主编译入口（输出至 dist/）
├── specimens/
│   ├── academic_specimen.tex       # XeLaTeX 学术数学与五语种六字形排版样张源码
│   ├── academic_specimen.pdf       # 编译生成的矢量样张 PDF
│   ├── academic_specimen.png       # 高清样张预览图
│   ├── comparison_sheet.png        # 书宋/楷体微观轮廓与六字形对比图
│   └── web_preview.html            # 网页前端多语种、正斜体与竖排交互预览沙盒
└── dist/                           # 本地编译产物目录（默认加入 .gitignore，建议通过 Release 分发）
    ├── standalone/                 # 独立 CJK 家族：LibertinusSerifCJK-{Regular,Italic,Semibold,SemiboldItalic,Bold,BoldItalic}.ttf
    ├── hybrid/                     # 中西文单文件合并家族：LibertinusSerifHybrid-{6 styles}.ttf（保留 smcp/onum/liga/locl/vert）
    └── web/                        # 前端全部 12 个 .woff2 文件及 libertinus-cjk.css
```

---

## 三、各平台调用指南

### 1. LaTeX（`XeLaTeX` / `LuaLaTeX` + `xeCJK`）

```latex
\usepackage{unicode-math}
\usepackage{xeCJK}

\setmainfont{Libertinus Serif}[
  Numbers = {Proportional, OldStyle},
  FontFace = {sb}{n}{Libertinus Serif Semibold},
  FontFace = {sb}{it}{Libertinus Serif Semibold Italic}
]
\setmathfont{Libertinus Math}

\setCJKmainfont{LibertinusSerifCJK}[
  Path = /path/to/dist/standalone/,
  Extension = .ttf,
  UprightFont = *-Regular,
  ItalicFont = *-Italic,
  BoldFont = *-Bold,
  BoldItalicFont = *-BoldItalic,
  FontFace = {sb}{n}{*-Semibold},
  FontFace = {sb}{it}{*-SemiboldItalic}
]
```
配置后，正文 `\textit{...}`、`\emph{...}`、定理环境（`amsthm` 默认斜体）及 `\textbf{\textit{...}}` 会自动将西文排为 `Libertinus Serif Italic`，将中日韩文字排为同灰度等级的人文楷书。

### 2. Typst 学术与书籍排版

```typst
// 方式 A：原版 Libertinus Serif + 独立 CJK 家族组合
#set text(
  font: ("Libertinus Serif", "Libertinus Serif CJK"),
  lang: "zh",
  region: "CN", // 改为 "TW" / "HK" 或设 lang: "ja" / "ko" 自动触发 locl 字形
  size: 10.5pt,
)
#show math.equation: set text(font: "Libertinus Math")

// 方式 B：单文件合并家族直出（正体书宋 + _斜体楷书_ + *粗宋* + *_粗楷_* 自动生效）
#set text(font: "Libertinus Serif Hybrid", lang: "zh", region: "CN")
```

### 3. 网页前端与 Markdown / UI（CSS `@font-face`）

```html
<link rel="stylesheet" href="./dist/web/libertinus-cjk.css" />

<article class="libertinus-editorial" lang="zh-CN">
  <h1>主标题 Bold 700 — <em>粗楷强调 Bold Italic</em></h1>
  <p>正文 Regular 400：定理叙述使用 <em>斜体标签（自动映射人文楷体与 Libertinus Italic）</em>，行高零跳动。</p>
</article>
```

---

## 四、从源码复现构建与 GitHub 发布

```bash
# 1. 安装 Python 依赖
uv sync

# 2. 自动下载上游 SIL OFL 1.1 母版至 sources/
uv run python -m scripts.fetch_sources

# 3. 多进程并行构建全部 6 款字形（Standalone + Hybrid + WOFF2 + CSS -> dist/）
uv run python -m scripts.build_all --out dist --workers 3
```

> **GitHub 推送与发布建议**：仓库已配置 `.gitignore` 忽略 `sources/` 与 `dist/` 大体积二进制文件，确保 `git push` 秒级上传且不触发 GitHub 50MB/100MB 单文件限制。推送标签（如 `git tag v1.0.0 && git push origin v1.0.0`）即可触发 `.github/workflows/release.yml` 在云端自动编译并将 TTF / WOFF2 压缩包发布至 **GitHub Releases**（也可直接将本地 `dist/` 打包上传至 Release）。

---

## 五、开源许可（License）

本项目代码与生成的派生字体严格遵循 **[SIL Open Font License 1.1](OFL.txt)**，致谢上游开源字体项目：
- [Libertinus Fonts](https://github.com/alerque/libertinus)
- [Adobe Source Han Serif（思源宋体）](https://github.com/adobe-fonts/source-han-serif)
- [Fontworks Klee One](https://github.com/fontworks-fonts/Klee) & [LXGW WenKai（霞鹜文楷）](https://github.com/lxgw/LxgwWenKai)
