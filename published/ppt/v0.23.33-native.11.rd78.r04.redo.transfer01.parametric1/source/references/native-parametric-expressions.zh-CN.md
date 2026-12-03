# Art 和 Output 的可参数化表达

用现有的 `scripts/native_chart_flow.py` 测量并生成。Art 以 `content.type="expression"` 表明需要组合表达，在 `content.expressions` 写入一个或多个对象结构。每项必须有唯一 `id`、`kind`。可选 `region` 用相对于正文范围的 `[x, y, width, height]` 表示区域，四个值使用 0 到 1 的比例。省略时占用整个正文范围。标题、口径、结论与来源继续用现有内容字段和样式。字号、颜色和布局服务于当前内容。

| 表达类型 | 输入 |
| --- | --- |
| `ratings` | `items` 包含 `id`、`label`、`value`。数值为 0 至 1 或 `null`，可用 `value_label` 写明等级含义。用 `orientation` 选 `vertical` 或 `horizontal`。 |
| `relations` | `nodes` 的每项含 `id`、`label`、相对本区域的 `box`。每条 `edges` 含 `id`、`start`、`end`、`start_side`、`end_side`。接点侧面为 `left`、`right`、`top`、`bottom`，可选 `arrow` 与 `route="straight"` 或 `"elbow"`。 |
| `assembly` | `rows`、`columns` 与全部 `parts` 一一对应，部件为 `id`、`row`、`column`、`label`，零起始行列，可选六位 RGB 的 `fill`。可选 `join_depth` 是 0 到 0.25 的接缝比例。 |
| `data-chart` | 同长的 `categories` 与 `values`、`series`、`chart_kind="line"` 或 `"column"`。`null` 保留为空，零保留为数值。单位或口径放到与该数据对应的文字中。 |
| `data-table` | `header` 和等列数的 `rows`，单元格为文字。 |

Art 使用下列命令生成冻结布局。Output 使用同一输入与布局，直接写出可编辑 PPTX。Art 的制稿资源清单把两文件分别登记为 `expression-input` 与 `expression-layout`，工作流的 Output 投影会按原字节传递。页图、设计页数和 Copy 保真检查沿用原合同。

```sh
python scripts/native_chart_flow.py art expression.json measured.json
python scripts/native_chart_flow.py output expression.json measured.json \
  --result editable.pptx --objects object-map.json
```

对象清单把业务标识映射到成品里的实际形状名、原生编号和类型，并绑定输入与 PPTX 的 SHA256。评级图的轮廓和填充在原生组内，可分别编辑。关系端点是实际连接符的形状引用。拼接件是带可编辑文字的独立闭合轮廓，同一接缝在相邻对象中以相反方向复用。图表采用内嵌数据，表格采用可改的原生单元格。要改变参数时，Art 在输入中改动相应项、保留其他对象标识、重新测量，再输出一份稿件。

当前实现由已有的 PPTX 生成后端写文件。后续若接入 Windows PowerPoint，对象清单可用于定位指定操作的目标与验收编辑前后。宿主兼容性应使用对应客户端实测记录。
