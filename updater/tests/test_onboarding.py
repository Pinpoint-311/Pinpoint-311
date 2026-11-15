"""detect / add-instance / doctor: setting the updater up without hand-editing."""
import json
from pathlib import Path

import pytest
import yaml

from pinpoint_updater import onboarding
from pinpoint_updater.config import ConfigError


def _instance_dir(tmp_path: Path) -> Path:
    d = tmp_path / "springfield"
    (d / "release").mkdir(parents=True)
    (d / "release.lock").write_text("PINPOINT_VERSION=1.9.0\nBACKEND_IMAGE=x\nFRONTEND_IMAGE=y\n")
    (d / ".env.springfield").write_text("X=1\n")
    (d / "release" / "docker-compose.yml").write_text("")
    (d / "docker-compose.springfield.yml").write_text("")
    return d


def _fake_docker(d: Path, *, env_files=None, api_port="58004", app_port="58003", backends=1):
    env_files = env_files or [str(d / ".env.springfield"), str(d / "release.lock")]
    backend = {
        "Config": {"Labels": {
            "com.docker.compose.project": "pinpoint-springfield",
            "com.docker.compose.service": "backend",
            "com.docker.compose.project.config_files":
                f"{d}/release/docker-compose.yml,{d}/docker-compose.springfield.yml",
            "com.docker.compose.project.environment_file": ",".join(env_files),
        }},
        "NetworkSettings": {"Ports": {"8000/tcp": [{"HostIp": "127.0.0.1", "HostPort": api_port}] if api_port else []}},
    }
    other = json.loads(json.dumps(backend))
    other["Config"]["Labels"]["com.docker.compose.project"] = "pinpoint-other"
    frontend = {"Config": {"Labels": {"com.docker.compose.project": "pinpoint-springfield"}},
                "NetworkSettings": {"Ports": {"80/tcp": [{"HostIp": "127.0.0.1", "HostPort": app_port}]}}}

    def docker(args):
        if args[0] == "ps":
            return "fe1\n" if any("service=frontend" in a for a in args) else "be1\nbe2\n"
        if args[0] == "inspect":
            if args[1] == "fe1":
                return json.dumps([frontend])
            return json.dumps([backend] + ([other] if backends == 2 else []))
        raise AssertionError(args)
    return docker


def test_detect_reads_everything_from_the_running_containers(tmp_path):
    d = _instance_dir(tmp_path)
    found = onboarding.detect(d, docker=_fake_docker(d))
    assert found.name == "springfield"
    assert found.instance == {
        "project": "pinpoint-springfield",
        "dir": str(d),
        "compose": ["release/docker-compose.yml", "docker-compose.springfield.yml"],
        "env_file": ".env.springfield",
        "lock_file": "release.lock",
        "app_url": "http://127.0.0.1:58003",
        "api_url": "http://127.0.0.1:58004",
    }


def test_detect_refuses_a_source_mounted_instance(tmp_path):
    d = _instance_dir(tmp_path)
    (d / "release.lock").unlink()
    with pytest.raises(onboarding.DetectError, match="release.lock"):
        onboarding.detect(d, docker=_fake_docker(d))


def test_detect_refuses_two_env_files_with_a_way_forward(tmp_path):
    d = _instance_dir(tmp_path)
    docker = _fake_docker(d, env_files=["/elsewhere/.env", str(d / "release.env"), str(d / "release.lock")])
    with pytest.raises(onboarding.DetectError, match="Merge them"):
        onboarding.detect(d, docker=docker)


def test_detect_needs_the_backend_on_loopback(tmp_path):
    d = _instance_dir(tmp_path)
    with pytest.raises(onboarding.DetectError, match="BACKEND_PORT"):
        onboarding.detect(d, docker=_fake_docker(d, api_port=None))


def test_merge_starts_from_the_official_signer_and_validates(tmp_path):
    d = _instance_dir(tmp_path)
    found = onboarding.detect(d, docker=_fake_docker(d))
    text, cfg = onboarding.merge(None, found, token_file="updater.token")
    data = yaml.safe_load(text)
    assert data["trust"]["issuer"] == "https://token.actions.githubusercontent.com"
    assert data["trust"]["identity"].startswith("^https://github\\.com/Pinpoint-311/")
    assert cfg.instances["springfield"].token_file == "updater.token"


