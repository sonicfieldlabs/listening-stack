"""Explicit offline technical qualification of pinned research bundles.

The operator supplies model directories, an isolated venv, its requirements.lock
and a ten-second fixture. This command never fetches weights or changes daemon
configuration. Only completed probes are published in the local profiles.
"""

import argparse
import json
import math
import os
from pathlib import Path
import platform
import re
import subprocess
import tempfile
import time

from .acoustic import digest, identity


# Repo, revision, checkpoint, SHA-256, license, sample rate, projection width.
PINS = {
    "clap-local": (
        "laion/larger_clap_general",
        "ada0c23a36c4e8582805bb38fec3905903f18b41",
        "pytorch_model.bin",
        "314eb00cce6ad68d25237b8446b659ccdb136ed4672c1bca470f142f72455026",
        "Apache-2.0",
        48000,
        512,
    ),
    "mert-95m": (
        "m-a-p/MERT-v1-95M",
        "12af15fef9d0ac838c3f475bfbbf26d2060dd4f5",
        "pytorch_model.bin",
        "a2b8b747f72c06e0595aeae41ae5473f4364938c6b39b2c58be38c48e6bd3fcd",
        "CC-BY-NC-4.0",
        24000,
        768,
    ),
    "muq": (
        "OpenMuQ/MuQ-large-msd-iter",
        "0562a57814f6f8bbd9fdea0a25921a2fce1a841a",
        "model.safetensors",
        "273febab2be02872c37d2c37e48a9d6c52c1c9392f3eeeabd498efa281ccb7a6",
        "CC-BY-NC-4.0",
        24000,
        1024,
    ),
    "muq-mulan": (
        "OpenMuQ/MuQ-MuLan-large",
        "2e01c796b71dca71b45251384c04cd7b237c9020",
        "pytorch_model.bin",
        "d42ae3f7cb9b66759ee0089ddc70e2f28b130c2d8ba621457358272d32dd0444",
        "CC-BY-NC-4.0",
        24000,
        512,
    ),
    "audiobox-aesthetics": (
        "facebook/audiobox-aesthetics",
        "9b1dd8e5df9af7216e836a98974fe3b82c56ded6",
        "checkpoint.pt",
        "a4931a7a01c3e6733352e9d85371835f03bf9135f8b31e1583c23538811d4a32",
        "CC-BY-4.0",
        16000,
        0,
    ),
    "dnsmos-p835": (
        "microsoft/DNS-Challenge",
        "785ab12275d5cf9341c5e946b0eee9f8825ece3b",
        "sig_bak_ovr.onnx",
        "269fbebdb513aa23cddfbb593542ecc540284a91849ac50516870e1ac78f6edd",
        "CC-BY-4.0",
        16000,
        0,
    ),
}
XLM = dict(
    id="FacebookAI/xlm-roberta-base",
    revision="e73636d4f797dec63c3081bb6ed5c7b0bb3f2089",
    sha256="6fd4797bc397c3b8b55d6bb5740366b57e6a3ce91c04c77f22aafc0c128e6feb",
)
CUSTOM_CODE = {
    "configuration_MERT.py": "ae0ec2bab8f59c724ba9878a7c20b67210189536ea62d34a56775968e9decb03",
    "modeling_MERT.py": "6c3ee73cef6f0c30ef494f88d96f891fa6925ffe663fa391b512f4b57abecc6c",
}


def write(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, allow_nan=False))
    tmp.chmod(0o600)
    tmp.replace(path)


def encoder_id(value):
    if (
        not isinstance(value, str)
        or value == "mock"
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.@-]{0,119}", value)
    ):
        raise ValueError("Invalid embedding deployment ID")
    return value


