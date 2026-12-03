"""E162 s2a C3 (D2), in-process gateway lane: ophiolite.restore over a bundle 2.17 exported by the production client
(a wells table, a log, tops and a survey bound to it, a grid). Wells first through the table import, then the logs and
grids, then the tops and surveys bound to the restored log, then the of-entity edges; a repeat returns the same
destinations and asserts nothing twice; a bundle outside the bounded shape is refused before anything is written."""
import hashlib

import pytest
from test_in_process_publish import web, shared, app, service, client  # noqa: F401 (fixtures)
from project_gateway.tests.test_applications import LAS
from ophiolite.errors import ImportIncomplete, Refused, RestoreIncomplete, Unavailable, ValidationFailed
from ophiolite.restore import restore, table_csv

WELLS = b'id,name,x,y\r\nS-1,Synthetic 1,600000.5,6080000.25\r\nS-2,Synthetic 2,601000,6081000\r\n'
DECLARED = {'crs': 'EPSG:23031', 'depth_unit': 'm', 'depth_kind': 'MD', 'depth_reference': 'unknown'}
TOPS = b'name,md\nTop A,100.5\nTop B,102\n'
SURVEY = b'md,inclination,azimuth\n100,0,0\n200,10,0\n'
GRID = b'ncols 2\nnrows 2\nxllcorner 0\nyllcorner 0\ncellsize 10\nNODATA_value -1\n0 -1\n2 3\n'
ATTRIBUTION = 'Restored from a synthetic bundle'


def landed(web, tmp_path, bound=True, table=True, more=None):
    """alice's project as land.py leaves it, exported: (alice, bundle, the well S-1). MORE(alice, well) (E211 s3): further
    selections, exported after the grid and before the table."""
    alice = client(web, 'alice', 'delegate')
    tmp_path.mkdir(parents=True, exist_ok=True)
    path = tmp_path / 'wells.csv'; path.write_bytes(WELLS)
    assert alice.imports.from_table(path, 'wells', {'id': 'id', 'name': 'name', 'x': 'x', 'y': 'y'}, authority='synthetic', declarations=DECLARED)['run']['state'] == 'complete'
    wells = {w.document['identity']['key']: w for w in alice.wells()}
    log = alice.upload_las(LAS.encode(), name='Log', attribution='Synthetic', audience=[], rights_confirmed=True)
    link = {'asset_id': log.asset_id, 'revision': log.revision} if bound else None
    tops = alice.upload_data(TOPS, profile='well-tops-csv/1', name='Tops', attribution='Synthetic', audience=[], rights_confirmed=True,
                             declared={'depth_unit': 'm', 'depth_basis': 'same-as-log'}, well_log=link)
    survey = alice.upload_data(SURVEY, profile='deviation-csv/1', name='Survey', filename='survey.csv', attribution='Synthetic', audience=[],
                               rights_confirmed=True, declared={'depth_unit': 'm', 'azimuth_reference': 'grid-north'}, well_log=link)
    grid = alice.upload_data(GRID, profile='esri-ascii-grid/1', name='Grid', attribution='Synthetic', audience=[], rights_confirmed=True,
                             declared={'crs': 'EPSG:23031', 'xy_unit': 'm', 'z_unit': 'm', 'z_meaning': 'depth', 'positive': 'down'})
    for a in (log, tops, survey): alice.of_entity(a.asset_id, a.revision, wells['S-1'].entity_id)  # (c): a person's of-entity on these revisions
    source = wells['S-1'].location['source']
    selections = [(log.asset_id, log.revision, ['GR']), (tops.asset_id, tops.revision, None), (survey.asset_id, survey.revision, None),
                  (grid.asset_id, grid.revision, None)] + (more(alice, wells['S-1']) if more else []) + ([(source['asset_id'], source['revision'], None)] if table else [])
    return alice, alice.export(selections, tmp_path / 'bundle'), wells['S-1']


def catalogue(alice):
    return sorted((i['asset_id'], i['revision']) for i in alice.assets())


