"""Offline, explicit research provisioning of reviewed deep specialists."""

import argparse
import fcntl
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

from .atomic import publish
from .omni_fixture import render
from .specialists import sha


def encode(value):
    return (json.dumps(value, indent=2, allow_nan=False) + "\n").encode()


def acquire(root, source, repository, revision, variant="omni"):
    from oida.specialists import omni

    spec = omni.recipe(variant)
    if (repository, revision) != (spec.repository, spec.revision):
        raise ValueError("Unreviewed upstream identity")
    names = {
        str(p.relative_to(source))
        for p in source.rglob("*")
        if ".cache" not in p.relative_to(source).parts and not p.is_dir()
    }
    # Source snapshots can also include illustrations, the alternate
    # monolithic AF3 export and optional adapter files. Never stage them implicitly.
    extras = names - set(spec.files)
    if variant != "omni":
        extras = {
            n for n in extras if not (n.startswith("static/") and n.endswith(".png"))
        }
    if variant in {"standard", "think"}:
        extras.discard("model.safetensors")
    if variant == "standard":
        extras -= set(omni.recipe("think").files) - set(spec.files)
    if extras or set(spec.files) - names:
        raise ValueError("Unexpected or incomplete snapshot")
    root.mkdir(mode=0o700)
    model = root / "model"
    model.mkdir()
    for name, expected in spec.files.items():
        src = source / name
        if src.resolve() != source.resolve() / name or not src.is_file():
            raise ValueError("Expected regular local model files")
        (model / name).parent.mkdir(parents=True, exist_ok=True)
        copied = Path(shutil.copyfile(src, model / name))
        if sha(copied) != expected:
            raise ValueError("Upstream hash mismatch")
    omni.model_files(model, variant)
    publish(root / "license-review.json", encode(omni.review(variant)))


def build(root, variant="omni"):
    from oida.specialists import omni

    requirements = Path(__file__).with_name("omni-requirements.txt")
    if sha(requirements) != omni.LOCK or json.loads(
        (root / "license-review.json").read_text()
    ) != omni.review(variant):
        raise ValueError("Invalid review or dependency pin")
    venv = root / "env"
    if venv.exists() or venv.is_symlink():
        raise FileExistsError(venv)
    python = venv / "bin/python"

    def uv(*args):
        return subprocess.check_output(["uv", "--no-config", "--offline", *args])

    uv("venv", "--python", "3.13.18", venv)
    if sha(python.resolve()) != omni.PYTHON:
        raise ValueError("Unreviewed interpreter")
    uv(
        "pip",
        "sync",
        "--only-binary",
        ":all:",
        "--link-mode",
        "copy",
        "--python",
        python,
        requirements,
    )
    frozen = uv("pip", "freeze", "--python", python)
    if (
        frozen != requirements.read_bytes()
        or omni.package_digest(venv / "lib", sha) != omni.PACKAGES
    ):
        raise ValueError("Worker environment differs from reviewed payload")
    publish(root / "environment.lock", frozen)


def validate(root, variant="omni"):
    from oida.specialists import omni
    from oida.specialists.runtime import Specialists

    if (root / "validation.json").exists() or (root / omni.FIXTURE).exists():
        raise FileExistsError("Use a fresh release directory")
    data, view = render()
    if hashlib.sha256(data).hexdigest() != omni.SOURCE or view != omni.VIEW:
        raise ValueError("Reference fixture differs")
    publish(root / omni.FIXTURE, data)
    owner = Specialists(isolated=True)
    report = omni.probe(owner, root, variant)
    publish(root / "validation.json", encode(report))
    entry = omni.deployment(root, report, sha(root / "validation.json"))
    publish(root / "candidate.json", encode({"deployments": [entry]}), check=reopen)


def reopen(path):
    from oida.specialists.runtime import Specialists

    value = json.loads(path.read_bytes())
    rows = value["deployments"]
    owner = Specialists(str(path), isolated=True)
    if owner.errors or not rows or len(owner.entries) != len(rows):
        raise ValueError("Owner did not admit the complete selection")
    return value


def merge(previous, entry, replace):
    rows = list(previous["deployments"])
    for i, row in enumerate(rows):
        if row["manifest"]["id"] == entry["manifest"]["id"]:
            if not replace or row["task"] != entry["task"]:
                raise ValueError(
                    "Replacement requires the same task and explicit approval"
                )
            rows[i] = entry
            break
    else:
        if replace:
            raise ValueError("Expected an existing deployment")
        rows.append(entry)
    return {**previous, "deployments": rows}


def select(root, target, *, replace=False, rollback=None, variant=None):
    from oida.specialists import omni

    if target.is_symlink() or target.resolve().is_relative_to(root):
        raise ValueError("Selection must be a separate regular file")
    with target.with_suffix(target.suffix + ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        prior = target.read_bytes() if target.exists() else None
        if rollback is not None:
            if (
                prior is None
                or len(rollback) != 64
                or any(c not in "0123456789abcdef" for c in rollback)
            ):
                raise ValueError("Invalid rollback digest")
            data = target.with_name(target.name + "." + rollback).read_bytes()
            if hashlib.sha256(data).hexdigest() != rollback:
                raise ValueError("Rollback changed")
        else:
            previous = reopen(target) if prior is not None else {"deployments": []}
            (entry,) = reopen(root / "candidate.json")["deployments"]
            if entry.get("provisioning") != omni.CONTRACT or entry["receipt"] != str(
                root / "validation.json"
            ):
                raise ValueError("Candidate belongs to another release")
            if variant is not None and entry.get("variant") != variant:
                raise ValueError("Candidate variant differs from selection")
            data = encode(merge(previous, entry, replace))

        def check(path):
            reopen(path)
            if prior is not None:
                key = hashlib.sha256(prior).hexdigest()
                backup = target.with_name(target.name + "." + key)
                if backup.exists():
                    if backup.read_bytes() != prior:
                        raise ValueError("Existing backup differs")
                else:
                    publish(backup, prior)
                print("Previous selection SHA-256", key)
            if (target.read_bytes() if target.exists() else None) != prior:
                raise ValueError("Selection changed concurrently")

        publish(target, data, check=check)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--variant", choices=("omni", "standard", "think", "music"), default="omni"
    )
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--noncommercial-research", action="store_true", required=True)
    sub = parser.add_subparsers(dest="action", required=True)
    acquire_args = sub.add_parser("acquire")
    acquire_args.add_argument("--source", type=Path, required=True)
    for key in ("repository", "revision"):
        acquire_args.add_argument("--" + key, required=True)
    sub.add_parser("build")
    sub.add_parser("validate")
    for action in ("promote", "rollback", "verify"):
        p = sub.add_parser(action)
        p.add_argument("--selection", type=Path, required=True)
        if action == "rollback":
            p.add_argument("--digest", required=True)
        if action == "promote":
            p.add_argument("--replace", action="store_true")
    args = parser.parse_args()
    os.environ["OIDA_RESEARCH_PROFILE"] = "noncommercial_research"
    os.umask(0o077)
    root = args.root.resolve()
    if args.action == "acquire":
        acquire(root, args.source, args.repository, args.revision, args.variant)
    elif args.action == "build":
        build(root, args.variant)
    elif args.action == "validate":
        validate(root, args.variant)
    elif args.action == "verify":
        reopen(args.selection)
    else:
        select(
            root,
            args.selection,
            replace=getattr(args, "replace", False),
            rollback=getattr(args, "digest", None),
            variant=args.variant,
        )
    print(args.action, "passed")


if __name__ == "__main__":
    main()
