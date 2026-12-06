# OpenCode agent part for the shared launcher core (launcher/core.sh). It
# mirrors agent/profile.json and agent/policies/default.json;
# tests/test_alignment.py compares them. See docs/launcher-contract.md in
# hull-core.
# The core sources this file: it reads the AGENT_* data and hook outputs and
# defines the core state the hooks read.
# shellcheck shell=bash disable=SC2034,SC2154
AGENT_NAME=hull-slate
AGENT_DISPLAY_NAME=OpenCode
AGENT_WRAPPER=hull-slate.sh
AGENT_ENV_PREFIX=HULL_SLATE
AGENT_LABEL_NAMESPACE=io.hull-slate
AGENT_IMAGE=localhost/hull-slate
AGENT_PROXY_IMAGE=localhost/hull-slate-egress
AGENT_HOME=/hull-home
AGENT_COMMAND=opencode
AGENT_EXEC=/usr/local/bin/opencode
AGENT_CONFIG_DIR_ENV=HULL_SLATE_CONFIG_DIR
AGENT_CONFIG_HOME=.config/opencode
AGENT_SHARED_DIRS=(.local/share/opencode .cache/opencode .local/state/opencode)
AGENT_PRIVATE_SHARED_DIRS=1
AGENT_APPROVAL_BYPASS_ENV=HULL_SLATE_YOLO
# OpenTUI extracts and loads its native renderer from /tmp (contract U7).
AGENT_EXEC_TMP=1
AGENT_INSTALL_FILES=()
AGENT_CREDENTIALS=(opencode=)
AGENT_POLICY_HOSTS=("opencode=ai-gateway.helicone.ai ai-gateway.vercel.sh api.302.ai api.anthropic.com api.cerebras.ai api.cohere.com api.deepinfra.com api.deepseek.com api.fireworks.ai api.groq.com api.llmgateway.io api.minimax.io api.mistral.ai api.moonshot.ai api.openai-compat.model-serving.eu01.onstackit.cloud api.openai.com api.scaleway.ai api.together.xyz api.tokenfactory.nebius.com api.venice.ai api.x.ai api.z.ai generativelanguage.googleapis.com inference.baseten.co inference.us-west.modal.direct integrate.api.nvidia.com oai.endpoints.kepler.ai.cloud.ovh.net ollama.com opencode.ai openrouter.ai router.huggingface.co zenmux.ai")
# OpenCode state lives at fixed XDG bases below the home; host values never
# relocate it, and the forwarding list cannot replace them.
AGENT_SESSION_ENV=(XDG_CONFIG_HOME=/hull-home/.config XDG_DATA_HOME=/hull-home/.local/share
    XDG_CACHE_HOME=/hull-home/.cache XDG_STATE_HOME=/hull-home/.local/state)
# Optional traffic stays off in offline, mirror and provider sessions. The core sets
# these after toolchain and forwarded variables and reserves them in those modes.
AGENT_RESTRICTED_ENV=(OPENCODE_DISABLE_AUTOUPDATE=1 OPENCODE_DISABLE_MODELS_FETCH=1)
AGENT_PROVIDER_ENV=()
AGENT_UNSET_ENV=()
AGENT_RESERVED_ENV=(XDG_CONFIG_HOME XDG_DATA_HOME XDG_CACHE_HOME XDG_STATE_HOME)

# The physical opted-in integration directories, set by agent_validate.
opencode_agents_dir=''
opencode_system_config=''

