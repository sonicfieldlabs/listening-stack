"""Smoke-test the two local source owners and MCP in disposable homes without weights."""

import argparse
import base64
from io import BytesIO
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory


def probe(owner):
    from fastapi.testclient import TestClient
    import numpy as np
    import soundfile as sf

    attempts = []

    def deny(sock, address):
        if sock.family in {socket.AF_INET, socket.AF_INET6}:
            attempts.append(True)
            raise AssertionError("Outbound connection attempted")
        return original(sock, address)

    original = socket.socket.connect
    socket.socket.connect = deny
    if owner == "oida":
        from oida.server import create_app

        app = create_app()
    else:
        from server.main import app
    with TestClient(
        app, base_url="http://127.0.0.1:8765" if owner == "oida" else "http://127.0.0.1:5178"
    ) as client:
        status = client.get("/health")
        status.raise_for_status()
        assert not status.json()["admission"]["residency"]["models"]
        if owner == "oida":
            assert status.json()["profile"] == "stub"
            response = client.post(
                "/mcp/",
                headers={"accept": "application/json, text/event-stream"},
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2025-06-18",
                        "capabilities": {},
                        "clientInfo": {"name": "offline-test", "version": "1"},
                    },
                },
            )
            response.raise_for_status()
            assert "serverInfo" in response.json()["result"]
            audio = BytesIO()
            sf.write(audio, np.sin(np.arange(16000) * 0.1), 16000, format="WAV")
            body = {"model_id": "mock", "wav_base64": base64.b64encode(audio.getvalue()).decode()}
            for route in ("speech-quality", "aesthetics"):
                a, b = [client.post("/judge/" + route, json=body) for _ in range(2)]
                a.raise_for_status()
                assert a.json() == b.json() and a.json()["mock"]
        else:
            assert status.json()["active_provider"] == "mock"
            assert not status.json()["models_loaded"]
        assert not client.get("/health").json()["admission"]["residency"]["models"]
    assert not attempts
    assert not ({"torch", "onnxruntime", "tensorflow", "transformers", "mlx"} & sys.modules.keys())
    assert not list(Path(os.environ["HF_HOME"]).rglob("*.safetensors"))
    print(owner, "offline startup passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--sources", type=Path, default=Path.cwd())
    parser.add_argument("--owner", choices=("germ", "oida"))
    args = parser.parse_args()
    if args.owner:
        probe(args.owner)
    else:
        sources = args.sources.resolve()
        for owner in ("oida", "germ"):
            with TemporaryDirectory() as tmp:
                home = Path(tmp)
                env = {
                    key: os.environ[key] for key in ("PATH", "TMPDIR", "LANG") if key in os.environ
                }
                env.update(
                    HOME=tmp,
                    HF_HOME=str(home / "hub"),
                    OIDA_DATA_DIR=str(home / "data"),
                    OIDA_AUDIO_DIR=str(home / "audio"),
                    GERM_OUTPUT_DIR=str(home / "output"),
                    AKOUSMATA_PATH=str(home / "library"),
                    LISTENINGSTACK_RESOURCE_DIR=str(home / "leases"),
                    OIDA_MOSS_PREWARM="1",
                    AKOUSMATA_WATCHER="0",
                    PYTHON_DOTENV_DISABLED="1",
                    PYTHONPATH=os.pathsep.join(
                        map(
                            str,
                            [
                                sources / owner,
                                sources / "earworm/packages/py-akousma",
                                sources / "akousmata",
                            ],
                        )
                    ),
                )
                subprocess.run(
                    [
                        sources / owner / ".venv/bin/python",
                        Path(__file__).resolve(),
                        "--owner",
                        owner,
                    ],
                    cwd=tmp,
                    env=env,
                    timeout=90,
                    check=True,
                )
