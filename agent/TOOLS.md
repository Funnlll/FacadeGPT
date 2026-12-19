# 工具目录

工具通过服务器工具注册中心统一管理。外部编排可使用 `/api/agent-tools` 的 Bearer 接口；FacadeGPT 自有 Agent 直接调用同一工具能力，不经过 Dify，也不向本服务器发起回环 HTTP 请求。所有工具只能访问当前用户拥有的项目。

## 只读工具

| 工具 | 用途 | 典型触发 |
| --- | --- | --- |
| `get_project_context` | 读取项目条件、参数范围和资源数量 | 开始处理项目问题时 |
| `search_facade_knowledge` | 检索外遮阳知识 | 用户询问原理、材料、设计影响时 |
| `evaluate_design_parameters` | 调用指定朝向的性能模型预测 LCCE、LCC、sDA | 用户调整参数或要求评价方案时 |
| `list_project_schemes` | 读取项目已保存方案 | 用户提及已有方案时 |
| `compare_schemes` | 比较方案并找出各单项最佳 | 用户要求比较或汇报时 |
| `list_project_assets` | 读取可用于效果图的建筑底图 | 生成效果图前 |

## 有副作用工具

| 工具 | 副作用 | 确认要求 |
| --- | --- | --- |
| `update_project_brief` | 更新项目条件和参数范围 | 先以 `confirmed=false` 预览，再确认 |
| `generate_scheme_candidates` | 运行优化并保存方案 | 先以 `confirmed=false` 预览，再确认 |
| `generate_concept_render` | 调用图像模型并保存效果图记录 | 先以 `confirmed=false` 预览，再确认 |

## 新增工具清单

1. 工具名称使用动词开头，避免与已有工具语义重叠。
2. 输入使用 Pydantic 模型并设置长度、数量和枚举约束。
3. 所有项目访问同时校验 `project_id` 和 `user_id`。
4. 写操作支持预览和确认，昂贵操作明确标注成本风险。
5. 返回统一结果信封并写入 `agent_tool_calls` 审计表。
6. 把接口加入受控 OpenAPI 文档。
7. 增加正常、越权、未确认和失败测试。
8. 如继续使用 Dify 做原型，再同步自定义工具定义；正式服务器 Agent 会自动读取注册中心。

## 规划中的工具域

- `solar_thermal`：立面光热、采光和能耗代理模型。
- `wind_environment`：建筑周边风环境与行人风舒适分析。
- `wind_driven_rain`：立面风驱雨暴露和构造风险分析。
- `acoustics`：噪声与声环境评估。
- `code_compliance`：规范条文检索与条件核对。
- `geometry`：体量、朝向、开窗和构件几何分析。
- `visualization`：概念效果图和分析结果表达。

新增工具只需实现输入模型、执行器和工具元数据，并注册到服务器工具目录；编排流程无需为每个工具重新开发。
