# Supported OpenCode Providers

`hull-slate` ships a single protected provider profile named **`opencode`** (`agent/policies/default.json`, revision `opencode-2026-12-06-v2`). In `provider` mode, the session CONNECT proxy allows outbound TLS (SNI-verified HTTPS on port `443`) **only** to the 32 fixed provider hosts listed below, while keeping optional background traffic (`OPENCODE_DISABLE_AUTOUPDATE=1`, `OPENCODE_DISABLE_MODELS_FETCH=1`) disabled.

> **Security trade-off:** The unified `opencode` profile trades single-vendor egress isolation for multi-provider flexibility across OpenCode's catalog. If you want a session restricted to a single provider host, supply a narrower custom policy via `HULL_SLATE_NETWORK_POLICY`.

## Supported providers (32 enabled hosts)

All 32 hosts are verified fixed HTTPS (`:443`) inference endpoints from the [OpenCode Providers directory](https://opencode.ai/v1/docs/providers) and the provider metadata (`models.opencode.ai/api.json`) read for OpenCode `2.6.5`.

| Provider | OpenCode ID | Enabled host (`:443`) | Credential variable | `HULL_SLATE_PROVIDER` value |
| --- | --- | --- | --- | --- |
| 302.AI | `302ai` | `api.302.ai` | `opencode auth login` *(non-POSIX env name)* | — |
| Anthropic | `anthropic` | `api.anthropic.com` | `ANTHROPIC_API_KEY` | `anthropic` |
| Baseten | `baseten` | `inference.baseten.co` | `BASETEN_API_KEY` | `baseten` |
| Cerebras | `cerebras` | `api.cerebras.ai` | `CEREBRAS_API_KEY` | `cerebras` |
| Cohere | `cohere` | `api.cohere.com` | `COHERE_API_KEY` | `cohere` |
| Deep Infra | `deepinfra` | `api.deepinfra.com` | `DEEPINFRA_API_KEY` | `deepinfra` |
| DeepSeek | `deepseek` | `api.deepseek.com` | `DEEPSEEK_API_KEY` | `deepseek` |
| Fireworks AI | `fireworks-ai` | `api.fireworks.ai` | `FIREWORKS_API_KEY` | `fireworks` |
| Google Gemini API | `google` | `generativelanguage.googleapis.com` | `GOOGLE_API_KEY`, `GOOGLE_GENERATIVE_AI_API_KEY`, `GEMINI_API_KEY` | `google` |
| Groq | `groq` | `api.groq.com` | `GROQ_API_KEY` | `groq` |
| Helicone | `helicone` | `ai-gateway.helicone.ai` | `HELICONE_API_KEY` | `helicone` |
| Hugging Face | `huggingface` | `router.huggingface.co` | `HF_TOKEN` | `huggingface` |
| LLM Gateway | `llmgateway` | `api.llmgateway.io` | `LLMGATEWAY_API_KEY` | `llmgateway` |
| MiniMax | `minimax` | `api.minimax.io` | `MINIMAX_API_KEY` | `minimax` |
| Mistral | `mistral` | `api.mistral.ai` | `MISTRAL_API_KEY` | `mistral` |
| Modal | `modal` | `inference.us-west.modal.direct` | `MODAL_PROXY_TOKEN` | `modal` |
| Moonshot AI | `moonshotai` | `api.moonshot.ai` | `MOONSHOT_API_KEY` | `moonshot` |
| Nebius Token Factory | `nebius` | `api.tokenfactory.nebius.com` | `NEBIUS_API_KEY` | `nebius` |
| NVIDIA | `nvidia` | `integrate.api.nvidia.com` | `NVIDIA_API_KEY` | `nvidia` |
| Ollama Cloud | `ollama-cloud` | `ollama.com` | `OLLAMA_API_KEY` | `ollama-cloud` |
| OpenAI | `openai` | `api.openai.com` | `OPENAI_API_KEY` *(+ `OPENAI_BASE_URL` in `unrestricted` only)* | `openai` |
| OpenCode Models / Go | `opencode` | `opencode.ai` | `OPENCODE_API_KEY` | `opencode` |
| OpenRouter | `openrouter` | `openrouter.ai` | `OPENROUTER_API_KEY` | `openrouter` |
| OVHcloud AI Endpoints | `ovhcloud` | `oai.endpoints.kepler.ai.cloud.ovh.net` | `OVHCLOUD_API_KEY` | `ovhcloud` |
| Scaleway | `scaleway` | `api.scaleway.ai` | `SCALEWAY_API_KEY` | `scaleway` |
| STACKIT | `stackit` | `api.openai-compat.model-serving.eu01.onstackit.cloud` | `STACKIT_API_KEY` | `stackit` |
| Together AI | `togetherai` | `api.together.xyz` | `TOGETHER_API_KEY` | `together` |
| Venice AI | `venice` | `api.venice.ai` | `VENICE_API_KEY` | `venice` |
| Vercel AI Gateway | `vercel` | `ai-gateway.vercel.sh` | `AI_GATEWAY_API_KEY` | `vercel` |
| xAI | `xai` | `api.x.ai` | `XAI_API_KEY` | `xai` |
| Z.AI | `zai` | `api.z.ai` | `ZHIPU_API_KEY` | `zai` |
| ZenMux | `zenmux` | `zenmux.ai` | `ZENMUX_API_KEY` | `zenmux` |

## Authentication methods

Because the `opencode` profile declares no fixed `credential_env`, no provider API key is reserved or blocked by another profile. You can authenticate in any of three ways:

1. **Interactive credential storage (recommended for multi-provider use):**
   Run `hull-slate auth login` (or `opencode auth login` inside a session) to store API keys in `~/.local/share/opencode/auth.json`. Works for all 32 providers without exporting host environment variables.
2. **Explicit environment variable forwarding (`HULL_SLATE_ENV_VARS`):**
   Forward one or more host variables by name (space-separated), e.g.:
   ```bash
   HULL_SLATE_ENV_VARS="ANTHROPIC_API_KEY OPENAI_API_KEY GROQ_API_KEY" hull-slate
   ```
   On Windows (`hull-slate.ps1`), `HULL_SLATE_ENV_VARS` is required for both native OpenCode variables and provider API keys.
3. **Single-provider shorthand (`HULL_SLATE_PROVIDER`):**
   Set `HULL_SLATE_PROVIDER=<name>` in `provider` or `unrestricted` mode to forward that provider's variable set by name. `offline` and `mirror` modes never forward provider variables, and `OPENAI_BASE_URL` is forwarded only in `unrestricted` mode.

## Excluded providers and how to use them

Providers from the OpenCode directory that are **not** included in the base `opencode` profile fall into four categories:

- **Dynamic-host cloud providers** (wildcards are forbidden by the egress policy contract):
  - **Amazon Bedrock** (`bedrock-runtime.<region>.amazonaws.com`; `HULL_SLATE_PROVIDER=amazon-bedrock` forwards `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN`, `AWS_REGION`, `AWS_BEARER_TOKEN_BEDROCK` in `unrestricted` or custom-policy sessions)
  - **Azure OpenAI / Cognitive Services** (`<resource>.openai.azure.com`, `<resource>.cognitiveservices.azure.com`; `HULL_SLATE_PROVIDER=azure` forwards `AZURE_RESOURCE_NAME`, `AZURE_API_KEY`)
  - **Google Vertex AI**, **Cloudflare AI Gateway / Workers AI**, **SAP AI Core**, **Snowflake Cortex**, **DigitalOcean**, **Poolside**
- **Browser-callback or account OAuth providers**:
  - **GitHub Copilot**, **GitLab Duo**, **xAI SuperGrok** (no host callback port is published into the sandbox)
- **Local / on-premises inference servers** (the egress proxy requires HTTPS with TLS SNI and blocks loopback/private addresses):
  - **Ollama** (local), **LM Studio**, **llama.cpp**, **Atomic Chat**, **NVIDIA NIM on-prem**
  - Controlled local inference support is planned as a separate follow-up change.
- **Additional niche fixed-host Directory providers** omitted to stay within the 32-host `agent/profile.json` cap:
  - **Cortecs** (`api.cortecs.ai`), **Eden AI** (`api.edenai.run`, `api.eu.edenai.run`), **FrogBot** (`app.frogbot.ai`), **GMI Cloud** (`api.gmi-serving.com`), **IO.NET** (`api.intelligence.io.solutions`), **SCX.ai** (`api.scx.ai`)

To reach an unlisted fixed-host HTTPS endpoint in `provider` mode, create an operator-owned policy JSON file and pass it via `HULL_SLATE_NETWORK_POLICY` and `HULL_SLATE_NETWORK_PROFILE` (see [docs/network-contract.md](network-contract.md)).
