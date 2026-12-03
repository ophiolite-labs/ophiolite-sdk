"""h-f3-sample-names: an exported bundle carries each item's name. `write_bundle(names=...)` fills only a name slot that is
empty today (None or ""): a non-empty curve display name or wells-table name wins, a typed item or a slice gets the
supplied name, and a supplied name is cut to 160 characters. `Client.export`, `Client.export_slices` and
`AsyncClient.export_slices` take the names from one traversal of the catalogue (the current labels; a failed page
fails the export and nothing is written). Without names the bytes are exactly what they were: the manifest digests
below were recorded from the writer before the change. Everything is synthetic."""
import hashlib
import json
from datetime import datetime, timezone

import anyio
import httpx
import pytest
from ophiolite import Client, bundle
from ophiolite.aio import AsyncClient
from ophiolite.errors import Unavailable

from test_bundle import Read, typed_read, typed_items
from test_bundle_source_records import Route
from test_bundle_well_table import items_and_graph, snapshot, source
from test_dlis_curves import B_CURVES, frame
from test_seismic import encode, mock, served, volume

FROZEN_AT = datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc)
EXPORTER = '0.0.0+names'
OMITTED = object()


@pytest.fixture
def fixed(monkeypatch):
    """created_at and the exporter version held still, so a manifest digest is a property of the content."""
    class Fixed(datetime):
        @classmethod
        def now(cls, tz=None): return FROZEN_AT
    monkeypatch.setattr(bundle, 'datetime', Fixed)
    monkeypatch.setattr(bundle, '__version__', EXPORTER)


def curve(display=OMITTED):
    """The LAS fixture's read (v1 curve-only), its descriptor carrying DISPLAY when one is given."""
    read = Read()
    if display is not OMITTED: read._wire_descriptors[0]['display'] = display
    d = read._wire_descriptors[0]
    return {'asset_id': d['asset_id'], 'revision': d['revision'], 'curves': ['GR']}, read


def slice_item():
    v = volume()
    from ophiolite import _core
    read = [_core.slice_result(v, encode(served(v, a, l)), v.descriptor.asset_id, v.descriptor.revision, a, l) for a, l in (('inline', 12), ('crossline', 101))]
    chosen = {'asset_id': v.descriptor.asset_id, 'revision': v.descriptor.revision, 'curves': [], 'slices': [{'axis': 'inline', 'label': 12}, {'axis': 'crossline', 'label': 101}]}
    return chosen, (v, read)


def well_table(name):
    """(items, graph) of a wells table named NAME with its two wells."""
    items, graph = items_and_graph()
    (chosen, read), = items
    raw = snapshot()
    return [(chosen, bundle.WellTable(raw, source(raw), name))], graph


def dlis_item():
    from ophiolite.testing import dlis_curve_set
    original, stored = frame('10B')
    read = dlis_curve_set(original, stored)
    first = read._wire_descriptors[0]
    return {'asset_id': first['asset_id'], 'revision': first['revision'], 'curves': B_CURVES}, read


def case(kind):
    """(items, write_bundle options) of one T1 bundle."""
    if kind == 'v1-curve': return [curve()], {}
    if kind == 'v1-curve-empty-name': return [curve({'name': ''})], {}
    if kind == 'v2-typed': return typed_items(), {}
    if kind == 'slice': return [slice_item()], {}
    if kind == 'well-table':
        items, graph = items_and_graph(); return items, {'graph': graph}
    if kind == 'well-table-empty-name':
        items, graph = well_table(''); return items, {'graph': graph}
    if kind == 'dlis': return [dlis_item()], {}
    raise AssertionError(kind)


def write(path, items, names=OMITTED, **options):
    if names is not OMITTED: options['names'] = names
    return bundle.write_bundle(path, items, **options)


def manifest_sha256(opened):
    return hashlib.sha256((opened.path / 'manifest.json').read_bytes()).hexdigest()


# --- T1: without names the bytes are what they were (recorded from the writer before this change) --------------------

