---
name: annotated-screenshot
description: >-
  智能红框标注截图技能（支持报错、提示弹窗、表单校验、关键字段、表格行与操作按钮精准红框框选）。
  当用户要求截图留证、执行自动化测试截图、生成缺陷/Bug截图、在截图中用红框框选/高亮/标注关键内容（报错Toast、红字校验、弹窗提示、关键字段或按钮），
  或对已有PNG/JPG截图批量补打红框时，必须读取并使用本技能。支持 Playwright、ego-browser、agent-browser 实时 DOM 像素级框选，以及离线中文 OCR / 视觉红字识别事后框选。
---

# 智能红框标注截图指南 (`annotated-screenshot`)

本技能提供**零外部 API 依赖、像素级对齐、适配高分屏与表格缩略图**的关键内容红框框选截图工具集，覆盖 **实时浏览器截图** 与 **已有图片事后补标** 两大场景。

> 下文 `<SKILL_DIR>` 指本 `SKILL.md` 文件所在的目录（所有辅助脚本均位于相对路径 [`./scripts/`](./scripts/) 下）。

---

## 一、快速选型路由表

| 场景 | 推荐工具 | 定位精度与核心能力 |
| :--- | :--- | :--- |
| **Python Playwright 自动化测试 / 页面留证** | [`scripts/pw_annotate.py`](./scripts/pw_annotate.py) | **100% DOM 像素级（零 DOM 污染）**：自动探测报错/提示 + 支持 `field=`/`row=`/`text=`/CSS 选择器 + 自动穿透子 `iframe` 换算坐标，Pillow 抗锯齿绘框 |
| **`ego-browser` / `agent-browser` 实时操作网页** | [`scripts/dom_highlight.mjs`](./scripts/dom_highlight.mjs) | **100% DOM 像素级**：注入顶层 `position:fixed` SVG 红框层（不受父元素 `overflow:hidden` 裁剪），截图后自动清理恢复原页面 |
| **已有 PNG/JPG 截图事后补标 / 桌面截图 / 批量重标** | [`scripts/annotate_image.py`](./scripts/annotate_image.py) | **离线 2x 超分中文 OCR + OpenCV 视觉识别 + 坐标**：支持 `--text`（Windows 原生简体中文 OCR / 跨平台 RapidOCR）、`--regex`、`--auto-error`（红字校验与报错 Toast 自动检测）、`--box` 与 `--batch` 批量清单 |

---

## 二、核心目标语法（`targets` 通用简写）

在 `pw_annotate.py` 与 `dom_highlight.mjs` 中，`targets` 数组除标准 CSS 选择器外，内置 3 种高频通用简写（均可传字符串或 `{"target": "...", "label": "说明"}`）：

1. **`field=<字段标签名>`**：如 `"field=用户名"`、`"field=联系邮箱"`、`"field=所属部门"`。自动匹配表单 Label 并**将整个表单项（标签 + 输入框/下拉框/开关 + 下方红字校验）合并框入同一个红框**。
2. **`row=<行内唯一文本>`**：如 `"row=ORD-1024"`、`"row=标准计算节点"`。自动定位包含该标识的整行（兼容 AntD / ElementUI 左右固定列分表合并框选）。
3. **`text=<可见文本片段>`**：如 `"text=请求超时"`、`"text=提交"`、`"text=导出数据"`。自动选取包含该文本的最小可见交互容器（Toast 卡片、按钮、单元格或标签）。
4. **自动探测预设（`auto_detect=True`）**：默认开启 `presets=["errors", "prompts"]`，自动框选当前视口内的：
   - **报错 (`errors`)**：顶部/右上角报错 Toast（`.ant-message-error` / `.el-message--error` / `.ant-notification-notice-error`）、错误确认弹窗、表单红字校验项（`.ant-form-item-has-error` / `.el-form-item.is-error`）。
   - **提示 (`prompts`)**：状态提示条、气泡确认框（`Popconfirm` / `Popover`）、模态确认框（`Modal.confirm` / `MessageBox`）、`Alert` 横幅。

---

## 三、标准调用方式

### 方式 1：Python Playwright 实时红框截图

