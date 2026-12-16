"""Build the reviewed local Turbo bundle from pre-existing offline inputs."""

import json
from pathlib import Path
import shutil
import subprocess


from listening_stack.generation import RUNTIME, contract


def run(*cmd, cwd=None):
    return subprocess.check_output(cmd, cwd=cwd, text=True).strip()


def resolve(export, source, environment):
    from packaging.markers import Marker

    requirements, excluded = [], []
    for line in export.splitlines():
        if not line or line.lstrip().startswith("#"):
            continue
        name, _, marker = line.partition(";")
        name = name.strip()
        local = name.startswith((".", "/", "file:")) or " @ file:" in name
        if marker and not Marker(marker.strip()).evaluate(environment=environment):
            if local:
                excluded.append(
                    dict(
                        dependency=name,
                        marker=marker.strip(),
                        reason="marker evaluated false",
                    )
                )
            continue
        if local:
            ref = name.split(" @ ")[-1].removeprefix("file:")
            path = (source / ref).resolve()
            if not path.is_relative_to(source) or not path.exists():
                raise ValueError("Unresolved required local dependency")
            name = str(path)
        requirements.append(name)
    return requirements, excluded


def build(root, source, germ):
    root, source = root.resolve(), source.resolve()
    if root.exists():
        raise FileExistsError("Build into a fresh directory")
    if run("git", "rev-parse", "HEAD", cwd=source / "upstream") != RUNTIME or run(
        "git", "--no-optional-locks", "status", "--porcelain", cwd=source / "upstream"
    ):
        raise ValueError("Expected the clean pinned runtime checkout")
    root.mkdir(parents=True)
    contract(germ).check_inventory(json.loads((source / "upstream.json").read_text()))
    upstream = root / "upstream"
    run("git", "clone", "--no-local", "--no-checkout", source / "upstream", upstream)
    run("git", "checkout", "--detach", RUNTIME, cwd=upstream)
    run("git", "remote", "remove", "origin", cwd=upstream)
    if run("git", "rev-parse", "HEAD", cwd=upstream) != RUNTIME:
        raise ValueError("Wrong runtime")
    venv = root / ".venv"
    run("uv", "venv", "--offline", "--python", "3.12", venv)
    python = venv / "bin/python"
    env = json.loads(
        run(
            python,
            "-I",
            "-c",
            'import sys,json,platform;print(json.dumps(dict(sys_platform=sys.platform,platform_machine=platform.machine(),python_full_version=platform.python_version(),python_version="3.12")))',
        )
    )
    if (env["sys_platform"], env["platform_machine"]) != ("darwin", "arm64"):
        raise ValueError("Unqualified target")
    export = run(
        "uv",
        "export",
        "--offline",
        "--frozen",
        "--no-hashes",
        "--no-emit-project",
        "--no-dev",
        cwd=upstream,
    )
    reqs, excluded = resolve(export, upstream, env)
    if [Path(e["dependency"]).name for e in excluded] != ["nano-vllm"]:
        raise ValueError("Unexpected excluded dependencies")
    (root / "markers.json").write_text(
        json.dumps(dict(environment=env, excluded=excluded), indent=2)
    )
    (root / "requirements.export.txt").write_text("\n".join(reqs) + "\n")
    run(
        "uv",
        "pip",
        "install",
        "--offline",
        "--python",
        python,
        "--no-deps",
        "-r",
        root / "requirements.export.txt",
        upstream,
        cwd=upstream,
    )
    run("uv", "pip", "check", "--python", python)
    frozen = run("uv", "pip", "freeze", "--python", python)
    (root / "requirements.lock").write_text(frozen + "\n")
    c = contract(germ)
    manifest = json.loads((source / "upstream.json").read_text())
    c.check_inventory(manifest)
    for item in manifest["files"]:
        name = item["rfilename"]
        dest = root / "checkpoints" / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        src = source / "checkpoints" / name
        if name in c.SYNCED:
            src = upstream / "acestep/models/turbo" / dest.name
        shutil.copyfile(src, dest)
    (root / "upstream.json").write_text(json.dumps(manifest, indent=2))
    (root / "license-review.json").write_text(json.dumps(c.REVIEW, indent=2))
    c.verify_components(root, manifest)
    (root / "reconciliation.json").write_text(
        json.dumps(
            dict(
                source="acestep/models/turbo", runtime_commit=RUNTIME, sha256=c.SYNCED
            ),
            indent=2,
        )
    )