def qualify(root, sources, name, research=False, *, deployment_id=None):
    repo, revision, weight, sha, license, rate, dim = PINS[name]
    if deployment_id is not None:
        encoder_id(deployment_id)
        if not dim:
            raise ValueError("Only encoders accept an alternate deployment ID")
    noncommercial = "NC" in license
    if noncommercial and not research:
        raise ValueError("Noncommercial weights require --local-research")
    model = root / "bundles" / name
    checkpoint = model / weight
    if digest(checkpoint) != sha:
        raise ValueError("Unexpected checkpoint hash")
    if name == "mert-95m":
        if {p.name: digest(p) for p in model.glob("*.py")} != CUSTOM_CODE:
            raise ValueError("MERT custom code has not been reviewed at this revision")
    components = [dict(id=repo, revision=revision, sha256=sha)]
    companions = {}
    if name == "muq-mulan":
        companions = {i: str(model.parent / i) for i in ("muq", "xlm-roberta-base")}
        muq = PINS["muq"]
        if (
            digest(model.parent / "muq" / muq[2]) != muq[3]
            or digest(model.parent / "xlm-roberta-base/model.safetensors")
            != XLM["sha256"]
        ):
            raise ValueError("Unverified MuLan companion")
        components.extend([dict(id=muq[0], revision=muq[1], sha256=muq[3]), XLM])
    dns = name == "dnsmos-p835"
    dual = name in {"clap-local", "muq-mulan"}
    task = "embed_audio" if dim else "speech_quality" if dns else "aesthetics"
    worker = (
        sources
        / "akousmata/akousmata_app/acoustic"
        / ("worker.py" if name == "clap-local" else "music_worker.py")
        if dim
        else sources
        / "oida/oida/specialists"
        / ("quality_worker.py" if dns else "aesthetics_worker.py")
    )
    review = model / ("LICENSE" if dns else "README.md")
    python = root / "venv/bin/python"
    lock = root / "requirements.lock"
    fixture = root / "probe.wav"
    if dim:
        items = [dict(path=str(fixture), seconds=10)]
        if dual:
            items.append({"text": "a ringing tone and intermittent noise"})
        if name == "muq-mulan":
            items.append({"text": "持续的音调和间歇的噪声"})
        request = dict(
            adapter=name, model=str(model), companions=companions, items=items
        )
    else:
        request = dict(checkpoint=str(checkpoint), path=str(fixture), task=task)
    files = [worker, python.resolve(), lock, review]
    for folder in [model, *map(Path, companions.values())]:
        files.extend(p for p in folder.iterdir() if p.is_file())
    site = next((root / "venv/lib").glob("python*/site-packages"))
    for package in ("muq", "audiobox_aesthetics", "transformers/models/clap"):
        files.extend((site / package).rglob("*.py"))
    hashes = {str(p): digest(p) for p in set(files)}
    with tempfile.TemporaryDirectory() as temp:
        temp = Path(temp)
        write(temp / "request.json", request)
        env = {k: v for k, v in os.environ.items() if k in {"PATH", "TMPDIR", "HOME"}}
        env.update(
            HF_HUB_OFFLINE="1",
            TRANSFORMERS_OFFLINE="1",
            HF_HOME=str(temp),
            PYTHONDONTWRITEBYTECODE="1",
            TOKENIZERS_PARALLELISM="false",
            OMP_NUM_THREADS="2",
        )
        start = time.monotonic()
        subprocess.run(
            [python, worker, temp / "request.json", temp / "result.json"],
            cwd=temp,
            env=env,
            timeout=180,
            check=True,
        )
        elapsed = time.monotonic() - start
        value = json.loads((temp / "result.json").read_text())
    if dim:
        if (
            len(value["items"]) != len(items)
            or value["items"][0]["receipt"]["end_seconds"] != 10
        ):
            raise ValueError("Expected complete fixture and all modalities")
        for row in value["items"]:
            if len(row["vector"]) != dim or not math.isclose(
                math.hypot(*row["vector"]), 1, rel_tol=1e-4
            ):
                raise ValueError("Invalid projection")
        view = value["items"][0]["receipt"]
    else:
        keys = ("sig", "bak", "ovrl") if dns else ("PQ", "PC", "CE", "CU")
        if value["duration_seconds"] != 10 or not all(
            math.isfinite(value["result"]["hypotheses"][0][k]) for k in keys
        ):
            raise ValueError("Invalid judge result")
        view = value
    if view["source_sha256"] != digest(fixture) or any(
        digest(k) != v for k, v in hashes.items()
    ):
        raise ValueError("Fixture or artifacts changed during validation")
    peak = value["peak_memory_mib"]
    receipt = root / (name + "-validation.json")
    write(
        receipt,
        dict(
            status="passed",
            scope="technical fixture only",
            task=task,
            fixture_sha256=digest(fixture),
            max_input_seconds=10,
            peak_memory_mib=peak,
            checkpoint_sha256=sha,
            model_sha256=sha,
            worker_sha256=digest(worker),
            wall_seconds=elapsed,
            dimensions=dim,
            components=components,
            environment_sha256=digest(lock),
        ),
    )
    hashes[str(receipt)] = digest(receipt)
    backend = "onnx" if dns else value.get("runtime_backend", "cpu")
    gb = math.ceil(peak * 1.3 / 1024)
    profile = dict(
        category="embedding" if dim else "judge",
        repo_or_package=repo,
        backend="onnxruntime"
        if dns
        else "torch"
        if task == "aesthetics"
        else "transformers"
        if name in {"mert-95m", "clap-local"}
        else "muq",
        runtime_backend=backend,
        worker_env="local-analysis",
        license=license,
        license_url=("https://github.com/" if dns else "https://huggingface.co/")
        + repo,
        license_conditions="Local noncommercial research only, attribution required"
        if noncommercial
        else "Retain attribution and component notices",
        commercial_ok=not noncommercial,
        gated_hf=False,
        min_ram_gb=gb,
        est_ram_gb=gb,
        measured_host=f"{platform.system()} {platform.release()} {platform.machine()}",
        sample_rate_hz=rate,
        channels=1,
        modalities=["audio", "text"] if dual else ["audio"],
    )
    manifest = dict(
        contract="earworm/model-deployment/v2",
        id=deployment_id or name,
        adapter=name,
        owner="akousmata" if dim else "oida",
        capabilities=[task, "embed_text"] if dual else [task],
        components=components,
        runtime_revision=digest(worker),
        license_review=digest(review),
        validation_receipt=digest(receipt),
        enabled=True,
        provisioned=True,
        max_input_seconds=10,
        max_output_seconds=0,
        measured_peak_memory_mib=math.ceil(peak),
        profile=profile,
    )
    entry = dict(manifest=manifest, python=str(python), receipt=str(receipt))
    if dim:
        prep = identity(
            {
                Path(k).name: v
                for k, v in hashes.items()
                if k.endswith(".json") and Path(k).parent == model
            }
            | {
                "worker": digest(worker),
                "environment": digest(lock),
                "components": components,
            }
        )
        space = dict(
            model=repo,
            revision=revision,
            preprocessing_sha256=prep,
            dimensions=dim,
            pooling="projected L2" if dual else "last hidden temporal mean L2",
            metric="cosine",
        )
        entry.update(
            space=space,
            artifacts=hashes,
            model=str(model),
            worker=str(worker),
            lock=str(lock),
            companions=companions,
        )
    else:
        entry.update(
            task=task,
            adapter=name,
            repository=repo,
            checkpoint=str(checkpoint),
            files=hashes,
            license=str(review),
            environment_lock=str(lock),
        )
    write(root / (name + "-deployment.json"), entry)
    return entry