def test_merge_keeps_other_instances_and_custom_trust(tmp_path):
    d = _instance_dir(tmp_path)
    existing = yaml.safe_load(onboarding.merge(None, onboarding.detect(d, docker=_fake_docker(d)))[0])
    existing["trust"] = {"key": "/etc/pinpoint-updater/cosign.pub"}
    other = dict(existing["instances"]["springfield"], project="pinpoint-shelbyville",
                 dir=str(tmp_path / "shelbyville"), lock_file="release.lock")
    existing["instances"]["shelbyville"] = other
    found = onboarding.detect(d, docker=_fake_docker(d, api_port="59999"))
    text, cfg = onboarding.merge(yaml.safe_dump(existing), found)
    assert set(cfg.instances) == {"springfield", "shelbyville"}
    assert cfg.instances["springfield"].api_url == "http://127.0.0.1:59999"
    assert yaml.safe_load(text)["trust"] == {"key": "/etc/pinpoint-updater/cosign.pub"}


def test_merge_refuses_what_load_config_would_refuse(tmp_path):
    d = _instance_dir(tmp_path)
    found = onboarding.detect(d, docker=_fake_docker(d))
    found.instance["app_url"] = "http://203.0.113.5:80"
    with pytest.raises(ConfigError):
        onboarding.merge(None, found)


def test_dropin_lists_each_instance_dir_once(tmp_path):
    d = _instance_dir(tmp_path)
    _, cfg = onboarding.merge(None, onboarding.detect(d, docker=_fake_docker(d)))
    text = onboarding.dropin_text(cfg)
    assert text.count("ReadWritePaths=") == 1 and f"ReadWritePaths={d}" in text
    assert "[Service]" in text


def test_doctor_reports_each_check(tmp_path, monkeypatch):
    d = _instance_dir(tmp_path)
    text, _ = onboarding.merge(None, onboarding.detect(d, docker=_fake_docker(d)))
    cfg_path = tmp_path / "instances.yml"
    cfg_path.write_text(text)
    monkeypatch.setattr(onboarding, "DROPIN_PATH", tmp_path / "absent.conf")
    checks = onboarding.doctor(cfg_path, probe=lambda url: 200, which=lambda b: f"/usr/bin/{b}",
                               systemctl=lambda a: "active\n")
    by = {c.name: c for c in checks}
    assert by["config"].ok and by["cosign"].ok and by["springfield: health"].ok
    assert by["springfield: console token"].ok  # none configured: command line only
    assert by["timer"].ok

    down = onboarding.doctor(cfg_path, probe=lambda url: 502, which=lambda b: None, systemctl=lambda a: "inactive\n")
    bad = {c.name for c in down if not c.ok}
    assert {"cosign", "springfield: health", "timer"} <= bad


def test_doctor_on_a_broken_config_says_why(tmp_path):
    p = tmp_path / "instances.yml"
    p.write_text("instances: {}\n")
    checks = onboarding.doctor(p)
    assert len(checks) == 1 and not checks[0].ok


def test_merge_refuses_a_name_another_directory_uses(tmp_path):
    a = _instance_dir(tmp_path)
    text, _ = onboarding.merge(None, onboarding.detect(a, docker=_fake_docker(a)))
    data = yaml.safe_load(text)
    data["instances"]["springfield"]["backup"] = {"mode": "off"}
    b = tmp_path / "other" / "springfield"
    b.parent.mkdir()
    a.rename(b)
    a = _instance_dir(tmp_path)  # the first town is still there
    with pytest.raises(ConfigError, match="--name"):
        onboarding.merge(yaml.safe_dump(data), onboarding.detect(b, docker=_fake_docker(b)))


def test_detect_names_the_instance_after_its_project_not_the_checkout(tmp_path):
    d = tmp_path / "Pinpoint-311"
    (d / "release").mkdir(parents=True)
    (d / "release.lock").write_text("")
    (d / ".env.springfield").write_text("")
    found = onboarding.detect(d, docker=_fake_docker(d))
    assert found.name == "springfield"


def test_detect_refuses_a_stack_that_uses_another_release_lock(tmp_path):
    d = _instance_dir(tmp_path)
    docker = _fake_docker(d, env_files=[str(d / ".env.springfield"), str(d / "nested" / "release.lock")])
    with pytest.raises(onboarding.DetectError, match="release.lock"):
        onboarding.detect(d, docker=docker)


@pytest.mark.parametrize("field,value", [
    ("dir", "/srv/a\nExecStartPre=+/bin/sh"),
    ("dir", "/srv/my town"),
    ("dir", "/srv/%h"),
    ("dir", "/srv/../etc"),
    ("env_file", "../../etc/shadow"),
    ("compose", ["release/docker-compose.yml", "x\ny"]),
    ("token_file", "a b"),
])
def test_paths_that_could_reach_systemd_or_acls_are_refused(tmp_path, field, value):
    d = _instance_dir(tmp_path)
    found = onboarding.detect(d, docker=_fake_docker(d))
    found.instance[field] = value
    with pytest.raises(ConfigError):
        onboarding.merge(None, found)
