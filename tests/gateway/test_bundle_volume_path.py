"""E211 s3 C2 (D1, D2): a seismic volume (segy/1) and a well path given as positions (well-path-positions-csv/1),
uploaded by one person, are exported by another with Client.export in bundle 2.21, opened offline and imported again;
each carries its original byte for byte, and the import plan declares again what the uploader declared, so the
re-imported item reads the same context.

The bytes are the SDK's own synthetic contract fixtures (`seismic.original`, `well-path.original`); every expected value
is a literal written by hand. The size, digest and permission boundaries of the download are tested against a stub
server in `tests/test_seismic.py`."""
import hashlib
import os
from importlib.resources import files

import pytest
try:
    from test_in_process_publish import web, shared, app, service, client  # noqa: F401 (fixtures)
except ImportError:
    if os.environ.get('OPHIOLITE_REQUIRE_GATEWAY') == '1': raise
    pytest.skip('Platform test runtime is needed for the gateway lane', allow_module_level=True)
from ophiolite.bundle import import_plan, open_bundle

FIX = files('ophiolite').joinpath('contracts/assets/v1/fixtures')
VOLUME = FIX.joinpath('seismic.original').read_bytes()
PATH = FIX.joinpath('well-path.original').read_bytes()
VOLUME_DECLARED = {'z_domain': 'time', 'crs': 'EPSG:23031', 'datum': 'mean sea level'}
PATH_DECLARED = {'crs': 'EPSG:23031', 'xy_unit': 'm', 'depth_unit': 'm', 'md_reference': 'KB', 'tvdss_datum': 'MSL'}


def test_the_fixtures_are_the_synthetic_ones():
    assert (hashlib.sha256(VOLUME).hexdigest(), len(VOLUME)) == ('b42095c0c9aab74a659cfd8e70375a80994b2d24dd7c3b5ed6f10def06bb468e', 5136)
    assert (hashlib.sha256(PATH).hexdigest(), len(PATH)) == ('6eb011569f7c4dc996b5d60ea96f724d60e575a3238b237f420c35a64c29af6b', 140)


def test_a_volume_and_a_path_export_open_and_import_again_as_they_were(web, tmp_path):
    alice, bob = client(web, 'alice', 'delegate'), client(web, 'bob', 'delegate')
    volume = alice.upload_data(VOLUME, profile='segy/1', name='Synthetic cube', attribution='Synthetic', audience=['bob'],
                               rights_confirmed=True, declared=VOLUME_DECLARED, command_id='e211s3-volume')
    path = alice.upload_data(PATH, profile='well-path-positions-csv/1', name='Synthetic path', attribution='Synthetic', audience=['bob'],
                             rights_confirmed=True, declared=PATH_DECLARED, command_id='e211s3-path')
    for item in (volume, path):
        alice._post('las-uploads', 'share', {'asset_id': item.asset_id, 'audience': ['bob'], 'expected_generation': 1})
    exported = bob.export([(volume.asset_id, volume.revision, None), (path.asset_id, path.revision, None)], tmp_path / 'bundle', entities=False)
    assert exported.manifest['bundle_version'] == '2.21.0'
    assert (exported.path / 'assets/0/original.sgy').read_bytes() == VOLUME and (exported.path / 'assets/1/original.csv').read_bytes() == PATH
    opened = open_bundle(exported.path)
    assert [(a.type, a.original) for a in opened.assets] == [('seismic-volume', VOLUME), ('well-path', PATH)]
    assert {k: opened.assets[0].data.context[k] for k in VOLUME_DECLARED} == VOLUME_DECLARED
    assert {k: opened.assets[1].data.context[k] for k in PATH_DECLARED} == PATH_DECLARED
    assert [(s['state'], s['profile'], s['declared']) for s in import_plan(opened, {})] == [
        ('ready', 'segy/1', VOLUME_DECLARED), ('ready', 'well-path-positions-csv/1', PATH_DECLARED)]
    results = bob.import_bundle(exported.path, audience=[], attribution='Imported', rights_confirmed=True)
    assert [(r['type'], r['state']) for r in results] == [('seismic-volume', 'imported'), ('well-path', 'imported')]
    for result, first, declared in zip(results, (volume, path), (VOLUME_DECLARED, PATH_DECLARED)):
        destination = result['destination']
        assert destination['revision'] == first.revision
        again, before = bob.read_data(destination['asset_id'], destination['revision']), bob.read_data(first.asset_id, first.revision)
        assert {k: again.context[k] for k in declared} == declared == {k: before.context[k] for k in declared}
