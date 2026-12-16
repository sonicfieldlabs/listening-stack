"""Read-only installation and host checks."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import platform
import re
import shutil
import stat
import subprocess
import sys
from typing import Dict, List, Mapping
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from . import __version__
from .catalog import (
    ACCOUNTABLE_LISTENING_CONTRACTS,
    ALL_REPOSITORIES,
    KHIPU_CONTRACTS,
    MEMORY_ACCOUNT_CAPABILITIES,
    MODELS,
    REPOSITORIES,
    germ_interoperability_metadata,
    memory_guidance,
    normalize_profile,
    profile_includes,
    source_keys,
)
from .installer import _normalise_git_url, environment_path, load_state, state_path
from .runtime import status as runtime_status
from .system import executable, is_apple_silicon, total_ram_gb
from .verification import core_probe_command, germ_probe_command, khipu_probe_command


@dataclass
class Check:
    name: str
    status: str
    detail: str
    remedy: str = ""


MAX_GATEWAY_CONTRACT_BYTES = 2 * 1024 * 1024
OIDA_SCHEMA_PATHS = {
    "host_perception": "/gateway/schema/host-perception",
    "listening_event": "/gateway/schema/listening-event",
    "listening_context": "/gateway/schema/listening-context",
    "route_outcome": "/gateway/schema/route-outcome",
}


def run_doctor(root: Path) -> Dict[str, object]:
    checks: List[Check] = []
    for command in ("git", "curl", "uv", "ffmpeg"):
        found = executable(command)
        level = "pass" if found else ("fail" if command in {"git", "uv"} else "warn")
        remedy = "Install %s and rerun the doctor." % command if not found else ""
        checks.append(
            Check("command:%s" % command, level, found or "not found", remedy)
        )

    checks.append(
        Check(
            "python",
            "pass" if sys.version_info >= (3, 11) else "fail",
            platform.python_version(),
        )
    )
    memory = total_ram_gb()
    disk = shutil.disk_usage(str(root.parent if root.parent.exists() else Path.home()))
    checks.append(
        Check(
            "disk",
            "pass" if disk.free >= 5 * 1024**3 else "warn",
            "%.1f GB free near %s" % (disk.free / 1024**3, root),
        )
    )

    try:
        state = load_state(root)
        checks.append(_check_private_file("state", state_path(root)))
    except (OSError, ValueError) as exc:
        checks.append(
            Check("state", "fail", str(exc), "Run `listening-stack install`.")
        )
        return _result(checks, {})

    checks.append(_check_private_file("environment", environment_path(root)))
    recorded_root = str(state.get("root", ""))
    checks.append(
        Check(
            "state:root",
            "pass" if recorded_root == str(root) else "warn",
            recorded_root or "not recorded",
            "Rerun the installer at this root to refresh relocated paths."
            if recorded_root != str(root)
            else "",
        )
    )
    installed_version = str(state.get("installer_version", "unknown"))
    checks.append(
        Check(
            "state:installer",
            "pass" if installed_version == __version__ else "warn",
            "%s (running %s)" % (installed_version, __version__),
            "Rerun `listening-stack install` to apply the current compatibility set."
            if installed_version != __version__
            else "",
        )
    )

    component = normalize_profile(str(state.get("profile") or state.get("component")))
    checks.append(
        Check(
            "state:profile",
            "pass",
            "%s (%s)" % (component, ", ".join(source_keys(component))),
        )
    )
    if component == "integrated":
        return _integrated_checks(root, state, checks)
    if profile_includes(component, "oida"):
        recorded_contracts = state.get("contracts")
        contract_set_matches = (
            isinstance(recorded_contracts, dict)
            and recorded_contracts == dict(ACCOUNTABLE_LISTENING_CONTRACTS)
        )
        checks.append(
            Check(
                "state:contracts",
                "pass" if contract_set_matches else "warn",
                "accountable-listening compatibility set recorded"
                if contract_set_matches
                else "missing or stale accountable-listening compatibility set",
                "Rerun `listening-stack install` with this installer to record the current contracts."
                if not contract_set_matches
                else "",
            )
        )
    if profile_includes(component, "germ"):
        checks.append(_check_germ_interoperability(state))
    if profile_includes(component, "khipu"):
        checks.append(_check_khipu_contracts_state(state))

    raw_models = state.get("models", [])
    model_keys = (
        [str(key) for key in raw_models] if isinstance(raw_models, list) else []
    )
    unknown_models = [key for key in model_keys if key not in MODELS]
    if unknown_models:
        checks.append(
            Check(
                "models:catalog",
                "warn",
                "unknown recorded models: %s" % ", ".join(unknown_models),
                "Rerun the installer with a current model selection.",
            )
        )
    selected = [MODELS[key] for key in model_keys if key in MODELS]
    single, concurrent = memory_guidance(selected)
    if memory is None:
        checks.append(Check("memory", "warn", "could not determine total RAM"))
    else:
        level = "pass" if memory >= single else "warn"
        checks.append(
            Check(
                "memory",
                level,
                "%.1f GB installed; %d GB suggested for one selected model, %d GB if both apps load models together"
                % (memory, single, concurrent),
            )
        )

    commits = state.get("commits", {}) if isinstance(state.get("commits"), dict) else {}
    for key in source_keys(component):
        path = root / "src" / key
        checks.append(_check_repository(path, key, str(commits.get(key, ""))))
    selected_apps = {model.application for model in selected}
    for key, path in (
        ("moss-audio", root / "vendor" / "MOSS-Audio"),
        ("stable-audio-3", root / "vendor" / "stable-audio-3"),
    ):
        application = "oida" if key == "moss-audio" else "germ"
        if application in selected_apps:
            checks.append(_check_repository(path, key, str(commits.get(key, ""))))

    hf_home = root / "models" / "huggingface" / "hub"
    for model in selected:
        checks.append(_check_model(root, hf_home, model))

    provider = str(state.get("provider", "mock"))
    if provider == "mlx" and not is_apple_silicon():
        checks.append(
            Check("provider", "fail", "MLX selected on a non-Apple-Silicon host")
        )
    elif provider == "mlx":
        binary = root / "vendor" / "stable-audio-3" / "optimized" / "mlx" / "sa3"
        checks.append(
            Check(
                "provider",
                "pass" if binary.is_file() and os.access(binary, os.X_OK) else "fail",
                "MLX executable at %s" % binary
                if binary.is_file() and os.access(binary, os.X_OK)
                else "MLX executable is missing or not executable at %s" % binary,
                "Rerun the installer with the MLX provider."
                if not binary.is_file()
                else "",
            )
        )
    elif provider == "python":
        python = root / "src" / "germ" / ".venv" / "bin" / "python"
        available = _module_available(python, "stable_audio_3")
        checks.append(
            Check(
                "provider",
                "pass" if available else "fail",
                "Stable Audio 3 Python provider is importable"
                if available
                else "stable_audio_3 is not importable from GERM's environment",
                "Rerun the installer with the Python provider."
                if not available
                else "",
            )
        )
        if any(model.key == "stable-medium" for model in selected):
            checks.append(
                Check(
                    "provider:cuda",
                    "pass" if executable("nvidia-smi") else "warn",
                    executable("nvidia-smi")
                    or "Stable Audio 3 Medium is selected but no NVIDIA utility was found",
                    "Use a compatible CUDA host for the Medium checkpoint."
                    if not executable("nvidia-smi")
                    else "",
                )
            )
    elif provider == "mock":
        checks.append(Check("provider", "pass", provider))
    else:
        checks.append(Check("provider", "fail", "unknown provider %s" % provider))

    environment = state.get("environment", {})
    if profile_includes(component, "oida"):
        checks.append(_check_core_environment(root, environment))
    if profile_includes(component, "khipu") and isinstance(environment, dict):
        checks.append(_check_khipu_environment(root, environment))
    shared_store = (
        str(environment.get("AKOUSMATA_PATH", ""))
        if isinstance(environment, dict)
        else ""
    )
    expected_store = str(root / "data" / "akousmata")
    checks.append(
        Check(
            "data:akousmata",
            "pass" if shared_store == expected_store else "warn",
            shared_store or "shared store is not pinned to the install root",
            "Rerun the installer so Oída and GERM share one bounded Akousmata store."
            if shared_store != expected_store
            else "",
        )
    )
    if profile_includes(component, "germ") and isinstance(environment, dict):
        checks.append(_check_germ_environment(root, environment))
        checks.append(_check_germ_boundary(root, environment))
    elif isinstance(environment, dict):
        unexpected_germ = sorted(
            key
            for key in environment
            if str(key).startswith("GERM_") or key == "OIDA_GERM_URL"
        )
        checks.append(
            Check(
                "security:core-boundary",
                "pass" if not unexpected_germ else "warn",
                "no GERM endpoint or provider configuration"
                if not unexpected_germ
                else "core state contains optional GERM settings: %s"
                % ", ".join(unexpected_germ),
                "Rerun the core installer to remove optional-component settings."
                if unexpected_germ
                else "",
            )
        )

    try:
        running = runtime_status(root)
    except (OSError, ValueError) as exc:
        checks.append(Check("runtime", "fail", str(exc)))
        running = {}
    for application in ("oida", "germ"):
        info = running.get(application)
        if isinstance(info, dict):
            identity_mismatch = bool(info.get("identity_mismatch"))
            is_running = bool(info.get("running"))
            checks.append(
                Check(
                    "gateway:%s" % application,
                    "pass" if is_running else ("fail" if identity_mismatch else "info"),
                    "running at %s" % info.get("url")
                    if is_running
                    else str(info.get("detail") or "not running"),
                    "Run `listening-stack start %s`." % application
                    if not is_running and not identity_mismatch
                    else "",
                )
            )
            if application == "oida" and is_running:
                checks.extend(
                    _check_oida_accountability_contracts(str(info.get("url") or ""))
                )
    if profile_includes(component, "khipu") and isinstance(environment, dict):
        host = str(environment.get("KHIPU_HOST") or "127.0.0.1")
        port = str(environment.get("KHIPU_PORT") or "5288")
        khipu_check = _check_khipu_runtime_contract("http://%s:%s" % (host, port))
        if khipu_check is not None:
            checks.append(khipu_check)
    return _result(checks, running)


def _check_oida_accountability_contracts(base_url: str) -> List[Check]:
    """Verify the installed listening stack at Oída's live boundary."""
    try:
        manifest = _fetch_local_json(base_url, "/gateway")
    except (HTTPError, URLError, TimeoutError, ValueError, OSError) as exc:
        return [
            Check(
                "contract:oida-gateway",
                "fail",
                "could not read the live gateway contract: %s" % exc,
                "Restart Oída from this installation and rerun the doctor.",
            )
        ]

    components = manifest.get("components")
    component_contracts = components if isinstance(components, dict) else {}
    actual = {
        "gateway": manifest.get("contract"),
        "akouo": _nested_value(component_contracts, "akouo", "contract"),
        "earworm": _nested_value(component_contracts, "earworm", "contract"),
        "akousma_schema": _nested_value(
            component_contracts, "earworm", "akousma_schema"
        ),
        "akousmata": _nested_value(component_contracts, "akousmata", "contract"),
    }
    expected = {
        key: ACCOUNTABLE_LISTENING_CONTRACTS[key]
        for key in ("gateway", "akouo", "earworm", "akousma_schema", "akousmata")
    }
    mismatches = [
        "%s=%s (expected %s)" % (key, actual[key] or "missing", expected[key])
        for key in expected
        if actual[key] != expected[key]
    ]
    expected_version = REPOSITORIES["oida"].version
    if manifest.get("version") != expected_version:
        mismatches.append(
            "oida=%s (expected %s)"
            % (manifest.get("version") or "missing", expected_version)
        )

    advertised = manifest.get("schemas")
    if not isinstance(advertised, dict):
        mismatches.append("schemas=missing")
    else:
        for key, path in OIDA_SCHEMA_PATHS.items():
            if advertised.get(key) != path:
                mismatches.append(
                    "schema.%s=%s (expected %s)"
                    % (key, advertised.get(key) or "missing", path)
                )

    memory_accounts = manifest.get("memory_accounts")
    if not isinstance(memory_accounts, dict):
        capability_mismatches = ["memory_accounts=missing"]
    else:
        capability_mismatches = [
            "%s=%r (expected %r)"
            % (key, memory_accounts.get(key), expected_value)
            for key, expected_value in MEMORY_ACCOUNT_CAPABILITIES.items()
            if memory_accounts.get(key) != expected_value
        ]

    checks = [
        Check(
            "contract:oida-gateway",
            "pass" if not mismatches else "fail",
            "Oída %s exposes %s with AKOÚŌ, Earworm, Akousma %s, "
            "and Akousmata ownership intact"
            % (expected_version, expected["gateway"], expected["akousma_schema"])
            if not mismatches
            else "; ".join(mismatches),
            "Rerun the installer and restart Oída to restore the pinned compatibility set."
            if mismatches
            else "",
        ),
        Check(
            "capability:memory-accounts",
            "pass" if not capability_mismatches else "fail",
            "separate human and machine records; listener_type classification; "
            "additive human revisions; immutable machine core"
            if not capability_mismatches
            else "; ".join(capability_mismatches),
            "Rerun the installer and restart Oída so its read-only gateway "
            "manifest advertises the pinned memory-account invariants."
            if capability_mismatches
            else "",
        ),
    ]
    for key, path in OIDA_SCHEMA_PATHS.items():
        expected_contract = ACCOUNTABLE_LISTENING_CONTRACTS[key]
        try:
            schema = _fetch_local_json(base_url, path)
            actual_contract = _nested_value(schema, "properties", "contract", "const")
            accepted = _nested_value(schema, "properties", "contract", "enum")
            matches = (actual_contract in (None, expected_contract)
                       and (accepted is None or isinstance(accepted, list) and expected_contract in accepted)
                       and (actual_contract is not None or accepted is not None))
            checks.append(
                Check(
                    "schema:%s" % key.replace("_", "-"),
                    "pass" if matches else "fail",
                    "%s at %s" % (actual_contract or accepted or "contract missing", path),
                    "Rerun the installer and restart Oída so the live schema matches %s."
                    % expected_contract
                    if not matches
                    else "",
                )
            )
        except (HTTPError, URLError, TimeoutError, ValueError, OSError) as exc:
            checks.append(
                Check(
                    "schema:%s" % key.replace("_", "-"),
                    "fail",
                    "could not read %s: %s" % (path, exc),
                    "Rerun the installer and restart Oída so this schema is available.",
                )
            )
    return checks


