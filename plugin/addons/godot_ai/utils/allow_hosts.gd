@tool
class_name McpAllowHosts
extends RefCounted

## Deprecated compatibility shim. Godot AI no longer gates remote access with
## `--allow-host`; the server exposes its HTTP and WebSocket endpoints on all
## interfaces without an allowlist. These methods stay inert so older callers
## and saved editor settings cannot block startup or show CIDR requirements.


static func normalize(_raw: String) -> String:
	return ""


static func token_is_valid(_token: String) -> bool:
	return false


static func invalid_tokens(_raw: String) -> PackedStringArray:
	return PackedStringArray()


static func is_lan_allowlist_active(_value: String) -> bool:
	return false


static func pick_lan_address(_addresses: PackedStringArray) -> Dictionary:
	return {"address": "", "ambiguous": false}


static func lan_url_note(
	_allow_hosts_value: String, _addresses: PackedStringArray, _http_port: int
) -> String:
	return ""


static func configuration_error(_raw: String, _platform: String = OS.get_name()) -> String:
	return ""
