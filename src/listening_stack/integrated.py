"""Install a reviewed, unpublished source selection under one Khipu supervisor."""

from __future__ import annotations

import hashlib
import json
import subprocess
import tomllib
from datetime import UTC, datetime
from pathlib import Path

from . import __version__
from .catalog import ACCOUNTABLE_LISTENING_CONTRACTS, KHIPU_CONTRACTS, source_keys
from .installer import (
    STATE_CONTRACT,
    STATE_DIRECTORY,
    Installer,
    Selection,
    _atomic_write,
    state_path,
)

SERVICES = ("akousmata", "oida", "germ", "khipu")
PORTS = {"khipu": 5188, "oida": 8765, "germ": 5178, "akousmata": 8766}
SHARED = {"akousma": "0.11.4", "akousmata": "0.10.7", "akouo-contract": "0.13.2"}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def inventory(path, expected):
    raw = path.read_bytes()
    if sha(raw) != expected:
        raise ValueError("Source inventory changed")
    rows = json.loads(raw)
    if not isinstance(rows, dict) or set(rows) != set(source_keys("integrated")):
        raise ValueError("An integrated snapshot needs exactly the core, GERM and Khipu")
    return rows


def verify_sources(source, rows, destination=None):
    """Copy only inventoried regular files, refusing drift before running any installer."""
    for name in source_keys("integrated"):
        entry = rows[name]
        files = entry["files"]
        if not files or entry["source_inputs_sha256"] != sha(
            json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
        ):
            raise ValueError("Invalid source inventory for " + name)
        for relative, metadata in files.items():
            p = source / name / relative
            if (
                not relative
                or Path(relative).is_absolute()
                or ".." in Path(relative).parts
                or p.resolve() != p
                or not p.is_file()
                or set(Path(relative).parts) & {".venv", ".git", "node_modules", ".env"}
            ):
                raise ValueError("Invalid local source in " + name)
            content = p.read_bytes()
            if sha(content) != metadata["sha256"]:
                raise ValueError("Changed local source: " + name + "/" + relative)
            if destination:
                target = destination / name / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("xb") as handle:
                    handle.write(content)
                target.chmod(0o755 if metadata["mode"] & 0o111 else 0o644)


def packages(source):
    """Khipu's reviewed manifest sets the exact bytes for every consumer."""
    entries = json.loads((source / "khipu/vendor/compatibility.json").read_bytes())["packages"]
    if (
        len(entries) != len(SHARED)
        or {row["distribution"]: row["version"] for row in entries} != SHARED
    ):
        raise ValueError("Unexpected integrated package set")

    def active(rows):
        return sorted((p["distribution"], p["version"], p["wheel"], p["sha256"]) for p in rows)

    for owner in (*SERVICES, "akouo"):
        vendor = source / owner / "vendor"
        records = json.loads((vendor / "compatibility.json").read_bytes())["packages"]
        sums = {
            file: digest
            for digest, file in (
                line.split()
                for line in (vendor / "SHA256SUMS").read_text().splitlines()
                if line.strip()
            )
        }

        expected = [
            p
            for p in entries
            if p["distribution"] != owner and (owner != "akouo" or p["distribution"] == "akousma")
        ]
        if active(records) != active(expected) or any(
            sums.get(Path(p["wheel"]).name if owner == "khipu" else p["wheel"]) != p["sha256"]
            for p in expected
        ):
            raise ValueError("Inconsistent wheel manifest in " + owner)
    projects = {
        owner: tomllib.loads((source / owner / "pyproject.toml").read_text()) for owner in SERVICES
    }
    locks = {owner: tomllib.loads((source / owner / "uv.lock").read_text()) for owner in SERVICES}
    for row in entries:
        name = row["distribution"]
        owners = list(SERVICES)
        if name == "akousmata":
            owners.remove("akousmata")
        if name == "akousma":
            owners.append("akouo")
        for owner in owners:
            vendor = source / owner / "vendor"
            wheel = vendor / Path(row["wheel"]).name
            if wheel.is_symlink() or sha(wheel.read_bytes()) != row["sha256"]:
                raise ValueError("Wheel mismatch in " + owner + " for " + name)
            if owner != "akouo":
                project = projects[owner]
                if project["tool"]["uv"]["sources"][name].get("path") != "vendor/" + wheel.name:
                    raise ValueError("Wheel source mismatch in " + owner + " for " + name)
                lock = locks[owner]
                locked = [p for p in lock["package"] if p["name"] == name]
                if (
                    len(locked) != 1
                    or locked[0].get("source") != {"path": "vendor/" + wheel.name}
                    or locked[0].get("version") != row["version"]
                    or not any(
                        w.get("hash") == "sha256:" + row["sha256"]
                        for w in locked[0].get("wheels", [])
                    )
                ):
                    raise ValueError("Lock hash mismatch in " + owner + " for " + name)
    return {e["distribution"]: e["sha256"] for e in entries}


