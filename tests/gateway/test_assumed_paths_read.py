"""E220 s6 C4, in-process gateway lane: a wells import that maps a total depth makes an assumed vertical path per row,
and the SDK reads the import's item as `AssumedPaths`: marked `assumed` at the top and on every path, every path naming
its `basis`. A served body without the mark, or without a basis, is refused (VerificationFailed) and no depth is shown.
Synthetic wells only."""
import copy
import hashlib
import json
import sqlite3

import pytest
from test_in_process_publish import web, shared, app, service  # noqa: F401 (fixtures)
from ophiolite import Client, Credential, _core
from ophiolite.bundle import ASSUMED_PATHS_REFUSED
from ophiolite.errors import Refused, VerificationFailed
from ophiolite.typed import CLASSES, TYPES, AssumedPaths

ORIGIN = 'https://workspace.example'
KEY = 'oph_api_alice:read,write'
ROWS = [('W-1', 'North 1', 4.1, 52.1, 2500.0), ('W-2', 'North 2', 4.2, 52.2, None), ('W-3', 'North 3', 4.3, 52.3, 1800.5)]
PROFILE = 'assumed-paths/1'
NOT_A_SURVEY = "Not a survey: each path is assumed vertical, from 0 to its row's total depth"
CONTEXT = {'type': 'assumed-paths', 'rows': 2,  # scientific-asset 1.41.0 (C3b): the context says it is not a survey
           'fidelity': {'status': 'assessed', 'unknown_context': [], 'losses': [NOT_A_SURVEY],
                        'preserved': ["each row's mapped total depth, as the import stated it", 'the unit, depth kind and depth reference the import stated']}}


def path(to, row):
    return {'assumed': True, 'vertical': True, 'from': 0, 'to': to, 'unit': 'm', 'depth_kind': 'MD', 'depth_reference': 'KB',
            'basis': {'field': 'depth', 'column': 'td', 'row': row}}


@pytest.fixture
def imported(web, tmp_path):
    """A SQL well table with a total depth column, imported with the depth mapped: (client, {name: served item})."""
    s = web.a.sources
    db_path = tmp_path / 'wells.sqlite'
    with sqlite3.connect(db_path) as db:
        db.execute('CREATE TABLE wells(id TEXT, name TEXT, x REAL, y REAL, td REAL)')
        db.executemany('INSERT INTO wells VALUES(?,?,?,?,?)', ROWS)
    s.registry.connections['sql'] = {'id': 'sql', 'type': 'sqlite', 'name': 'SQL', 'namespace': 'sql-e220s6', 'path': str(db_path),
                                     'principals': {'alice': True}, 'tables': {'w': {'table': 'wells', 'name': 'Wells'}},
                                     'identifiers': {'authority': 'synthetic'},
                                     'release_policy': {'retention_permitted': True, 'redistribution_permitted': True, 'audience': ['alice']}}
    found = s.call('schema', {'project_id': 'p', 'connection_id': 'sql', 'key': 'w', 'profile': 'sql-wells/1'}, 'alice')
    mapping = {'entity': 'well', 'fields': {'id': 'id', 'name': 'name', 'x': 'x', 'y': 'y', 'depth': 'td'}, 'crs': 'EPSG:4326',
               'depth_unit': 'm', 'depth_kind': 'MD', 'depth_reference': 'KB', 'schema_digest': found['schema_digest']}
    client = Client(ORIGIN, 'p', Credential.bearer(KEY), web.c)
    imports = client.well_imports()
    review = imports.preview('sql', 'w', mapping)
    started = imports.start('sql', 'w', mapping, preview_digest=review['preview_digest'], audience=[], command_id='e220s6-sdk')
    assert imports.run(started['id'])['state'] in ('complete', 'complete-with-skipped')
    items = {}
    for well in client.entities('well'):
        for bore in well.wellbores():
            items.update({well.name: item for item in bore.assets(profile=PROFILE)})
    return client, items


