"""Read-only diagnostics for a trusted local stack configuration."""

import json
import os
import tomllib
from pathlib import Path

from .doctor import Check, _result
from .planning import PINS, admit_families, sha


def inspect_planner(config):
    ports = config.get("ports", {})
    if not isinstance(ports, dict):
        raise TypeError("Invalid port table")
    if "planning_config" not in config:
        if "planner" in ports or {"planner_checkout", "planner_python"} & config.keys():
            raise ValueError("Incomplete planner configuration")
        return Check("planner", "info", "Disabled explicitly or unconfigured")
    path = Path(config["planning_config"]).expanduser()
    if not path.is_absolute() or not path.is_file():
        raise ValueError("Planner manifest missing")
    value = json.loads(path.read_text())
    port = ports["planner"]
    if (
        type(port) is not int
        or not 1 <= port <= 65535
        or list(ports.values()).count(port) != 1
        or value.get("base_url", "http://127.0.0.1:5194/v1").rstrip("/")
        != f"http://127.0.0.1:{port}/v1"
    ):
        raise ValueError("Planner port mismatch")
    token = Path(value["token_file"])
    if (
        not token.is_absolute()
        or token.is_symlink()
        or not token.is_file()
        or token.stat().st_uid != os.getuid()
        or token.stat().st_mode & 0o077
        or not 32 <= token.stat().st_size <= 4096
        or len(token.read_text().strip()) < 32
    ):
        raise ValueError("Owner credential missing or insecure")
    python = Path(value["python"])
    if (
        not python.is_absolute()
        or not python.is_file()
        or not os.access(python, os.X_OK)
    ):
        raise ValueError("Runtime unavailable")
    checkout = Path(
        config.get("planner_checkout") or config["oida_checkout"]
    ).expanduser()
    local = checkout.resolve() / "oida/reasoning/local"
    models = value["models"]
    if not models or value["recommended_model"] not in {m["id"] for m in models}:
        raise ValueError("Missing selected planner")
    for model in models:
        files = model["files"]
        weights = Path(model["path"])
        key = weights.name
        if (
            not weights.is_absolute()
            or not weights.is_dir()
            or key not in PINS
            or model["revision"] != PINS[key]
            or model["status"] != "admitted"
        ):
            raise ValueError("Planner volume or pinned model unavailable")
        root = path.parent
        required = [
            local / "worker.py",
            local / "gateway.py",
            python.resolve(),
            root / "requirements.lock",
            root / "upstream.json",
            root / "license-review.json",
        ]
        inventory = next(
            item
            for item in json.loads((root / "upstream.json").read_text())
            if item["id"] == key
        )
        if (
            inventory["revision"] != PINS[key]
            or json.loads((root / "license-review.json").read_text())["status"]
            != "reviewed"
        ):
            raise ValueError("Planner inventory or review changed")
        names = {item["rfilename"] for item in inventory["files"]}
        if "model.safetensors" not in names or names != {
            p.name for p in weights.iterdir() if p.is_file()
        }:
            raise ValueError("Incomplete model inventory")
        required.extend(weights / n for n in names)
        site = python.parent.parent / "lib"
        for package in ("mlx_lm", "mlx", "transformers", "tokenizers"):
            dirs = list(site.glob("python*/site-packages/" + package))
            if len(dirs) != 1:
                raise ValueError("Missing planner runtime")
            required.extend(
                p
                for p in dirs[0].rglob("*")
                if p.is_file() and "__pycache__" not in p.parts
            )
        if any(str(p) not in files for p in required):
            raise ValueError("Missing artifact binding")
        if any(
            not Path(name).is_absolute()
            or not Path(name).is_file()
            or sha(name) != digest
            for name, digest in files.items()
        ):
            raise ValueError("Planner integrity failure")
        report = json.loads(
            Path(
                next(p for p, h in files.items() if h == model["evaluation_sha256"])
            ).read_text()
        )
        if report["worker_sha256"] != files[str(local / "worker.py")]:
            raise ValueError("Worker differs")
        families = admit_families([r for r in report["rows"] if r["model"] == key])
        if not families["planning"]["admitted"] or model["tasks"] != [
            n for n, r in families.items() if r["admitted"]
        ]:
            raise ValueError("Planner tasks differ from evaluation")
    return Check(
        "planner",
        "pass",
        "Verified admission for "
        + ", ".join(m["id"] + " (" + ", ".join(m["tasks"]) + ")" for m in models),
    )


def diagnose(path):
    try:
        with Path(path).open("rb") as stream:
            config = tomllib.load(stream)
        check = inspect_planner(config)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, StopIteration):
        check = Check(
            "planner",
            "fail",
            "Missing, inconsistent or unverified planner bundle",
            "Check volume, coupled settings, permissions, evaluation and runtime hashes.",
        )
    return _result([check], {})
