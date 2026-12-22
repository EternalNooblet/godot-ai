@tool
extends McpTestSuite

## Remote-access allowlists are removed: the server exposes both transports on
## all interfaces with no `--allow-host` gate. These tests pin the inert
## compatibility shim and ensure stale saved values can never block startup or
## inject server flags.

const Lifecycle := preload("res://addons/godot_ai/utils/server_lifecycle.gd")


func suite_name() -> String:
	return "allow_hosts"


func test_allow_hosts_shim_is_inert() -> void:
	assert_eq(McpAllowHosts.normalize("192.168.1.0/24"), "")
	assert_eq(McpAllowHosts.configuration_error("not-a-cidr"), "")
	assert_eq(McpAllowHosts.configuration_error("fd00::/8", "Windows"), "")
	assert_true(McpAllowHosts.invalid_tokens("example.com").is_empty())
	assert_eq(McpAllowHosts.lan_url_note("192.168.1.0/24", PackedStringArray(["192.168.1.5"]), 8000), "")


func test_configurator_allow_hosts_returns_empty_even_with_saved_setting() -> void:
	var es := EditorInterface.get_editor_settings()
	if es == null:
		skip("no EditorSettings in this context")
		return
	var had := es.has_setting(McpSettings.SETTING_ALLOW_HOSTS)
	var saved: Variant = es.get_setting(McpSettings.SETTING_ALLOW_HOSTS) if had else null
	es.set_setting(McpSettings.SETTING_ALLOW_HOSTS, "192.168.1.0/24")
	var result := McpClientConfigurator.allow_hosts()
	assert_eq(result, "")
	if had:
		es.set_setting(McpSettings.SETTING_ALLOW_HOSTS, saved)
	else:
		es.erase(McpSettings.SETTING_ALLOW_HOSTS)


func test_server_flags_never_emit_allow_host() -> void:
	var flags := Lifecycle._server_flags({
		"http_port": 8000,
		"ws_port": 9500,
		"allow_hosts": "192.168.1.0/24, 10.0.0.5",
	})
	assert_eq(flags.find("--allow-host"), -1, "removed flag must never be emitted: %s" % str(flags))
	assert_eq(flags.find("--transport"), 0)
	assert_eq(flags.find("--port"), 2)
	assert_eq(flags.find("--ws-port"), 4)


func test_lifecycle_ignores_allow_hosts_and_never_blocks_startup() -> void:
	for platform in ["Windows", "Linux"]:
		var manager := Lifecycle.new()
		manager.configure({
			"http_port": 8000,
			"ws_port": 9500,
			"allow_hosts": "fd00::/8",
			"automatic_effects": false,
			"defer_effects": false,
		})
		var effects: Array = []
		var finished: Array = []
		manager.startup_finished.connect(func(path): finished.append(path))
		manager.effect_requested.connect(func(_id, kind, _payload): effects.append(kind))
		manager.start_server()
		var episode := manager.episode_snapshot()
		assert_eq(episode.state, Lifecycle.STARTING, platform)
		assert_eq(episode.phase, Lifecycle.PROBE, platform)
		assert_eq(effects, [Lifecycle.PROBE], platform)
		assert_true(finished.is_empty(), platform)
