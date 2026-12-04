---
name: annotated-screenshot
description: >-
  智能红框标注截图技能（支持报错、提示弹窗、表单校验、关键字段、表格行与操作按钮精准红框框选）。
  当用户要求截图留证、执行自动化测试截图、生成缺陷/Bug截图、在截图中用红框框选/高亮/标注关键内容（报错Toast、红字校验、弹窗提示、关键字段或按钮），
  或对已有PNG/JPG截图批量补打红框与合规质检时，必须读取并使用本技能。支持 Playwright、ego-browser、agent-browser 实时 DOM/ShadowDOM 像素级框选，以及离线中文 OCR / 视觉红字识别事后框选。
---

# 智能红框标注截图指南 (`annotated-screenshot`)

本技能提供**零外部 API 依赖、像素级对齐、适配高分屏与表格缩略图**的关键内容红框框选截图工具集，覆盖 **实时浏览器截图**、**已有图片事后补标** 与 **零读图批量质检** 三大场景。

> 下文 `<SKILL_DIR>` 指本 `SKILL.md` 文件所在的目录（所有辅助脚本均位于相对路径 [`./scripts/`](./scripts/) 下）。

---

## 一、快速选型路由表

| 场景 | 推荐工具 | 定位精度与核心能力 |
| :--- | :--- | :--- |
| **Python Playwright 自动化测试 / 页面留证** | [`scripts/pw_annotate.py`](./scripts/pw_annotate.py) | **100% DOM + Locator 双轨像素级（零 DOM 污染）**：原生支持 `:visible`、`:has-text()`、`xpath=`、`role=`、开放 **Shadow DOM** 与子 `iframe` 穿透；内置单轮 `fallback_targets`、`max_boxes` 防过载与像素自检指标 |
| **`ego-browser` / `agent-browser` 实时操作网页** | [`scripts/dom_highlight.mjs`](./scripts/dom_highlight.mjs) | **100% DOM + Shadow DOM 像素级**：注入顶层 `position:fixed` SVG 红框层（不受父元素 `overflow:hidden` 裁剪），支持 `:visible` / `:has-text()`，截图后自动清理恢复页面 |
| **已有 PNG/JPG 事后补标 / 批量目录合规质检** | [`scripts/annotate_image.py`](./scripts/annotate_image.py) | **离线 2x 超分中文 OCR + OpenCV 视觉识别 + 批量质检**：支持 `--text`、`--regex`、`--auto-error`、`--box`、`--batch` 清单，以及 **`--verify` 一键扫描全目录尺寸/非白屏/红框连通域** |

---

## 二、核心目标语法（`targets` 全面支持简写与 Playwright 伪类）

在 `pw_annotate.py` 与 `dom_highlight.mjs` 中，`targets` 与 `fallback_targets` 支持以下全部写法（自动消融中日韩双字按钮中间空格，如 `"text=保存"` 自动命中 `"保 存"`）：

1. **`field=<字段标签名>`**：如 `"field=用户名"`、`"field=联系邮箱"`。自动匹配表单 Label 并**将整个表单项（标签 + 输入控件 + 下方红字校验）合并框入同一个红框**。
2. **`row=<行内唯一文本>`**：如 `"row=SRV-1024"`。自动定位包含该标识的整行（自动按 `data-row-key` 合并左右固定列分表）。
3. **`text=<可见文本片段>`**：如 `"text=请求超时"`、`"text=提交"`（兼容 Ant Design 双字插空格 `"提 交"` / `"确 定"` / `"查 询"`）。
4. **`section=<区块标题>`**：如 `"section=基本配置"`。自动框选包含该小标题的卡片或面板区块。
5. **`box=x,y,w,h[:标签]`**：如 `"box=225,56,1680,1000:右侧内容区空白"`（支持像素或 `0..1` 比例坐标，白屏/缺失区域留证无需另起子进程）。
6. **`{"union": [...], "label": "..."}`**：如 `{"union": ["text=日志", "text=返回"], "label": "顶部操作栏"}` 或 `{"union": ["field=所属区域", ".ant-select-dropdown:visible"]}`，将多个关联元素合并为单个紧致外接红框。
7. **Playwright 伪类与层叠浮层选择**：直接支持 `button:has-text('确定')`、`.pro-drawer-content:visible`、`.ant-modal-content:visible table` 等语法；多层弹窗/抽屉叠加时自动优先命中**最顶层激活实例**，并自动拦截 `body`/`html` 全屏无效大框。