BEFORE = {  # manifest.json sha256 at origin/main 972152c29, FROZEN_AT and EXPORTER held still
    'v1-curve': '28443d3bf9fa6d86c7a7acef4fccbf9ff7722d9443d9b243aa564df1e46d6197',  # 1.0.0, name null
    'v1-curve-empty-name': 'ec8da0714faff3021353f1e17dde5992a1b0b1f85abe6a564da1b9f0a8d1d3a2',  # 1.0.0, display name ""
    'v2-typed': 'bcde44f85c27b44095afceca466004b817d2ba87e8d1221ebc0d2b2bfd72d6a8',  # 2.0.0: log, tops, trajectory, grid
    'slice': '7a52714364eaef4e17163bc314ed2e5fc17dd29a17b8ea5aee9e2123f04c341e',  # 2.3.0
    'well-table': '3e930e9bebb059dbcc912bb79fdc31e3f7e3da918dbdf5f149f06c5ed5138fb9',  # 2.17.0, its kept name
    'well-table-empty-name': 'c37f1f51354f9323469d250b9570b5792fe7abcc43ce121df0c4239e8d507ef3',  # 2.17.0, name ""
    'dlis': 'd312396bdf4dad0c6ec0da548862d4419afc42af8dbdebd8f2065acbf56e8e42',  # 2.22.0
}


@pytest.mark.parametrize('kind', sorted(BEFORE))
@pytest.mark.parametrize('names', [OMITTED, None, {}], ids=['omitted', 'none', 'empty'])
def test_t1_without_names_the_manifest_is_the_one_written_before(tmp_path, fixed, kind, names):
    """Mutation M6 (a typed slot falls back to a descriptor display name) changes no T1 digest by itself: T2 kills it."""
    items, options = case(kind)
    assert manifest_sha256(write(tmp_path / 'b', items, names, **options)) == BEFORE[kind]


@pytest.mark.parametrize('kind', sorted(BEFORE))
def test_t1_names_for_other_assets_change_nothing(tmp_path, fixed, kind):
    """A map that names none of the exported items is the same as no map."""
    items, options = case(kind)
    assert manifest_sha256(write(tmp_path / 'b', items, {'f' * 64: 'Elsewhere'}, **options)) == BEFORE[kind]


# --- T2: per kind, an existing non-empty name wins over a conflicting supplied one; only an empty slot is filled ------

def asset_id(item):
    chosen, read = item
    return chosen['asset_id']


def names_of(opened):
    return [a['name'] for a in opened.manifest['assets']]


def typed(name, display=OMITTED):
    read = typed_read(name)
    if display is not OMITTED: read._wire_descriptor['display'] = display
    d = read._wire_descriptor
    return {'asset_id': d['asset_id'], 'revision': d['revision'], 'curves': None}, read


def test_t2_a_curve_keeps_its_display_name_and_takes_the_supplied_one_without_it(tmp_path):
    item = curve({'name': 'A'})
    assert names_of(write(tmp_path / 'kept', [item], {asset_id(item): 'B'})) == ['A']  # M2
    item = curve()
    assert names_of(write(tmp_path / 'filled', [item], {asset_id(item): 'B'})) == ['B']
    item = dlis_item()
    assert names_of(write(tmp_path / 'dlis', [item], {asset_id(item): 'B'})) == ['B']


def test_t2_a_wells_table_keeps_its_kept_name_and_takes_the_supplied_one_without_it(tmp_path):
    items, graph = well_table('A')
    assert names_of(write(tmp_path / 'kept', items, {asset_id(items[0]): 'B'}, graph=graph)) == ['A']  # M3
    items, graph = well_table('')
    assert names_of(write(tmp_path / 'filled', items, {asset_id(items[0]): 'B'}, graph=graph)) == ['B']


def test_t2_typed_items_and_slices_take_the_supplied_name_and_never_a_descriptor_display_name(tmp_path):
    tops, trajectory = typed('tops'), typed('trajectory', {'name': 'Descriptor trajectory'})
    opened = write(tmp_path / 'typed', [tops, trajectory], {asset_id(tops): 'B'})
    assert names_of(opened) == ['B', None]  # M1 (B lost); M6 (the descriptor's display name taken)
    item = slice_item()
    assert names_of(write(tmp_path / 'slice', [item], {asset_id(item): 'B'})) == ['B']


def test_t2_a_supplied_name_is_cut_to_160_and_an_existing_name_is_never_cut(tmp_path):
    item = typed('tops')
    assert names_of(write(tmp_path / 'cut', [item], {asset_id(item): 'n' * 200})) == ['n' * 160]  # M4
    item = curve({'name': 'e' * 200})
    assert names_of(write(tmp_path / 'existing', [item], {asset_id(item): 'B'})) == ['e' * 200]


