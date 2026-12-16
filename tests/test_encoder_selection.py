import json

import pytest

from listening_stack.analysis import profiles


def test_explicit_alternate_and_duplicate_protection(tmp_path):
    base = tmp_path / "clap-local-deployment.json"
    alt = tmp_path / "other.json"

    def bundle(key):
        return json.dumps(
            dict(
                space={}, manifest=dict(owner="akousmata", adapter="clap-local", id=key)
            )
        )

    base.write_text(bundle("first"))
    alt.write_text(bundle("second"))
    profiles(tmp_path, [alt])
    selected = tmp_path / "embeddings.json"
    previous = selected.read_bytes()
    assert json.loads(previous)["deployments"] == dict(
        first=str(base.resolve()), second=str(alt.resolve())
    )
    for bad in ["first", "mock", "../invalid"]:
        alt.write_text(bundle(bad))
        with pytest.raises(ValueError):
            profiles(tmp_path, [alt])
        assert selected.read_bytes() == previous
