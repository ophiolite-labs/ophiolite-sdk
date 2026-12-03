"""E221 s0 C4: `ophiolite data catalog recent|summary` and `Client.data_assets()` / `data_asset_summary()`: the data
assets you may read, newest change first, read whole over the pages of catalog/recent, in plain words by default (never
an id) and as the served ophiolite.data-assets/1 document with --json. The fake gateway serves the contract's two page
fixtures and its summary fixture. Each test names the mutation it catches."""
import json
from importlib import resources

import httpx
import pytest

from ophiolite import Client, cli
from ophiolite.errors import PermissionRefused, VerificationFailed


def fixture(name):
    return json.loads(resources.files('ophiolite').joinpath('contracts/catalog/v1/fixtures/valid/' + name).read_text())


PAGES = [fixture('data-assets-page-1.json'), fixture('data-assets-page-2.json')]
SUMMARY = fixture('data-asset-summary.json')
WORDS = ['Top Delft (esri-ascii-grid/1), changed by Ben on 2026-11-25T16:12:00Z',
         'WLD-GT-01, GR (las2/1), changed by Ana on 2026-11-22T09:31:00Z',
         'WLD-GT-01, DT (las2/1), changed by Ana on 2026-11-21T10:00:00Z',
         'Tops (well-tops-csv/1), changed by Ana on 2026-11-19T14:05:00Z',
         'An unnamed item (table-csv/1), changed by Ana on 2026-11-18T08:00:00Z',
         'DT (curve), changed by: not recorded']
SUMMARY_WORDS = ['esri-ascii-grid/1: 1 item, changed by Ben on 2026-11-25T16:12:00Z',
                 'las2/1: 2 items, changed by Ana on 2026-11-22T09:31:00Z',
                 'well-tops-csv/1: 1 item, changed by Ana on 2026-11-19T14:05:00Z',
                 'table-csv/1: 1 item, changed by Ana on 2026-11-18T08:00:00Z',
                 'curve: 1 item, changed by: not recorded',
                 'Wells: 2; wellbores: 3']


class Gateway:
    """catalog/recent over PAGES (page 2 behind page 1's cursor, or page 1 again when `repeat`) and catalog/summary."""
    def __init__(self, repeat=False, member=True, project='p-west'):
        self.bodies, self.repeat, self.member, self.project = [], repeat, member, project

    def __call__(self, request):
        op = request.url.path.rsplit('/', 1)[1]
        assert request.url.path == '/api/v1/projects/p-west/catalog/' + op and op in ('recent', 'summary')
        body = json.loads(request.content); self.bodies.append((op, body))
        if not self.member: return httpx.Response(403, json={'error': 'Project access denied', 'code': 'PERMISSION_DENIED', 'message': 'Project access denied'})
        if op == 'summary': return httpx.Response(200, json=dict(SUMMARY, project=self.project))
        page = PAGES[0] if body.get('cursor') is None or self.repeat else PAGES[1]
        return httpx.Response(200, json=dict(page, project=self.project))


def client(gateway):
    return Client('https://gateway.example', 'p-west', None, httpx.Client(transport=httpx.MockTransport(gateway)))


def run(gateway, *argv):
    return cli._catalog(cli.parser().parse_args(['catalog', *argv]), client(gateway))


def test_recent_is_said_in_plain_words_newest_first(capsys):
    """D-4. Mutations: the author's id printed for a named author -> 'ben'; the unnamed row printed blank; only the
    first page read -> three lines."""
    g = Gateway()
    run(g, 'recent')
    out = capsys.readouterr().out
    assert out.splitlines() == WORDS
    assert not any(token in out for token in ('a-horizon', 'r-gr-1', 'ben', 'name-not-recorded'))  # only --json carries them
    assert g.bodies == [('recent', {'project_id': 'p-west', 'limit': 100}),
                        ('recent', {'project_id': 'p-west', 'limit': 100, 'cursor': '2026-11-21T10:00:00Z|retained|a-dt'})]


def test_recent_json_is_the_served_document_read_whole(capsys):
    """Mutations: only the first page kept -> three rows; the second page's names dropped; `next` left as page 1's."""
    shown = run(Gateway(), 'recent', '--json')
    assert json.loads(capsys.readouterr().out) == shown
    assert shown == dict(PAGES[0], rows=PAGES[0]['rows'] + PAGES[1]['rows'], next=None)


def test_summary_in_words_and_as_json(capsys):
    """Mutation: the wells line dropped; the plural lost ('2 item')."""
    run(Gateway(), 'summary')
    assert capsys.readouterr().out.splitlines() == SUMMARY_WORDS
    assert run(Gateway(), 'summary', '--json') == SUMMARY


def test_a_project_you_are_not_in_exits_with_access():
    with pytest.raises(PermissionRefused) as refused: run(Gateway(member=False), 'summary')
    assert cli.exit_code(refused.value) == cli.EXIT['access'] == 3


@pytest.mark.parametrize('gateway, asked', [(Gateway(repeat=True), 2), (Gateway(project='p-other'), 1)], ids=['repeated-cursor', 'other-project'])
def test_a_page_that_cannot_be_trusted_stops_the_read(gateway, asked):
    """Mutations: the seen-cursor guard removed -> the read runs to DATA_ASSET_PAGES (1000 requests); the project check
    removed -> the other project's rows are read whole."""
    with pytest.raises(VerificationFailed): run(gateway, 'recent')
    assert len(gateway.bodies) == asked


def test_the_verb_is_in_the_data_group_and_async():
    parsed = cli.parser().parse_args(['data', 'catalog', 'summary'])
    assert (parsed.command, parsed.action) == ('catalog', 'summary')
    from ophiolite.aio import AsyncClient
    assert all(callable(getattr(AsyncClient, name)) for name in ('data_assets', 'data_asset_pages', 'data_asset_summary'))
