"""h-pack-outline-optional: an export whose survey is in a system Ophiolite declares but does not convert has no
outline, and its report (`ophiolite.starter-export/2`) says so; every other report stays /1, byte for byte.

C1, the reader: `ophiolite starter build` takes a /2 report only with `outline` null and `outline_absent` exactly
{reason, crs, sentence}; a /1 report is read as before. The reports here are sb's real export of the synthetic survey
(test_starter_archive_pack's `exports`) with the report rewritten and its outline file removed."""
import json

import pytest

from ophiolite import starter
from ophiolite import starter_archive as sa
from test_starter_archive_pack import SENTENCE, another, build, copied, current, exports, nothing_landed, project, refused  # noqa: F401 (fixtures)
from test_starter_export import exported_once, staged  # noqa: F401 (fixture)
from test_starter_outline_crs import LICENCE, SENTENCE as UNCONVERTED

pytest.importorskip('numpy')
pytest.importorskip('pyproj')

ABSENT = {'reason': 'not-converted', 'crs': 'EPSG:9999',
          'sentence': 'A declared system is kept as stated but is not converted to longitude and latitude, so no outline from the data is drawn.'}


def absent(change=None):
    """A change for `another`: the report as /2 with its outline absent, then CHANGE(report); the outline file removed."""
    def apply(target, report):
        (target / 'files/outline.geojson').unlink()
        report.update(format='ophiolite.starter-export/2', outline=None, outline_absent=dict(ABSENT))
        if change: change(report)
    return apply


def tree(path):
    return {str(p.relative_to(path)): p.read_bytes() for p in sorted(path.rglob('*')) if p.is_file() and p.name != 'landing.json'}


def test_a_report_that_states_its_outline_absent_builds_the_same_pack(exports, tmp_path, project):
    """Catches: /2 not accepted; the reader needing the outline file. The pack's files are those of the /1 build; only
    the journal's binding of the report differs (it is the report's sha256)."""
    folder1, export1 = copied(exports, 'time', tmp_path / 'one')
    build(folder1, export1, project)
    project.__init__()  # a new project for the second build: the same files land again
    folder2, export2 = copied(exports, 'time', tmp_path / 'two')
    another(export2, 'absent-1', absent())
    build(folder2, export2, project)
    assert tree(folder2 / 'pack') == tree(folder1 / 'pack')
    bound = [json.loads((f / 'pack/landing.json').read_text())['bindings']['export']['report'] for f in (folder1, folder2)]
    assert bound[0] != bound[1] and bound[1] == starter.sha256((current(export2) / 'derived.json').read_bytes())


CASES = {
    'outline named': lambda r: r.update(outline='outline.geojson'),
    'no outline key': lambda r: r.pop('outline'),
    'no outline_absent': lambda r: r.pop('outline_absent'),
    'outline_absent a string': lambda r: r.update(outline_absent=ABSENT['sentence']),
    'an extra key': lambda r: r['outline_absent'].update(note='more'),
    'no reason': lambda r: r['outline_absent'].pop('reason'),
    'no crs': lambda r: r['outline_absent'].pop('crs'),
    'no sentence': lambda r: r['outline_absent'].pop('sentence'),
    'reason approximate': lambda r: r['outline_absent'].update(reason='approximate'),
    'crs empty': lambda r: r['outline_absent'].update(crs=''),
    'crs a number': lambda r: r['outline_absent'].update(crs=9999),
    'sentence empty': lambda r: r['outline_absent'].update(sentence=''),
    'sentence a list': lambda r: r['outline_absent'].update(sentence=[ABSENT['sentence']]),
    'version 3': lambda r: r.update(format='ophiolite.starter-export/3'),
}


@pytest.mark.parametrize('case', sorted(CASES))
def test_a_report_that_does_not_state_the_absence_whole_is_refused(exports, tmp_path, project, case):
    """Catches each part of the check: the null, both keys, the closed reason list, the strings, and the version exactly
    (a valid absent report with only its version changed to /3)."""
    folder, export = copied(exports, 'time', tmp_path)
    another(export, 'absent-1', absent(CASES[case]))
    assert refused(build, folder, export, project) == SENTENCE % export + starter.NOT_WRITTEN
    nothing_landed(folder, project)


# --- C2, the writer ---------------------------------------------------------------------------------------------------
# The catalogue fixture: the packaged rows, with the synthetic survey's own system (EPSG:32631) or one stated in its
# place re-marked as a row Ophiolite declares but does not convert, under a literal name.

NAME = 'A declared survey system'
SENT = 'A declared survey system is kept as stated but is not converted to longitude and latitude, so no outline from the data is drawn.'
TOOLS = {'python': '3.12.0', 'ophiolite': '0', 'lasio': '0', 'pyproj': '0'}
FROZEN = ('71acd7c4793e889d93c4343423ab3085da16f4239e5124a3fa72617d8c397f2c',  # derived.json, measured on main 85bdc2fa4 before C1
          'b1f6db9785a6fb09286099b9f4538ca38e8ef98aa4cbf3a9e1d2e0a687115ae2')  # outline.geojson, the same run


def declared(monkeypatch, code='EPSG:32631', convertible=False, declarable=True):
    catalogue = {**sa.convertible(), code: {**sa.convertible().get(code, {}), 'code': code, 'name': NAME, 'declarable': declarable, 'convertible': convertible}}
    monkeypatch.setattr(sa, 'convertible', lambda: catalogue)


@pytest.fixture
def spy(monkeypatch):
    import pyproj
    built, real = [], pyproj.Transformer.from_crs
    monkeypatch.setattr(pyproj.Transformer, 'from_crs', lambda *a, **kw: built.append(a[0]) or real(*a, **kw))
    return built