def _fetch_local_json(base_url: str, path: str) -> Dict[str, object]:
    parsed = urlsplit(base_url)
    if (
        parsed.scheme != "http"
        or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
        or parsed.username
        or parsed.password
    ):
        raise ValueError("gateway URL must be an unauthenticated loopback HTTP URL")
    if not path.startswith("/") or path.startswith("//"):
        raise ValueError("gateway path must be absolute")
    url = base_url.rstrip("/") + path
    request = Request(
        url,
        headers={"User-Agent": "sonicfield-listening-stack/%s" % __version__},
        method="GET",
    )
    with urlopen(request, timeout=2.0) as response:
        if response.geturl() != url:
            raise ValueError("refusing redirected gateway contract response")
        raw = response.read(MAX_GATEWAY_CONTRACT_BYTES + 1)
    if len(raw) > MAX_GATEWAY_CONTRACT_BYTES:
        raise ValueError("gateway contract response is too large")
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("gateway contract response is not an object")
    return value


def _nested_value(value: object, *keys: str) -> object:
    current = value
    for key in keys:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def _check_private_file(name: str, path: Path) -> Check:
    if path.is_symlink():
        return Check(
            name,
            "fail",
            "refusing symlink at %s" % path,
            "Replace it by rerunning the installer at a trusted install root.",
        )
    if not path.is_file():
        return Check(name, "fail", "missing at %s" % path)
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
    except OSError as exc:
        return Check(name, "fail", str(exc))
    private = mode & 0o077 == 0
    return Check(
        name,
        "pass" if private else "warn",
        "%s (mode %04o)" % (path, mode),
        "Restrict the file to its owner with `chmod 600`." if not private else "",
    )