def test_a_bundle_is_restored_wells_first_and_a_repeat_changes_nothing(web, tmp_path):
    alice, bundle, well = landed(web, tmp_path)
    digest = hashlib.sha256((bundle.path / 'manifest.json').read_bytes()).hexdigest()
    rows = restore(alice, bundle.path, audience=[], attribution=ATTRIBUTION, rights_confirmed=True, expected_manifest_sha256=digest)
    assert [(r['type'], r['state']) for r in rows] == [('well-log', 'restored'), ('well-tops', 'restored'), ('trajectory', 'restored'),
                                                        ('regular-grid-surface', 'restored'), ('well-table', 'restored')]
    log, tops, survey, grid, table = [r['destination'] for r in rows]
    assert log['asset_id'] != bundle.assets[0].asset_id and log['revision'] == bundle.assets[0].revision  # a new upload of the same bytes
    now = {w.entity_id: w for w in alice.wells()}
    assert sorted(now) == sorted(e.entity_id for e in bundle.entities)  # the wells were here already: found by identity, none added
    assert table == {k: now[well.entity_id].location['source'][k] for k in ('asset_id', 'revision')} != {k: well.location['source'][k] for k in ('asset_id', 'revision')}
    for bound in (tops, survey):  # (b): bound to the restored log at its exact revision
        assert alice.read_data(bound['asset_id'], bound['revision']).relationships == {'well_log': log}
    held = {(i['asset_id'], i['revision']) for i in alice.data(well.entity_id)}
    assert {(d['asset_id'], d['revision']) for d in (log, tops, survey)} <= held
    restored = {(d['asset_id'], d['revision']) for d in (log, tops, survey)}  # E162 s2d: the sentence a well page shows, no digest
    assert {i['association']['evidence'].get('statement') for i in alice.data(well.entity_id) if (i['asset_id'], i['revision']) in restored} == {'Restored from the portable bundle.'}
    before, edges = catalogue(alice), len(alice.data(well.entity_id))
    again = restore(alice, bundle.path, audience=[], attribution=ATTRIBUTION, rights_confirmed=True, expected_manifest_sha256=digest)
    assert [r['destination'] for r in again] == [r['destination'] for r in rows]
    assert catalogue(alice) == before and len(alice.data(well.entity_id)) == edges


def test_the_restored_wells_table_keeps_its_name(web, tmp_path):
    """E211 s3b (the owner's F3 tree, 1 Dec): a table kept as wells.csv is restored as wells.csv. Catches: '.csv' added to
    a name that already ends in it (wells.csv.csv)."""
    alice, bundle, _ = landed(web, tmp_path)
    assert [a.name for a in bundle.assets if a.type == 'well-table'] == ['wells.csv']
    rows = restore(alice, bundle.path, audience=[], attribution=ATTRIBUTION, rights_confirmed=True)
    table = rows[-1]['destination']
    from ophiolite.well_sources import KeptCopies
    assert KeptCopies(alice).kept(table['asset_id'], table['revision'])[1]['name'] == 'wells.csv'


def test_refusals_come_before_any_write(web, tmp_path):
    alice, bundle, _ = landed(web, tmp_path)
    before = catalogue(alice)
    with pytest.raises(ValidationFailed):
        restore(alice, bundle.path, audience=[], attribution=ATTRIBUTION, rights_confirmed=False)
    with pytest.raises(Refused, match='This bundle is not the expected one: its manifest has SHA-256 [0-9a-f]{64}, not 0{64}. Nothing was written.'):
        restore(alice, bundle.path, audience=[], attribution=ATTRIBUTION, rights_confirmed=True, expected_manifest_sha256='0' * 64)
    assert catalogue(alice) == before


def test_a_bundle_without_its_wells_table_or_with_an_unbound_survey_is_refused(web, tmp_path):
    alice, bundle, _ = landed(web, tmp_path / 'a', table=False)
    with pytest.raises(Refused, match='This bundle holds no wells table'):
        restore(alice, bundle.path, audience=[], attribution=ATTRIBUTION, rights_confirmed=True)
    alice, bundle, _ = landed(web, tmp_path / 'b', bound=False)
    before = catalogue(alice)
    with pytest.raises(Refused, match='well-tops [0-9a-f]+ is bound to no well log'):
        restore(alice, bundle.path, audience=[], attribution=ATTRIBUTION, rights_confirmed=True)
    assert catalogue(alice) == before