@pytest.mark.parametrize('supplied', [OMITTED, None, '', 7], ids=['absent', 'none', 'empty', 'not-a-string'])
def test_t2_an_empty_existing_name_stays_exactly_as_it_was_without_a_usable_supplied_name(tmp_path, supplied):
    item = curve({'name': ''}); items, graph = well_table('')
    names = {} if supplied is OMITTED else {asset_id(item): supplied, asset_id(items[0]): supplied}
    assert names_of(write(tmp_path / 'curve', [item], names)) == ['']
    assert names_of(write(tmp_path / 'table', items, names, graph=graph)) == ['']
    item = typed('tops')
    assert names_of(write(tmp_path / 'typed', [item], {} if supplied is OMITTED else {asset_id(item): supplied})) == [None]


def test_t2_an_empty_existing_name_is_replaced_by_a_supplied_one(tmp_path):
    item = curve({'name': ''})
    assert names_of(write(tmp_path / 'curve', [item], {asset_id(item): 'B'})) == ['B']


# --- T3: a named manifest is valid against its own major's schema ------------------------------------------------------

def schema(major):
    from importlib.resources import files
    return json.loads(files('ophiolite.contracts').joinpath('bundles/v%d/manifest-schema.json' % major).read_text())


def test_t3_named_manifests_validate_against_their_majors_schema(tmp_path):
    import jsonschema
    v1 = curve()
    opened = write(tmp_path / 'v1', [v1], {asset_id(v1): 'Synthetic log ' + 'l' * 200})
    assert opened.manifest['bundle_version'].startswith('1.') and len(names_of(opened)[0]) == 160
    assert list(jsonschema.Draft202012Validator(schema(1)).iter_errors(opened.manifest)) == []
    for kind in ('v2-typed', 'slice', 'well-table-empty-name', 'dlis'):
        items, options = case(kind)
        names = {asset_id(item): 'Synthetic %s %d' % (kind, n) for n, item in enumerate(items)}
        opened = write(tmp_path / kind, items, names, **options)
        assert opened.manifest['bundle_version'].startswith('2.') and None not in names_of(opened)
        assert list(jsonschema.Draft202012Validator(schema(2)).iter_errors(opened.manifest)) == [], kind


# --- T4 / T5: the exporters take one traversal of the paged catalogue; current labels fill only empty names ----------

FAILED_PAGE = 500  # answered once (a 503 is asked again by the transport), raised as Unavailable


def entry(asset, name, revision='0' * 64):
    """One catalogue item as the server lists it."""
    return {'asset_id': asset, 'revision': revision, 'name': name, 'origin': 'retained-capture', 'authority': 'synthetic', 'profile': 'synthetic/1',
            'custodian': None, 'curves': [], 'sample_count': None, 'allowed_operations': ['read', 'export']}


def filler(page, count):
    return [entry('%02d%062d' % (page, n), 'Other %d.%d' % (page, n)) for n in range(count)]


class Catalogue:
    """The catalogue route paged as PAGES ([[item]]): cursor page-N asks page N; FAIL_AT answers that page with a server
    error. Every other request goes to INNER."""
    def __init__(self, pages, inner, fail_at=None):
        self.pages, self.inner, self.fail_at, self.asked = pages, inner, fail_at, []

    def __call__(self, request):
        if request.url.path.endswith('/scientific-assets'):
            cursor = request.url.params.get('cursor', '')
            assert request.url.params.get('limit') == '100'
            self.asked.append(cursor)
            index = int(cursor.removeprefix('page-')) if cursor else 0
            if index == self.fail_at: return httpx.Response(FAILED_PAGE, json={'error': {'code': 'unavailable', 'message': 'Try again later.'}})
            return httpx.Response(200, json={'items': self.pages[index], 'next_cursor': 'page-%d' % (index + 1) if index + 1 < len(self.pages) else None})
        return self.inner(request)


def exporting(route, reads):
    """A Client whose exact reads are READS (counted) and whose catalogue and provenance go over HTTP."""
    client = Client('http://localhost', 'p', http=httpx.Client(transport=httpx.MockTransport(route)))
    by_id = {asset_id(item): item[1] for item in reads}
    client.reads = []
    def read(asset, revision, *curves, **options): client.reads.append(asset); return by_id[asset]
    client.read, client.read_data, client._kept_original = read, read, lambda *args: None
    return client, [(c['asset_id'], c['revision'], c['curves']) for c, _ in reads]