def _check_germ_boundary(root: Path, environment: Mapping[str, object]) -> Check:
    expected_inputs = {
        str(root / "data" / "germ"),
        str(root / "data" / "akousmata"),
    }
    if environment.get("GERM_OIDA_URL"):
        expected_inputs.add(str(root / "data" / "audio"))
    expected_models = {
        str(root / "vendor" / "stable-audio-3"),
        str(root / "models"),
        str(root / "data" / "germ"),
    }
    hosts = _comma_values(environment.get("GERM_ALLOWED_HOSTS", ""))
    inputs = _comma_values(environment.get("GERM_ALLOWED_INPUT_ROOTS", ""))
    models = _comma_values(environment.get("GERM_ALLOWED_MODEL_ROOTS", ""))
    cloud_disabled = str(environment.get("GERM_ENABLE_CLOUD_VISION", "")) == "0"
    expected_hosts = {"localhost", "127.0.0.1"}
    bounded = (
        hosts == expected_hosts
        and inputs == expected_inputs
        and models == expected_models
        and cloud_disabled
    )
    return Check(
        "security:germ-boundary",
        "pass" if bounded else "warn",
        "loopback hosts, install-root input/model paths, cloud vision disabled"
        if bounded
        else "GERM's recorded host, path, or cloud boundary differs from the installer default",
        "Review the change or rerun the installer to restore the local-only boundary."
        if not bounded
        else "",
    )


