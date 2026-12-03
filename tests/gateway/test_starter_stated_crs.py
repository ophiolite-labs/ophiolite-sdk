"""h-survey-crs-stated C2: a starter pack whose crs decisions are one chosen system exports a survey whose OpendTect
settings name none (the fake odbind's `nocrs`), places it in the outline and declares it on every landing.

The real exporter runs on the fake odbind in its own process (as `test_starter_export` runs it); the build lands each
derived file through the Connectors' typed readers (`test_starter_archive_pack.Intake`). Every expected value is a
literal: the fake's positions are EPSG:32631 metres, so the outline is `test_starter_export`'s RINGS and HEADS."""
import json
import os
import subprocess

import pytest

from ophiolite import starter_archive as sa
from test_starter_archive_pack import CRS, DECLARED, PATH_DECLARED, build, current, project  # noqa: F401 (fixture)
from test_starter_export import CONNECTOR, FAKE, HEADS, RINGS, made, refused, run

NOTE = 'the system the survey\'s own note names'
CHOSEN = ('A coordinate system is stated to the export only when every crs decision is chosen, with one value; this pack\'s crs '
          'decisions are not. Choose one system for every object, each with its note, or take every crs from the data. Nothing was sent.')


def chose(d, crs=CRS, only=None, other=None):
    """Every crs decision (or ONLY's subjects) chosen as CRS with its note; OTHER {subject: value} chosen otherwise."""
    for r in d['decisions']:
        if r['topic'] == 'crs' and (only is None or r['subject'] in only):
            r.update(value=(other or {}).get(r['subject'], crs), source='chosen', note=NOTE)


@pytest.fixture
def spied(monkeypatch):
    """The exporter's argv, each call; the real process runs on the fake odbind stating no coordinate system."""
    calls, real = [], subprocess.run
    monkeypatch.setenv('PYTHONPATH', os.pathsep.join([str(FAKE), str(CONNECTOR)]))
    monkeypatch.setenv('FAKE_ODBIND_VARIANT', 'nocrs')
    monkeypatch.setattr(sa.subprocess, 'run', lambda argv, **kw: calls.append(list(argv)) or real(argv, **kw))
    return calls


def test_a_chosen_crs_reaches_the_export_the_outline_and_every_landing(tmp_path, spied, project):
    """Catches: the chosen crs not passed as --crs (the export refuses the wells); `effective_crs` reading the survey's
    crs only (the outline refuses); `declarations` keeping the survey's own (`unknown` is declared); the statement
    written into the survey's crs (the literal '' fails)."""
    folder, export = made(tmp_path / 'definition', edit=chose), tmp_path / 'export'
    report, _ = run(folder, export)
    assert len(spied) == 1 and spied[0][-2:] == ['--crs', CRS]
    files = current(export) / 'files'
    survey = json.loads((files / 'export.json').read_text())['survey']
    assert (survey['crs'], survey['stated_crs']) == ('', CRS)
    assert (report['survey']['crs'], report['survey']['stated_crs']) == ('', CRS)
    derived = json.loads((current(export) / 'derived.json').read_text())['survey']
    assert (derived['crs'], derived['stated_crs']) == ('', CRS)
    o = json.loads((files / 'outline.geojson').read_text())
    assert {f['properties']['name']: f['geometry']['coordinates'] for f in o['features'] if f['properties']['kind'] == 'wellbore'} == HEADS
    assert {f['properties']['name']: f['geometry']['coordinates'] for f in o['features'] if f['properties']['kind'] == 'survey-3d'} == {n: [r] for n, r in RINGS.items()}
    build(folder, export, project)
    assert {n: d for n, (_, d, _) in project.read.items()} == {
        'Syn.sgy': DECLARED['time']['segy/1'], 'Syn2.sgy': DECLARED['time']['segy/1'], 'Top.csv': DECLARED['time']['points-csv/1'],
        'SYN-A-positions.csv': PATH_DECLARED, 'SYN-B-positions.csv': PATH_DECLARED, 'SYN-A.las': None}
    assert (project.read['Syn.sgy'][2]['crs'], project.read['Top.csv'][2]['crs']) == ('EPSG:32631', 'EPSG:32631')


@pytest.mark.parametrize('edit', [
    lambda d: chose(d, only=('SYN-A',)),                     # one chosen beside crs decisions from the data
    lambda d: chose(d, other={'Syn': 'EPSG:23031'}),         # every crs chosen, two values
], ids=['one-chosen-others-data', 'two-chosen-values'])
def test_crs_decisions_that_are_not_one_chosen_value_refuse_before_the_export_runs(tmp_path, spied, edit):
    """Catches: passing --crs when the decisions disagree (the exporter is started, and its argv recorded)."""
    folder, out = made(tmp_path / 'definition', edit=edit), tmp_path / 'out'
    assert refused(run, folder, out) == CHOSEN
    assert spied == [] and not (out / 'derived.json').exists()


def test_the_survey_system_wins_over_a_stated_one_in_the_agreement(tmp_path):
    """`agreed` is called directly (the connector refuses this pair before any file): the survey's crs is what the
    decisions must match. Catches: the stated system read before the survey's."""
    survey = {'crs': 'EPSG:32631', 'stated_crs': 'EPSG:23031', 'zdomain': 'twt', 'zunit': 'ms'}
    sa.agreed(sa.definition(made(tmp_path / 'a', edit=chose) / 'definition.json'), {'survey': survey})
    defn = sa.definition(made(tmp_path / 'b', edit=lambda d: chose(d, crs='EPSG:23031')) / 'definition.json')
    assert refused(sa.agreed, defn, {'survey': survey}) == 'Decision crs for Syn is EPSG:23031; the survey says EPSG:32631. Nothing was sent.'