def configuration(root, ports=PORTS):
    lines = []
    for key, path in {
        "operator_root": root / "data/khipu",
        "trial_root": root / "data/trial",
        "python": root / "src/khipu/.venv/bin/python",
        **{s + "_checkout": root / "src" / s for s in SERVICES},
        **{s + "_python": root / "src" / s / ".venv/bin/python" for s in SERVICES},
    }.items():
        lines.append(f"{key} = {json.dumps(str(path))}")
    lines.extend(
        [
            "[ports]",
            *(f"{key} = {port}" for key, port in ports.items()),
            "[profiles]",
            'oida = "stub"',
            'germ = "mock"',
            "[analysis]",
            "handoff = true",
            "acoustic_library = false",
        ]
    )
    return "\n".join(lines) + "\n"


def managed_ports(root):
    # Only ports are local preferences in this profile. All source paths,
    # output roots and providers belong to this particular selection.
    config = root / STATE_DIRECTORY / "stack.toml"
    actual = tomllib.loads(config.read_text())
    template = tomllib.loads(configuration(root))
    ports = actual.pop("ports", None)
    template.pop("ports")
    if actual != template or config.is_symlink():
        raise ValueError("Integrated configuration differs from the installed selection")
    if (
        not isinstance(ports, dict)
        or set(ports) != set(PORTS)
        or any(type(port) is not int or not 1 <= port <= 65535 for port in ports.values())
        or len(set(ports.values())) != len(ports)
    ):
        raise ValueError("Expected four distinct local service ports")
    return ports


def install_candidate(candidate, root, runner, *, ports=PORTS):
    candidate = candidate.expanduser().resolve()
    root = root.expanduser().resolve()
    if root.exists() or root.is_relative_to(candidate):
        raise ValueError("Use a fresh installation root outside the source snapshot")
    installer = Installer(Selection("integrated", [], [], "mock", root), runner)
    installer._validate_root()
    selection = json.loads((candidate / "selection.json").read_bytes())
    if (
        not isinstance(selection, dict)
        or selection.get("contract") != "listening-stack/source-selection/v1"
        or selection.get("status") != "source-ready"
        or selection.get("published") is not False
    ):
        raise ValueError("Expected a local source selection")
    fingerprint = selection.get("source_inventory_sha256")
    rows = inventory(candidate / "source-inventory.json", fingerprint)
    try:
        verify_sources(candidate / "sources", rows)
        wheels = packages(candidate / "sources")
    except (AttributeError, KeyError, TypeError) as exc:
        raise ValueError("Invalid integrated source manifest or project metadata") from exc
    if runner.dry_run:
        return dict(
            profile="integrated",
            root=str(root),
            wheels=wheels,
            source_inventory_sha256=fingerprint,
            services=list(SERVICES),
            models=[],
            dry_run=True,
        )
    root.mkdir(mode=0o700, parents=True)
    dest = root / "src"
    verify_sources(candidate / "sources", rows, dest)
    packages(dest)
    control = root / STATE_DIRECTORY
    control.mkdir(mode=0o700)
    manifest = control / "source-inventory.json"
    _atomic_write(manifest, (candidate / "source-inventory.json").read_text(), mode=0o600)
    inventory(manifest, fingerprint)
    for name in SERVICES:
        directory = dest / name
        sync = [installer.uv, "sync", "--locked", "--no-dev", "--python", "3.13"]
        if name == "germ":
            sync.extend(["--extra", "spectral"])
        # Choose the application environment explicitly, even when called inside another venv.
        env = {"UV_PROJECT_ENVIRONMENT": str(directory / ".venv")}
        if name == "khipu":
            runner.run([*sync, "--no-install-project"], cwd=directory, env=env)
            runner.run(
                [str(directory / ".venv/bin/python"), "scripts/check_local_packages.py"],
                cwd=directory,
            )
            installer._build_khipu(directory)
        runner.run(sync, cwd=directory, env=env)
    config = control / "stack.toml"
    _atomic_write(config, configuration(root, ports), mode=0o600)
    environment = {
        "KHIPU_CONFIG": str(config),
        "KHIPU_HOST": "127.0.0.1",
        "KHIPU_PORT": str(ports["khipu"]),
    }
    installer._write_environment(environment)
    state = dict(
        schema_version=2,
        contract=STATE_CONTRACT,
        installer_version=__version__,
        installed_at=datetime.now(UTC).isoformat(),
        root=str(root),
        component="integrated",
        profile="integrated",
        components=list(source_keys("integrated")),
        core_components=list(source_keys("core")),
        optional_components=["germ", "khipu"],
        commits={key: item["base_commit"] for key, item in rows.items()},
        repositories={
            key: {"inputs_sha256": item["source_inputs_sha256"]} for key, item in rows.items()
        },
        source_inventory_sha256=fingerprint,
        wheels=wheels,
        models=[],
        provider="mock",
        integrations=[],
        contracts=dict(ACCOUNTABLE_LISTENING_CONTRACTS),
        khipu_contracts=dict(KHIPU_CONTRACTS),
        environment=environment,
        published=False,
    )
    state["identity"] = verify_install(root, state)
    supervise(root, "status", "all", state)
    _atomic_write(state_path(root), json.dumps(state, indent=2) + "\n", mode=0o600)
    return state


