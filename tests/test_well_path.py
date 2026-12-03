"""E125 s3a: a well path given as positions read offline as WellPath and verified exactly; E211 s3 C2: written in bundle
2.21 with its original and its five declarations (E125 s3a refused it, SENTENCE). The expected values are the literals
of the strategy's §6 (the contract fixture `contracts/assets/v1/fixtures/well-path.original`): TVDSS rises and falls, so
its range is not [first, last]."""
import copy
import hashlib
import importlib.util
import json
from importlib.resources import files
from pathlib import Path

import pytest

from ophiolite import _core, bundle
from ophiolite.errors import VerificationFailed
from ophiolite.typed import CLASSES, TYPES, Trajectory, WellPath

FIXTURES = files('ophiolite').joinpath('contracts/assets/v1/fixtures')
STATIONS = [{'md': 0.0, 'x': 1000.0, 'y': 2000.0, 'tvdss': 50.0}, {'md': 150.0, 'x': 1000.0, 'y': 2000.0, 'tvdss': -12.5},
            {'md': 400.5, 'x': 1003.25, 'y': 2010.5, 'tvdss': 300.25}, {'md': 800.0, 'x': 1010.0, 'y': 2030.0, 'tvdss': 610.75},
            {'md': 1100.25, 'x': 1020.5, 'y': 2055.25, 'tvdss': 480.5}]
DECLARED = {'crs': 'EPSG:23031', 'xy_unit': 'm', 'depth_unit': 'm', 'md_reference': 'KB', 'tvdss_datum': 'MSL'}
SENTENCE = 'A well path given as positions is not exported in a bundle yet; export it on its own as the original file.'


def load():
    return (json.loads(FIXTURES.joinpath('well-path.json').read_bytes()), FIXTURES.joinpath('well-path-data.json').read_bytes(),
            FIXTURES.joinpath('well-path.original').read_bytes())


def test_read_offline_and_registered():
    descriptor, body, original = load()
    path = _core.typed_result(descriptor, body, original)
    assert isinstance(path, WellPath) and 'well-path' in TYPES and CLASSES['well-path'] is WellPath and CLASSES['trajectory'] is Trajectory
    assert path.stations == STATIONS and len(path) == 5 and path.original == original and path._wire_data_bytes == body
    assert {k: path.context[k] for k in DECLARED} == DECLARED
    assert (path.context['count'], path.context['md_range'], path.context['tvdss_range']) == (5, [0.0, 1100.25], [-12.5, 610.75])
    assert repr(path) == '<WellPath 5 stations, EPSG:23031, MD from KB, TVDSS below MSL>'


def test_to_frame_literal():
    pytest.importorskip('pandas')
    frame = _core.typed_result(*load()).to_frame()
    assert list(frame.columns) == ['md', 'x', 'y', 'tvdss'] and frame.shape == (5, 4)
    assert frame.values.tolist() == [[s['md'], s['x'], s['y'], s['tvdss']] for s in STATIONS]
    assert frame.iloc[1].tolist() == [150.0, 1000.0, 2000.0, -12.5]


def rehash(descriptor, body):
    rep = next(r for r in descriptor['representations'] if r['kind'] == 'normalized'); rep['bytes'], rep['sha256'] = len(body), hashlib.sha256(body).hexdigest()


def test_a_changed_descriptor_data_or_original_is_refused():
    descriptor, body, original = load()
    with pytest.raises(VerificationFailed, match='integrity mismatch'): _core.typed_result(descriptor, body[:-1] + b' ', original)
    with pytest.raises(VerificationFailed): _core.typed_result(descriptor, body, original + b'x')
    changed = copy.deepcopy(descriptor); changed['scientific']['md_reference'] = 'DF'
    with pytest.raises(VerificationFailed, match='disagrees'): _core.typed_result(changed, body, original)


def swap(p):
    p['stations'][1], p['stations'][2] = p['stations'][2], p['stations'][1]


