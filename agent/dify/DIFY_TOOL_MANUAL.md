# Dify 网页版接入 FacadeGPT 工具操作指南

本文用于在 Dify Cloud 中手动配置 FacadeGPT 自定义工具，并验证 Agent 能读取项目、评价性能和调用后续能力。

## 一、准备信息

- Dify 工作区已配置可用的对话模型，例如 DeepSeek。
- FacadeGPT 工具描述地址：`https://facadegpt-scd.site/api/agent-tools/openapi.json`
- FacadeGPT 服务端已设置环境变量 `AGENT_TOOL_API_KEY`。
- 在本地保存与服务器一致的密钥，但不要把密钥写入 Git、DSL、提示词或聊天记录。

## 二、导入 Swagger 工具

1. 登录 Dify 网页版，进入“集成”。
2. 选择“工具” -> “Swagger API 作为工具”。
3. 点击“添加 Swagger API 作为工具”。
4. 名称填写 `FacadeGPT Tools`。
5. 点击“从 URL 中导入”，填写：

   `https://facadegpt-scd.site/api/agent-tools/openapi.json`

6. 确认 Dify 识别出 9 个工具，包括 `get_project_context`、`evaluate_design_parameters`、`generate_scheme_candidates` 等。

## 三、配置 Bearer 鉴权

在自定义工具编辑窗口中打开“鉴权方法”，按下面填写：

| 字段 | 设置 |
| --- | --- |
| 鉴权类型 | 请求头 |
| 鉴权头部前缀 | Bearer |
| 键 | `Authorization` |
| 值 | 与服务器 `AGENT_TOOL_API_KEY` 完全一致的密钥 |

先保存鉴权弹窗，再保存整个自定义工具。Dify 最终发送的请求头应当等价于：

```text
Authorization: Bearer <AGENT_TOOL_API_KEY>
```

不要在“值”中手动加入 `Bearer ` 前缀；选择 Bearer 后由 Dify 自动添加。

## 四、在 Chatflow 中连接工具

推荐的最小流程为：

```text
开始 -> FacadeGPT Agent -> 回复用户
```

### 开始节点

添加两个必填字符串输入：

- `user_id`：FacadeGPT 用户 ID。
- `project_id`：FacadeGPT 项目 ID。

### Agent 节点

- Agent 策略：`FunctionCalling`。
- 模型：选择已配置的 DeepSeek 对话模型。
- 最大迭代次数：`8`。
- 记忆：开启；调试阶段记忆窗口可设为 `20`。
- 工具：加入并启用 FacadeGPT Tools 的全部 9 个工具。
- 系统提示词：使用同目录下的 `FACADEGPT_SYSTEM_PROMPT.md`。
- 将开始节点的 `user_id` 和 `project_id` 变量插入系统提示词，要求每次工具调用原样传递。

OpenAPI 中的 `X-FacadeGPT-User-Id` 是每次工具调用必须携带的业务用户标识；它与 Bearer 密钥作用不同：

- Bearer 密钥证明请求来自受信任的 Dify 编排层。
- `X-FacadeGPT-User-Id` 决定读取哪个 FacadeGPT 用户的数据。
- `project_id` 决定具体读取哪个项目。

### 回复用户节点

将回复内容绑定到 `FacadeGPT Agent / text`。

## 五、首次调试

打开“预览”，在用户输入字段中填写一个确实存在且互相匹配的 `user_id` 和 `project_id`，然后发送：

```text
读取当前项目并概括设计条件
```

成功时，Agent 应调用 `get_project_context`，并根据接口结果返回项目名称、地点/气候区、建筑类型、朝向、设计需求、方案数量和底图数量。它不应凭空编造性能数值。

之后可依次测试：

1. `评价当前方案的三项性能`
2. `比较项目中已有的遮阳方案`
3. `生成四种优化方向的方案`

涉及更新项目、生成方案或生成效果图时，应先用 `confirmed=false` 预览；只有用户明确确认后才允许用 `confirmed=true` 执行。

## 六、常见错误排查

### 401 Invalid agent tool API key

说明请求已到达 FacadeGPT，但 Bearer 密钥不匹配。

1. 检查 Dify 是否选择了“请求头 + Bearer”。
2. 检查键是否为 `Authorization`。
3. 检查“值”中是否只填密钥本体，没有重复填写 `Bearer `。
4. 检查服务器当前 `AGENT_TOOL_API_KEY` 是否与 Dify 保存值一致。
5. 修改后要先保存鉴权弹窗，再保存自定义工具。

### 401 Missing FacadeGPT user id

检查 Agent 是否把开始节点的 `user_id` 传给工具参数 `X-FacadeGPT-User-Id`，并确认系统提示词中的变量引用没有失效。

### 404 Project not found

通常表示项目不存在，或该 `project_id` 不属于当前 `user_id`。必须使用同一账户下互相匹配的两个 ID。

### Dify 没有调用工具，直接生成答案

1. 确认 Agent 节点已启用相应工具。
2. 在系统提示词中明确要求“先读取项目上下文，不得编造项目数据”。
3. 检查模型是否支持 Function Calling。
4. 在运行日志中确认 Agent 的工具调用过程。

### 工具列表与后端不一致

后端接口变更后，重新从 OpenAPI URL 导入 Schema，并检查 operationId 是否稳定。若删除或重命名工具，还需要回到 Agent 节点重新选择工具。

## 七、安全约定

- `AGENT_TOOL_API_KEY` 只保存在服务器环境变量和 Dify 鉴权配置中。
- 不要把密钥写入 OpenAPI、DSL、提示词、截图或仓库。
- 调试写操作时始终先预览，再确认执行。
- 发布应用后生成的 Dify App API Key 也属于独立密钥，应只保存在 FacadeGPT 服务端环境变量中。