@pytest.fixture
def fake(monkeypatch):
    """The real exporter on the fake odbind, in its own process."""
    import os
    from test_starter_export import CONNECTOR, FAKE
    monkeypatch.setenv('PYTHONPATH', os.pathsep.join([str(FAKE), str(CONNECTOR)]))
    monkeypatch.delenv('FAKE_ODBIND_VARIANT', raising=False)
    return monkeypatch


def exported(tmp_path, name='definition', **kw):
    from test_starter_export import made, run
    folder, out = made(tmp_path / name), tmp_path / (name + '-out')
    out.mkdir()
    report, export = run(folder, out, **kw)
    return folder, out, report, export


def test_a_declared_system_is_exported_without_an_outline_and_the_report_says_why(tmp_path, fake, spy):
    """Catches: the file still written; a transformer built first; the code in the sentence instead of the name. The
    report is the /1 report of the same export with only the outline fields changed."""
    _, _, before, _ = exported(tmp_path, 'one', instance='lab-7')
    declared(fake)
    spy.clear()
    _, _, report, export = exported(tmp_path, 'two', instance='lab-7')
    assert {k: report[k] for k in ('format', 'outline', 'outline_absent')} == {
        'format': 'ophiolite.starter-export/2', 'outline': None, 'outline_absent': {'reason': 'not-converted', 'crs': 'EPSG:32631', 'sentence': SENT}}
    rest = lambda r: {k: v for k, v in r.items() if k not in ('format', 'outline', 'outline_absent', 'definition')}
    assert rest(report) == rest(before) and 'outline_absent' not in before
    assert not (export / 'files/outline.geojson').exists() and spy == []
    assert json.loads((export / 'derived.json').read_text()) == report


def test_the_writer_and_the_reader_agree(tmp_path, fake, project):
    """Catches: the writer and the reader disagreeing (F7): the real /2 export, no outline file, builds."""
    from test_starter_archive_pack import build as built
    declared(fake)
    folder, out, report, export = exported(tmp_path)
    assert report['format'] == 'ophiolite.starter-export/2' and not (export / 'files/outline.geojson').exists()
    built(folder, out, project)
    assert (folder / 'pack/starter.json').exists() and 'outline' not in json.loads((folder / 'pack/starter.json').read_text())


def test_a_convertible_export_keeps_its_report_and_outline_byte_for_byte(tmp_path, fake):
    """The "no behaviour change" proof: with the tools pinned, the /1 report and the outline equal the bytes measured on
    main before this lane (the producer instance named, as the computer's own differs per run). Catches: /2 or
    `outline_absent` leaking into /1; any reordering."""
    fake.setattr(starter, 'tools', lambda: dict(TOOLS))
    _, _, report, export = exported(tmp_path, instance='lab-7')
    assert (starter.sha256((export / 'derived.json').read_bytes()), starter.sha256((export / 'files/outline.geojson').read_bytes())) == FROZEN


@pytest.fixture
def doc(tmp_path, exported_once):
    return staged(tmp_path, exported_once)


def test_a_stated_system_in_the_row_is_not_drawn_and_names_that_system(monkeypatch, doc, spy):
    """Catches: the survey's own field read instead of the effective system."""
    stage, d, defn = doc
    d['survey'] = {**d['survey'], 'crs': '', 'stated_crs': 'EPSG:9999'}
    declared(monkeypatch, 'EPSG:9999')
    assert sa.outline(defn, d, LICENCE, stage) is None and spy == []
    assert sa.absence(d['survey']) == {'reason': 'not-converted', 'crs': 'EPSG:9999', 'sentence': SENT}


def test_a_row_neither_converted_nor_declared_still_refuses(monkeypatch, doc, spy):
    """Catches: the branch keyed on "not convertible" alone."""
    stage, d, defn = doc
    declared(monkeypatch, declarable=False)
    assert refused(sa.outline, defn, d, LICENCE, stage) == UNCONVERTED % 'EPSG:32631' and spy == []


def test_no_system_with_positioned_features_still_refuses_as_before(monkeypatch, doc):
    """Catches: the absent branch taken before the no-system check."""
    stage, d, defn = doc
    d['survey'] = {**d['survey'], 'crs': ''}
    declared(monkeypatch)
    assert refused(sa.outline, defn, d, LICENCE, stage).startswith('The survey states no coordinate system, so the outline cannot place the ')


def test_nothing_positioned_in_the_row_gives_the_empty_outline_as_before(monkeypatch, doc, spy):
    """Catches: the new branch moved outside the guard for positioned features (F9)."""
    stage, d, defn = doc
    d = {**d, 'cubes': {}, 'wells': {}, 'files': [f for f in d['files'] if f['kind'] != 'seismic-2d']}
    declared(monkeypatch)
    assert sa.outline(defn, d, LICENCE, stage)['features'] == [] and spy == []


def test_the_surveys_own_convertible_system_wins_over_a_stated_one_in_the_row(monkeypatch, doc, spy):
    """Catches: the stated system read before the survey's own (F10)."""
    stage, d, defn = doc
    d['survey'] = {**d['survey'], 'crs': 'EPSG:32631', 'stated_crs': 'EPSG:9999'}
    declared(monkeypatch, 'EPSG:9999')
    assert len(sa.outline(defn, d, LICENCE, stage)['features']) == 4 and spy == ['EPSG:32631']


def test_the_constants_the_writer_uses():
    assert (sa.REPORT, sa.REPORT2, sa.ABSENT_REASONS) == ('ophiolite.starter-export/1', 'ophiolite.starter-export/2', ('not-converted',))
    assert sa.OUTLINE_ABSENT % 'NAD27 / UTM zone 15N' == ('NAD27 / UTM zone 15N is kept as stated but is not converted to longitude and latitude, '
                                                          'so no outline from the data is drawn.')