---

## 三、标准调用方式

### 方式 1：Python Playwright 实时红框截图

```python
import sys
sys.path.append("<SKILL_DIR>/scripts")
from pw_annotate import capture_annotated, launch_chromium  # 异步脚本导入 capture_annotated_async

meta = capture_annotated(
    page,
    output_path="screenshots/step_01.png",
    auto_detect=True,                                      # 自动框选报错 Toast / 确认弹窗 / 表单红字
    targets=[
        "row=SRV-1024",
        {"union": ["button:has-text('详情')", "button:has-text('返回')"], "label": "顶部按钮区"},
    ],
    fallback_targets=[".ant-modal-content:visible", ".ant-table-wrapper"],  # 主目标未命中时同轮单次兜底
    max_boxes=5,                                           # 防止整表必填报错时满屏红框过载（默认上限 5）
    stroke_width=4,
)
# 返回 JSON 自带零 Token 质检指标：count, image_size, pixel_std, is_blank, red_pixels, red_box_components
assert meta["count"] >= 1 and not meta["is_blank"]
```

### 方式 2：`ego-browser` 实时网页红框截图

```javascript
import { screenshotWithRedBoxes } from "file:///<SKILL_DIR>/scripts/dom_highlight.mjs";

const task = await claimTaskSpace(spaceId);
const page = task.page("p1");

const meta = await screenshotWithRedBoxes(page, "C:/temp/issue_shot.png", {
  autoDetect: true,
  targets: ["field=用户名", "button:has-text('提交')"],
  fallbackTargets: [".ant-modal-content:visible"],
  maxBoxes: 5,
});
console.log(JSON.stringify(meta));
await task.finish({ keep: [page.label] });
```

### 方式 3：对已有 PNG/JPG 离线补标 & 全目录一键合规质检（CLI）

```powershell
# A. 按关键字离线 OCR 定位 + 自动检测顶部报错卡片/红字校验
python "<SKILL_DIR>/scripts/annotate_image.py" `
  -i "screenshots/raw_issue.png" -o "screenshots/boxed_issue.png" `
  --auto-error --text "SRV-1024::目标节点" --first-only

# B. 批量清单模式（单次命令标注多张截图）
python "<SKILL_DIR>/scripts/annotate_image.py" --batch "manifest.json"

# C. 零 Token 批量质检全目录截图（校验 1920x1080 分辨率、非白屏方差、红框连通域 >= 1）
python "<SKILL_DIR>/scripts/annotate_image.py" `
  --verify "screenshots/" --pattern "*.png" --expect-size 1920x1080
```

---

## 四、红框标注质量与上下文卫生守则（必读）

1. **宁准勿滥，善用 `max_boxes` 与 `union`**：
   - 每张截图聚焦 **1~4 个核心证据区**（默认 `max_boxes=5` 自动按 `显式 targets -> 顶层报错/弹窗 -> 表单红字` 排序截断）；同一操作栏内的相邻按钮建议用 `{"union": [...]}` 合并为 1 个整体框。
   - 切勿传 `fallback_targets=["body"]` 制造无意义全屏红框（引擎已内置全屏容器自动过滤）。
2. **绝不遮挡原文内容（内置碰撞规避求解器）**：
   - 默认外扩 `6~8px` 内边距；外置角标自动按 `右侧空白 -> 右上 -> 右下 -> 左上 -> 左下` 避开相邻红框与左对齐标题。
3. **零读图校验（严防大图撑爆上下文）**：
   - 单张直接断言返回 JSON 的 `count >= 1`、`not is_blank`、`red_box_components >= 1`；收尾阶段直接运行 `annotate_image.py --verify <目录>` 一次性终检全量图片，无需手写 PIL 校验脚本，也无需在主会话连续 `read_file` 读取几十张 PNG。
4. **进阶选择器与批量清单模板**：详见 [`references/ui-selectors-and-recipes.md`](./references/ui-selectors-and-recipes.md)。
