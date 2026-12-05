## OpenCode session notes

OpenCode can use `~/.agents` and `/etc/opencode` as optional read-only
integrations. Set `OPENCODE_CONTAINER_AGENTS_DIR=1` or
`OPENCODE_CONTAINER_SYSTEM_CONFIG=1` to enable the corresponding mount.
With a desktop Podman Machine, the guest supplies these paths. A missing
opted-in directory stops the launch.

Unrestricted sessions can forward credentials for one provider selected with
`OPENCODE_CONTAINER_PROVIDER`. The default is `none`. Listed variables with
values in the launch environment are forwarded.

| Provider | Variables |
| --- | --- |
| `anthropic` | `ANTHROPIC_API_KEY` |
| `openai` | `OPENAI_API_KEY`, `OPENAI_BASE_URL` |
| `google` | `GOOGLE_API_KEY`, `GOOGLE_GENERATIVE_AI_API_KEY`, `GEMINI_API_KEY` |
| `openrouter` | `OPENROUTER_API_KEY` |
| `amazon-bedrock` | `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN`, `AWS_REGION`, `AWS_BEARER_TOKEN_BEDROCK` |
| `azure` | `AZURE_RESOURCE_NAME`, `AZURE_API_KEY` |
| `opencode` | `OPENCODE_API_KEY` (OpenCode Zen) |

For a managed restricted session, choose `opencode-zen` in setup to use
OpenCode Zen's protected destinations. Credentials saved by
`opencode auth login` live in the selected OpenCode data directory.

Plugin downloads need unrestricted networking. If OpenCode hangs at startup
in a restricted session, check for `plugin` entries in `opencode.json` or a
`package.json` in the configuration directory. The session diagnostics can
show whether `registry.npmjs.org:443` was denied. To keep the plugin setup and
installed packages in their own state, launch with:

```bash
OPENCODE_CONTAINER_NETWORK=unrestricted \
OPENCODE_CONTAINER_STATE_DIR="$HOME/.local/state/opencode-container-plugins" \
  opencode-container
```

Authenticate separately in each isolated state. Plugins run with OpenCode's
authority and unrestricted networking.
