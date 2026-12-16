"""No subprocesses, model downloads, or occupied ports required."""

import json

import pytest
from listening_stack import cli, doctor, integrated
from listening_stack.installer import Installer, Selection
from listening_stack.system import Runner


@pytest.fixture
def current():
    expected = dict(
        version="0.15.1", versions=integrated.SHARED, source_sha256="a" * 64, inputs_sha256="b" * 64
    )
    workspace = dict(id="testing", generation="current")
    payload = dict(
        identity=dict(
            contract="centaur/runtime-identity/v1",
            service="khipu",
            source_version=expected["version"],
            distribution_versions={"sonicfield-khipu": expected["version"], **integrated.SHARED},
            source_sha256=expected["source_sha256"],
            local_packages=dict(status="verified"),
        ),
        served_artifact=dict(status="verified", inputs_sha256=expected["inputs_sha256"]),
        workspace_mode="workspace",
        owner_controls=True,
        workspace=workspace.copy(),
    )
    return expected, workspace, payload


@pytest.mark.parametrize(
    "drift",
    [
        None,
        "empty",
        "array",
        "source",
        "distribution",
        "artifact",
        "generation",
        "owner_controls",
        "contract",
    ],
)
def test_doctor_requires_running_selection_and_workspace(monkeypatch, current, drift):
    expected, workspace, payload = current
    if drift == "empty":
        payload = {}
    elif drift == "array":
        payload = []
    elif drift == "source":
        payload["identity"]["source_sha256"] = "f" * 64
    elif drift == "distribution":
        payload["identity"]["distribution_versions"]["akousma"] = "0.11.2"
    elif drift == "artifact":
        payload["served_artifact"]["inputs_sha256"] = "c" * 64
    elif drift == "generation":
        payload["workspace"]["generation"] = "old"
    elif drift == "owner_controls":
        payload["owner_controls"] = False
    elif drift == "contract":
        payload["contract"] = "foreign"
    monkeypatch.setattr(doctor, "_fetch_local_json", lambda *_: payload)
    check = doctor._check_khipu_runtime_contract("http://127.0.0.1", expected, workspace)
    assert check.status == ("pass" if drift is None else "fail")


def test_unreachable_managed_khipu_is_not_a_stopped_optional_gateway(monkeypatch, current):
    def unavailable(*_):
        raise TimeoutError()

    monkeypatch.setattr(doctor, "_fetch_local_json", unavailable)
    assert doctor._check_khipu_runtime_contract("http://127.0.0.1").status == "info"
    assert doctor._check_khipu_runtime_contract("http://127.0.0.1", *current[:2]).status == "fail"


def test_managed_owner_checks_storage_and_generation(monkeypatch):
    running = dict(
        active=dict(id="testing", generation="now"), expected_bindings={"germ": "ab" * 32}
    )
    payload = dict(
        contract="centaur/owner-identity/v1",
        owner="germ",
        mode="workspace",
        workspace_id="testing",
        generation="now",
        binding="ab" * 32,
    )
    monkeypatch.setattr(doctor, "_fetch_local_json", lambda *_: payload)
    assert doctor._check_managed_owner("germ", 5178, running).status == "pass"
    for field in payload:
        value = payload[field]
        payload[field] = "other"
        assert doctor._check_managed_owner("germ", 5178, running).status == "fail"
        payload[field] = value


def test_install_is_explicit_and_runtime_has_one_supervisor(tmp_path):
    with pytest.raises(SystemExit) as result:
        cli.main(["install", "--component", "integrated", "--root", str(tmp_path / "app"), "--yes"])
    assert result.value.code == 1
    with pytest.raises(ValueError, match="single supervisor"):
        integrated.supervise(tmp_path, "start", "germ", {})
    assert not list(tmp_path.iterdir())


def test_only_distinct_ports_can_be_changed(tmp_path):
    config = tmp_path / ".listening-stack/stack.toml"
    config.parent.mkdir()
    default = integrated.configuration(tmp_path)
    config.write_text(default.replace("5188", "15188"))
    assert integrated.managed_ports(tmp_path)["khipu"] == 15188
    for invalid in (
        default.replace("5188", "5178"),
        default.replace("stub", "mac-mps"),
        default.replace("/src/germ", "/other"),
        default.replace("5188", "true"),
    ):
        config.write_text(invalid)
        with pytest.raises(ValueError):
            integrated.managed_ports(tmp_path)


def test_source_selection_dry_run_and_changed_byte_refusal(tmp_path, monkeypatch):
    candidate = tmp_path / "candidate"
    target = tmp_path / "installation"
    rows = {}
    for owner in integrated.source_keys("integrated"):
        file = candidate / "sources" / owner / "README"
        file.parent.mkdir(parents=True)
        file.write_bytes(b"reviewed")
        files = {"README": {"sha256": integrated.sha(b"reviewed"), "mode": 0o644}}
        rows[owner] = dict(
            files=files,
            source_inputs_sha256=integrated.sha(
                json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
            ),
        )
    inventory = json.dumps(rows).encode()
    (candidate / "source-inventory.json").write_bytes(inventory)
    (candidate / "selection.json").write_text(
        json.dumps(
            dict(
                contract="listening-stack/source-selection/v1",
                status="source-ready",
                published=False,
                source_inventory_sha256=integrated.sha(inventory),
            )
        )
    )
    monkeypatch.setattr(integrated, "packages", lambda *_: {})
    runner = Runner(dry_run=True, quiet=True)
    assert integrated.install_candidate(candidate, target, runner)["models"] == []
    assert not target.exists()
    file.write_bytes(b"changed")
    with pytest.raises(ValueError, match="Changed local source"):
        integrated.install_candidate(candidate, target, runner)
    assert not target.exists()


def test_existing_readers_are_rebuilt_before_install(tmp_path, monkeypatch):
    directory = tmp_path / "src/khipu"
    for folder in ("scripts", "dist", "dist-artifact", "node_modules"):
        (directory / folder).mkdir(parents=True)
    (directory / "scripts/build_frontends.mjs").touch()
    runner = Runner(dry_run=True, quiet=True)
    commands = []
    monkeypatch.setattr(runner, "run", lambda cmd, cwd: commands.append((cmd, cwd)))
    installer = Installer(Selection("khipu", [], [], "mock", tmp_path), runner)
    installer._sync_applications()
    assert [cmd[1] for cmd, cwd in commands if cwd == directory] == [
        "ci",
        "scripts/build_frontends.mjs",
        "sync",
    ]
