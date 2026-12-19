# Dify 网页版配置

更完整的网页端手动配置、联调和错误排查步骤见 `DIFY_TOOL_MANUAL.md`。

## 1. 导入应用

在 Dify 工作室中选择“导入 DSL 文件”，上传 `facadegpt-agent-prototype.yml`。DeepSeek 已在工作区配置时，模型会自动关联；如果节点显示模型缺失，在 Agent 节点重新选择 `deepseek-chat`。

## 2. 导入 FacadeGPT 工具

1. 打开“工具” -> “自定义” -> “创建自定义工具”。
2. 从 URL 导入：`https://facadegpt-scd.site/api/agent-tools/openapi.json`。
3. 身份验证选择 Bearer，并填入服务器端 `AGENT_TOOL_API_KEY` 对应的值。
4. 保存后回到 Agent 节点，把 FacadeGPT 工具全部加入可用工具。

可移植 DSL 不能预先写入工作区自定义工具的内部 ID，因此第 2 至第 4 步必须在你的 Dify 工作区完成一次。

## 3. Agent 节点

- 策略：Function Calling。
- 模型：`deepseek-chat`。
- Temperature：0.2。
- 最大迭代：建议 8。
- 工具：加入全部 FacadeGPT 自定义工具。
- 系统提示：与 `FACADEGPT_SYSTEM_PROMPT.md` 保持一致。

## 4. 输入变量

应用包含两个必填输入：

- `user_id`：FacadeGPT 当前用户 ID。
- `project_id`：当前项目 ID。

FacadeGPT 后端通过 Dify API 调用应用时，应把它们放在 `inputs` 中。浏览器内手工测试时，在会话开始表单中填写。

## 5. 发布前检查

1. 用 `TEST_CASES.yaml` 逐条测试。
2. 确认未得到用户确认时不会写入项目或生成图片。
3. 确认模型失败时不会编造性能数值。
4. 在 Dify 发布应用后生成应用 API Key，保存在 FacadeGPT 服务器环境变量中，不写入仓库。
