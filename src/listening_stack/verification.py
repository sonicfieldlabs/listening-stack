"""Shared, isolated verification of the installed core and its selected paths."""

from __future__ import annotations

import json
from pathlib import Path
from typing import List

from .catalog import REPOSITORIES


def core_probe_command(root: Path) -> List[str]:
    """Import actual installed packages without cwd/PYTHONPATH fallback or writes."""
    root = root.resolve()
    packages = {
        "oida": ("sonicfield-oida", "oida", "oida"),
        "akouo_contract": ("akouo-contract", "akouo", "src/akouo_contract"),
        "akousma": ("akousma", "earworm", "packages/py-akousma/akousma"),
        "akousmata_app": ("akousmata", "akousmata", "akousmata_app"),
    }
    expected = {
        module: {
            "distribution": distribution,
            "version": REPOSITORIES[key].distribution_version,
            "path": str(root / "src" / key / relative),
            "project": str(
                root / "src" / key / ("packages/py-akousma" if key == "earworm" else "")
            ),
        }
        for module, (distribution, key, relative) in packages.items()
    }
    script = '''import importlib, importlib.metadata, json, os, sys
from pathlib import Path
from urllib.parse import unquote, urlsplit
expected = json.loads(sys.argv[1])
root = Path(sys.argv[2])
vendor_dir = (root / 'src/oida/vendor').resolve()
results = {}
for name, spec in expected.items():
    module = importlib.import_module(name)
    actual = Path(module.__file__).resolve().parent
    wanted = Path(spec["path"])
    dist = importlib.metadata.distribution(spec["distribution"])
    if actual == wanted and wanted.resolve() == wanted:
        installation = 'editable'
    else:
        site = Path(dist.locate_file('')).resolve()
        venv = root / 'src/oida/.venv'
        if venv not in site.parents or actual != site / name:
            raise RuntimeError("installed module outside selected environment: " + name)
        direct = json.loads(dist.read_text('direct_url.json') or '{}')
        url = urlsplit(direct.get('url', ''))
        if url.scheme != 'file' or url.netloc:
            raise RuntimeError("package was built from an unselected source: " + name)
        origin_path = Path(unquote(url.path)).resolve()
        from_project = origin_path == Path(spec['project']).resolve()
        from_vendor = origin_path.parent == vendor_dir and origin_path.suffix == '.whl'
        if not (from_project or from_vendor):
            raise RuntimeError("package was built from an unselected source: " + name)
        installation = 'packaged'
    version = dist.version
    if version != spec["version"]:
        raise RuntimeError("installed distribution version mismatch: " + name)
    results[name] = {"path": str(actual), "version": version, "installation": installation}
from akouo_contract import schema_path
schema = schema_path('listening-context')
if root not in schema.resolve().parents:
    raise RuntimeError('AKOUO schema outside selected installation')
json.loads(schema.read_text())
paths = {"AKOUSMATA_PATH": "data/akousmata", "HF_HOME": "models/huggingface",
         "OIDA_DATA_DIR": "data/oida", "OIDA_AUDIO_DIR": "data/audio"}
for name, relative in paths.items():
    wanted = root / relative
    if os.environ.get(name) != str(wanted) or wanted.resolve() != wanted:
        raise RuntimeError("configured path outside selected installation: " + name)
from akousmata_app.paths import store_root
if store_root() != root / "data/akousmata":
    raise RuntimeError("navigator resolves a different store")
print(json.dumps({"modules": results, "store": str(store_root()), "paths_checked": list(paths)}))
'''
    return [
        str(root / "src/oida/.venv/bin/python"),
        "-I",
        "-B",
        "-c",
        script,
        json.dumps(expected),
        str(root),
    ]