```python
import sys
sys.path.append("<SKILL_DIR>/scripts")
from pw_annotate import capture_annotated, launch_chromium  # 异步脚本请导入 capture_annotated_async

# 提示：Windows 若未下载内置 headless shell，可用 launch_chromium(p, headless=True) 自动优先调本机 Chrome/Edge
meta = capture_annotated(
    page,
    output_path="screenshots/step_01.png",
    auto_detect=True,                       # 自动框选页面上的报错 Toast / 弹窗提示 / 表单红字
    targets=[
        "row=SRV-1024",                     # 同时框选目标数据行
        {"target": "field=联系邮箱", "label": "关键字段"},  # 可选：带防碰撞外置角标文字
    ],
    stroke_width=4,                         # 4px 鲜红描边 + 白色高对比外衬，缩略图内依然醒目
    numbered=False,                         # 多框需要序号引导时可设 True（生成 1, 2... 外置角标）
)
print(meta)  # 返回 {"output": "...", "count": 2, "boxes": [{"x":...,"text":...}]}
```

### 方式 2：`ego-browser` 实时网页红框截图

在 Windows PowerShell 下按 `ego-browser` 规范写入 UTF-8 `.mjs` 脚本后执行 `ego-browser nodejs -e "await import('file:///C:/.../shot.mjs')"`：

```javascript
import { screenshotWithRedBoxes } from "file:///<SKILL_DIR>/scripts/dom_highlight.mjs";

const task = await claimTaskSpace(spaceId);
const page = task.page("p1");

const meta = await screenshotWithRedBoxes(page, "C:/temp/issue_shot.png", {
  autoDetect: true,                         // 自动框选报错与提示弹窗
  targets: ["field=用户名", "text=提交"],    // 叠加框选关键字段与操作按钮
  strokeWidth: 3.5,
  showLabels: false,                        // 默认纯红框最清爽；需文字标签可设 true
});
console.log(JSON.stringify(meta));
await task.finish({ keep: [page.label] });
```

### 方式 3：对已有 PNG/JPG 截图事后补打红框（CLI 单张或批量）

无需打开浏览器，直接用离线 2x 超分中文 OCR、正则、视觉红字/Toast 检测或精确坐标给图片补框：

```powershell
# A. 按关键字离线 OCR 定位 + 自动检测顶部报错卡片/红字校验（支持 "::标签" 添加防碰撞外置角标）
python "<SKILL_DIR>/scripts/annotate_image.py" `
  -i "screenshots/raw_issue.png" `
  -o "screenshots/boxed_issue.png" `
  --auto-error `
  --text "SRV-1024::目标节点" `
  --first-only

# B. 指定像素坐标或 0..1 归一化比例坐标框
python "<SKILL_DIR>/scripts/annotate_image.py" `
  -i "screenshots/form_err.png" --in-place `
  --box "620,18,680,52:接口报错提示"

# C. 批量模式（一次性处理多张截图，仅触发 1 次命令调用）
python "<SKILL_DIR>/scripts/annotate_image.py" `
  --batch "manifest.json"
```

---

## 四、红框标注质量与上下文卫生守则（必读）

1. **宁准勿滥，一图聚焦 1~3 个重点**：
   - 每张截图只框选**本步骤真正需要证明的核心证据**（例如：报错 Toast + 触发该报错的关键输入字段/按钮，最多不超过 3~4 个红框），严禁满屏乱打十几个红框导致重点丧失。
   - 若需突出页面异常出现的控件或状态标签，直接用 `targets=["text=编辑", "text=删除"]` 定向框选。
2. **绝不遮挡原文内容（内置碰撞规避求解器）**：
   - 脚本默认向外扩充 `6~8px` 内边距（`padding`），外置角标会按 `右侧空白 -> 右上 -> 右下 -> 左上 -> 左下` 顺序自动检测并避开相邻红框与左对齐标题，绝不遮盖文字、数值或编号。
   - 默认保持纯正高对比红框（`#FF1E1E` + 白色外发光衬底，`show_labels=False`），画面干净无贴纸感；仅在同一张图需区分多个易混淆区域时开启 `show_labels=True`、`numbered=True` 或传简短 `label`。
3. **验证结果优先看 JSON，严防大图撑爆上下文**：
   - 脚本均返回结构化 JSON（含 `count`、每个红框的 `x, y, w, h` 与命中的 `text`）。批量截图/补框时直接检查返回的 `count >= 1` 及 `boxes[].text` 即可确认命中，**仅抽检 1~2 张代表性截图肉眼复核**，切勿在主会话连续读取大量大图。
4. **进阶用法与组件库选择器速查**：
   - 复杂表格单元格定位、`agent-browser` CLI 注入及表格报告缩略图线宽建议，详见 [`references/ui-selectors-and-recipes.md`](./references/ui-selectors-and-recipes.md)。
