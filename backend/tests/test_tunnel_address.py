"""A new tunnel address is used without restarting the backend, and the pre-call check doesn't call a working tunnel
dead because the Mac's own DNS can't find it.

Seen 2026-11-20: the Mac lost its network at 23:24, Cloudflare deleted both quick tunnels' addresses while cloudflared
kept running, and a call at 01:13 got "Voice is offline". The tunnel scripts now start a new tunnel by themselves
(scripts/tunnel_keep.sh) and write its address to .env; the backend must read it from there.
"""
import asyncio
import os

import pytest

from app import config
from app.session import routes


@pytest.fixture
def env(tmp_path, monkeypatch):
    path = tmp_path / ".env"
    path.write_text("PUBLIC_BASE_URL=https://old-name.trycloudflare.com\nFRONTEND_PUBLIC_URL=https://old-app.trycloudflare.com\n")
    s = config.get_settings()
    monkeypatch.setattr(s, "public_base_url", "https://old-name.trycloudflare.com")
    monkeypatch.setattr(s, "frontend_public_url", "https://old-app.trycloudflare.com")
    monkeypatch.setattr(config, "ENV_FILE", path)
    monkeypatch.setattr(config, "ENV_CHECK_S", 0.0)
    monkeypatch.setattr(config, "_env", {"mtime": os.stat(path).st_mtime, "checked": 0.0})
    monkeypatch.delenv("PUBLIC_BASE_URL", raising=False)
    monkeypatch.delenv("FRONTEND_PUBLIC_URL", raising=False)
    return path


def _write(path, text):
    before = os.stat(path).st_mtime
    path.write_text(text)
    os.utime(path, (before + 5, before + 5))      # a new mtime even on a coarse clock


def test_a_new_address_in_env_is_used_without_a_restart(env):
    _write(env, "PUBLIC_BASE_URL=https://new-name.trycloudflare.com\nFRONTEND_PUBLIC_URL=https://new-app.trycloudflare.com\n")
    s = config.get_settings()
    assert s.public_base_url == "https://new-name.trycloudflare.com"
    assert s.frontend_public_url == "https://new-app.trycloudflare.com"


def test_unchanged_env_is_not_read_again(env, monkeypatch):
    reads = []
    monkeypatch.setattr(config, "dotenv_values", lambda p: reads.append(p) or {})
    config.get_settings()
    config.get_settings()
    assert reads == []


def test_a_blank_value_does_not_clear_the_address(env):
    _write(env, "PUBLIC_BASE_URL=\n")
    assert config.get_settings().public_base_url == "https://old-name.trycloudflare.com"


def test_a_real_environment_variable_still_wins(env, monkeypatch):
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://pinned.example.com")
    _write(env, "PUBLIC_BASE_URL=https://new-name.trycloudflare.com\n")
    assert config.get_settings().public_base_url == "https://old-name.trycloudflare.com"


def test_checks_the_file_at_most_every_couple_of_seconds(env, monkeypatch):
    monkeypatch.setattr(config, "ENV_CHECK_S", 2.0)
    config.get_settings()                                     # checked just now
    _write(env, "PUBLIC_BASE_URL=https://new-name.trycloudflare.com\n")
    assert config.get_settings().public_base_url == "https://old-name.trycloudflare.com"
    config._env["checked"] -= 3
    assert config.get_settings().public_base_url == "https://new-name.trycloudflare.com"


def _pings(monkeypatch, plain, through_ip=None, ip="104.16.230.132"):
    calls = []

    async def ping(url, via=None):
        calls.append((url, via))
        return through_ip if via else plain

    async def dns(host):
        calls.append(("dns", host))
        return ip

    monkeypatch.setattr(routes, "_ping", ping)
    monkeypatch.setattr(routes, "_public_dns", dns)
    return calls


def test_tunnel_ok_when_the_ping_works(env, monkeypatch):
    calls = _pings(monkeypatch, plain=True)
    assert asyncio.run(routes._tunnel_ok()) is True
    assert calls == [("https://old-name.trycloudflare.com/llm/ping", None)]


def test_a_tunnel_that_answers_badly_is_down_without_asking_dns(env, monkeypatch):
    calls = _pings(monkeypatch, plain=False)
    assert asyncio.run(routes._tunnel_ok()) is False
    assert len(calls) == 1


def test_when_the_macs_dns_cant_find_it_public_dns_decides(env, monkeypatch):
    calls = _pings(monkeypatch, plain=None, through_ip=True)
    assert asyncio.run(routes._tunnel_ok()) is True
    assert calls[1] == ("dns", "old-name.trycloudflare.com")
    assert calls[2] == ("https://old-name.trycloudflare.com/llm/ping", "104.16.230.132")


def test_a_name_public_dns_doesnt_know_is_down(env, monkeypatch):
    calls = _pings(monkeypatch, plain=None, through_ip=True, ip=None)
    assert asyncio.run(routes._tunnel_ok()) is False
    assert len(calls) == 2


def test_tunnel_ok_uses_the_new_address(env, monkeypatch):
    calls = _pings(monkeypatch, plain=True)
    _write(env, "PUBLIC_BASE_URL=https://new-name.trycloudflare.com\n")
    assert asyncio.run(routes._tunnel_ok()) is True
    assert calls == [("https://new-name.trycloudflare.com/llm/ping", None)]