# The variables one HULL_SLATE_PROVIDER value forwards (the provider
# metadata of the pinned OpenCode release; see docs/providers.md).
# Pass mode as $2; OPENAI_BASE_URL is only forwarded in unrestricted mode.
opencode_provider_names() {
    local provider=$1 mode=${2:-unrestricted}
    case "$provider" in
        anthropic) printf '%s\n' ANTHROPIC_API_KEY ;;
        openai)
            printf '%s\n' OPENAI_API_KEY
            [[ "$mode" != unrestricted ]] || printf '%s\n' OPENAI_BASE_URL
            ;;
        google) printf '%s\n' GOOGLE_API_KEY GOOGLE_GENERATIVE_AI_API_KEY GEMINI_API_KEY ;;
        xai) printf '%s\n' XAI_API_KEY ;;
        deepseek) printf '%s\n' DEEPSEEK_API_KEY ;;
        mistral) printf '%s\n' MISTRAL_API_KEY ;;
        cohere) printf '%s\n' COHERE_API_KEY ;;
        opencode) printf '%s\n' OPENCODE_API_KEY ;;
        openrouter) printf '%s\n' OPENROUTER_API_KEY ;;
        vercel) printf '%s\n' AI_GATEWAY_API_KEY ;;
        helicone) printf '%s\n' HELICONE_API_KEY ;;
        huggingface) printf '%s\n' HF_TOKEN ;;
        llmgateway) printf '%s\n' LLMGATEWAY_API_KEY ;;
        zenmux) printf '%s\n' ZENMUX_API_KEY ;;
        groq) printf '%s\n' GROQ_API_KEY ;;
        cerebras) printf '%s\n' CEREBRAS_API_KEY ;;
        fireworks) printf '%s\n' FIREWORKS_API_KEY ;;
        together) printf '%s\n' TOGETHER_API_KEY ;;
        deepinfra) printf '%s\n' DEEPINFRA_API_KEY ;;
        nvidia) printf '%s\n' NVIDIA_API_KEY ;;
        baseten) printf '%s\n' BASETEN_API_KEY ;;
        nebius) printf '%s\n' NEBIUS_API_KEY ;;
        modal) printf '%s\n' MODAL_PROXY_TOKEN ;;
        venice) printf '%s\n' VENICE_API_KEY ;;
        ollama-cloud) printf '%s\n' OLLAMA_API_KEY ;;
        moonshot) printf '%s\n' MOONSHOT_API_KEY ;;
        minimax) printf '%s\n' MINIMAX_API_KEY ;;
        zai) printf '%s\n' ZHIPU_API_KEY ;;
        scaleway) printf '%s\n' SCALEWAY_API_KEY ;;
        ovhcloud) printf '%s\n' OVHCLOUD_API_KEY ;;
        stackit) printf '%s\n' STACKIT_API_KEY ;;
        amazon-bedrock) printf '%s\n' AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN AWS_REGION \
            AWS_BEARER_TOKEN_BEDROCK ;;
        azure) printf '%s\n' AZURE_RESOURCE_NAME AZURE_API_KEY ;;
        none) ;;
        *) return 1 ;;
    esac
}