def test_an_interrupted_restoration_reports_every_item_and_a_repeat_finishes(web, tmp_path, monkeypatch):
    alice, bundle, _ = landed(web, tmp_path)
    original = type(alice).upload_data
    def lost(self, *args, **kwargs):
        if kwargs.get('profile') == 'deviation-csv/1': raise Unavailable('The answer was lost')
        return original(self, *args, **kwargs)
    monkeypatch.setattr(type(alice), 'upload_data', lost)
    with pytest.raises(RestoreIncomplete) as stopped:
        restore(alice, bundle.path, audience=[], attribution=ATTRIBUTION, rights_confirmed=True)
    assert isinstance(stopped.value, ImportIncomplete)
    assert [(r['type'], r['state']) for r in stopped.value.details['assets']] == [('well-log', 'restored'), ('well-tops', 'restored'), ('trajectory', 'failed'),
                                                                                  ('regular-grid-surface', 'restored'), ('well-table', 'restored')]
    monkeypatch.setattr(type(alice), 'upload_data', original)
    done = restore(alice, bundle.path, audience=[], attribution=ATTRIBUTION, rights_confirmed=True)
    assert [r['state'] for r in done] == ['restored'] * 5 and done[0]['destination'] == stopped.value.details['assets'][0]['destination']


# --- E211 s3 C3: a point set, a seismic volume and a well path are restored with their context ----------------------

POINTS = b'x,y,z\n600000.5,6080000.25,1500.5\n600010.5,6080010.25,1502.75\n600020.5,6080000.25,1499.25\n'
POINTS_DECLARED = {'crs': 'EPSG:23031', 'xy_unit': 'm', 'z_unit': 'm', 'z_meaning': 'depth', 'positive': 'down', 'vertical_datum': 'MSL'}
VOLUME_DECLARED = {'z_domain': 'time', 'crs': 'EPSG:23031', 'datum': 'mean sea level'}
PATH = b'md,x,y,tvdss\n0,600000.5,6080000.25,-25.5\n500.5,600010.75,6080020.5,474.25\n1200,600060.25,6080090,1150.75\n'
PATH_DECLARED = {'crs': 'EPSG:23031', 'xy_unit': 'm', 'depth_unit': 'm', 'md_reference': 'KB', 'tvdss_datum': 'MSL'}
INLINES, CROSSLINES, SAMPLES = range(10, 26), range(20, 36), 960  # 256 traces of 960 samples: 1,048,080 bytes


def cube():
    """A synthetic SEG-Y rev 1 cube of IEEE floats, laid out as the OpendTect export writes it; sample k of trace (i, c)
    is i + c/4 + k/16, exact in float32."""
    import struct
    head = bytearray(3600)
    struct.pack_into('>H', head, 3216, 4000); struct.pack_into('>H', head, 3220, SAMPLES); struct.pack_into('>h', head, 3224, 5)
    out = bytearray(head)
    for i in INLINES:
        for c in CROSSLINES:
            th = bytearray(240)
            struct.pack_into('>h', th, 70, -100); struct.pack_into('>i', th, 180, 60000050 + 2500 * (c - 20)); struct.pack_into('>i', th, 184, 608000025 + 2500 * (i - 10))
            struct.pack_into('>i', th, 188, i); struct.pack_into('>i', th, 192, c); struct.pack_into('>h', th, 108, 0)
            out += th + struct.pack('>%df' % SAMPLES, *(i + c / 4 + k / 16 for k in range(SAMPLES)))
    return bytes(out)


def landed_more(web, tmp_path):
    """landed() with a point set, a 1 MiB volume and a well path of S-1 beside it: (alice, bundle, S-1, the three uploads)."""
    uploads = []
    def more(alice, well):
        uploads.extend([
            alice.upload_data(POINTS, profile='points-csv/1', name='Points', attribution='Synthetic', audience=[], rights_confirmed=True, declared=POINTS_DECLARED),
            alice.upload_data(cube(), profile='segy/1', name='Cube', filename='cube.sgy', attribution='Synthetic', audience=[], rights_confirmed=True,
                              declared=VOLUME_DECLARED),
            alice.upload_data(PATH, profile='well-path-positions-csv/1', name='Path', filename='path.csv', attribution='Synthetic', audience=[],
                              rights_confirmed=True, declared=PATH_DECLARED)])
        alice.of_entity(uploads[2].asset_id, uploads[2].revision, well.entity_id)
        return [(u.asset_id, u.revision, None) for u in uploads]
    alice, bundle, well = landed(web, tmp_path, more=more)
    return alice, bundle, well, tuple(uploads)


