# ComfyUI EX API

[English](README.md) · [版本发布](https://github.com/xzcode/comfyui-ex-api/releases)

轻量级 ComfyUI 自定义节点，直接使用自己的 OpenAI 或兼容接口 API Key。无需独立后端、数据库、Fork ComfyUI 或购买 Comfy Credits。API 推理不需要本地 GPU。

## 安装

在 ComfyUI 的 Python 环境中执行：

```bash
cd ComfyUI/custom_nodes
git clone https://github.com/xzcode/comfyui-ex-api.git
cd comfyui-ex-api
python -m pip install -r requirements.txt
```

仓库已公开，可直接克隆，无需 GitHub 认证。依赖须安装到 ComfyUI 实际使用的 Python 环境。

任选一种配置方式：

- 设置进程环境变量 EX_OPENAI_API_KEY、EX_OPENAI_BASE_URL（可选）。
- 复制 config.example.json 为 config.local.json 并填写自己的配置。

EX 专用环境变量优先，其次为本地配置文件，最后使用 OPENAI_API_KEY / OPENAI_BASE_URL。默认地址为 https://api.openai.com/v1。仅使用可信地址；密钥、提示词和参考图片会发送到该地址。本地配置是明文文件，请限制访问权限，切勿提交到 Git 或分享密钥。

重启 ComfyUI，在 EX API/OpenAI 分类中搜索节点。

## 功能

- EX OpenAI Image Generate：文生图。
- EX OpenAI Image Edit：图生图、多参考图（每次最多 16 张）、可选局部编辑 MASK（白色表示需要编辑）。
- 模型名称及尺寸可填写；支持质量、复杂度、背景、PNG/WebP/JPEG。具体参数和模型权限以提供商为准。默认模型为 gpt-image-2.6-sunburst，也可填写 gpt-image-2.6-flare。
- IMAGE 输出连接预览或保存节点；透明背景的 MASK 输出可连接 Join Image with Alpha 后保存 PNG。MASK 为反相 alpha，1 表示透明。
- usage_json 返回接口报告的用量，不等同于费用统计。
- run_nonce 用于控制缓存，不是模型随机种子。改变它或选择生成后递增/随机化，可重新调用 API。不变的输入可能命中缓存。真实请求会产生费用，不自动重试。

第一版每次请求生成一张位图；输出为 ComfyUI 图像张量，实际保存格式由下游节点决定。暂未实现 SVG/GIF、异步 Batch API 或其他厂商。兼容网关必须支持 Images API 及 base64 位图响应。

API 格式示例见 examples/generate.api.json，可由 ComfyUI API 客户端提交；直接执行会扣费。

离线测试：在同一 Python 环境运行 `python -m unittest discover -s tests -v`。测试不消耗 API 费用；真实 API 联调和 ComfyUI 实机验收仍待完成。

## 全局账户管理（预览）

在 ComfyUI 的 Python 环境中执行 `python ex_auth.py add-api --account my-api`，交互输入 API Key。生图节点的可选 api_account 参数填写该账户别名；default 仍兼容原有配置。`python ex_auth.py login --account default` 使用官方 ChatGPT OAuth 首次登录，`python ex_auth.py models --account default` 查询可用模型，status 查看账户，logout 退出。凭据保存在用户目录 ~/.config/comfyui-ex-api/（Unix 仅所有者可读写，明文存储），跨工作流和重启复用，按需自动刷新。也可以通过 EX API 侧栏管理本地账户、获取模型列表及生成质检工作流；实际登录及额度资格仍待验证。图片生成始终使用 API Key。套餐使用及额度设置：https://chatgpt.com/settings/usage 。

## 文本、视觉和判断节点（预览）

新增 Chat、Vision、Structured Output、Decision Yes/No、Score、Choice、Pick Image、Image Quality Check。每个节点独立选择 ChatGPT OAuth 或 API Key，以及本地账户别名、模型。OAuth 仅调用官方公开 Responses API；不自动降级到付费 API。请在 https://chatgpt.com/settings/usage 管理应用套餐及额外 Credits 权限，如果只允许套餐计费，请关闭套餐耗尽后使用 Credits 的设置。

质检节点每次审核一张候选图片，可连接参考图批次、原始提示词、自定义审核规则、及格分数。输出 BOOLEAN passed、INT score、STRING repair_prompt、STRING issues_json、IMAGE。接口失败、额度不足、模型拒绝或无效 JSON 会停止任务，不会作为不合格触发生图重试。评分不是经校准的概率。工作流接线说明见 docs/quality-workflow.md；真实 OAuth、结构化输出与完整 ComfyUI 工作流尚待验证。

## 0.2.0 预览版：全局账户侧栏及批量生产

更新依赖并重启后，点击 EX API 侧栏即可登录 ChatGPT、配置 API 账户、获取模型列表，并将选中的模型应用到画布选中的 EX 文本/质检节点。支持根据原始提示词、审核规则、及格分数、重做方式与重试次数生成质检工作流；可直接载入（取决于前端版本）或下载 API JSON。

工作流使用原生 ComfySwitchNode（If/Else Switch），须使用包含此节点的 ComfyUI 版本。通过后跳过剩余付费分支；最终保存至 approved 或 rejected。输出为 RGB；透明底需要另配流程。请仅在本机回环地址运行 ComfyUI：能访问其执行 API 的用户可以执行付费节点。不要对不可信网络开放，不要执行未经检查的工作流。

批量生产支持 CSV/JSON，见 [批量指南](docs/batch.md)；默认 dry run，添加 --execute 才实际提交。用相同命令恢复已有 journal，跳过完成任务；提交状态不明确时停止而不是重复扣费。暂不支持图内断点及并发生产。真实 OAuth、前端接线、ComfyUI 执行及模型能力仍须实机验收。版本说明见 CHANGELOG.md。