def profiles(root, alternates=()):
    encoders, judges = {}, []
    defaults = [root / (name + "-deployment.json") for name in PINS]
    for path, required in [(p, False) for p in defaults] + [
        (Path(p), True) for p in alternates
    ]:
        if not required and not path.is_file():
            continue
        entry = json.loads(path.read_text())
        if "space" not in entry and not required:
            judges.append(entry)
            continue
        manifest = entry["manifest"]
        key = encoder_id(manifest["id"])
        if (
            "space" not in entry
            or manifest.get("owner") != "akousmata"
            or key in encoders
        ):
            raise ValueError("Expected a distinct, named embedding deployment")
        encoders[key] = str(path.resolve())
    write(root / "embeddings.json", dict(deployments=encoders))
    write(root / "judges.json", dict(deployments=judges))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--sources", type=Path, required=True)
    parser.add_argument("--local-research", action="store_true")
    parser.add_argument("models", nargs="+", choices=PINS)
    parser.add_argument("--alternate", type=Path, action="append", default=[])
    parser.add_argument(
        "--deployment-id", help="Unique ID for one encoder in its own root"
    )
    args = parser.parse_args()
    if args.deployment_id is not None and len(args.models) != 1:
        parser.error("--deployment-id requires one encoder")
    for name in args.models:
        print("Qualifying", name, PINS[name][4], flush=True)
        qualify(
            args.root.resolve(),
            args.sources.resolve(),
            name,
            args.local_research,
            deployment_id=args.deployment_id,
        )
        profiles(args.root.resolve(), args.alternate)
