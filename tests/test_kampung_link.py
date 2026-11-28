import json
import os
import shlex
import stat
import subprocess
import time
from pathlib import Path

import httpx
import pytest

from blueclaw import kampung
from blueclaw.kampung import KampungLink, KampungOff, SessionGone, why_off
from blueclaw.models import SessionConfig


def make_config(**kw):
    cfg = SessionConfig()
    cfg.kampung.enabled = True
    for k, v in kw.items():
        setattr(cfg.kampung, k, v)
    return cfg


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    return tmp_path / "home"


def write_cfg(home, **data):
    d = home / ".config" / "kampung"
    d.mkdir(parents=True, exist_ok=True)
    body = {"server": "https://k.example.com", "key": "secret"}
    body.update(data)
    (d / "config.json").write_text(json.dumps(body))


class Recorder:
    def __init__(self, register=None, peek=None):
        self.calls = []
        self.register = register or {
            "session": "7",
            "suffix": "ab",
            "mailbox": "mac/blueclaw-agent",
            "branch": None,
            "name": "n",
        }
        self.peek = peek

    def __call__(self, req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content) if req.content else None
        self.calls.append((req.method, req.url.path, body))
        if req.url.path == "/v1/sessions":
            return httpx.Response(200, json=self.register)
        if req.url.path.endswith("/peek") and self.peek:
            return self.peek
        return httpx.Response(200, json={})


def make_link(tmp_path, rec, cfg=None, name="s1", root=None):
    http = httpx.Client(
        transport=httpx.MockTransport(rec), base_url="https://k.example.com"
    )
    root = root or tmp_path / "ws"
    root.mkdir(exist_ok=True)
    return KampungLink(
        cfg or make_config(),
        root,
        name,
        http=http,
        cache_dir=tmp_path / "cache",
    )


def test_why_off_reasons(home, monkeypatch):
    ok = subprocess.CompletedProcess([], 0)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: ok)
    cfg = make_config()
    reasons = []
    docker = make_config()
    docker.sandbox.mode = "docker"
    reasons.append(why_off(docker))
    reasons.append(why_off(SessionConfig()))
    reasons.append(why_off(cfg))  # no config file
    write_cfg(home)
    monkeypatch.setattr(
        subprocess, "run", lambda *a, **k: subprocess.CompletedProcess([], 2)
    )
    reasons.append(why_off(cfg))
    reasons.append(why_off(make_config(command="")))
    reasons.append(why_off(make_config(command="a 'b")))
    assert all(reasons) and len(set(reasons)) == len(reasons)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: ok)
    assert why_off(cfg) is None


def test_insecure_url_refused(home):
    write_cfg(home, server="http://example.com")
    with pytest.raises(KampungOff):
        kampung.load_client_config()
    write_cfg(home, server="http://example.com", allow_insecure_http=True)
    assert kampung.load_client_config() == ("http://example.com", "secret", True)


def test_loopback_http_allowed(home):
    for host in ("localhost", "127.0.0.1", "[::1]"):
        write_cfg(home, server=f"http://{host}:8080")
        assert kampung.load_client_config()[1] == "secret"


@pytest.mark.parametrize("name", [None, "my-name"])
def test_start_registers_with_spec_body(tmp_path, monkeypatch, name):
    monkeypatch.delenv("KAMPUNG_NAME", raising=False)
    if name:
        monkeypatch.setenv("KAMPUNG_NAME", name)
    rec = Recorder()
    link = make_link(tmp_path, rec)
    line = link.start()
    assert line == "[kampung] reachable as mac/blueclaw-agent#ab"
    method, path, body = rec.calls[0]
    expected = {
        "agent": "other",
        "hooks": True,
        "idle_wake": True,
        "cwd": str(tmp_path / "ws"),
        "repo": "blueclaw-agent",
        "agent_session_id": "blueclaw-s1",
        "client_version": body["client_version"],
    }
    if name:
        expected.update(title=name, title_kind="env")
    assert (method, path) == ("POST", "/v1/sessions")
    assert body == expected and body["client_version"]


def test_session_file_written_0600_with_keys(tmp_path):
    link = make_link(tmp_path, Recorder())
    link.start()
    f = link.session_file
    assert f == tmp_path / "cache" / "s1.json"
    assert stat.S_IMODE(f.stat().st_mode) == 0o600
    data = json.loads(f.read_text())
    assert set(data) == {"session", "suffix", "mailbox", "cwd", "agent_session_id"}
    assert data["session"] == "7" and data["agent_session_id"] == "blueclaw-s1"


def test_two_links_same_workspace_have_separate_files(tmp_path):
    a = make_link(tmp_path, Recorder(), name="a")
    b = make_link(tmp_path, Recorder(), name="b")
    a.start()
    b.start()
    assert a.session_file != b.session_file
    assert a.session_file.exists() and b.session_file.exists()