def test_a_point_set_a_volume_and_a_path_are_restored_with_their_context_and_values(web, tmp_path):
    assert len(cube()) == 1048080
    alice, bundle, well, (points, volume, path) = landed_more(web, tmp_path)
    assert bundle.manifest['bundle_version'] == '2.21.0'
    rows = restore(alice, bundle.path, audience=[], attribution=ATTRIBUTION, rights_confirmed=True)
    assert [(r['type'], r['state']) for r in rows] == [
        ('well-log', 'restored'), ('well-tops', 'restored'), ('trajectory', 'restored'), ('regular-grid-surface', 'restored'),
        ('point-set', 'restored'), ('seismic-volume', 'restored'), ('well-path', 'restored'), ('well-table', 'restored')]
    restored = {r['type']: r['destination'] for r in rows}
    for kind, first, declared in (('point-set', points, POINTS_DECLARED), ('seismic-volume', volume, VOLUME_DECLARED), ('well-path', path, PATH_DECLARED)):
        again = alice.read_data(restored[kind]['asset_id'], restored[kind]['revision'])
        assert restored[kind]['asset_id'] != first.asset_id and restored[kind]['revision'] == first.revision
        for key, value in declared.items(): assert (kind, key, again.context[key]) == (kind, key, value)
    stations = alice.read_data(restored['well-path']['asset_id'], restored['well-path']['revision']).stations
    assert (stations[1], stations[2]) == ({'md': 500.5, 'x': 600010.75, 'y': 6080020.5, 'tvdss': 474.25}, {'md': 1200.0, 'x': 600060.25, 'y': 6080090.0, 'tvdss': 1150.75})
    plane = alice.read_slice(restored['seismic-volume']['asset_id'], restored['seismic-volume']['revision'], 'sample', 5).values
    assert (plane[2][4], plane[15][15]) == (18.3125, 34.0625)  # (inline 12, crossline 24) and (25, 35) at sample 5: i + c/4 + 5/16
    held = {(i['asset_id'], i['revision']) for i in alice.data(well.entity_id)}
    assert (restored['well-path']['asset_id'], restored['well-path']['revision']) in held  # the path is associated with S-1 again
    before, edges = catalogue(alice), len(alice.data(well.entity_id))
    again = restore(alice, bundle.path, audience=[], attribution=ATTRIBUTION, rights_confirmed=True)
    assert [r['destination'] for r in again] == [r['destination'] for r in rows]
    assert catalogue(alice) == before and len(alice.data(well.entity_id)) == edges


def test_the_kept_rows_are_written_again_in_column_order(web, tmp_path):
    _, bundle, _ = landed(web, tmp_path)
    table = next(a for a in bundle.assets if a.type == 'well-table').data
    assert table_csv(table) == b'id,name,x,y\r\nS-1,Synthetic 1,600000.5,6080000.25\r\nS-2,Synthetic 2,601000.0,6081000.0\r\n'


