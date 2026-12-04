# ComfyUI EX API

[简体中文](README.zh-CN.md) · [Releases](https://github.com/xzcode/comfyui-ex-api/releases)

Lightweight custom nodes for calling your own OpenAI-compatible image API directly from ComfyUI. No separate service, Comfy Credits, GPU for API inference, or ComfyUI fork is required.

## Install

In the ComfyUI Python environment:

```sh
cd ComfyUI/custom_nodes
git clone https://github.com/xzcode/comfyui-ex-api.git
cd comfyui-ex-api
python -m pip install -r requirements.txt
```

The repository is public; no GitHub authentication is needed to clone it. Use the actual ComfyUI interpreter (including its virtual environment or embedded Python). Configure the API before starting/restarting ComfyUI.

Option A: set `EX_OPENAI_API_KEY` and optionally `EX_OPENAI_BASE_URL` in the ComfyUI process environment. The standard `OPENAI_API_KEY` and `OPENAI_BASE_URL` are fallbacks.

Option B: copy `config.example.json` to `config.local.json`, fill in your credentials, and restrict access to the file. It is intentionally ignored by Git. EX-specific environment variables take precedence over the local file; standard OpenAI variables are the final fallback. The base URL must include any required version prefix (normally /v1). Only use a provider endpoint you trust: your API key, prompts and reference images are sent there. Never commit keys, paste keys into workflows, or use an untrusted proxy. The local file is plaintext, not encrypted.

## Nodes

- **EX OpenAI Image Generate**: text to image.
- **EX OpenAI Image Edit**: image edit, optional reference batches (up to 16 total), optional mask on the first image. A white mask region indicates the area to edit.
- Both accept a free-form model name and size, quality, optional complexity/background, and raster output format. GPT Image 2.6 Sunburst is the default; use `gpt-image-2.6-flare` for Flare. Actual options and access depend on the provider/model.
- Connect IMAGE to Preview Image or Save Image. For alpha preservation, use the alpha MASK output with ComfyUI's Join Image with Alpha node before saving a PNG. MASK is inverted alpha (1 = transparent).
- usage_json is the provider-reported usage JSON, or null if absent. This is not a price calculator.
- run_nonce is a cache-busting control, not a model seed. Change it (or select increment/randomize after generation) to request a new image. Unchanged inputs may reuse ComfyUI's cache. Each real request is billable; no automatic retry is performed.

The nodes return a decoded image tensor, not the original encoded file. Downstream nodes determine how it is saved. v0.1 handles single raster output per request; SVG/GIF, asynchronous Batch API, and additional providers are future extensions. Compatible gateways must support the Images API and base64 raster responses.

## Example

Import an API-format example using your own ComfyUI API client, or create a node from EX API/OpenAI and connect its IMAGE output to Save Image. See `examples/generate.api.json`. Executing it consumes your provider's API balance.

## Offline tests

```sh
python -m unittest discover -s tests -v
```

Tests use fake API responses; they do not require a key or make paid requests. Live API and ComfyUI integration still need verification in a real installation.

## Global account manager (preview)

Run `python ex_auth.py add-api --account my-api` to store a named API account. Select the alias in the optional `api_account` input. The existing default account still reads config.local.json and environment variables. Account secrets are not stored in workflows.

Official Sign in with ChatGPT (local installation preview): `python ex_auth.py login --account default`, approve in the browser once, then `python ex_auth.py models --account default`. `status` and `logout` manage saved accounts. Use the same OS user and Python environment as ComfyUI. Credentials are stored under `~/.config/comfyui-ex-api/`, with owner-only Unix permissions (plaintext at rest), persisted host/client identity, and serialized refresh. This is not a Codex token or cookie import. OAuth inference is limited to supported public Responses API capabilities; images still require API keys. Account eligibility and live OAuth remain unverified. Manage plan/credit access at https://chatgpt.com/settings/usage. The EX API sidebar also provides local account management, model discovery and quality workflow setup.

## Text, vision and decision nodes (preview)

EX OpenAI Chat, EX OpenAI Vision, EX AI Structured Output, EX AI Decision (Yes/No), (Score), (Choice), (Pick Image) and EX AI Image Quality Check support explicit `ChatGPT OAuth` or `API Key` authentication. Use a model listed by the account that supports the requested inputs and structured outputs. Default model is an example, not a guarantee of access. OAuth requests go only to the public OpenAI Responses API, with store=false and stream=true. No automatic fallback to paid API. Review app-specific plan and credit settings at https://chatgpt.com/settings/usage; disable credit use after plan limits if you require subscription-only billing.

Quality Check expects one candidate IMAGE per execution, optional reference IMAGE batch, original prompt, review rules and passing score. It returns BOOLEAN passed, INT score, STRING repair_prompt, STRING issues_json and IMAGE. A refusal, malformed response, quota limit, or incomplete stream stops execution rather than returning false. Scores are model judgments, not calibrated probabilities. See docs/quality-workflow.md for wiring. Use a lazy switch and ensure failed images never reach formal output. Actual OAuth/model/structured-output compatibility and full graph behavior still require real ComfyUI testing.

## 0.2.0 preview: local account panel and batch production

After updating dependencies and restarting, open the **EX API** sidebar. Select an account alias, sign in once, fetch models and select a vision-capable model. Apply it to selected EX text/review nodes, or generate a bounded quality workflow from the sidebar. Loading the API graph depends on frontend support; download its JSON if unavailable. No separate backend is deployed. Keep ComfyUI bound to loopback: anyone with access to the existing ComfyUI execution API could submit paid nodes. Do not expose it to an untrusted network or run untrusted workflows.

The quality workflow supports 0–10 retries, default 2, edit or regeneration, and native lazy If/Else Switch. All successful early candidates bypass the remaining paid branches. Output is sorted into approved and rejected. Use the latest ComfyUI with ComfySwitchNode; older versions are unsupported for this graph. Output is RGB. The account panel, graph import and real provider calls still require local acceptance testing.

See [batch guide](docs/batch.md) for CSV/JSON, dry-run, local journal and safe resume. No mid-graph recovery and no automatic retries of uncertain paid jobs. Review subscription credit permissions in ChatGPT settings. See [changelog](CHANGELOG.md).
