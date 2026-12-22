# Godot AI

Connect AI assistants to a live Godot editor via the [Model Context Protocol](https://modelcontextprotocol.io/introduction) (MCP).

Godot AI bridges Claude Code, Codex, Antigravity, DeepSeek Harness, and other MCP clients with your editor — inspect scenes, create nodes, modify properties, run tests, search project files, and more, all from a prompt.

## Quick Start

Already installed? Click **Update** in the Godot AI dock.
See the [v3 migration guide](https://github.com/EternalNooblet/godot-ai/blob/main/docs/v4-migration.md)
if you are moving from v3.

1. Install Godot AI from the **Asset Store** tab.
2. Enable **Project → Project Settings → Plugins → Godot AI**.
3. Open **Godot AI → Clients & Tools** and choose your app. Click
   **Configure** or follow its manual setup instructions. Local clients launch
   `godot-ai attach` over stdio and need no token.

## Networking and security

The MCP HTTP server (default `8642`) and editor WebSocket (default `9500`)
listen on all interfaces by default with no authentication or allowlist. Local
clients are configured automatically; remote HTTP clients can use
`http://<host>:8642/mcp` directly or discover servers through mDNS
`_godot-ai._tcp.local.` (best effort). The optional `godot_ai/server_host`
Editor Setting connects the editor to a remote server instead of spawning a
local one.

Any network peer that can reach these ports can edit project files and run
code in the editor with your account’s permissions. Use a trusted network or
firewall the ports on shared networks.

## Requirements

- Godot 4.7+ within the 4.x line
- [uv](https://docs.astral.sh/uv/) (used to install the Python server)
  <details>
  <summary>Install uv</summary>

  **macOS / Linux:**
  ```bash
  curl -LsSf https://astral.sh/uv/install.sh | sh
  ```

  **Windows (PowerShell):**
  ```powershell
  powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
  ```

  **Homebrew (macOS / Linux):**
  ```bash
  brew install uv
  ```

  **pipx:**
  ```bash
  pipx install uv
  ```

  See the [uv install docs](https://docs.astral.sh/uv/getting-started/installation/) for more options.

  </details>
- An MCP client ([Claude Code](https://docs.anthropic.com/en/docs/claude-code) | [Codex](https://openai.com/index/codex/) | [Antigravity](https://www.antigravity.dev/))

## Documentation

Full documentation, contributing guide, and source code: [github.com/EternalNooblet/godot-ai](https://github.com/EternalNooblet/godot-ai)

## License

[MIT](LICENSE)
