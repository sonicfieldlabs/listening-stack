"""Run a real-time pulsed Khipu session on synthetic audio in a new integrated root."""

import argparse
import json
import math
import signal
import struct
import time
import tomllib
import wave
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from check_integrated import local_ports, require

from listening_stack import runtime
from listening_stack.doctor import run_doctor
from listening_stack.integrated import install_candidate
from listening_stack.system import Runner


def prepare(root, live, seconds, every):
    active = live["active"]
    require(active["slug"] == "testing", "Only the new testing workspace is admissible")
    port = tomllib.loads((root / ".listening-stack/stack.toml").read_text())["ports"][
        "khipu"
    ]
    headers = {
        "X-Khipu-Workspace": active["id"],
        "X-Khipu-Generation": active["generation"],
        "Content-Type": "application/json",
    }

    def request(path, body=None, method=None):
        url = f"http://127.0.0.1:{port}/api/owner/" + path
        req = Request(
            url,
            headers=headers,
            data=json.dumps(body).encode() if body is not None else None,
            method=method,
        )
        try:
            with urlopen(req, timeout=20) as response:
                require(response.geturl() == url, "Unexpected redirect")
                return json.load(response)
        except HTTPError as e:
            raise RuntimeError(f"Owner failed with HTTP {e.code} at {path}") from e

    if request("transport/state")["admission"] == "stopped":
        request("transport/resume", {})
    token = "trial" + str(int(time.time()))
    folder = root / "data/khipu/workspaces" / active["slug"] / "germ" / token
    folder.mkdir()
    for i in range(math.ceil(seconds / every) + 1):
        with wave.open(str(folder / f"{i:04d}.wav"), "wb") as out:
            out.setparams((1, 2, 8000, 0, "NONE", ""))
            out.writeframes(
                b"".join(
                    struct.pack(
                        "<h", round(2400 * math.sin(n * math.pi * (320 + i) / 4000))
                    )
                    for n in range(8000)
                )
            )
    pool = request(
        "pools/" + token,
        {
            "expected_revision": 0,
            "changes": {"name": "Synthetic", "folders": [{"path": str(folder)}]},
        },
        "PUT",
    )
    request("pools/" + token + "/folders/" + pool["folders"][0]["id"] + "/read", {})
    source = {
        "kind": "library",
        "ref": "a" * 64,
        "label": "Synthetic",
        "seconds": 1,
        "model_id": "instruct",
        "route_preset": "signal",
    }
    request(
        "control/presets",
        {
            "id": token,
            "name": "Synthetic",
            "options": {"source": source, "memory": "record"},
        },
    )
    order = {
        "title": "Local endurance",
        "workspace": active["id"],
        "timing": {
            "form": "pulsed",
            "hours": seconds / 3600,
            "pulse": {"listen_seconds": 1, "every_seconds": every},
        },
        "sources": {"pools": [{"pool": token}]},
        "listening": {"preset": token},
        "relay": "private",
    }
    preview = request("sessions/preview", {"order": order})
    started = time.monotonic()
    run = request("sessions/start", {"order": order, "digest": preview["digest"]})
    return request, run["id"], started


def observe(request, identifier, started, seconds, every, emit):
    expected = math.ceil(seconds / every)
    previous = 0
    interval = min(30, every / 5)
    last = started
    while True:
        detail = request("sessions/" + identifier)
        current = time.monotonic()
        count = detail["windows"]
        state = detail["state"]
        emit(
            "sample",
            elapsed=round(current - started, 3),
            windows=count,
            state=state,
            moves=detail["moves"],
            failed=detail["failed"],
            gap=round(current - last, 3),
        )
        require(
            current - last < 2 * interval + 30,
            "Observation gap exceeded the sampling budget",
        )
        require(
            current - started < seconds + 90,
            "Session did not end at the requested time",
        )
        require(state in {"listening", "resting", "ended"}, "Session interrupted")
        require(
            previous <= count <= expected and not detail["failed"],
            "Window loss or failure",
        )
        require(
            count == detail["moves"] and not detail.get("skipped"),
            "Unexpected move count",
        )
        require(current - started < count * every + 60, "Listening stalled")
        if state == "ended":
            require(
                detail["end"] == "time_passed" and current - started >= seconds - 0.05,
                "Premature end",
            )
            require(
                count == expected == detail["sounds"], "Unexpected number of listenings"
            )
            brief = request("sessions/" + identifier + "/brief")
            require(
                brief["session"] == identifier
                and brief["heard"]["windows"] == expected,
                "Brief drift",
            )
            return count
        previous = count
        last = current
        time.sleep(min(interval, max(0.3, seconds - (current - started))))


def qualify(candidate, root, seconds, every, emit):
    installed = install_candidate(
        candidate, root, Runner(quiet=True), ports=local_ports()
    )
    emit("installed", source_inventory_sha256=installed["source_inventory_sha256"])
    try:
        live = runtime.start(root)
        require(run_doctor(root)["ok"], "Initial Doctor failed")
        request, identifier, started = prepare(root, live, seconds, every)
        emit(
            "started",
            seconds=seconds,
            interval=every,
            expected=math.ceil(seconds / every),
        )
        count = observe(request, identifier, started, seconds, every, emit)
        require(run_doctor(root)["ok"], "Final Doctor failed")
    finally:
        runtime.stop(root)
        require(
            not any(p["owned_alive"] for p in runtime.status(root)["processes"]),
            "A managed process survived shutdown",
        )
        emit("stopped")
    emit("passed", windows=count)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", required=True, type=Path)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--journal", required=True, type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--hours", type=int, choices=(8, 24))
    mode.add_argument(
        "--smoke", action="store_true", help="26 seconds, never qualifies as endurance"
    )
    args = parser.parse_args()

    def terminate(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, terminate)
    with args.journal.open("x", encoding="utf-8") as stream:

        def emit(event, **fields):
            entry = dict(at=datetime.now(UTC).isoformat(), event=event, **fields)
            print(json.dumps(entry), file=stream, flush=True)

        try:
            qualify(
                args.candidate.resolve(),
                args.root.resolve(),
                26 if args.smoke else 3600 * args.hours,
                10 if args.smoke else 300,
                emit,
            )
        except BaseException as exc:
            emit("failed", kind=type(exc).__name__)
            raise


if __name__ == "__main__":
    main()
