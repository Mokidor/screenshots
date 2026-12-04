# 常见组件库选择器、复杂场景与批量质检速查

## 1. Web 管理后台（Ant Design / Element UI / Shadow DOM）高频精准选择器

本技能选择器引擎已原生支持 **开放 Shadow DOM 穿透**、**`:visible`**、**`:has-text('...')`**（自动兼容 AntD 双汉字插空格如 `"确 定"`），并在多层弹窗叠加时默认优先命中**最顶层可见浮层**：

| 目标内容 | 推荐写法（Ant Design / ProComponents / Element UI） |
| :--- | :--- |
| **当前最顶层激活弹窗** | `".ant-modal-content:visible"` 或 `".el-dialog:visible"` |
| **抽屉面板（含 Shadow DOM 抽屉）** | `".pro-drawer-content:visible"` 或 `".ant-drawer-content:visible"` |
| **弹窗内表格或底部按钮** | `".ant-modal-content:visible table"`、`".ant-modal-content:visible button:has-text('确定')"` |
| **表单项及其展开下拉面板（联合框选）** | `{"union": ["field=服务区域", ".ant-select-dropdown:visible"]}` |
| **页面顶部操作栏（证明缺少某按钮）** | `{"union": ["button:has-text('日志')", "button:has-text('返回')"], "label": "顶部按钮栏"}` |
| **某小标题所在完整配置卡片** | `"section=告警通知配置"` |
| **右侧白屏/空内容区异常留证** | `"box=225,56,1680,1000:主内容区空白"` |
| **二次确认气泡框** | `".ant-popover-inner:visible"` 或 `".el-popconfirm:visible"` |

---

## 2. `agent-browser` CLI 调用方式

- **推荐工作流**：先用 `agent-browser screenshot raw.png` 截取干净视口图，随后调用 `annotate_image.py` 用 `--auto-error`、`--text` 或 `--box` 绘制红框，既保持 CLI 极简又完全避免 shell 多层引号转义问题。
- 若需直接基于 DOM/ShadowDOM 精确框选，也可通过 `agent-browser eval` 执行 `dom_highlight.mjs` 导出的函数体，完成 `screenshot` 后执行 `{ action: "clear" }` 移除覆盖层。

---

## 3. 批量补标清单 `manifest.json` 与全目录 `--verify` 质检

### 3.1 批量补标 (`--batch`)
```json
[
  {
    "input": "shots/case_01.png",
    "output": "shots_boxed/case_01.png",
    "auto_error": true,
    "texts": [
      "SRV-1024::目标节点"
    ],
    "first_only": true
  },
  {
    "input": "shots/case_02.png",
    "output": "shots_boxed/case_02.png",
    "boxes": [
      "225,56,1680,1000:内容区渲染为空"
    ]
  }
]
```

### 3.2 收尾一键全量截图质检 (`--verify`)
无需在每个测试脚本中重复手写 Pillow/OpenCV 循环，直接运行：
```bash
python "<SKILL_DIR>/scripts/annotate_image.py" \
  --verify "screenshots/" \
  --pattern "*.png" \
  --expect-size 1920x1080
```
输出 JSON 包含 `total`、`passed`、`failed`、`all_ok` 及异常文件明细（自动拦截文件损坏、尺寸不符、白屏 `pixel_std < 6.0`、以及漏打红框 `red_box_components < 1`）。

---

## 4. 适配文档与表格缩略图的视觉参数建议

- **线宽建议**：维持默认 `stroke_width=4`（4K 高分屏可设 `5`）。`4px` 鲜红框配 `2px` 白色高对比外衬在缩略图下采样后依然清晰醒目，放大查看原图时锐利不压字。
- **无框原图留底（可选）**：在 `capture_annotated(..., save_raw_path=...)` 中传入底图保存路径，便于后续微调框选目标而无需重跑浏览器流程。