@pytest.fixture
def elsewhere(web, service, monkeypatch):  # noqa: F811
    """{project: alice's client there} for two further projects q and r, made as test_starter_survey_two_projects makes
    its second project (the gateway has no public operation that makes one): the project and alice's membership in the
    control database, the platform's answer naming them, and alice's access key for each by web's own key rule."""
    from ophiolite import Client, Credential
    from project_gateway.automation import Automation
    others, permissions = ('q', 'r'), web.permissions
    projects = lambda t: [{'id': x, **permissions[t]} for x in ('p',) + others] if t in permissions else []
    with service.connect() as db:
        for other in others:
            db.execute('INSERT INTO ab_projects(id,name) VALUES(%s,%s) ON CONFLICT DO NOTHING', (other, 'Restored ' + other))
            db.execute('INSERT INTO ab_members(project_id,user_id,role,can_compute) VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING',
                       (other, 'alice', permissions['alice']['role'], permissions['alice']['can_compute']))
    monkeypatch.setattr(service, 'account', lambda token: {'user_id': token, 'projects': projects(token)})
    prior = web.a.sources.platform
    monkeypatch.setattr(web.a.sources, 'platform', lambda m, body, t: (
        {'members': [{'user_id': 'alice'}]} if m == 'ListProjectMembers' and (body or {}).get('project_id') in others
        else {'user_id': t, 'projects': projects(t)} if m == 'ListProjects' else prior(m, body, t)))
    key = Automation.authorize

    def authorize(self, token, project, scope):
        name, _, scopes = token.removeprefix('oph_api_').partition(':')
        if project not in others: return key(self, token, project, scope)
        if name != 'alice' or scope not in scopes.split(','): raise PermissionError('Automation scope denied')
        return name, project, scopes.split(',')
    monkeypatch.setattr(Automation, 'authorize', authorize)
    return {other: Client('https://workspace.example', other, Credential.bearer('oph_api_alice:read,write'), web.c) for other in others}


def variant(bundle, folder, names, display=None):
    """A copy of BUNDLE with its manifest names set from NAMES ({type: name or None}) and, with DISPLAY, the log's
    descriptor carrying that display name (its digest and size restated in the manifest, so the copy checks)."""
    import json
    import shutil
    shutil.copytree(bundle.path, folder)
    manifest = json.loads((folder / 'manifest.json').read_text())
    for entry in manifest['assets']:
        if entry.get('type', 'well-log') in names: entry['name'] = names[entry.get('type', 'well-log')]
    if display is not None:
        log = next(e for e in manifest['assets'] if e.get('type', 'well-log') == 'well-log')
        row = next(f for f in log['files'] if f['role'] == 'descriptor')
        target = folder / row['path']; descriptor = json.loads(target.read_text()); descriptor['display'] = {'name': display}
        raw = (json.dumps(descriptor, indent=2) + '\n').encode(); target.write_bytes(raw)
        row.update(sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw))
    (folder / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    return folder


def test_restored_items_are_named_as_the_bundle_names_them(web, tmp_path, elsewhere):
    """h-f3-sample-names T6: the export names each item by its catalogue label, and a restoration into another project
    names each restored item by the manifest name, keyed by the destinations the restoration returns. Cases: a manifest
    name beside a different descriptor display name (the manifest name wins); a null manifest name with a display name
    (the display name); neither (Imported <type>). The wells table is restored through its kept copy, its manifest name
    reaching the CSV filename with '/' as '-' and cut to 80. Mutation M12 (import_plan ignores the manifest name): the
    log is restored as 'Descriptor log' in q."""
    alice, bundle, _ = landed(web, tmp_path)
    assert [(a.type, a.name) for a in bundle.assets] == [('well-log', 'Log'), ('well-tops', 'Tops'), ('trajectory', 'Survey'),
                                                         ('regular-grid-surface', 'Grid'), ('well-table', 'wells.csv')]
    before, long = catalogue(alice), 'Field/North wells ' + 'w' * 90
    q = variant(bundle, tmp_path / 'q', {'well-tops': None, 'well-table': long}, display='Descriptor log')
    r = variant(bundle, tmp_path / 'r', {'well-log': None}, display='Descriptor log')
    from ophiolite.well_sources import KeptCopies
    expected = {'q': ['Log', 'Imported well tops', 'Survey', 'Grid', ('Field-North wells ' + 'w' * 90)[:80] + '.csv'],
                'r': ['Descriptor log', 'Tops', 'Survey', 'Grid', 'wells.csv']}
    for project, folder in (('q', q), ('r', r)):
        there = elsewhere[project]
        rows = restore(there, folder, audience=[], attribution=ATTRIBUTION, rights_confirmed=True)
        assert [r['state'] for r in rows] == ['restored'] * 5
        listed = {i['asset_id']: i['name'] for i in there.assets()}
        table = rows[-1]['destination']
        got = [listed[row['destination']['asset_id']] for row in rows[:-1]] + [KeptCopies(there).kept(table['asset_id'], table['revision'])[1]['name']]
        assert (project, got) == (project, expected[project])
    assert catalogue(alice) == before  # p is unchanged by either
