"""h-f3-sample-names T7, in-process gateway lane: each public exporter names the items of its bundle by their catalogue
labels, taken from one traversal of the catalogue before any read. The gateway's own catalogue answer is split into two
pages on the transport the client uses (the chosen items on the later page); a failed later page fails the export and
nothing is written. Literal labels per method: sync `export`, sync `export_slices`, async `export` (run by the
application driver) and async `export_slices`. Mutations: M5 (export passes {}), M8 (sync export_slices drops names),
M10 (async export_slices drops names), M7 and M11 (the page requests), M9 (the failed page). Synthetic data only."""
import json

import anyio
import httpx
import pytest
from test_in_process_publish import web, shared, app, service, client  # noqa: F401 (fixtures)
from project_gateway.tests.test_applications import LAS
from ophiolite import Credential
from ophiolite.aio import AsyncClient
from ophiolite.errors import Unavailable

TOPS = b'name,md\nTop A,100.5\nTop B,102\n'
GRID = b'ncols 2\nnrows 2\nxllcorner 0\nyllcorner 0\ncellsize 10\nNODATA_value -1\n0 -1\n2 3\n'
LATER = 'later'


class Paged:
    """The catalogue route split in two pages: the first page is the gateway's answer without CHOSEN, the second (asked
    with cursor LATER) holds CHOSEN, or is a server error with FAIL. `asked` lists the cursors asked."""
    def __init__(self, chosen, fail=False):
        self.chosen, self.fail, self.asked, self.held = set(chosen), fail, [], []

    def catalogue(self, request):
        return request.method == 'GET' and request.url.path.endswith('/scientific-assets')

    def first(self, request, answer):
        body = json.loads(answer)
        assert body['next_cursor'] in (None, '')  # the gateway's catalogue fits one page here
        self.held = [i for i in body['items'] if i['asset_id'] in self.chosen]
        return response(request, 200, {'items': [i for i in body['items'] if i['asset_id'] not in self.chosen], 'next_cursor': LATER})

    def later(self, request):
        if self.fail: return response(request, 500, {'error': {'code': 'unavailable', 'message': 'Synthetic failure.'}})
        return response(request, 200, {'items': self.held, 'next_cursor': None})


def response(request, status, body):
    """An answer of the HTTP library the request was made with (the sync test client's is not this module's httpx)."""
    import importlib
    return importlib.import_module(type(request).__module__.split('.')[0]).Response(status, json=body)


class SyncPaged:
    """Wraps the sync test client's own transport."""
    def __init__(self, inner, paged): self.inner, self.paged = inner, paged

    def handle_request(self, request):
        if not self.paged.catalogue(request): return self.inner.handle_request(request)
        cursor = request.url.params.get('cursor', ''); self.paged.asked.append(cursor)
        if cursor == LATER: return self.paged.later(request)
        answer = self.inner.handle_request(request); return self.paged.first(request, answer.read())

    def close(self): self.inner.close()


class AsyncPaged(httpx.AsyncBaseTransport):
    def __init__(self, inner, paged): self.inner, self.paged = inner, paged

    async def handle_async_request(self, request):
        if not self.paged.catalogue(request): return await self.inner.handle_async_request(request)
        cursor = request.url.params.get('cursor', ''); self.paged.asked.append(cursor)
        if cursor == LATER: return self.paged.later(request)
        answer = await self.inner.handle_async_request(request); return self.paged.first(request, await answer.aread())


def made(web):
    """alice's log, tops, grid and seismic cube, each under its own synthetic name."""
    from asset_connectors import segy
    alice = client(web, 'alice', 'delegate')
    log = alice.upload_las(LAS.encode(), name='Synthetic log', attribution='Synthetic', audience=[], rights_confirmed=True)
    tops = alice.upload_data(TOPS, profile='well-tops-csv/1', name='Synthetic tops', attribution='Synthetic', audience=[], rights_confirmed=True,
                             declared={'depth_unit': 'm', 'depth_basis': 'same-as-log'}, well_log={'asset_id': log.asset_id, 'revision': log.revision})
    grid = alice.upload_data(GRID, profile='esri-ascii-grid/1', name='Synthetic grid', attribution='Synthetic', audience=[], rights_confirmed=True,
                             declared={'crs': 'EPSG:23031', 'xy_unit': 'm', 'z_unit': 'm', 'z_meaning': 'depth', 'positive': 'down'})
    cube = [[[float(i * 10 + j + k) for k in range(3)] for j in range(2)] for i in range(2)]
    volume = alice.upload_data(segy.write(None, cube, inlines=[1, 2], crosslines=[5, 6]), profile='segy/1', name='Synthetic cube', attribution='Synthetic',
                               audience=[], rights_confirmed=True, declared={'z_domain': 'time'})
    return alice, {'log': log, 'tops': tops, 'grid': grid, 'cube': volume}


def export(web, monkeypatch, method, items, paged, to):
    """The bundle METHOD writes at TO through the paged catalogue."""
    selections = [(items[k].asset_id, items[k].revision, ['GR'] if k == 'log' else None) for k in ('log', 'tops', 'grid')]
    cube = items['cube']
    if method.startswith('sync'):
        monkeypatch.setattr(web.c, '_transport', SyncPaged(web.c._transport, paged))
        alice = client(web, 'alice', 'delegate')
        if method == 'sync export': return alice.export(selections, to, groups=False, entities=False)
        return alice.export_slices(cube.asset_id, cube.revision, [('inline', 1)], to)
    async def main():
        transport = AsyncPaged(httpx.ASGITransport(app=web.app), paged)
        async with httpx.AsyncClient(transport=transport, base_url='https://workspace.example') as http:
            async with AsyncClient('https://workspace.example', 'p', Credential.bearer('oph_api_alice:read,write'), http) as alice:
                if method == 'async export': return await alice.export(selections, to, groups=False, entities=False)
                return await alice.export_slices(cube.asset_id, cube.revision, [('crossline', 5)], to)
    return anyio.run(main)


EXPECTED = {'sync export': ['Synthetic log', 'Synthetic tops', 'Synthetic grid'], 'sync export_slices': ['Synthetic cube'],
            'async export': ['Synthetic log', 'Synthetic tops', 'Synthetic grid'], 'async export_slices': ['Synthetic cube']}


@pytest.mark.parametrize('method', sorted(EXPECTED))
def test_t7_each_exporter_names_its_items_from_a_later_page_of_one_traversal(web, tmp_path, monkeypatch, method):
    _, items = made(web)
    chosen = [items[k].asset_id for k in (('cube',) if method.endswith('slices') else ('log', 'tops', 'grid'))]
    paged = Paged(chosen)
    opened = export(web, monkeypatch, method, items, paged, tmp_path / 'b')
    assert [a['name'] for a in opened.manifest['assets']] == EXPECTED[method]
    assert paged.asked == ['', LATER] and len(paged.held) == len(chosen)  # one traversal of both pages


@pytest.mark.parametrize('method', sorted(EXPECTED))
def test_t7_a_failed_later_page_fails_each_exporter_and_writes_nothing(web, tmp_path, monkeypatch, method):
    _, items = made(web)
    paged = Paged([items['cube'].asset_id, items['tops'].asset_id], fail=True)
    out = tmp_path / 'out'; out.mkdir()
    with pytest.raises(Unavailable): export(web, monkeypatch, method, items, paged, out / 'b')
    assert paged.asked == ['', LATER] and list(out.iterdir()) == []