def germ_probe_command(root: Path) -> List[str]:
    """Verify GERM's selected source, interpreter, dependency and paths without app startup."""
    root = root.resolve()
    expected = {
        "germ_version": REPOSITORIES["germ"].distribution_version,
        "akousma_versions": sorted({"0.11.0", REPOSITORIES["earworm"].distribution_version}),
        "akousma_revision": REPOSITORIES["earworm"].revision,
    }
    script = '''import importlib.metadata, json, os, sys
from pathlib import Path
from urllib.parse import unquote, urlsplit
root = Path(sys.argv[1])
expected = json.loads(sys.argv[2])
project = root / 'src/germ'
if project.resolve() != project or sys.version_info < (3, 12):
    raise RuntimeError('GERM needs its selected source and Python 3.12+ environment')
sys.path.insert(0, str(project))
import server.identity, server.config, akousma
if Path(server.identity.__file__).resolve().parent != project / 'server':
    raise RuntimeError('GERM imported from another checkout')
if server.identity.__version__ != expected['germ_version']:
    raise RuntimeError('GERM version mismatch')
dist = importlib.metadata.distribution('akousma')
site = Path(dist.locate_file('')).resolve()
if project / '.venv' not in site.parents or Path(akousma.__file__).resolve().parent != site / 'akousma':
    raise RuntimeError('GERM dependency imported outside its environment')
direct = json.loads(dist.read_text('direct_url.json') or '{}')
url = urlsplit(direct.get('url', ''))
from_vcs = direct.get('vcs_info', {}).get('commit_id') == expected['akousma_revision']
from_vendor = (
    url.scheme == 'file'
    and not url.netloc
    and Path(unquote(url.path)).resolve().parent == (project / 'vendor').resolve()
    and Path(unquote(url.path)).suffix == '.whl'
)
if dist.version not in expected['akousma_versions'] or not (from_vcs or from_vendor):
    raise RuntimeError('GERM Akousma dependency does not match the pinned revision or reviewed vendor wheel')
settings = server.config.get_settings()
for name, relative in {'GERM_OUTPUT_DIR': 'data/germ', 'AKOUSMATA_PATH': 'data/akousmata',
                       'HF_HOME': 'models/huggingface'}.items():
    wanted = root / relative
    if os.environ.get(name) != str(wanted) or wanted.resolve() != wanted:
        raise RuntimeError('GERM configured path outside selected installation: ' + name)
if settings.output_root.resolve() != root / 'data/germ':
    raise RuntimeError('GERM resolves an unselected output directory')
print(json.dumps({'germ_version': server.identity.__version__, 'python': sys.version.split()[0],
                  'akousma_version': dist.version, 'akousma_revision': expected['akousma_revision'],
                  'source': str(project), 'output': str(settings.output_root)}))
'''
    return [
        str(root / "src/germ/.venv/bin/python"),
        "-I",
        "-B",
        "-c",
        script,
        str(root),
        json.dumps(expected),
    ]


def khipu_probe_command(root: Path) -> List[str]:
    """Verify Khipu's selected source, v5 wheel cohort, and bounded paths without app startup."""
    root = root.resolve()
    expected = {
        "khipu_version": REPOSITORIES["khipu"].distribution_version,
        "cohort": {
            "akousma": REPOSITORIES["earworm"].distribution_version,
            "akousmata": REPOSITORIES["akousmata"].distribution_version,
            "akouo-contract": REPOSITORIES["akouo"].distribution_version,
        },
    }
    script = '''import importlib.metadata, json, os, sys
from pathlib import Path
from urllib.parse import unquote, urlsplit
root = Path(sys.argv[1])
expected = json.loads(sys.argv[2])
project = root / 'src/khipu'
if project.resolve() != project or sys.version_info < (3, 12):
    raise RuntimeError('Khipu needs its selected source and Python 3.12+ environment')
import khipu
actual = Path(khipu.__file__).resolve().parent
venv = project / '.venv'
in_source = actual == (project / 'src/khipu').resolve()
in_venv = venv in actual.parents
if not (in_source or in_venv):
    raise RuntimeError('Khipu imported outside selected installation')
if getattr(khipu, '__version__', None) != expected['khipu_version']:
    raise RuntimeError('Khipu version mismatch')
vendor_dir = (project / 'vendor').resolve()
cohort = {}
for dist_name, wanted_version in expected['cohort'].items():
    dist = importlib.metadata.distribution(dist_name)
    site = Path(dist.locate_file('')).resolve()
    if venv not in site.parents:
        raise RuntimeError('Khipu dependency outside its environment: ' + dist_name)
    if dist.version != wanted_version:
        raise RuntimeError('Khipu dependency version mismatch: ' + dist_name)
    direct = json.loads(dist.read_text('direct_url.json') or '{}')
    url = urlsplit(direct.get('url', ''))
    if url.scheme != 'file' or url.netloc or Path(unquote(url.path)).resolve().parent != vendor_dir:
        raise RuntimeError('Khipu dependency not installed from reviewed vendor wheel: ' + dist_name)
    cohort[dist_name] = dist.version
for name, relative in {'KHIPU_WORKSPACES': 'data/khipu', 'AKOUSMATA_PATH': 'data/akousmata'}.items():
    wanted = root / relative
    if os.environ.get(name) != str(wanted) or wanted.resolve() != wanted:
        raise RuntimeError('Khipu configured path outside selected installation: ' + name)
print(json.dumps({'khipu_version': khipu.__version__, 'python': sys.version.split()[0],
                  'cohort': cohort, 'source': str(project)}))
'''
    return [
        str(root / "src/khipu/.venv/bin/python"),
        "-I",
        "-B",
        "-c",
        script,
        str(root),
        json.dumps(expected),
    ]
