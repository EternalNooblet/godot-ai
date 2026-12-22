"""Contracts for open-server shell smoke discovery helpers."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from godot_ai.transport.capability import (
    CAPABILITY_DIR_ENV,
    HTTP_CAPABILITY_ENV,
    WS_CAPABILITY_ENV,
    write_capabilities,
)

ROOT = Path(__file__).resolve().parents[2]
CI_ENV = ROOT / "script" / "_ci_env.sh"
AUTH_HELPER = ROOT / "script" / "_transport_auth.py"
LOCAL_HTTP_CAPABILITY = "local-ci-http-capability-0123456789abcdef"
REMOTE_HTTP_CAPABILITY = "remote-ci-http-capability-0123456789abcdef"
WS_CAPABILITY = "0123456789abcdef" * 4
INSTANCE_NONCE = "1234567890abcdef1234567890abcdef"


def _environment(**overrides: str) -> dict[str, str]:
    environment = os.environ.copy()
    for name in (CAPABILITY_DIR_ENV, HTTP_CAPABILITY_ENV, WS_CAPABILITY_ENV):
        environment.pop(name, None)
    environment.update(overrides)
    environment["PYTHON_CMD"] = sys.executable
    python_path = [str(ROOT / "src")]
    if inherited := environment.get("PYTHONPATH"):
        python_path.append(inherited)
    environment["PYTHONPATH"] = os.pathsep.join(python_path)
    return environment


def _load_discovery(environment: dict[str, str]) -> subprocess.CompletedProcess[str]:
    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("bash is required for shell harness contracts")
    return subprocess.run(
        [
            bash,
            "-c",
            'set -euo pipefail; source "$1"; ci_load_http_discovery; '
            'printf "%s\\n" "$HTTP_DISCOVERY_INSTANCE"',
            "ci-env-test",
            str(CI_ENV),
        ],
        cwd=ROOT,
        env=environment,
        text=True,
        capture_output=True,
        check=False,
    )


def _capability_fixture(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    if os.name == "nt":
        return tmp_path / "godot-ai" / "capabilities", {"LOCALAPPDATA": str(tmp_path)}
    directory = tmp_path / "capabilities"
    return directory, {CAPABILITY_DIR_ENV: str(directory)}


def test_ci_env_uses_public_discovery_api() -> None:
    source = CI_ENV.read_text(encoding="utf-8")
    helper = AUTH_HELPER.read_text(encoding="utf-8")

    assert "capability_from_env" not in source
    assert "raw_capability" not in source
    assert "Authorization" not in source
    assert "Bearer" not in source
    assert "from _transport_auth import discovery_instance" in source
    assert 'HTTP_DISCOVERY_INSTANCE="$instance"' in source
    assert "read_capabilities" not in source
    assert "validate_capability" not in source
    assert "Authorization" not in helper
    assert "Bearer" not in helper
    assert "def discovery_record(" in helper
    assert "def discovery_instance(" in helper


@pytest.mark.parametrize(
    "url",
    (
        "http://127.0.0.1:18123/mcp",
        "http://localhost:18123/mcp",
        "http://[::1]:18123/mcp",
    ),
)
def test_ci_env_reads_loopback_discovery_record_and_ignores_environment(
    tmp_path: Path,
    url: str,
) -> None:
    capability_dir, capability_environment = _capability_fixture(tmp_path)
    write_capabilities(
        18123,
        LOCAL_HTTP_CAPABILITY,
        WS_CAPABILITY,
        instance_nonce=INSTANCE_NONCE,
        directory=capability_dir,
    )
    result = _load_discovery(
        _environment(
            **{
                "MCP_SERVER_URL": url,
                **capability_environment,
                HTTP_CAPABILITY_ENV: REMOTE_HTTP_CAPABILITY,
            }
        )
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [INSTANCE_NONCE]
    assert "Authorization" not in result.stdout


def test_ci_env_reads_https_discovery_record_by_port(tmp_path: Path) -> None:
    capability_dir, capability_environment = _capability_fixture(tmp_path)
    write_capabilities(
        443,
        LOCAL_HTTP_CAPABILITY,
        WS_CAPABILITY,
        instance_nonce=INSTANCE_NONCE,
        directory=capability_dir,
    )
    result = _load_discovery(
        _environment(
            **{
                "MCP_SERVER_URL": "https://remote.example.invalid/mcp",
                **capability_environment,
                HTTP_CAPABILITY_ENV: "invalid remote capability value",
            }
        )
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [INSTANCE_NONCE]


@pytest.mark.parametrize(
    "url",
    (
        "http://remote.example.invalid/mcp",
        "http://127.0.0.1.evil.invalid/mcp",
    ),
)
def test_ci_env_rejects_missing_loopback_record_without_environment_fallback(
    tmp_path: Path,
    url: str,
) -> None:
    _capability_dir, capability_environment = _capability_fixture(tmp_path)
    result = _load_discovery(
        _environment(
            **{
                "MCP_SERVER_URL": url,
                **capability_environment,
                HTTP_CAPABILITY_ENV: REMOTE_HTTP_CAPABILITY,
            }
        )
    )

    assert result.returncode != 0
    assert result.stdout == ""
    assert "missing Godot AI discovery record" in result.stderr
    assert REMOTE_HTTP_CAPABILITY not in result.stderr


@pytest.mark.parametrize(
    "url, message",
    (
        ("ftp://remote.example.invalid/mcp", "discovery target must be"),
        (
            "http://localhost@remote.example.invalid/mcp",
            "discovery target must be",
        ),
        (
            "https://user:password@remote.example.invalid/mcp",
            "discovery target must be",
        ),
        ("https:///mcp", "discovery target must be"),
        ("http://127.0.0.1:not-a-port/mcp", "invalid discovery target port"),
    ),
)
def test_ci_env_rejects_unsafe_target_before_loading_record(
    url: str, message: str
) -> None:
    result = _load_discovery(
        _environment(
            **{
                "MCP_SERVER_URL": url,
                HTTP_CAPABILITY_ENV: REMOTE_HTTP_CAPABILITY,
            }
        )
    )
    assert result.returncode != 0
    assert result.stdout == ""
    assert message in result.stderr
    assert REMOTE_HTTP_CAPABILITY not in result.stderr