PROBE = """
import hashlib, importlib.metadata as meta, importlib.util, json, sys
from pathlib import Path
service, project = sys.argv[1], Path.cwd()
prefix = project / ".venv"
if Path(sys.prefix).resolve() != prefix:
    raise ValueError("Wrong Python environment")
main = {"akousmata":"akousmata_app","khipu":"src/khipu","oida":"oida","germ":"server"}[service]
def origin(module):
    return Path(importlib.util.find_spec(module).origin).resolve()
if origin(Path(main).name) != project / main / "__init__.py":
    raise ValueError("Unexpected service module")
payload = project.parent / "khipu/vendor/package-payloads.json"
versions = {}
for row in json.loads(payload.read_bytes())["packages"]:
    name = row["distribution"]
    dist = meta.distribution(name)
    versions[name] = dist.version
    editable = name == service == "akousmata"
    module = {"akousmata":"akousmata_app","akousma":"akousma","akouo-contract":"akouo_contract"}[name]
    base = project if editable else Path(dist.locate_file("")).resolve()
    if not editable and not base.is_relative_to(prefix):
        raise ValueError("Unexpected distribution path")
    if origin(module) != base / module / "__init__.py":
        raise ValueError("Unexpected dependency module")
    for rel, expected in row["files"].items():
        if editable:
            if ".dist-info/" in rel:
                continue
            if rel.startswith("akousmata_app/static/"):
                rel = rel.removeprefix("akousmata_app/")
        path = base / rel
        if path.resolve() != path or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError("Changed package payload: " + name + "/" + rel)
result = {"versions": versions}
if sys.argv[1] == "khipu":
    from khipu.build_identity import aggregate, input_manifest, verify_assets
    from khipu.runtime_identity import snapshot
    runtime = snapshot()
    if runtime['local_packages']['status'] != 'verified':
        raise ValueError('Unverified local dependencies')
    expected = aggregate(input_manifest(Path.cwd()))
    for name in ('dist','dist-artifact'):
        verified = verify_assets(Path(name))
        if verified.get('status') != 'verified' or verified.get('inputs_sha256') != expected:
            raise ValueError('Stale or damaged Khipu reader')
    result.update(source_sha256=runtime['source_sha256'], inputs_sha256=expected, version=runtime['source_version'])
print(json.dumps(result))
"""


def verify_install(root, state):
    if state.get("root") != str(root):
        raise ValueError("Integrated installation root changed")
    managed_ports(root)
    source = root / "src"
    rows = inventory(
        root / STATE_DIRECTORY / "source-inventory.json", state["source_inventory_sha256"]
    )
    verify_sources(source, rows)
    if packages(source) != state["wheels"]:
        raise ValueError("Installed wheel inventory changed")
    identity = None
    for name in SERVICES:
        directory = source / name
        completed = subprocess.run(
            [str(directory / ".venv/bin/python"), "-I", "-B", "-c", PROBE, name],
            cwd=directory,
            capture_output=True,
            text=True,
            timeout=45,
        )
        if completed.returncode:
            raise ValueError(f"{name} failed installed package or frontend verification")
        result = json.loads(completed.stdout)
        if result.get("versions") != SHARED:
            raise ValueError(f"Installed package mismatch in {name}")
        if name == "khipu":
            identity = result
    if not identity or state.get("identity", identity) != identity:
        raise ValueError("Installed Khipu identity changed")
    return identity


def supervise(root, action, target, state):
    if target != "all":
        raise ValueError("The integrated profile has a single supervisor. Use target all.")
    if action == "start":
        verify_install(root, state)
    directory = root / "src/khipu"
    cmd = [
        str(directory / ".venv/bin/python"),
        "-I",
        "-B",
        "scripts/stack.py",
        "--config",
        str(root / STATE_DIRECTORY / "stack.toml"),
        action,
    ]
    result = subprocess.run(cmd, cwd=directory, text=True, capture_output=True, timeout=300)
    if result.returncode:
        raise RuntimeError(
            "Khipu supervisor failed: " + result.stderr.strip().splitlines()[-1][:300]
            if result.stderr.strip()
            else "Khipu supervisor failed"
        )
    return json.loads(result.stdout)
