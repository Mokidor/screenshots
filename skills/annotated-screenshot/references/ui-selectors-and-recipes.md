# 常见组件库选择器、复杂场景与报告缩略图参数速查

## 1. Web 管理后台（Ant Design / Element UI）高频精准选择器

当同一页面存在多个同名按钮（例如页面既有筛选区【重置】，弹窗内又有【重置】）或复杂嵌套表格时，优先传精确 CSS 选择器：

| 目标内容 | Ant Design (v3 / v4 / v5) | Element UI / Element Plus |
| :--- | :--- | :--- |
| **当前激活弹窗整体** | `.ant-modal-wrap:not([style*="display: none"]) .ant-modal-content` | `.el-dialog__wrapper:not([style*="display: none"]) .el-dialog` |
| **弹窗底部主操作按钮** | `.ant-modal-footer .ant-btn-primary` | `.el-dialog__footer .el-button--primary` |
| **顶部全局报错/提示条** | `.ant-message-notice-content` | `.el-message` |
| **右上角通知卡片** | `.ant-notification-notice` | `.el-notification` |
| **二次确认气泡框** | `.ant-popover:not(.ant-popover-hidden) .ant-popover-content` | `.el-popconfirm`, `.el-popover[aria-hidden="false"]` |
| **侧边抽屉面板** | `.ant-drawer-open .ant-drawer-content-wrapper` | `.el-drawer__open .el-drawer` |
| **指定行操作列按钮区** | `tr:has-text("SRV-1024") td:last-child`（Playwright）或 `"row=SRV-1024"` | `.el-table__row` 配合 `"row=SRV-1024"` |

---

## 2. `agent-browser` CLI 调用方式

当使用 `agent-browser` CLI 时（注意区分其自带的 `--annotate` 全页元素数字打标与本技能的**关键区域红框框选**）：

- **推荐工作流**：先用 `agent-browser screenshot raw.png` 截取干净视口图，随后调用 `annotate_image.py` 用 `--auto-error`、`--text` 或 `--box` 绘制红框，既保持 CLI 极简又完全避免 shell 多层引号转义问题。
- 若需直接基于 DOM 精确框选，也可通过 `agent-browser eval` 执行 `dom_highlight.mjs` 导出的函数体，完成 `screenshot` 后执行 `{ action: "clear" }` 移除覆盖层。

---

## 3. 批量补标清单 `manifest.json` 标准格式

当已有数十张截图需要根据用例或问题描述批量补打红框时，编写 `manifest.json` 后单次调用 `python annotate_image.py --batch manifest.json`：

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
    "texts": [
      "导出",
      "编辑",
      "删除"
    ],
    "first_only": true
  },
  {
    "input": "shots/case_03.png",
    "output": "shots_boxed/case_03.png",
    "boxes": [
      "240,150,1620,220:表单详情区域为空"
    ],
    "auto_error": true
  }
]
```

---

## 4. 适配文档与表格缩略图的视觉参数建议

当 `1920x1080` 截图需要嵌入文档或电子表格单元格作为缩略图预览时：

- **线宽建议**：维持默认 `stroke_width=4`（4K 高分屏可设 `5`）。`1~2px` 细红线在缩略图下采样后会变淡发虚，而 `4px` 鲜红框配 `2px` 白色高对比外衬在缩略图里一眼可见，放大查看原图时依然锐利清晰。
- **无框原图留底（可选）**：对已有截图批量补框时，建议输出到独立目录（如 `screenshots_boxed/`）或在 `capture_annotated(..., save_raw_path=...)` 中记录原始底图路径，便于后续随时微调框选目标。