@pytest.mark.parametrize('edit,context', [
    (lambda p: p['stations'].pop(), {'md_range': [0.0, 800.0], 'tvdss_range': [-12.5, 610.75]}),  # count 5 kept, four stations
    (lambda p: None, {'tvdss_range': [50.0, 480.5]}),                                            # [first, last] instead of [min, max]
    (swap, {}),                                                                                   # md no longer increasing
    (lambda p: None, {'md_range': [0.0, 1100.0]}),                                               # R3-6: a wrong md range
])
def test_semantic_corruption_with_recomputed_digests_is_refused_offline(edit, context):
    descriptor, body, original = load()
    payload = json.loads(body); edit(payload); payload['context'].update(context)
    raw = json.dumps(payload).encode(); d = copy.deepcopy(descriptor); d['scientific'] = payload['context']; rehash(d, raw)
    with pytest.raises(VerificationFailed, match='Stations and their context disagree|Measured depth must strictly increase'):
        _core.typed_result(d, raw, original)


def test_feet_are_read_as_feet():  # R3-5: the same numbers, declared in ft, are not converted
    descriptor, body, original = load()
    payload = json.loads(body); payload['context'].update(xy_unit='ft', depth_unit='ft')
    raw = json.dumps(payload).encode(); d = copy.deepcopy(descriptor); d['scientific'] = payload['context']; rehash(d, raw)
    path = _core.typed_result(d, raw, original)
    assert path.stations == STATIONS and (path.context['xy_unit'], path.context['depth_unit'], path.context['tvdss_range']) == ('ft', 'ft', [-12.5, 610.75])


def path_bundle(tmp_path, name='b'):
    path = _core.typed_result(*load()); d = path._wire_descriptor
    return bundle.write_bundle(tmp_path / name, [({'asset_id': d['asset_id'], 'revision': d['revision']}, path)])


def test_a_well_path_travels_in_bundle_2_21_with_its_original_and_declarations(tmp_path):
    # E211 s3 C2: what E125 s3a refused (SENTENCE) is now written; the stations, the original and the five declarations
    _, _, original = load()
    opened = path_bundle(tmp_path)
    asset = opened.assets[0]
    assert opened.manifest['bundle_version'] == '2.21.0' and asset.type == 'well-path' and asset.original == original
    assert [f['path'] for f in asset.entry['files'] if f['role'] == 'original'] == ['assets/0/original.csv']
    assert asset.data.stations == STATIONS and {k: asset.data.context[k] for k in DECLARED} == DECLARED
    assert [(s['state'], s['profile'], s['declared']) for s in bundle.import_plan(opened, {})] == [('ready', 'well-path-positions-csv/1', DECLARED)]
    assert SENTENCE not in (Path(bundle.__file__).read_text())


def test_a_well_path_in_a_bundle_naming_2_20_is_refused(tmp_path):  # R2-9
    opened = path_bundle(tmp_path)
    manifest = json.loads((opened.path / 'manifest.json').read_text()); manifest['bundle_version'] = '2.20.0'
    (opened.path / 'manifest.json').write_text(json.dumps(manifest))
    with pytest.raises(VerificationFailed) as refused: bundle.open_bundle(opened.path)
    assert str(refused.value) == 'A seismic volume or a well path needs bundle version 2.21 or later.'


def test_a_reader_before_2_21_finds_the_well_path_an_unknown_type(tmp_path):  # R2-10: a path-only bundle
    opened = path_bundle(tmp_path)
    spec = importlib.util.spec_from_file_location('ophiolite._frozen_bundle_path_211', Path(__file__).parent / 'frozen' / 'bundle_2_11.py')
    old = importlib.util.module_from_spec(spec); spec.loader.exec_module(old)
    assert [a['type'] for a in opened.manifest['assets']] == ['well-path']
    with pytest.raises(VerificationFailed) as refused: old.open_bundle(opened.path)
    assert str(refused.value) == 'An asset has an unknown type.'
