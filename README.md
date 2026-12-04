# Annotated Screenshot Skill (`annotated-screenshot`)

面向 AI Coding / QA 测试智能体（Antigravity、Claude Code、Codex、Cursor 等）的**关键区域智能红框标注截图技能**。  
专为自动化测试留证、缺陷（Bug）反馈截图、操作指南配图打造——自动或定向用**高对比鲜红圆角框**精准框选页面中的**报错提示、弹窗/气泡确认、红字表单校验、关键字段、目标数据行与操作按钮**，绝不遮挡原文内容。

![Annotated Screenshot Demo](./assets/demo-annotated.png)

---

## 核心特性

- **双引擎全场景覆盖**：
  1. **实时浏览器 DOM 像素级框选**（[`pw_annotate.py`](./skills/annotated-screenshot/scripts/pw_annotate.py) & [`dom_highlight.mjs`](./skills/annotated-screenshot/scripts/dom_highlight.mjs)）：
     - 原生适配 **Playwright（同步/异步）**、**`ego-browser`**、**`agent-browser`**。
     - 支持 **开放 Shadow DOM 穿透**、Playwright 伪类链（`:visible`、`:has-text()`）、中日韩双字按钮插空格自动容错（如 `"text=保存"` 自动命中 `"保 存"`）与多层弹窗置顶选取。
     - 内置 **Ant Design (v3/v4/v5)** 与 **Element UI / Element Plus** 报错 Toast、右上角通知、确认弹窗、气泡确认框与表单红字校验自动探测器（`auto_detect=True`，带 `max_boxes` 防满屏过载保护）。
     - 支持丰富简写语法：`field=字段名`、`row=行内标识`、`text=可见文本`、`section=区块标题`、`box=x,y,w,h`、`{"union": [...]}` 多元素合并外接框及单轮 `fallback_targets` 兜底（自动过滤 `body`/`html` 全屏无效框）。
  2. **已有 PNG/JPG 截图离线事后补标**（[`annotate_image.py`](./skills/annotated-screenshot/scripts/annotate_image.py)）：
     - 无需启动浏览器，直接对已有截图或桌面应用截图补打红框。
     - **离线 2x 超分中文/英文 OCR 定位**（Windows 直接调用系统内置 `Windows.Media.Ocr` 零额外依赖，macOS/Linux 自动回退 `rapidocr_onnxruntime`），内置 `0/O` 容错与字符级子框插值。
     - **OpenCV 视觉异常检测（`--auto-error`）**：自动识别画面中的顶部报错悬浮卡片与红字表单校验文本。
     - **批量清单与全目录质检（`--batch` & `--verify`）**：单次命令批量标注多张截图，或一键校验全目录截图分辨率、非白屏像素标准差与红框连通域。
- **工程级视觉细节**：
  - **高对比双层描边**：`4px` 鲜红主框（`#FF1E1E`）+ `2px` 白色高对比外衬，在深色导航栏、灰色遮罩及文档/表格缩略图中依然清晰醒目。
  - **碰撞规避外置角标求解器**：启用文字标签或序号引导时，自动按 `右侧空白 -> 右上 -> 右下 -> 左上 -> 左下` 探测无碰撞位置，绝不压盖原文或相邻红框。
  - **结构化 JSON 输出省 Token**：返回每个红框的精确坐标 `(x, y, w, h)` 与命中文案，方便智能体免读图核验标注结果。

---

## 一键安装

### 使用 `skills` CLI 安装（推荐）

```bash
npx skills add Mokidor/screenshots -g -y
```

### 手动安装到各智能体全局技能目录

克隆本仓库并将 `skills/annotated-screenshot` 复制或软链至对应目录：

```bash
git clone https://github.com/Mokidor/screenshots.git

# Antigravity 全局技能目录
cp -r screenshots/skills/annotated-screenshot ~/.gemini/config/skills/

# 通用 Agent Skills (.agents / Claude Code / Codex)
cp -r screenshots/skills/annotated-screenshot ~/.agents/skills/
```

### 运行环境依赖

- **Python 3.9+**：`pip install pillow opencv-python playwright`（仅使用 `dom_highlight.mjs` 时无需 Python）
- **OCR 支持**：
  - **Windows 10/11**：开箱即用（直接调用系统原生简体中文/英文 `Windows.Media.Ocr`）
  - **macOS / Linux**（可选）：`pip install rapidocr_onnxruntime`

---

## 快速上手

### 1. Python Playwright 自动化测试实时框选

```python
import sys
sys.path.append("path/to/annotated-screenshot/scripts")
from pw_annotate import capture_annotated

meta = capture_annotated(
    page,
    output_path="screenshots/issue_01.png",
    auto_detect=True,  # 自动框选报错 Toast / 确认弹窗 / 表单红字校验
    targets=[
        {"target": "field=联系邮箱", "label": "关键字段"},
        {"target": "row=SRV-1024", "label": "目标数据行"},
    ],
    show_labels=True,
)
print(meta)
```

### 2. `ego-browser` 网页实时红框截图

```javascript
import { screenshotWithRedBoxes } from "file:///path/to/annotated-screenshot/scripts/dom_highlight.mjs";

const meta = await screenshotWithRedBoxes(page, "C:/temp/shot.png", {
  autoDetect: true,
  targets: ["field=用户名", "text=提交"],
});
```

### 3. 对已有 PNG/JPG 图片离线补打红框（CLI）

```bash
# 自动识别顶部报错卡片 + OCR 关键字精准框选
python skills/annotated-screenshot/scripts/annotate_image.py \
  -i raw_shot.png \
  -o boxed_shot.png \
  --auto-error \
  --text "SRV-1024::目标节点" \
  --first-only

# 批量处理多张截图
python skills/annotated-screenshot/scripts/annotate_image.py --batch manifest.json

# 一键质检全目录截图（校验 1920x1080 尺寸、非白屏方差、红框连通域 >= 1）
python skills/annotated-screenshot/scripts/annotate_image.py --verify screenshots/ --expect-size 1920x1080
```

---

## 目录结构

```text
.
├── README.md
├── LICENSE
├── assets/
│   └── demo-annotated.png
└── skills/
    └── annotated-screenshot/
        ├── SKILL.md                           # 智能体主指令文档
        ├── scripts/
        │   ├── pw_annotate.py                 # Playwright 同步/异步智能红框截图模块
        │   ├── dom_highlight.mjs              # 通用浏览器顶层 SVG 红框注入引擎
        │   ├── annotate_image.py              # 离线图片 OCR / 视觉红字 / 坐标批量标注 CLI
        │   └── win_ocr.ps1                    # Windows 原生 2x 超分离线 OCR 提取器
        └── references/
            └── ui-selectors-and-recipes.md    # AntD/ElementUI 选择器与批量清单速查手册
```

## License

[MIT](./LICENSE)
