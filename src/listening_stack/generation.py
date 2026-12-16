"""Admit an evaluated, pinned ACE-Step deployment without replacing Stable Audio."""

from pathlib import Path
import hashlib
import json
import subprocess
from listening_stack.atomic import publish

PIN = "19671f406d603126926c1b7e2adc169acbcade22"
RUNTIME = "ca1e85fe9430179831e6bc6be790c332190a3866"


def sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def contract(germ):
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "ace_contract", germ.resolve() / "server/ace/contract.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def render(root, germ, out):
    import os
    import time
    from tempfile import TemporaryDirectory

    c = contract(germ)
    worker = germ / "server/ace/worker.py"
    worker_hash = sha(worker)
    env = {
        key: os.environ[key] for key in ("PATH", "HOME", "TMPDIR") if key in os.environ
    }
    env.update(HF_HUB_OFFLINE="1", PYTHONDONTWRITEBYTECODE="1")
    out.mkdir()
    for name, mode, fields in c.cases(out):
        parent = sha(out / "text.wav") if "input_audio_path" in fields else None
        print("Rendering", name, flush=True)
        with TemporaryDirectory() as directory:
            tmp = Path(directory)
            req, receipt, audio = (
                tmp / "request.json",
                tmp / "receipt.json",
                tmp / "output.wav",
            )
            req.write_text(
                json.dumps(
                    dict(
                        checkpoints=str(root / "checkpoints"),
                        output=str(audio),
                        mode=mode,
                        request=fields,
                    )
                )
            )
            start = time.monotonic()
            subprocess.run(
                [root / ".venv/bin/python", "-IB", worker, req, receipt],
                cwd=tmp,
                env=env,
                check=True,
                timeout=c.LIMITS["max_job_seconds"],
            )
            wall = time.monotonic() - start
            if parent and parent != sha(out / "text.wav"):
                raise ValueError("Parent changed")
            result = json.loads(receipt.read_text())
            if result["worker_sha256"] != worker_hash or sha(worker) != worker_hash:
                raise ValueError("Worker changed")
            row = dict(
                case=name, mode=mode, request=fields, wall_seconds=wall, receipt=result
            )
            audio.replace(out / (name + ".wav"))
            publish(out / (name + ".json"), json.dumps(row, indent=2).encode())
            print(name, wall, result, flush=True)


def checkout(root):
    def git(*args):
        return subprocess.check_output(
            ["git", *args], cwd=root / "upstream", text=True
        ).strip()

    if git("rev-parse", "HEAD") != RUNTIME or git("status", "--porcelain"):
        raise ValueError("Runtime checkout changed")


def evaluate(root, germ):
    root, germ = root.resolve(), germ.resolve()
    checkout(root)
    c = contract(germ)
    before = c.runtime(root, germ)
    out = root / "evaluation"
    render(root, germ, out)
    data, after = c.report(root, germ, out)
    if before != after:
        raise ValueError("Runtime changed during evaluation")
    checkout(root)
    target = out / "report.json"
    publish(target, json.dumps(data, indent=2, allow_nan=False).encode())
    return target


def prepare(root: Path, germ: Path, evaluation: Path):
    root, germ, evaluation = root.resolve(), germ.resolve(), evaluation.resolve()
    upstream = json.loads((root / "upstream.json").read_text())
    if upstream["revision"] != PIN or upstream["runtime_commit"] != RUNTIME:
        raise ValueError("Unreviewed ACE-Step revision")
    worker = germ / "server/ace/worker.py"
    data = json.loads(evaluation.read_text())
    if data["worker_sha256"] != sha(worker):
        raise ValueError("Worker differs from evaluation")
    if len(data["rows"]) != 4:
        raise ValueError("Required generation evaluations did not pass")
    checkout(root)
    value = contract(germ).admission(root, germ, evaluation)
    target = root / "deployment.json"
    publish(target, json.dumps(value, indent=2, allow_nan=False).encode())
    return target


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=["build", "evaluate", "prepare"], nargs="?", default="prepare"
    )
    for key in ("root", "germ", "evaluation", "source"):
        parser.add_argument("--" + key, type=Path, required=key in ("root", "germ"))
    args = parser.parse_args()
    if args.action == "build":
        from listening_stack.ace_build import build

        if not args.source:
            parser.error("build requires --source")
        build(args.root, args.source, args.germ)
    elif args.action == "evaluate":
        print(evaluate(args.root, args.germ))
    else:
        print(
            prepare(
                args.root,
                args.germ,
                args.evaluation or args.root / "evaluation/report.json",
            )
        )


if __name__ == "__main__":
    main()