opencode_opt_in() {
    local variable=$1 path=$2 resolved
    [[ "${!variable:-}" == 1 ]] || return 0
    resolved=$(cd -- "$path" 2>/dev/null && pwd -P) && [[ "$path" == /* && -d "$resolved" ]] \
        || { printf '%s: %s=1 but the directory does not exist: %s\n' "$AGENT_NAME" "$variable" "$path" >&2; return 1; }
    printf '%s' "$resolved"
}

# Runs before any engine query or state operation.
agent_validate() {
    local mode=$1 yolo=${HULL_SLATE_YOLO:-}
    if [[ -n "${HULL_SLATE_PROVIDER+x}" ]]; then
        opencode_provider_names "$HULL_SLATE_PROVIDER" "$mode" >/dev/null || {
            printf '%s: HULL_SLATE_PROVIDER must be one of: anthropic, openai, google, xai, deepseek, mistral, cohere, opencode, openrouter, vercel, helicone, huggingface, llmgateway, zenmux, groq, cerebras, fireworks, together, deepinfra, nvidia, baseten, nebius, modal, venice, ollama-cloud, moonshot, minimax, zai, scaleway, ovhcloud, stackit, amazon-bedrock, azure, none\n' \
                "$AGENT_NAME" >&2
            return 1
        }
    fi
    opencode_agents_dir=$(opencode_opt_in HULL_SLATE_AGENTS_DIR "${HOME:-}/.agents") || return 1
    opencode_system_config=$(opencode_opt_in HULL_SLATE_SYSTEM_CONFIG /etc/opencode) || return 1
    case "${yolo,,}" in
        1|true|yes)
            if ((! shell_mode)) && [[ -n "${OPENCODE_CONFIG_CONTENT:-}" ]]; then
                printf '%s: HULL_SLATE_YOLO cannot be combined with OPENCODE_CONFIG_CONTENT; unset one of them\n' \
                    "$AGENT_NAME" >&2
                return 1
            fi
            ;;
    esac
}

# The opted-in integrations, read-only from their physical directories.
agent_mounts() {
    local home=$2
    [[ -z "$opencode_agents_dir" ]] || agent_mount_specs+=("ro:$opencode_agents_dir:$home/.agents")
    [[ -z "$opencode_system_config" ]] || agent_mount_specs+=("ro:$opencode_system_config:/etc/opencode")
}

# OpenCode's native variables, forwarded by name when set; in provider and
# unrestricted modes also the selected HULL_SLATE_PROVIDER variable set; in
# unrestricted mode also the forwarded optional-traffic switches.
agent_environment() {
    local mode=$1 name
    agent_env=(OPENCODE_CONFIG OPENCODE_CONFIG_DIR OPENCODE_CONFIG_CONTENT OPENCODE_CLI_CONFIG_CONTENT
        OPENCODE_SERVER_PASSWORD)
    if [[ "$mode" == unrestricted ]]; then
        agent_env+=(OPENCODE_DISABLE_AUTOUPDATE OPENCODE_DISABLE_MODELS_FETCH OPENCODE_DISABLE_FREE_MODELS)
    fi
    if [[ "$mode" == provider || "$mode" == unrestricted ]] && [[ -n "${HULL_SLATE_PROVIDER:-}" ]]; then
        while IFS= read -r name; do
            agent_env+=("$name")
        done < <(opencode_provider_names "$HULL_SLATE_PROVIDER" "$mode")
    fi
}

# Run server-backed OpenCode invocations with a private in-process server so
# concurrent containers never race on shared service.json files or leave
# detached daemons behind. Omit --standalone when the caller selects --standalone
# or --server, or invokes a subcommand that rejects it.
agent_command_args() {
    local token first='' second='' skip_next=0
    for token in "${args[@]}"; do
        if ((skip_next)); then
            skip_next=0
            continue
        fi
        case "$token" in
            --) break ;;
            --standalone|--server|--server=*) return 0 ;;
            --log-level|--completions|--prompt|--session|-s) skip_next=1 ;;
            --*=*|-*) ;;
            *)
                if [[ -z "$first" ]]; then
                    first=$token
                elif [[ -z "$second" ]]; then
                    second=$token
                fi
                ;;
        esac
    done
    case "$first" in
        upgrade|update|uninstall|acp|service|pair|serve|machine) return 0 ;;
        debug)
            case "$second" in
                agents|config) ;;
                *) return 0 ;;
            esac
            ;;
        mcp)
            case "$second" in
                list|auth|logout) ;;
                *) return 0 ;;
            esac
            ;;
        plugin)
            case "$second" in
                list|check|update) ;;
                *) return 0 ;;
            esac
            ;;
    esac
    agent_mode_args=(--standalone)
}

# HULL_SLATE_YOLO: allow every user OpenCode permission request; the core
# skips it in shell mode and the qualification probe.
agent_approval_bypass() {
    agent_bypass_env=('OPENCODE_CONFIG_CONTENT={"permissions":[{"action":"*","resource":"*","effect":"allow"}]}')
}

agent_help() {
    printf '  HULL_SLATE_YOLO auto-approve every OpenCode permission request,\n'
    printf '                          including configured ask/deny rules: 1, true or yes\n'
    printf '                          (case-insensitive; default: disabled; never applied in\n'
    printf '                          shell mode; refused with a host OPENCODE_CONFIG_CONTENT)\n'
    printf '  HULL_SLATE_PROVIDER forward one provider'"'"'s API-key variables by name in\n'
    printf '                          provider and unrestricted sessions: anthropic, openai,\n'
    printf '                          google, xai, deepseek, mistral, cohere, opencode,\n'
    printf '                          openrouter, vercel, helicone, huggingface, llmgateway,\n'
    printf '                          zenmux, groq, cerebras, fireworks, together, deepinfra,\n'
    printf '                          nvidia, baseten, nebius, modal, venice, ollama-cloud,\n'
    printf '                          moonshot, minimax, zai, scaleway, ovhcloud, stackit,\n'
    printf '                          amazon-bedrock, azure or none (default; OPENAI_BASE_URL\n'
    printf '                          is forwarded only in unrestricted mode; offline and\n'
    printf '                          mirror modes forward no provider variable)\n'
    printf '  HULL_SLATE_AGENTS_DIR exactly 1 mounts ~/.agents read-only\n'
    printf '                          (default: not mounted)\n'
    printf '  HULL_SLATE_SYSTEM_CONFIG exactly 1 mounts /etc/opencode read-only\n'
    printf '                          (default: not mounted)\n'
    printf '\nProvider authentication: the unified opencode profile covers 32 fixed-host\n'
    printf 'HTTPS providers compatible with hull-slate (see docs/providers.md). Store keys\n'
    printf 'with `hull-slate auth login`, list variables in HULL_SLATE_ENV_VARS, or select\n'
    printf 'one variable set with HULL_SLATE_PROVIDER.\n'
    printf '\nOPENCODE_CONFIG, OPENCODE_CONFIG_DIR, OPENCODE_CONFIG_CONTENT,\n'
    printf 'OPENCODE_CLI_CONFIG_CONTENT and OPENCODE_SERVER_PASSWORD are forwarded by name\n'
    printf 'when set. Unrestricted sessions also forward OPENCODE_DISABLE_AUTOUPDATE,\n'
    printf 'OPENCODE_DISABLE_MODELS_FETCH and OPENCODE_DISABLE_FREE_MODELS. Offline, mirror\n'
    printf 'and provider sessions set OPENCODE_DISABLE_AUTOUPDATE and\n'
    printf 'OPENCODE_DISABLE_MODELS_FETCH to 1; forwarded variables and settings cannot\n'
    printf 'override them. Server-backed invocations receive --standalone automatically.\n'
}
