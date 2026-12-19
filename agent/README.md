# FacadeGPT 智能体工作区

这个目录是 FacadeGPT 智能体的可编辑规格源。以后需要改变智能体的工作方式时，优先修改这里的文件，再让代码和 Dify 配置跟随规格更新。

## 从哪里开始

- `AGENT_SPEC.md`：智能体目标、边界和总流程。
- `TOOLS.md`：工具清单、调用条件和扩展约定。
- `INTERACTION.md`：面向用户的交互与确认规则。
- `TEST_CASES.yaml`：修改后必须回归的对话场景。
- `dify/FACADEGPT_SYSTEM_PROMPT.md`：Dify Agent 节点使用的系统提示词。
- `dify/facadegpt-agent-prototype.yml`：可导入 Dify 网页版的原型 DSL。
- `dify/SETUP.md`：Dify 网页版配置步骤。

## 当前运行方式

- 网站正式对话入口由 FacadeGPT 服务器内的 LangGraph 编排器处理，不依赖 Dify API。
- Dify 保留为提示词和工作流原型环境，便于可视化调试。
- 当前默认使用 DeepSeek；模型供应商由统一适配层选择，修改配置后可切换，不需要改工具代码。
- 九个现有工具都注册在 backend/services/agent/tools.py，新增专业模型时从这里接入。
- 产品与架构说明见 FacadeGPT_Agent_产品说明与架构.md。

## 修改约定

1. 行为变化先写进 `AGENT_SPEC.md` 或 `INTERACTION.md`。
2. 新能力先在 `TOOLS.md` 定义输入、输出、副作用和确认要求，再实现 API。
3. 每次行为变化至少在 `TEST_CASES.yaml` 增加或修改一个用例。
4. Dify 只负责快速编排和验证；稳定后的规则再迁移到代码编排层，工具 API 保持不变。

工具 API 的 OpenAPI 地址：

`https://facadegpt-scd.site/api/agent-tools/openapi.json`

本地开发时可将域名替换为本地后端地址。