def _comma_values(value: object) -> set[str]:
    return {item.strip() for item in str(value).split(",") if item.strip()}


def _check_model(root: Path, hf_home: Path, model) -> Check:
    if model.application == "oida":
        path = root / "models" / "moss-audio" / model.model_id.rsplit("/", 1)[-1]
        config_present = (path / "config.json").is_file()
        weights_present = _contains_file(path, "*.safetensors")
    else:
        cache_name = "models--" + model.model_id.replace("/", "--")
        path = hf_home / cache_name / "snapshots"
        config_present = _contains_file(path, "model_config.json")
        weights_present = _contains_file(path, "*.safetensors")
    present = config_present and weights_present
    missing = []
    if not config_present:
        missing.append("configuration")
    if not weights_present:
        missing.append("Safetensors weights")
    return Check(
        "model:%s" % model.key,
        "pass" if present else "warn",
        str(path) if present else "%s missing at %s" % (" and ".join(missing), path),
        "Run the installer again with this model selected." if not present else "",
    )


def _contains_file(root: Path, pattern: str) -> bool:
    if not root.is_dir():
        return False
    try:
        return any(path.is_file() for path in root.rglob(pattern))
    except OSError:
        return False


def _check_core_environment(root: Path, environment: Mapping[str, object]) -> Check:
    merged = os.environ.copy()
    merged.update({str(key): str(value) for key, value in environment.items()})
    try:
        result = subprocess.run(core_probe_command(root), env=merged, text=True,
                                capture_output=True, timeout=20, check=False)
        if result.returncode != 0:
            raise ValueError("installed core import or path verification failed")
        details = json.loads(result.stdout)
        if not isinstance(details, dict) or not isinstance(details.get("modules"), dict) or len(details["modules"]) != 4:
            raise ValueError("incomplete installed core verification")
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return Check("environment:core", "fail", str(exc),
                     "Rerun the installer to restore its core environment and bounded paths.")
    return Check("environment:core", "pass",
                 "Four pinned distributions import from this installation; store and model/config paths match.")



