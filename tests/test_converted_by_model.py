"""E227 s0 C4: the SDK reads a converted volume's acquisition.converted_by (scientific-asset 1.43.0). Each test names
the mutation it catches."""
import json
import re
from pathlib import Path

import jsonschema

from ophiolite.models import generated

SDK = Path(__file__).resolve().parents[1]
CONTRACTS = SDK / 'ophiolite/contracts'
CONVERTED = {'reader': 'asset_connectors.openvds_reader/1', 'library': {'name': 'openvds', 'version': '3.4.9'},
             'original': {'name': 'survey.vds', 'bytes': 81920, 'sha256': 'a' * 64}, 'kept': 'a' * 64,
             'compression': {'method': 'Wavelet', 'tolerance': 4.0, 'lossy': True}, 'channel': 'Amplitude',
             'not_read': ['Trace'], 'stated': {'crs_wkt': 'LOCAL_CS["synthetic"]', 'inline_axis': 'Inline (unitless)'}}


def released():
    return json.loads((CONTRACTS / 'assets/v1/fixtures/sourced-by.json').read_text())


def converted():
    """The shared sourced-by fixture as a converted file instead: one procedure per record."""
    doc = released()
    doc['acquisition'].pop('sourced_by')
    doc['acquisition']['converted_by'] = json.loads(json.dumps(CONVERTED))
    return doc


def test_a_converted_volume_exposes_converted_by_typed():
    """Mutation: the generated model without ConvertedBy (extra fields ignored): converted_by reads None (red); or the
    compression typed as a plain dict: the attribute access fails (red)."""
    parsed = generated.ScientificAsset.model_validate(converted())
    got = parsed.acquisition.converted_by
    assert isinstance(got, generated.ConvertedBy)
    assert (got.library.name, got.library.version, got.kept, got.channel) == ('openvds', '3.4.9', 'a' * 64, 'Amplitude')
    assert (got.compression.method, got.compression.tolerance, got.compression.lossy) == ('Wavelet', 4.0, True)
    assert (got.original.name, got.original.bytes, got.not_read) == ('survey.vds', 81920, ['Trace'])
    assert got.model_dump() == CONVERTED
    jsonschema.Draft202012Validator(json.loads((CONTRACTS / 'assets/v1/schema.json').read_text())).validate(converted())


def test_a_descriptor_without_converted_by_still_loads():
    """Mutation: converted_by required in the model: an older server's descriptor no longer parses (red)."""
    parsed = generated.ScientificAsset.model_validate(released())
    assert parsed.acquisition.converted_by is None
    assert parsed.acquisition.sourced_by is not None


def test_another_reader_is_refused():
    """Mutation: ConvertedBy.reader widened to str: a record naming another reader parses (red)."""
    doc = converted()
    doc['acquisition']['converted_by']['reader'] = 'asset_connectors.segy_reader/1'
    try:
        generated.ScientificAsset.model_validate(doc)
    except ValueError as exc:
        assert 'reader' in str(exc)
    else:
        raise AssertionError('another reader was accepted')


def test_the_sdk_never_imports_openvds():
    """D136: the SDK reads the record only; the wheel is the deployment's. Mutation: an `import openvds` in any SDK
    module: red, naming the file."""
    pattern = re.compile(r'^\s*(import\s+openvds\b|from\s+openvds\b)', re.M)
    found = [str(p.relative_to(SDK)) for p in (SDK / 'ophiolite').rglob('*.py') if pattern.search(p.read_text(encoding='utf-8'))]
    assert found == []
