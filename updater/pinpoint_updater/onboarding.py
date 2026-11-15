"""Setting the updater up without hand-editing anything.

``detect`` reads a running Pinpoint instance's own compose labels -- project,
compose files, env file, loopback ports -- so nobody has to copy them into
YAML by hand. ``add_instance`` merges the result into instances.yml (validated
by the same model ``load_config`` uses before anything is written) and
regenerates the systemd drop-in that lets the sandboxed service write to each
instance directory. ``doctor`` says, check by check, whether the result works.

Used by updater/install.sh and by the ``detect``, ``add-instance`` and
``doctor`` subcommands.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import yaml

from pinpoint_updater.config import INSTANCE_NAME_RE, ConfigError, UpdaterConfig, parse_config

COSIGN_VERSION = "v2.6.5"
SERVICE_USER = "pinpoint-updater"
DROPIN_PATH = Path("/etc/systemd/system/pinpoint-updater.service.d/instances.conf")

# The official release source and signer. An instance added with no config yet
# gets these; an existing config keeps whatever it says.
DEFAULT_CONFIG: dict = {
    "release_source": {
        "provider": "github",
        "api": "https://api.github.com",
        "project": "Pinpoint-311/Pinpoint-311",
        "registry": "ghcr.io/pinpoint-311",
        "backend_image": "pinpoint-311-backend",
        "frontend_image": "pinpoint-311-frontend",
        "image_tag": "version",
    },
    "trust": {
        "issuer": "https://token.actions.githubusercontent.com",
        "identity": r"^https://github\.com/Pinpoint-311/Pinpoint-311/\.github/workflows/build-publish\.yml@refs/tags/v",
        "attestation_types": ["spdxjson"],
    },
    "log_dir": "/var/log/pinpoint-updater",
    "disk_path": "/var/lib/docker",
}

Docker = Callable[[list[str]], str]


def _docker(args: list[str]) -> str:
    out = subprocess.run(["docker", *args], check=True, capture_output=True, text=True, timeout=60)
    return out.stdout


class DetectError(ValueError):
    """The directory is not a running Pinpoint instance the updater can manage."""


@dataclass
class Detected:
    name: str
    instance: dict

    def as_dict(self) -> dict:
        return {"name": self.name, **self.instance}


def _rel(path: str, base: Path) -> str:
    p = Path(path)
    try:
        return str(p.relative_to(base))
    except ValueError:
        return str(p)


def _loopback_port(container: dict, port: str) -> Optional[int]:
    for binding in (container.get("NetworkSettings", {}).get("Ports") or {}).get(port) or []:
        if binding.get("HostIp") in ("127.0.0.1", "::1"):
            return int(binding["HostPort"])
    return None


def detect(directory: Path, docker: Docker = _docker) -> Detected:
    """What the updater needs to know about the instance run from ``directory``."""
    directory = directory.resolve()
    if not (directory / "release.lock").is_file():
        raise DetectError(f"{directory}: no release.lock. The updater manages instances that run from "
                          "release images (docs/RELEASES.md); this one does not yet.")
    ids = docker(["ps", "-q", "--filter", "label=com.docker.compose.service=backend"]).split()
    if not ids:
        raise DetectError("no running Pinpoint backend container found. Start the instance first.")
    containers = json.loads(docker(["inspect", *ids]))

    def belongs(c: dict) -> bool:
        labels = c.get("Config", {}).get("Labels") or {}
        files = (labels.get("com.docker.compose.project.config_files") or "").split(",")
        envs = (labels.get("com.docker.compose.project.environment_file") or "").split(",")
        return any(f and Path(f).resolve().is_relative_to(directory) for f in files + envs)

    mine = [c for c in containers if belongs(c)]
    if not mine:
        raise DetectError(f"no running backend uses compose or env files under {directory}.")
    if len(mine) > 1:
        projects = sorted({(c["Config"]["Labels"] or {}).get("com.docker.compose.project", "?") for c in mine})
        raise DetectError(f"more than one compose project uses {directory}: {', '.join(projects)}.")
    backend = mine[0]
    labels = backend["Config"]["Labels"]
    project = labels["com.docker.compose.project"]

    compose = [_rel(f, directory) for f in labels.get("com.docker.compose.project.config_files", "").split(",") if f]
    env_files = [f for f in labels.get("com.docker.compose.project.environment_file", "").split(",") if f]
    locks = [f for f in env_files if Path(f).name == "release.lock"]
    if [Path(f).resolve() for f in locks] != [(directory / "release.lock").resolve()]:
        raise DetectError(f"the running stack does not use {directory / 'release.lock'} as its env file "
                          f"({', '.join(locks) or 'no release.lock'}). Start it with --env-file release.lock "
                          "from this directory, then re-run.")
    others = [f for f in env_files if Path(f).name != "release.lock"]
    if len(others) != 1:
        raise DetectError(f"the instance uses {len(others)} env files besides release.lock "
                          f"({', '.join(others) or 'none'}); the updater takes exactly one. Merge them, then re-run.")

    api_port = _loopback_port(backend, "8000/tcp")
    if api_port is None:
        raise DetectError("the backend's port 8000 is not published on 127.0.0.1 (BACKEND_PORT).")
    frontend_ids = docker(["ps", "-q", "--filter", f"label=com.docker.compose.project={project}",
                           "--filter", "label=com.docker.compose.service=frontend"]).split()
    app_port = None
    if frontend_ids:
        app_port = _loopback_port(json.loads(docker(["inspect", frontend_ids[0]]))[0], "80/tcp")
    if app_port is None:
        raise DetectError("the frontend's port 80 is not published on 127.0.0.1 (FRONTEND_PORT).")

    # Named after the compose project ("pinpoint-springfield" -> "springfield"):
    # directory names repeat across towns (every checkout is "Pinpoint-311").
    name = re.sub(r"^pinpoint[-_]", "", project) or project
    if not INSTANCE_NAME_RE.match(name):
        name = project
    return Detected(name=name, instance={
        "project": project,
        "dir": str(directory),
        "compose": compose,
        "env_file": _rel(others[0], directory),
        "lock_file": "release.lock",
        "app_url": f"http://127.0.0.1:{app_port}",
        "api_url": f"http://127.0.0.1:{api_port}",
    })


def merge(existing: Optional[str], found: Detected, *, token_file: Optional[str] = None) -> tuple[str, UpdaterConfig]:
    """The new instances.yml text, validated. Nothing is written here."""
    data = yaml.safe_load(existing) if existing and existing.strip() else None
    if not isinstance(data, dict):
        data = json.loads(json.dumps(DEFAULT_CONFIG))
    instances = data.setdefault("instances", {}) or {}
    entry = dict(instances.get(found.name) or {})
    if entry and str(entry.get("dir")) != found.instance["dir"]:
        # Same name, different directory: another town. Never overwrite it or
        # hand this one its settings (backup mode, token, approval floor).
        raise ConfigError(f"an instance named {found.name!r} already manages {entry.get('dir')}. "
                          "Choose another name with --name.")
    entry.update(found.instance)
    if token_file:
        entry["token_file"] = token_file
    instances[found.name] = entry
    data["instances"] = instances
    cfg = parse_config(data)  # raises ConfigError with the model's own message
    text = ("# /etc/pinpoint-updater/instances.yml (root:pinpoint-updater, 0640)\n"
            "# Written by `pinpoint-updater add-instance`. Edits are kept when it runs\n"
            "# again (it updates one instance); comments are not.\n"
            + yaml.safe_dump(data, sort_keys=False, default_flow_style=False))
    return text, cfg


def dropin_text(cfg: UpdaterConfig) -> str:
    """systemd drop-in: the service may write each instance directory, nothing else."""
    lines = ["# Generated by pinpoint-updater add-instance from instances.yml. Do not edit:",
             "# re-run add-instance (or install.sh) after changing the instance list.",
             "[Service]"]
    for inst in sorted({str(i.dir) for i in cfg.instances.values()}):
        lines.append(f"ReadWritePaths={inst}")
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- doctor

@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""


def _owner_mode(path: Path) -> tuple[str, int]:
    st = path.stat()
    try:
        import pwd
        owner = pwd.getpwuid(st.st_uid).pw_name
    except (KeyError, ImportError):
        owner = str(st.st_uid)
    return owner, stat.S_IMODE(st.st_mode)


def doctor(config_path: Path, *, probe: Optional[Callable[[str], int]] = None,
           which: Callable[[str], Optional[str]] = shutil.which,
           systemctl: Optional[Callable[[list[str]], str]] = None) -> list[Check]:
    checks: list[Check] = []
    try:
        from pinpoint_updater.config import load_config
        cfg = load_config(config_path)
        checks.append(Check("config", True, f"{config_path}: {len(cfg.instances)} instance(s)"))
    except ConfigError as exc:
        return [Check("config", False, str(exc))]

    cosign = which("cosign")
    checks.append(Check("cosign", bool(cosign), cosign or "not on PATH; run install.sh"))
    checks.append(Check("trust policy", True,
                        f"key {cfg.trust.key}" if getattr(cfg.trust, "key", None)
                        else f"keyless, issuer {cfg.trust.issuer}"))

    def http_status(url: str) -> int:
        import httpx
        return httpx.get(url, timeout=5.0, follow_redirects=False).status_code

    probe = probe or http_status
    for name, inst in cfg.instances.items():
        for label, path in (("release.lock", inst.lock_path), ("env file", inst.env_path)):
            checks.append(Check(f"{name}: {label}", path.is_file(), str(path)))
        for c in inst.compose_paths:
            checks.append(Check(f"{name}: compose file", c.is_file(), str(c)))
        try:
            code = probe(f"{inst.app_url}/api/health/quick")
            checks.append(Check(f"{name}: health", code == 200, f"{inst.app_url} answered {code}"))
        except Exception as exc:
            checks.append(Check(f"{name}: health", False, f"{inst.app_url} unreachable ({exc.__class__.__name__})"))
        if inst.token_path:
            if not inst.token_path.is_file():
                checks.append(Check(f"{name}: console token", False, f"{inst.token_path} missing"))
            else:
                owner, mode = _owner_mode(inst.token_path)
                ok = owner == SERVICE_USER and mode & 0o077 == 0
                checks.append(Check(f"{name}: console token", ok,
                                    f"{inst.token_path} owner {owner}, mode {mode:o}"
                                    + ("" if ok else f" (want {SERVICE_USER}, 600)")))
        else:
            checks.append(Check(f"{name}: console token", True, "none: upgrades from the command line only"))
        writable = os.access(inst.dir, os.W_OK) if os.geteuid() != 0 else True
        checks.append(Check(f"{name}: writable dir", writable, str(inst.dir)))

    if systemctl is not None or which("systemctl"):
        run = systemctl or (lambda a: subprocess.run(["systemctl", *a], capture_output=True, text=True).stdout)
        state = run(["is-active", "pinpoint-updater.timer"]).strip()
        checks.append(Check("timer", state == "active", f"pinpoint-updater.timer {state or 'unknown'}"))
        if DROPIN_PATH.exists():
            want = dropin_text(cfg)
            checks.append(Check("systemd paths", DROPIN_PATH.read_text() == want,
                                "matches instances.yml" if DROPIN_PATH.read_text() == want
                                else "out of date: re-run add-instance"))
    return checks


def _write_atomic(path: Path, text: str, mode: int, group: Optional[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text)
    os.chmod(tmp, mode)
    if group is not None and os.geteuid() == 0:
        import grp
        os.chown(tmp, 0, grp.getgrnam(group).gr_gid)
    os.replace(tmp, path)


def write_files(config_path: Path, config_text: str, dropin: str) -> None:
    """instances.yml (root:pinpoint-updater 0640) and the systemd drop-in (root 0644)."""
    group = SERVICE_USER if os.geteuid() == 0 else None
    _write_atomic(config_path, config_text, 0o640, group)
    _write_atomic(DROPIN_PATH, dropin, 0o644, None)
