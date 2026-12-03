"""h-survey-crs-send C3: the starter outline places a cube, a well or a line only in a coordinate system the packaged
`ophiolite.coordinate-systems/1` marks convertible; any other refuses before a transformer is built and before the
export publishes anything. The export is test_starter_export's real one (`Syn_Survey` on the fake odbind); the codes
outside the catalogue are named only, no position in them is written anywhere. h-pack-outline-optional: the code outside
the catalogue is EPSG:2154, which no catalogue version declares (EPSG:26720 becomes declarable with NAD27 / UTM)."""
import json

import pytest

from ophiolite import starter_archive as sa
from test_starter_export import APACHE, exported_once, made, refused, run, staged  # noqa: F401 (fixture)

pytest.importorskip('numpy')
pyproj = pytest.importorskip('pyproj')

SENTENCE = ('The survey\'s coordinate system %s is not one Ophiolite converts to longitude and latitude, so the pack\'s outline '
            'cannot place its cubes, wells or lines. Nothing was sent.')
LICENCE = {'spdx': 'Apache-2.0', 'name': APACHE['name']}


@pytest.fixture
def spy(monkeypatch):
    """Every `Transformer.from_crs` call, by its source system."""
    built, real = [], pyproj.Transformer.from_crs
    monkeypatch.setattr(pyproj.Transformer, 'from_crs', lambda *a, **kw: built.append(a[0]) or real(*a, **kw))
    return built


def test_a_survey_outside_the_catalogue_is_refused_before_any_transformer(tmp_path, exported_once, spy):
    """Catches: the check removed (the outline is placed in EPSG:2154); the check after the transformer (the spy)."""
    stage, doc, defn = staged(tmp_path, exported_once)
    doc['survey']['crs'] = 'EPSG:2154'
    assert refused(sa.outline, defn, doc, LICENCE, stage) == SENTENCE % 'EPSG:2154'
    assert spy == []


def test_a_stated_system_outside_the_catalogue_is_refused_the_same_way(tmp_path, exported_once, spy):
    stage, doc, defn = staged(tmp_path, exported_once)
    doc['survey'] = {**doc['survey'], 'crs': '', 'stated_crs': 'EPSG:2154'}
    assert refused(sa.outline, defn, doc, LICENCE, stage) == SENTENCE % 'EPSG:2154' and spy == []


def test_a_convertible_system_that_is_not_declarable_still_places_the_outline(tmp_path, exported_once, spy):
    """Catches: the check reading `declarable` (EPSG:3857 is convertible, not declarable)."""
    stage, doc, defn = staged(tmp_path, exported_once)
    doc['survey']['crs'] = 'EPSG:3857'
    assert len(sa.outline(defn, doc, LICENCE, stage)['features']) == 4 and spy == ['EPSG:3857']


def test_a_pack_without_positioned_features_does_not_ask_the_catalogue(tmp_path, exported_once, spy):
    """Nothing to place: the outline is empty as before, whatever the system."""
    stage, doc, defn = staged(tmp_path, exported_once)
    doc = {**doc, 'survey': {**doc['survey'], 'crs': 'EPSG:2154'}, 'cubes': {}, 'wells': {},
           'files': [f for f in doc['files'] if f['kind'] != 'seismic-2d']}
    assert sa.outline(defn, doc, LICENCE, stage)['features'] == [] and spy == []


def test_the_export_publishes_nothing_when_the_outline_refuses(tmp_path, monkeypatch, exported_once):
    """The real export, the catalogue read without the survey's own EPSG:32631: refused, no derived.json anywhere."""
    from test_starter_export import CONNECTOR, FAKE
    import os
    folder, out = made(tmp_path / 'definition'), tmp_path / 'out'
    out.mkdir()
    catalogue = {code: s for code, s in sa.convertible().items() if code != 'EPSG:32631'}
    monkeypatch.setattr(sa, 'convertible', lambda: catalogue)
    monkeypatch.setenv('PYTHONPATH', os.pathsep.join([str(FAKE), str(CONNECTOR)]))
    monkeypatch.delenv('FAKE_ODBIND_VARIANT', raising=False)
    assert refused(run, folder, out) == SENTENCE % 'EPSG:32631'
    assert sorted(p.name for p in out.rglob('derived.json')) == []
    assert json.loads((exported_once[1] / 'derived.json').read_text())['export'].startswith('exports/')  # the same export with the catalogue's own
