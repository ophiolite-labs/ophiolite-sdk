"""E212 s1b C5 (T5a-T5c), in-process gateway lane: an exported kept wells table carries the credit its rows record, read
from the package download the export already makes (`public_sources`, one entry per manifest asset, at the exact kept
revision), never from where the wells are located today. Strategy E212-s1b-wells-credit-COMMIT-STRATEGY.md (rev 3), C5.

The world is the Platform's test_public_dataset_wells (a sample restore's wells import through the start's key, the
synthetic dataset `synthetic-a`); the export is alice's `Client.export` with a citation."""
import pytest

from ophiolite import export_citation
from ophiolite.bundle import _descriptors_contract
from project_gateway.tests.real_credentials import ORIGIN, access, project, service  # noqa: F401 (fixtures)
from project_gateway.tests.test_public_dataset_link import linked, sdk  # noqa: F401 (fixture)
from project_gateway.tests.test_sample_projects_routes import one_document, world  # noqa: F401 (fixtures)
from project_gateway.tests.test_public_dataset_wells import DECLARED, MAPPING, STATEMENTS, answer, import_wells, listed, located

CITATION = {'title': 'Kept wells', 'description': 'The wells table a sample restore kept.'}
# The same two wells, elsewhere: imported by alice's own key, so their rows record no dataset.
ELSEWHERE = b'id,name,x,y\r\nS-1,Synthetic 1,610000.5,6090000.25\r\nS-2,Synthetic 2,611000,6091000\r\n'


@pytest.fixture(autouse=True)
def organisation(monkeypatch):
    """The citation's publisher and creators are not under test here (a machine key may not read a story)."""
    monkeypatch.setattr(export_citation, 'publisher', lambda client: 'Synthetic organisation')
    monkeypatch.setattr(export_citation, 'stories', lambda client, selections: [])


def cited(w, asset, revision, path):
    """alice's cited export of the kept rows at exactly (ASSET, REVISION): (licence, notice) as the bundle states them."""
    try: opened = sdk(w, w.key('alice')).export([(asset, revision, None)], path, citation=CITATION)
    finally: w.c.cookies.clear()
    [table] = opened.assets
    assert (table.type, table.asset_id, table.revision) == ('well-table', asset, revision)
    citation = opened.manifest['citation']
    return citation['licence'], citation.get('notice')


# --- T5a: the export of the restored kept table credits the dataset ---------------------------------------------------------

def test_the_kept_table_export_credits_the_dataset_its_rows_record(linked, tmp_path):
    w = linked
    asset, revision = import_wells(w, w.K['key'], tmp_path)
    assert cited(w, asset, revision, tmp_path / 'b') == (None, ' '.join(STATEMENTS) + ' ' + _descriptors_contract().MIXED)


# --- T5b: the wells moved to uncredited rows; the export of the first rows keeps their credit ---------------------------------

def test_a_relocated_well_does_not_take_the_credit_from_the_kept_rows(linked, tmp_path):
    w = linked
    asset, revision = import_wells(w, w.K['key'], tmp_path)
    path = tmp_path / 'elsewhere.csv'; path.write_bytes(ELSEWHERE)
    try: done = sdk(w, w.key('alice')).imports.from_table(path, 'wells', MAPPING, declarations=DECLARED, authority='synthetic', command_id='elsewhere')
    finally: w.c.cookies.clear()
    assert done['run']['state'] == 'complete', done
    now = located(w)
    assert {(s['asset_id'], s['revision']) for s in now.values()} != {(asset, revision)}  # every well is located elsewhere now
    # rev 4 (M4): the wells answer credits none of them now (its map, beside the entities, has no entry)
    assert all(named is None for _, _, named in listed(w).values()) and 'public_sources' not in answer(w)
    assert cited(w, asset, revision, tmp_path / 'b') == (None, ' '.join(STATEMENTS) + ' ' + _descriptors_contract().MIXED)


# --- T5c: a gateway that serves no `public_sources` (an older one): no credit is invented ------------------------------------

def test_a_download_without_the_field_credits_nothing(linked, tmp_path, monkeypatch):
    w = linked
    from project_gateway.releases import Releases
    asset, revision = import_wells(w, w.K['key'], tmp_path)
    monkeypatch.setattr(Releases, 'credits_locked', lambda self, release: [None] * len(release['manifest']['assets']))
    assert cited(w, asset, revision, tmp_path / 'b') == (None, _descriptors_contract().UNSTATED)