def test_the_sdk_reads_the_imports_assumed_paths_as_one_marked_item(imported):
    client, items = imported
    assert sorted(items) == ['North 1', 'North 3']  # the row with no depth has no path
    assert len({(i['asset_id'], i['revision']) for i in items.values()}) == 1  # one item per import
    one = items['North 1']
    read = client.read_data(one['asset_id'], one['revision'])
    assert isinstance(read, AssumedPaths) and CLASSES['assumed-paths'] is AssumedPaths and 'assumed-paths' in TYPES
    assert read.assumed is True and read.data['assumed'] is True and read.context == CONTEXT
    described = read._wire_descriptor  # the descriptor the client verified, as served
    assert described['scientific'] == CONTEXT and described['display']['type'] == 'Assumed vertical paths (result)'
    assert [r['losses'] for r in described['representations'] if r['kind'] == 'normalized'] == [[NOT_A_SURVEY]]
    keys = {name: item['row'] for name, item in items.items()}
    assert read.paths == {keys['North 1']: path(2500.0, keys['North 1']), keys['North 3']: path(1800.5, keys['North 3'])}
    assert repr(read) == '<AssumedPaths 2 assumed vertical paths, not surveys>' and len(read) == 2
    assert read.lineage['import_id'] and set(read.lineage['source']) == {'asset_id', 'revision'}
    assert one['assumed_path'] == path(2500.0, keys['North 1'])  # the wellbore's entity assets give the same marked path


def test_a_bundle_naming_assumed_paths_is_refused_before_anything_is_written(imported, tmp_path):
    """Bundles do not carry assumed paths yet (a named follow-on): naming one is refused in plain words, and no bundle or
    staging folder is left. Before this refusal the writer failed after staging with a KeyError on the profile."""
    client, items = imported
    one = items['North 1']
    with pytest.raises(Refused) as refused:
        client.export([(one['asset_id'], one['revision'], None)], tmp_path / 'out' / 'bundle')
    assert str(refused.value).startswith(ASSUMED_PATHS_REFUSED)
    assert ASSUMED_PATHS_REFUSED == 'Assumed vertical paths are not exported in a bundle yet; leave them out of the selection. They are not surveys.'
    assert not (tmp_path / 'out').exists()  # nothing written, not even the parent folder


def served(client, item):
    """The exact descriptor, data and original the gateway serves for ITEM."""
    read = client.read_data(item['asset_id'], item['revision'])
    return read._wire_descriptor, read._wire_data_bytes, read.original


def refit(descriptor, body):
    """BODY as the served data, the descriptor's normalized row re-stated for its bytes and its optional revision manifest
    left off, so only the content is judged. With the manifest kept, every edited body is refused by the manifest check
    ("not the one the revision manifest names") before any rule about the mark is reached."""
    d = copy.deepcopy(descriptor)
    rep = next(r for r in d['representations'] if r['kind'] == 'normalized'); rep['bytes'], rep['sha256'] = len(body), hashlib.sha256(body).hexdigest()
    d['manifest'] = None
    return d, body


def without(where, key):
    def edit(value):
        targets = [value] if where == 'top' else list(value['rows'].values())[:1]
        for target in targets: target.pop(key)
    return edit


def unmarked(value):
    list(value['rows'].values())[0]['assumed'] = False


def no_column(value):
    list(value['rows'].values())[0]['basis'].pop('column')


def other_row(value):
    first, second = list(value['rows'])
    value['rows'][first]['basis']['row'] = second


def miscounted(value):
    value['rows'].popitem()


CONTRACT = 'Scientific data does not satisfy the declared contract.'  # the payload model: the mark and the basis are required


@pytest.mark.parametrize('edit, sentence', [(without('top', 'assumed'), CONTRACT), (without('row', 'assumed'), CONTRACT), (without('row', 'basis'), CONTRACT),
                                            (unmarked, CONTRACT), (no_column, CONTRACT),
                                            (other_row, 'An assumed path names another row than its own'),
                                            (miscounted, 'The assumed paths and their context disagree')],
                         ids=['no top mark', 'no row mark', 'no basis', 'row marked false', 'no basis column', 'basis names another row', 'a row dropped'])
def test_a_body_without_its_mark_or_basis_is_refused_offline(imported, edit, sentence):
    client, items = imported
    descriptor, body, original = served(client, items['North 1'])
    assert isinstance(_core.typed_result(descriptor, body, original), AssumedPaths)  # the served bytes read offline
    assert isinstance(_core.typed_result(*refit(descriptor, body), original), AssumedPaths)  # and unedited, refitted, still read
    value = json.loads(body); edit(value)
    with pytest.raises(VerificationFailed) as refused:
        _core.typed_result(*refit(descriptor, json.dumps(value).encode()), original)
    assert str(refused.value).startswith(sentence)  # refused by its own rule, not by an integrity check