def test_start_sweeps_stale_files(tmp_path):
    cache = tmp_path / "cache"
    cache.mkdir()
    old, new = cache / "old.json", cache / "new.json"
    old.write_text("{}")
    new.write_text("{}")
    past = time.time() - 25 * 3600
    os.utime(old, (past, past))
    make_link(tmp_path, Recorder()).start()
    assert not old.exists() and new.exists()


def test_close_ends_then_deletes_and_is_idempotent(tmp_path):
    rec = Recorder()
    link = make_link(tmp_path, rec)
    link.start()
    link.close()
    link.close()
    ends = [c for c in rec.calls if c[1] == "/v1/sessions/7/end"]
    assert len(ends) == 1
    assert not link.session_file.exists()


def test_reregister_rewrites_file(tmp_path):
    rec = Recorder()
    link = make_link(tmp_path, rec)
    link.start()
    rec.register = dict(rec.register, session="9", suffix="zz")
    link.reregister()
    data = json.loads(link.session_file.read_text())
    assert data["session"] == "9" and data["suffix"] == "zz"


def test_reregister_after_close_is_a_noop(tmp_path):
    rec = Recorder()
    link = make_link(tmp_path, rec)
    link.start()
    link.close()
    calls = len(rec.calls)
    link.reregister()
    assert len(rec.calls) == calls
    assert not link.session_file.exists()


def test_peek_and_human_turn(tmp_path):
    rec = Recorder(peek=httpx.Response(200, json={"pending": 2}))
    link = make_link(tmp_path, rec)
    link.start()
    assert link.peek() == {"pending": 2}
    link.human_turn()
    assert ("POST", "/v1/sessions/7/human-turn", {}) in rec.calls


@pytest.mark.parametrize("code", ["session_ended", "unknown_session"])
def test_peek_raises_session_gone(tmp_path, code):
    rec = Recorder(peek=httpx.Response(409, json={"error": code, "hint": "x"}))
    link = make_link(tmp_path, rec)
    link.start()
    with pytest.raises(SessionGone):
        link.peek()


def test_start_failure_raises_kampung_off(tmp_path):
    def boom(req):
        raise httpx.ConnectError("down")

    link = make_link(tmp_path, boom)
    with pytest.raises(KampungOff):
        link.start()


def test_extra_mcp_spec(tmp_path, monkeypatch):
    monkeypatch.setenv("KAMPUNG_NAME", "nm")
    cfg = make_config()
    link = make_link(tmp_path, Recorder(), cfg=cfg)
    (spec,) = link.extra_mcp()
    assert spec.command == shlex.split(cfg.kampung.command)
    assert spec.cwd == tmp_path / "ws"
    assert spec.env == {
        "KAMPUNG_SESSION_FILE": str(link.session_file),
        "KAMPUNG_NAME": "nm",
    }
    monkeypatch.delenv("KAMPUNG_NAME")
    assert "KAMPUNG_NAME" not in link.extra_mcp()[0].env


def test_outbox_warning_when_workspace_inside_git_subdir(tmp_path):
    repo = tmp_path / "repo"
    sub = repo / "sub"
    sub.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    link = make_link(tmp_path, Recorder(), root=sub)
    link.start()
    assert any("attachments" in w for w in link.warnings)
    top = make_link(tmp_path, Recorder(), name="t", root=repo)
    top.start()
    assert top.warnings == []


@pytest.mark.parametrize("call", ["peek", "human_turn"])
def test_success_refreshes_session_file_so_sweep_spares_it(tmp_path, call):
    rec = Recorder(peek=httpx.Response(200, json={}))
    a = make_link(tmp_path, rec, name="a")
    a.start()
    past = time.time() - 25 * 3600
    os.utime(a.session_file, (past, past))
    getattr(a, call)()
    assert a.session_file.stat().st_mtime > time.time() - 60
    make_link(tmp_path, Recorder(), name="b").start()
    assert a.session_file.exists()


@pytest.mark.parametrize(
    "resp",
    [
        httpx.Response(404, json={"error": "unknown_session"}),
        httpx.Response(409, json={"error": "session_ended"}),
        httpx.Response(500),
    ],
)
def test_failed_human_turn_does_not_refresh_file(tmp_path, resp):
    def handler(req):
        if req.url.path.endswith("/human-turn"):
            return resp
        return Recorder()(req)

    link = make_link(tmp_path, handler)
    link.start()
    past = time.time() - 25 * 3600
    os.utime(link.session_file, (past, past))
    link.human_turn()
    assert link.session_file.stat().st_mtime < time.time() - 24 * 3600
