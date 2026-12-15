import struct
import tomllib
from pathlib import Path

import yaml


def test_supervisor_package_has_assets_versions_permissions_and_architectures():
    app = Path(__file__).resolve().parents[1]
    repo = yaml.safe_load((app.parent / "repository.yaml").read_text(encoding="utf-8-sig"))
    assert repo["name"] == "EVCC Smart Companion Apps"
    config = yaml.safe_load((app / "config.yaml").read_text(encoding="utf-8-sig"))
    build = yaml.safe_load((app / "build.yaml").read_text(encoding="utf-8-sig"))
    manifest = tomllib.loads((app / "pyproject.toml").read_text(encoding="utf-8-sig"))
    assert config["version"] == manifest["project"]["version"]
    assert set(config["arch"]) == set(build["build_from"]) == {"amd64", "aarch64"}
    assert config["ingress"] and config["panel_admin"] and config["homeassistant_api"]
    assert config["hassio_role"] == "default" and config["backup"] == "cold"
    assert not any(config.get(key) for key in ["host_network", "full_access", "privileged", "docker_api"])
    for filename, dimensions in (("icon.png", (256, 256)), ("logo.png", (512, 256))):
        data = (app / filename).read_bytes()
        assert data[:8] == b"\x89PNG\r\n\x1a\n" and struct.unpack(">2I", data[16:24]) == dimensions
    for name in ("README.md", "DOCS.md", "CHANGELOG.md", "Dockerfile", "uv.lock", "frontend/pnpm-lock.yaml"):
        assert (app / name).stat().st_size > 0


def test_supervisor_build_uses_python_even_when_build_from_is_overridden():
    app = Path(__file__).resolve().parents[1]
    dockerfile = (app / "Dockerfile").read_text(encoding="utf-8-sig")
    stages = [line.split() for line in dockerfile.splitlines() if line.startswith("FROM ")]
    assert stages[-1][1] == "python:3.13-slim-bookworm"
    config = yaml.safe_load((app / "config.yaml").read_text(encoding="utf-8-sig"))
    assert config["init"] is True
