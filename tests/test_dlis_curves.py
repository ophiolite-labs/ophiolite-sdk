"""E225 s0 C4: the SDK reads the curves of a DLIS frame as stored, and a bundle carries a DLIS original through export
and re-import.

A DLIS frame's channel has its own curve context (index channel, stated unit, index kind, no missing-value marker) and
the DLIS reader's identity (frame, logical file), only together (C2); a LAS curve keeps its marker. A time index reads
as a time. A bundle carries the frame's curves as asset type dlis-well-log (bundle 2.22) beside original.dlis; an
import uploads that file again as dlis/1 with the frame, never as LAS; a released reader refuses the type.

The fixtures under tests/fixtures/dlis are synthetic: two_frames.dlis and time_frame.dlis are copies of the Connectors
fixtures written by make_fixtures.py (E225 s0 C1), and the JSON files hold the curves a deployment with the DLIS
reader stores for frames 10B and 2000T (Connectors dlis_reader.read_frame, Platform kernel.dlis_payloads). The
expected values below are literals of those inputs.

Mutations, each named by the test that kills it: the pairing rule a no-op, the marker rule applied to a DLIS curve,
the descriptor's exactly-one rule removed, the
index-kind rule of the asset removed (test_marker_rule_pair); the axis kind always depth (test_time_index_reads_as_time);
a DLIS asset imported as las2/1, or exported as original.las (test_bundle_round_trip); a DLIS frame's curves written as
type well-log (test_old_reader_refuses)."""
import copy
import hashlib
import importlib.util
import json
from importlib.resources import files
from pathlib import Path

import jsonschema
import pytest

from ophiolite import bundle, validate
from ophiolite.errors import AxisMismatch, VerificationFailed
from ophiolite.testing import dlis_curve_set

FIX = Path(__file__).resolve().parent / 'fixtures' / 'dlis'
TWO_FRAMES_SHA256 = '78e8c05bf1c0eb1a2cf940463c204067e0fba5af2ed8d8fd8f5db6ccdb50c5ac'  # 9,432 bytes, the C1 rights register's digest
TIME_FRAME_SHA256 = '82a15d581a4453b107925d16c6999ab614e767e4612272e21a4c4cbf950ef2c7'  # 5,570 bytes
B_CURVES = ['B0', 'B1', 'B2', 'B3', 'B4', 'B5', 'B6']  # frame 10B: index TDEP and seven channels
PAIRING = 'A DLIS curve, and only it, has the DLIS reader and context'
LAS_INTERPRETATION = {'reader': 'asset_connectors.las_reader/1', 'lasio_version': '0.32', 'mapping': 'application-curve/1',
                      'null_policy': 'strict declared NULL; nonfinite samples mapped to null; wrapped rows use declared curve count',
                      'parsing_policy': 'las2-strict-null/1'}


def frame(name):
    """(original bytes, the stored curves) of a synthetic frame."""
    stem = {'10B': 'two_frames', '2000T': 'time_frame'}[name]
    return (FIX / (stem + '.dlis')).read_bytes(), json.loads((FIX / ('%s-%s.json' % (stem, name))).read_text())['curves']


def pair(original, curve, described=None):
    """The served descriptor (of DESCRIBED, by default the curve itself) and the curve's bytes, as `dlis_curve_set`
    builds them."""
    from ophiolite.testing import _dlis_descriptor
    raw = json.dumps(curve, sort_keys=True, separators=(',', ':')).encode()
    return _dlis_descriptor(original, described or curve, raw, 'dlis-log', 'synthetic-project'), raw


def refused(descriptor, raw):
    with pytest.raises(VerificationFailed) as caught: validate.pair(descriptor, raw)
    return str(caught.value) + ' ' + str(getattr(caught.value, 'details', '') or '')


def test_marker_rule_pair():
    original, stored = frame('10B')
    read = dlis_curve_set(original, stored, ['B1'])
    meta = read.to_numpy()[1]
    assert (meta.axis.kind, meta.axis.unit, meta.axis.depth_index, meta.axis.depth_reference, meta.axis.order) == ('depth', '0.1 in', 'TDEP', 'DF', 'decreasing')
    assert meta.curves['B1'].marker is None and meta.interpretation['frame'] == '10B' and meta.interpretation['logical_file'] == 'LF1'
    scientific = read.descriptors[0].model_dump(by_alias=True, exclude_none=True)['scientific']
    assert scientific['index_kind'] == 'depth' and 'missing_value_marker' not in scientific and scientific['sample_count'] == 138

    curve = copy.deepcopy(stored[1])
    descriptor, raw = pair(original, dict(curve, interpretation=dict(LAS_INTERPRETATION)))  # a DLIS context with the LAS reader
    descriptor['scientific'] = {**{k: v for k, v in descriptor['scientific'].items() if k != 'index_kind'}, 'missing_value_marker': '-999.25'}
    assert PAIRING in refused(descriptor, raw)
    las_context = dict(curve, context={**{k: v for k, v in curve['context'].items() if k != 'index_kind'}, 'missing_value_marker': '-999.25'})
    assert PAIRING in refused(*pair(original, las_context, curve))  # a LAS context (a marker) with the DLIS reader
    no_marker = dict(curve, context={k: v for k, v in curve['context'].items() if k != 'index_kind'}, interpretation=dict(LAS_INTERPRETATION))
    refused(*pair(original, no_marker, curve))  # a LAS curve without a marker matches no curve context

    descriptor, raw = pair(original, curve)
    both = copy.deepcopy(descriptor); both['scientific']['missing_value_marker'] = '-999.25'
    assert 'exactly one of the two' in refused(both, raw)
    neither = copy.deepcopy(descriptor); del neither['scientific']['index_kind']
    assert 'exactly one of the two' in refused(neither, raw)
    marked = copy.deepcopy(descriptor); del marked['scientific']['index_kind']; marked['scientific']['missing_value_marker'] = '-999.25'
    assert 'A curve read from a DLIS frame, and only it, states an index kind' in refused(marked, raw)