def _check_germ_environment(root: Path, environment: Mapping[str, object]) -> Check:
    merged = os.environ.copy()
    merged.update({str(key): str(value) for key, value in environment.items()})
    try:
        result = subprocess.run(germ_probe_command(root), env=merged, text=True,
                                capture_output=True, timeout=20, check=False)
        if result.returncode != 0:
            raise ValueError("installed GERM interpreter, dependency or path verification failed")
        details = json.loads(result.stdout)
        if details.get("germ_version") != REPOSITORIES["germ"].version:
            raise ValueError("incomplete installed GERM verification")
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return Check("environment:germ", "fail", str(exc),
                     "Rerun the installer to restore GERM's selected Python 3.12 environment.")
    return Check("environment:germ", "pass",
                 "Pinned GERM source and Akousma dependency verified with selected paths on Python 3.12.")

def _module_available(python: Path, module: str) -> bool:
    if not python.is_file() or not os.access(python, os.X_OK):
        return False
    try:
        result = subprocess.run(
            [
                str(python),
                "-c",
                "import importlib.util, sys; sys.exit(importlib.util.find_spec(%r) is None)"
                % module,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except OSError:
        return False
    return result.returncode == 0


def _check_repository(path: Path, key: str, expected_commit: str) -> Check:
    if not (path / ".git").is_dir():
        return Check("repo:%s" % key, "fail", "missing at %s" % path)
    try:
        origin = subprocess.check_output(
            ["git", "remote", "get-url", "origin"],
            cwd=str(path),
            text=True,
            stderr=subprocess.STDOUT,
        ).strip()
        commit = subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=str(path),
            text=True,
            stderr=subprocess.STDOUT,
        ).strip()
        dirty = subprocess.check_output(
            ["git", "status", "--porcelain"],
            cwd=str(path),
            text=True,
            stderr=subprocess.STDOUT,
        ).strip()
    except (OSError, subprocess.SubprocessError) as exc:
        return Check("repo:%s" % key, "fail", str(exc))
    spec = ALL_REPOSITORIES[key]
    origin_ok = _normalise_git_url(origin) == _normalise_git_url(spec.url)
    commit_ok = (
        not expected_commit or expected_commit == "planned" or commit == expected_commit
    )
    if not origin_ok:
        return Check("repo:%s" % key, "fail", "unexpected origin %s" % origin)
    if dirty:
        return Check("repo:%s" % key, "warn", "checkout has local changes")
    if not commit_ok:
        return Check(
            "repo:%s" % key, "warn", "commit differs from recorded installation state"
        )
    if spec.revision and commit != spec.revision:
        release = "v%s" % spec.version if spec.version else spec.ref
        return Check(
            "repo:%s" % key,
            "warn",
            "%s at %s; current compatibility set expects %s at %s"
            % (origin, commit[:12], release, spec.revision[:12]),
            "Rerun `listening-stack install` to update the pinned checkout.",
        )
    release = " v%s" % spec.version if spec.version else ""
    return Check(
        "repo:%s" % key,
        "pass",
        "%s%s at %s" % (spec.name, release, commit[:12]),
    )


def _result(checks: List[Check], running: Mapping[str, object]) -> Dict[str, object]:
    counts = {
        level: sum(1 for check in checks if check.status == level)
        for level in ("pass", "info", "warn", "fail")
    }
    return {
        "ok": counts["fail"] == 0,
        "summary": counts,
        "checks": [asdict(check) for check in checks],
        "runtime": dict(running),
    }


def _check_khipu_environment(root: Path, environment: Mapping[str, object]) -> Check:
    merged = os.environ.copy()
    merged.update({str(key): str(value) for key, value in environment.items()})
    try:
        result = subprocess.run(
            khipu_probe_command(root),
            env=merged,
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
        )
        if result.returncode != 0:
            raise ValueError("installed Khipu environment, cohort, or path verification failed")
        details = json.loads(result.stdout)
        if details.get("khipu_version") != REPOSITORIES["khipu"].distribution_version:
            raise ValueError("incomplete installed Khipu verification")
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return Check(
            "environment:khipu",
            "fail",
            str(exc),
            "Rerun the installer with `--component khipu` to restore Khipu's v6 environment.",
        )
    return Check(
        "environment:khipu",
        "pass",
        "Pinned Khipu v%s and v6 wheel cohort verified with bounded paths."
        % REPOSITORIES["khipu"].version,
    )


def _check_khipu_contracts_state(state: Mapping[str, object]) -> Check:
    matches = state.get("khipu_contracts") == dict(KHIPU_CONTRACTS)
    return Check(
        "state:khipu-contracts",
        "pass" if matches else "warn",
        "Khipu contract set recorded"
        if matches
        else "missing or stale Khipu contract set",
        "Rerun `listening-stack install --component khipu` to record current Khipu contracts."
        if not matches
        else "",
    )


def _integrated_checks(root, state, checks):
    from .integrated import SERVICES, managed_ports, verify_install

    try:
        config = root / ".listening-stack" / "stack.toml"
        checks.append(_check_private_file("stack.toml", config))
        ports = managed_ports(root)
        identity = verify_install(root, state)
        checks.append(Check("integrated:sources", "pass", "Verified local source inventory, locks, dependencies and both readers"))
        running = runtime_status(root)
        alive = {p["name"] for p in running["processes"] if p["owned_alive"]}
        if not alive:
            checks.append(Check("integrated:services", "info", "Stopped. Live runtime was not checked."))
        elif not set(SERVICES) <= alive or not running.get("active"):
            checks.append(Check("integrated:services", "fail", "Incomplete managed process group or workspace"))
        else:
            checks.append(_check_khipu_runtime_contract(
                f"http://127.0.0.1:{ports['khipu']}", identity, running["active"]
            ))
            for name in ("akousmata", "oida", "germ"):
                checks.append(_check_managed_owner(name, ports[name], running))
        return _result(checks, running)
    except (KeyError, OSError, ValueError, RuntimeError, TypeError, subprocess.SubprocessError) as exc:
        checks.append(Check("integrated:installation", "fail", str(exc)))
        return _result(checks, {})


def _check_managed_owner(name, port, running):
    active = running["active"]
    binding = running.get("expected_bindings", {}).get(name)
    expected = {
        "contract": "centaur/owner-identity/v1",
        "owner": name,
        "mode": "workspace",
        "workspace_id": active["id"],
        "generation": active["generation"],
        "binding": binding,
    }
    try:
        result = _fetch_local_json(f"http://127.0.0.1:{port}", "/owner/identity")
    except (OSError, ValueError):
        return Check("contract:" + name, "fail", "Owner identity unavailable")
    if (not binding or not isinstance(result, dict)
            or any(result.get(k) != v for k, v in expected.items())):
        return Check("contract:" + name, "fail", "Workspace, generation or storage binding mismatch")
    return Check("contract:" + name, "pass", "Verified active workspace and storage binding")


def _check_khipu_runtime_contract(base_url: str, expected=None, workspace=None) -> Check:
    """A responding gateway must identify itself. An optional stopped one is informational."""
    def fail(message):
        return Check("contract:khipu-runtime", "fail", message)

    try:
        payload = _fetch_local_json(base_url, "/runtime.json")
    except (HTTPError, ValueError):
        return fail("Invalid Khipu runtime response")
    except (URLError, TimeoutError, OSError):
        return Check("gateway:khipu", "fail" if expected else "info", "Khipu unavailable at " + base_url)
    if not isinstance(payload, dict):
        return fail("Expected a Khipu runtime object")
    identity = payload.get("identity")
    if identity is None and not expected and payload.get("contract") == KHIPU_CONTRACTS["runtime"]:
        version = payload.get("version")
        if version != REPOSITORIES["khipu"].version:
            return fail("Missing or incompatible legacy Khipu version")
        return Check("contract:khipu-runtime", "pass", f"Khipu {version} (legacy contract only)")
    if not isinstance(identity, dict) or identity.get("contract") != "centaur/runtime-identity/v1" or identity.get("service") != "khipu":
        return fail("Missing or incompatible Khipu runtime identity")
    if "contract" in payload and payload["contract"] != KHIPU_CONTRACTS["runtime"]:
        return fail("Conflicting runtime contracts")
    version = identity.get("source_version")
    versions = identity.get("distribution_versions")
    required = (expected or {}).get("versions") or {
        "akousma": REPOSITORIES["earworm"].distribution_version,
        "akousmata": REPOSITORIES["akousmata"].distribution_version,
        "akouo-contract": REPOSITORIES["akouo"].distribution_version,
    }
    if (version != (expected or {}).get("version", REPOSITORIES["khipu"].version)
            or not isinstance(versions, dict) or versions.get("sonicfield-khipu") != version
            or any(versions.get(k) != v for k, v in required.items())
            or _nested_value(identity, "local_packages", "status") != "verified"):
        return fail("Unverified or incompatible installed Khipu packages")
    if not re.fullmatch("[0-9a-f]{64}", str(identity.get("source_sha256", ""))):
        return fail("Missing Khipu source digest")
    if _nested_value(payload, "served_artifact", "status") != "verified":
        return fail("Khipu frontend bytes are unverified")
    if expected and (identity["source_sha256"] != expected["source_sha256"]
                     or _nested_value(payload, "served_artifact", "inputs_sha256") != expected["inputs_sha256"]):
        return fail("Running source or frontend differs from the installed selection")
    if workspace is not None and (payload.get("owner_controls") is not True
            or payload.get("workspace_mode") != "workspace"
            or any(not workspace.get(k) or _nested_value(payload, "workspace", k) != workspace[k]
                   for k in ("id", "generation"))):
        return fail("Khipu owner controls or active workspace generation mismatch")
    return Check("contract:khipu-runtime", "pass", f"Khipu {version} verified at {base_url}")


def _check_germ_interoperability(state: Mapping[str, object]) -> Check:
    matches = (
        state.get("germ_interoperability") == germ_interoperability_metadata()
    )
    return Check(
        "state:germ-interoperability",
        "pass" if matches else "warn",
        "GERM interoperability compatibility set recorded"
        if matches
        else "missing or stale GERM interoperability compatibility set",
        "Rerun `listening-stack install` with this installer to record the current GERM boundaries."
        if not matches
        else "",
    )