def selected():
    """A log the catalogue does not list, tops on page 2 and a trajectory on page 3 (pages of 100, 100 and 3)."""
    log, tops, trajectory = curve(), typed('tops'), typed('trajectory')
    pages = [filler(0, 100), filler(1, 99) + [entry(asset_id(tops), 'Tops from the catalogue')],
             filler(2, 2) + [entry(asset_id(trajectory), 'Trajectory from the catalogue')]]
    return [log, tops, trajectory], pages


def test_t4_export_names_items_on_later_pages_from_one_traversal(tmp_path):
    reads, pages = selected()
    route = Catalogue(pages, Route())
    client, selections = exporting(route, reads)
    with client: opened = client.export(selections, tmp_path / 'b', groups=False, entities=False)
    assert names_of(opened) == [None, 'Tops from the catalogue', 'Trajectory from the catalogue']  # M5, M8-sync, M11
    assert route.asked == ['', 'page-1', 'page-2']  # one traversal, every page (M7, M11)


@pytest.mark.parametrize('fail_at', [1, 2])
def test_t4_a_failed_later_page_fails_the_export_and_writes_nothing(tmp_path, fail_at):
    reads, pages = selected()
    route = Catalogue(pages, Route(), fail_at=fail_at)
    client, selections = exporting(route, reads)
    out = tmp_path / 'out'; out.mkdir()
    with client, pytest.raises(Unavailable): client.export(selections, out / 'b', groups=False, entities=False)
    assert list(out.iterdir()) == [] and route.asked == ['', 'page-1', 'page-2'][:fail_at + 1]  # M9


def test_t5_current_labels_fill_only_empty_names(tmp_path):
    """An older revision of tops renamed since carries the label the catalogue lists now (at its newer revision); a
    curve with a non-empty historical display name keeps it."""
    log, tops = curve({'name': 'Historical log'}), typed('tops')
    pages = [[entry(asset_id(log), 'Current log', revision='1' * 64), entry(asset_id(tops), 'Tops renamed since', revision='2' * 64)]]
    assert tops[0]['revision'] != '2' * 64
    route = Catalogue(pages, Route())
    client, selections = exporting(route, [log, tops])
    with client: opened = client.export(selections, tmp_path / 'b', groups=False, entities=False)
    assert names_of(opened) == ['Historical log', 'Tops renamed since']


def slices_route(fail_at=None, listed=True):
    v = volume()
    transport, _ = mock(v, lambda axis, label: encode(served(v, axis, label)), [])
    pages = [filler(0, 100), filler(1, 4) + ([entry(v.descriptor.asset_id, 'Synthetic cube')] if listed else [])]
    return v, Catalogue(pages, transport.handler, fail_at=fail_at)


def export_slices(v, route, to, asynchronous):
    if not asynchronous:
        with httpx.Client(transport=httpx.MockTransport(route)) as http:
            return Client('http://localhost', v.descriptor.project_id, http=http).export_slices(v.descriptor.asset_id, v.descriptor.revision, [('inline', 10)], to)
    async def main():
        async with httpx.AsyncClient(transport=httpx.MockTransport(route)) as http:
            return await AsyncClient('http://localhost', v.descriptor.project_id, http=http).export_slices(v.descriptor.asset_id, v.descriptor.revision, [('inline', 10)], to)
    return anyio.run(main)


@pytest.mark.parametrize('asynchronous', [False, True], ids=['sync', 'async'])
def test_t4_export_slices_names_the_volume_from_a_later_page(tmp_path, asynchronous):
    v, route = slices_route()
    opened = export_slices(v, route, tmp_path / 'b', asynchronous)
    assert names_of(opened) == ['Synthetic cube'] and route.asked == ['', 'page-1']  # M8 (sync), M10 (async), M11
    v, route = slices_route(listed=False)  # a successful listing that omits the volume: exported as before
    assert names_of(export_slices(v, route, tmp_path / 'unlisted', asynchronous)) == [None]


@pytest.mark.parametrize('asynchronous', [False, True], ids=['sync', 'async'])
def test_t4_export_slices_fails_on_a_failed_later_page_and_writes_nothing(tmp_path, asynchronous):
    v, route = slices_route(fail_at=1)
    out = tmp_path / 'out'; out.mkdir()
    with pytest.raises(Unavailable): export_slices(v, route, out / 'b', asynchronous)
    assert list(out.iterdir()) == [] and route.asked == ['', 'page-1']