def test_time_index_reads_as_time():
    original, stored = frame('2000T')
    assert [c['curve'] for c in stored] == ['V']  # AIMG (5 values per sample) is not read
    read = dlis_curve_set(original, stored, asset_id='dlis-time')
    frame_, meta = read.to_frame()
    assert (meta.axis.kind, meta.axis.unit, meta.axis.depth_index, meta.axis.depth_reference) == ('time', 'ms', 'TIME', 'not applicable: time index')
    assert frame_.index.name == 'time' and list(frame_.columns) == ['V'] and frame_.index[0] == 0.0 and frame_.index[-1] == 396.0
    assert frame_['V'].iloc[0] == 1500.0 and meta.curves['V'].unit == 'm/s' and meta.curves['V'].marker is None
    assert read.descriptors[0].scientific.index_kind == 'time'

    depth = copy.deepcopy(stored[0])  # the same axis read as a depth: a time index never combines with it
    depth.update(curve='W', context=dict(depth['context'], index_kind='depth', depth_reference='not applicable: time index'))
    both = dlis_curve_set(original, [stored[0], depth], asset_id='dlis-time')
    with pytest.raises(AxisMismatch) as caught: both.to_numpy()
    assert caught.value.details['reason'] == 'index-kind' and caught.value.message == 'These curves have different index kinds (depth or time).'


def written(tmp_path):
    original, stored = frame('10B')
    read = dlis_curve_set(original, stored)
    first = read._wire_descriptors[0]
    return bundle.write_bundle(tmp_path / 'bundle', [({'asset_id': first['asset_id'], 'revision': first['revision'], 'curves': B_CURVES}, read)])


def test_bundle_round_trip(tmp_path, monkeypatch):
    opened = written(tmp_path)
    [asset] = opened.assets
    assert opened.manifest['bundle_version'] == '2.22.0' and opened.manifest['schema'] == 'ophiolite.portable-bundle/2'
    assert (asset.type, asset.entry['profile'], bundle.dlis_frame(asset)) == ('dlis-well-log', 'dlis/1', ('10B', 'LF1'))
    original = next(f for f in asset.entry['files'] if f['role'] == 'original')
    assert (original['path'], original['sha256'], original['bytes']) == ('assets/0/original.dlis', TWO_FRAMES_SHA256, 9432)
    assert hashlib.sha256(asset.original).hexdigest() == TWO_FRAMES_SHA256
    assert sorted(asset.curves) == B_CURVES and asset.curves['B3'].values[100] == 3.0 and asset.curves['B3'].axis[100] == 3800.0
    schema = json.loads(files('ophiolite.contracts').joinpath('bundles/v2/manifest-schema.json').read_text())
    assert list(jsonschema.Draft202012Validator(schema).iter_errors(opened.manifest)) == []

    [step] = bundle.import_plan(opened.path, {})
    assert (step['state'], step['profile'], step['declared'], step['filename']) == ('ready', 'dlis/1', {'frame': '10B'}, 'original.dlis')
    assert hashlib.sha256(step['original']).hexdigest() == TWO_FRAMES_SHA256

    sent = {}
    class Runs:  # the folder upload the import goes through: one file, its frame declared
        def upload(self, path, **options):
            [member] = list(Path(path).iterdir())
            sent.update(name=member.name, sha256=hashlib.sha256(member.read_bytes()).hexdigest(), declare=options['declare'])
            return type('Report', (), {'items': [{'state': 'added', 'asset_id': 'imported-dlis', 'revision': TWO_FRAMES_SHA256}]})()
    from ophiolite.client import Client
    monkeypatch.setattr(Client, 'upload_runs', property(lambda self: Runs()))
    client = object.__new__(Client)
    [row] = client.import_bundle(opened.path, audience=[], attribution='Synthetic', rights_confirmed=True)
    assert sent == {'name': 'original.dlis', 'sha256': TWO_FRAMES_SHA256, 'declare': {'dlis/1': {'frame': '10B'}}}
    assert (row['state'], row['destination']) == ('imported', {'asset_id': 'imported-dlis', 'revision': TWO_FRAMES_SHA256})


def test_old_reader_refuses(tmp_path):
    root = written(tmp_path).path
    spec = importlib.util.spec_from_file_location('ophiolite._frozen_bundle_2_11_dlis', Path(__file__).parent / 'frozen/bundle_2_11.py')
    frozen = importlib.util.module_from_spec(spec); spec.loader.exec_module(frozen)
    with pytest.raises(VerificationFailed, match='unknown type'): frozen.open_bundle(root)

    manifest = json.loads((root / 'manifest.json').read_text())  # the same curves as a well log: refused here too
    manifest['assets'][0]['type'] = 'well-log'
    (root / 'manifest.json').write_text(json.dumps(manifest))
    with pytest.raises(VerificationFailed, match='travel as a dlis-well-log asset'): bundle.open_bundle(root)
