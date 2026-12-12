"""Qualify a fresh, unpublished installation with a synthetic tone and no playback."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import socket
import struct
import time
import wave
from contextlib import ExitStack
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from listening_stack import runtime
from listening_stack.doctor import run_doctor
from listening_stack.integrated import SERVICES, install_candidate
from listening_stack.system import Runner


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def local_ports():
    ports = {}
    with ExitStack() as stack:
        for name in SERVICES:
            listener = stack.enter_context(socket.socket())
            listener.bind(("127.0.0.1", 0))
            ports[name] = listener.getsockname()[1]
    return ports


def request(port, path, body=None, headers=None):
    url = f"http://127.0.0.1:{port}{path}"
    req = Request(url, headers=headers or {}, data=json.dumps(body).encode() if body else None)
    with urlopen(req, timeout=45) as response:
        require(response.geturl() == url, "Redirected local request")
        return json.load(response)


def handoff(directory, port, workspace, previous_headers):
    tone = directory / "oida-audio/qualification.wav"
    if previous_headers is None:
        with wave.open(str(tone), "wb") as wave_file:
            wave_file.setparams((1, 2, 24000, 0, "NONE", ""))
            wave_file.writeframes(
                b"".join(
                    struct.pack("<h", round(3000 * math.sin(i * math.pi * 440 / 12000)))
                    for i in range(48000)
                )
            )
    digest = hashlib.sha256(tone.read_bytes()).hexdigest()
    body = dict(
        request_id="qualification",
        operation="enhance",
        source=str(tone),
        sha256=digest,
        grant="derive-and-retain",
        model="mock",
        seconds=2,
        consent_granted=True,
    )
    headers = {
        "Content-Type": "application/json",
        "X-Khipu-Generation": workspace["generation"],
        "X-Khipu-Workspace": workspace["id"],
        "X-Khipu-Binding": request(port, "/owner/identity")["binding"],
    }
    if previous_headers is not None:
        try:
            request(port, "/process/handoff", dict(body, request_id="stale"), previous_headers)
        except HTTPError as exc:
            if exc.code != 409:
                raise
        else:
            raise RuntimeError("Stale workspace accepted")
    group = request(port, "/process/handoff", body, headers)["group"]
    require(
        group.get("status") == "done"
        and group.get("source_sha256") == digest
        and group.get("model") == "mock"
        and group.get("outputs"),
        "Invalid mock receipt",
    )
    outputs = directory / "germ/processing/qualification"
    for row in group["outputs"]:
        path = outputs / (row["role"] + ".wav")
        require(
            path.resolve().parent == outputs
            and hashlib.sha256(path.read_bytes()).hexdigest() == row["sha256"],
            "Output digest mismatch",
        )
    return headers, {p.name: p.stat().st_mtime_ns for p in outputs.iterdir()}


def qualify(candidate, root):
    ports = local_ports()
    installed = install_candidate(candidate, root, Runner(quiet=True), ports=ports)
    runs = []
    previous_headers = None
    previous_files = None
    try:
        for _ in range(2):
            started = time.monotonic()
            live = runtime.start(root)
            elapsed = time.monotonic() - started
            active = live["active"]
            require(
                {p["name"] for p in live["processes"] if p["owned_alive"]} == set(SERVICES),
                "Incomplete process group",
            )
            if previous_headers:
                require(
                    active["generation"] != previous_headers["X-Khipu-Generation"]
                    and active["id"] == previous_headers["X-Khipu-Workspace"],
                    "Unexpected restart identity",
                )
            report = run_doctor(root)
            require(report["ok"], "Doctor failed: " + str(report["summary"]))
            require(
                request(ports["khipu"], "/build-status.json")["status"] == "verified",
                "Unverified reader",
            )
            require(request(ports["khipu"], "/api/owner/line")["waiting"] == [], "Unexpected queue")
            require(
                isinstance(request(ports["germ"], "/process/models"), dict)
                and isinstance(request(ports["oida"], "/embeddings/status"), dict),
                "Missing analysis capabilities",
            )
            directory = root / "data/khipu/workspaces" / active["slug"]
            previous_headers, files = handoff(directory, ports["oida"], active, previous_headers)
            if previous_files is not None:
                require(files == previous_files, "Repeated processing rewrote a retained result")
            previous_files = files
            runtime.stop(root)
            require(
                not any(p["owned_alive"] for p in runtime.status(root)["processes"]),
                "Managed process survived stop",
            )
            runs.append(dict(start_seconds=round(elapsed, 3), doctor=report["summary"]))
    finally:
        if any(p["owned_alive"] for p in runtime.status(root)["processes"]):
            runtime.stop(root)
    return dict(
        source_inventory_sha256=installed["source_inventory_sha256"],
        runs=runs,
        handoff="mock",
        replay="unchanged",
        stale_generation="refused",
        stopped=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", required=True, type=Path)
    parser.add_argument("--root", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(qualify(args.candidate.resolve(), args.root.resolve()), indent=2))
