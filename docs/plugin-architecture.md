# Plugin architecture

[Tools](TOOLS.md) · [Clients](client-configuration.md) · [Server lifecycle](#server-lifecycle) · [Updates](self-update.md) · [Verification](verification.md)

## Architecture Overview

The AI client launches `godot-ai attach` over stdio. The bridge talks to the
Python FastMCP server over open, unauthenticated HTTP (default port `8642`),
and the editor plugin connects to that server over a plain, unauthenticated
WebSocket (default port `9500`). Both listeners bind all interfaces by default.
The capability record holds only non-secret discovery metadata with fixed
placeholders; it is not a credential. Remote clients can also use the open HTTP
endpoint directly or discover servers through mDNS `_godot-ai._tcp.local.`
(best effort). See the [security model](#security-model).

## Dispatch

Queue WebSocket commands for `_process()`. Keep editor APIs on the main thread.
Use `call_deferred()` for scene mutations. Spread heavy reads across frames.
Resume deferred replies only for the requesting session and command.
Cancel pending work on disconnect. Game capture travels via the debugger
bridge to the helper in the running game. See [screenshots](testing.md#screenshots).

## Undo Contract

Use `EditorUndoRedoManager` for scene changes. Create missing dependencies
in the same undo action and resolve generated indices at undo time.
Instance scenes with `GEN_EDIT_STATE_INSTANCE`. Test the stored Variant and
exercise undo and redo. Mark file writes as non-undoable. A batch rollback
can leave files on disk.

## Server lifecycle

One episode serializes startup, adoption, recovery and replacement.
Discard stale worker completions. Only adopt a compatible backend after its
open status probe identifies it. See [port conflicts](port-conflicts.md)
for the user choices and [self-update](self-update.md) for migration.

The three authority values are deliberately separate:

- `TransportAuthority` contains the HTTP/WS ports, server instance ID, and
  public discovery metadata. It carries no secrets and permits communication,
  not process control.
- `OwnedProcessGrant` binds a PID to a process fingerprint. `_complete_launch()`
  records the launcher so Stop can end it before the backend publishes its
  discovery record. Once the backend is identified, the grant is replaced with
  the backend's. Stop and Restart recheck process identity before termination.
- `ReplacementAuthorization` is created only from an explicit Dock intent. It
  is short-lived, bound to one instance/version/port tuple, and spend-once.
  Re-probing must match that tuple before replacement proceeds.

Possessing transport metadata, seeing a branded status response, or occupying
the expected port never upgrades into kill authority. A foreign, changed, or
otherwise incompatible occupant leaves the lifecycle in `BLOCKED`.

An adopted backend remains external. Ordinary teardown drops the transport and
leaves it running. A plugin-launched backend is stopped only with its matching
owned-process grant, except when `keep_server_on_exit` is enabled or a live
attach lease requires continuity; in either case the plugin deliberately
detaches. Lease counts are finite and every HTTP route, including status and
leases, is open. During planned teardown the plugin disconnects its socket-loss
listener before closing the socket. This keeps the open status endpoint
available until the lifecycle checks for live leases.

On socket loss, probe before launching. A lost connection never authorizes
stopping a healthy backend. Repeated losses back off for 1, 2, 4, 8 and 16
seconds. A minute in `READY` resets the budget. Once exhausted, a read-only
watch can adopt a compatible server every minute without starting or stopping one.

The non-reload CLI backend exits on HTTP accept failure or three consecutive
failed listener probes after a successful one. A single slow poll under load
must leave a healthy server running. The probe disarms during shutdown.

## Plugin reload

`editor_reload_plugin` disables and re-enables the plugin in the same editor.
Wait for a distinct replacement session. Reserve the reload before scanning,
block nested ticks and stop dispatching new commands until teardown or a scan
timeout. Already deferred work can remain active. Reject `reload_plugin`
inside a batch before any commands run.

For earlier design notes see [startup and ownership](https://github.com/hi-godot/godot-ai/blob/91231285bbfdfd9a882288fdfa1b322f45352130/docs/server-lifecycle.md)
and [deferred response patterns](https://github.com/hi-godot/godot-ai/blob/91231285bbfdfd9a882288fdfa1b322f45352130/docs/plugin-architecture.md).
Check [verification](verification.md) before changing the lifecycle.

## Session And Readiness Model

Each `SessionRegistry` entry binds the exact WebSocket peer to an immutable
session snapshot and pending replies. Publish it on ACK. On disconnect remove
only that peer's entry and fail its pending calls.

`session_manage(op="list")` reports the project, versions, editor PID, scene,
play state, readiness, heartbeat and launch tier. Treat `session_id` as an
opaque key, including when two editors share a project. The launch tier alone
cannot establish process ownership.

### Readiness states

The editor reports `ready`, `importing`, `playing` or `no_scene`.
Write handlers call `await require_writable_async(runtime)`. The plugin
reports readiness at handshake, on changes and in every command envelope,
including deferred replies and errors. The gate probes a cached blocked
state once. Only `importing` gets a bounded wait (about eight seconds).
Keep the top-level `EDITOR_NOT_READY` code and put the concrete reason
in `data.sub_code`. Use `ErrorCodes.make_not_ready` and keep the Python and
GDScript vocabularies in sync. Allow stopping a playing project.

Selected structured MCP errors may also include optional `error.data.next_call`:
`tool`, `arguments` (pinned to the original editor `session_id`), and `reason`.
It suggests only existing read-only tools: `scene_get_hierarchy` for
`NODE_NOT_FOUND` while editing a node property, `node_get_properties` for
`PROPERTY_NOT_ON_CLASS` in node edits (not inline Resource validation), and
`editor_state` for live-confirmed importing/playing rejections. Suggestions
are advisory: the client must verify the scene and decide separately whether
any retry is safe. Nothing executes or retries automatically. Omit the field
without a known original session, on an inconclusive readiness probe, or
when a write outcome is uncertain; preserve the other error metadata.

`ScanSettleTracker` waits for `sources_changed` because `is_scanning()` may
clear before script classes register. An external scan can still briefly
appear ready before Godot installs the new root. See `FAIL_OPEN_MSEC` for
the fallback when the editor reports no activity.

## Security Model

Godot AI exposes an open, unauthenticated control surface on the network. Any
peer that can reach the HTTP MCP port (`8642` by default) or the editor
WebSocket port (`9500` by default) can read and write project files and run
code in the editor with your user account’s permissions. For example, creating
a custom `@tool` resource with `resource_manage(op="create")` can run its
`_init()` method in the editor even when the game is stopped. Use Godot AI
only on a trusted network, or firewall/VPN the two ports if that network is
shared.

Both listeners bind all interfaces by default and require no setup. The HTTP
MCP endpoint is reachable at `http://<host>:<port>/mcp`; the editor WebSocket
uses a plain WebSocket handshake. All authentication has been removed: there is
no bearer capability, token, challenge/proof, HMAC, or authenticated lease
check. The browser Origin, DNS-rebinding, and `--allow-host`/allow-host guards
are removed, so browser and remote peers are accepted directly. Status and
lease HTTP routes are open like the tool endpoint. The plugin still offers the
port picker and custom ports, and its optional remote `godot_ai/server_host`
setting connects to a remote server; the default local spawn is unchanged.

The per-port capability record remains only as non-secret discovery metadata
with fixed placeholder fields. It is not used for authentication. Servers also
advertise mDNS service `_godot-ai._tcp.local.` on a best-effort basis for remote
client discovery; direct URLs and `godot-ai attach` do not depend on mDNS.

Process ownership checks are still separate from network access: holding
metadata, seeing the open status response, or occupying port `8642` never gives
the plugin authority to stop or replace another process.

### Project paths: links and `user://`

Handler path checks are lexical, so `McpPathValidator` also refuses writes,
and reads that return file contents, through a symlink, junction or reparse
point inside `res://` (#1305). A scene save checks the scene's own path and
every external resource it references that the editor could write back,
because `EditorNode::_save_scene` also saves modified external resources
(#1320).

`user://` is not a sandbox against the project's own settings (#1317). By
default it resolves to `<OS data dir>/godot/app_userdata/<project name>`, but
with `application/config/use_custom_user_dir` on it resolves to
`<OS data dir>/<custom_user_dir_name>`. Godot keeps `/` in that name and
replaces only `..` and `:*?"<>|`, so a project can point `user://` at another
application's data folder without any link. `user://` paths are only checked
lexically for traversal. Reads that return file contents from `user://` (JSON
loaded by `resource_manage`) refuse links below `user://`, and are refused
outright while a custom user dir is set.

---

## Custom Tools (Third-Party Addons)

Other Godot addons can register their own MCP tools with the `custom_tools/`
registry. The design keeps every trust decision in the editor process and
every advertisement decision in the user's hands.

### Registering

```gdscript
var spec := McpCustomToolSpec.new()
spec.name = "gdunit_run"                       # ascii identifier, unique
spec.description = "Run the GdUnit4 suite"     # agent-facing, ≤600 chars
spec.params_schema = {"type": "object", ...}   # JSON Schema, ≤8 KB UTF-8
spec.script_path = "res://addons/my_addon/mcp_handler.gd"
spec.method = &"run_suite"                     # func(params: Dictionary, ctx: McpCallContext) -> Dictionary
spec.source_path = "res://addons/my_addon/plugin.cfg"
McpToolRegistry.get_instance().register(spec)  # or batch_register([...]) — atomic
```

Handlers are materialized lazily from `script_path` (hot-reload safe, #229);
`source_path` is a cooperative collision/ownership policy, NOT a security
boundary — same path replaces (hot reload), different path colliding on a
name is rejected. `spec.validate()` enforces the budgets at register time.

### The call context — stable surface

`McpCallContext` hands handlers `request_id`, `session_id`, `deadline_msec`,
`spec`, `is_expired()`, and `send_deferred(payload)` (for `deferred = true`
specs). Underscore-prefixed members are internal wiring — published
`class_name`s are permanent compat surface, so the addon-facing API is kept
deliberately narrow. Params arrive UNVALIDATED: `params_schema` is
advertised to agents, but the handler owns its own input validation.

### Exposure: custom_manage vs promoted

Every enabled tool is reachable through `custom_manage(op="list"/"invoke")`
and the `godot://custom-tools` resource ("active session only" — list and
invoke always resolve the same editor). A spec with `promoted = true` opts
into ALSO being registered as a first-class MCP tool named
`custom_<name>`, advertising the addon's `params_schema` verbatim so MCP
clients validate params natively. Promotion is capped server-side
(`MAX_PROMOTED_TOOLS` in `services/promoted_tools.py`) to protect the
repo's tool budget; overflow stays behind `custom_manage`, and the sync
follows every catalog change live via `tools/list_changed`.

### User control (dock)

The dock's Tools tab lists every registered custom tool with its source
addon and a per-tool checkbox. Toggles apply immediately: a disabled tool
is dropped from the catalog push (never advertised), rejected at dispatch
with `CUSTOM_TOOL_DISABLED` (covers stale client lists and
`batch_execute`), and its promotion is withdrawn. The choice persists
per-project via `EditorSettings` project metadata — deliberately not
machine-global, and not `project.godot` churn.

### Execution contract

`requires_writable` gates play/import on BOTH sides (plugin wrapper and
server handler). `deferred = true` tools must reply via
`ctx.send_deferred` within `timeout_ms` (500..120000 ms, honored by the
server-side future too); a handler that defers without declaring it is an
error, and deferred tools are rejected from `batch_execute` (their reply
would outlive the batch response). Only `undoable = true` tools may join
`batch_execute(undo=true)`. Before the editor releases a materialized handler
(editor exit, plugin disable, hot-update reload, or a custom tool being
unregistered or replaced), the dispatcher calls its `on_teardown()` if it
defines one, built-in and custom-tool handlers alike:
switch off anything the handler started outside the editor and drop its
signal connections there.
