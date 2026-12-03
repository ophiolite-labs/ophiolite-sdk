"""h-cube-nulls-stated C1 (finding 16a): a horizon's `nulls` decision says what its file holds. A 3D horizon's
points-csv/1 keeps every node with z empty where OpendTect holds no value ("undefined left empty"); a 2D horizon's line
omits its undefined picks ("undefined omitted"). The export entry of a 3D horizon counts its empty rows (`undefined`),
and the read-back compares that count with the file. A pack finalised under the earlier words keeps its record.

On the fake odbind of ophiolite-opendtect/tests/fake_odbind: horizon `Top` has 16 nodes, one undefined (12, 24); the
2D horizon `Syn2DH` is test_starter_horizons2d's. Every expected value is a literal."""
import json
import os
import shutil
import sys

import pytest

from ophiolite import starter, starter_archive as sa
from ophiolite.errors import Refused
from test_starter_archive_pack import build, derive, odbind, project, qualified, survey_at  # noqa: F401 (fixtures)
from test_starter_export import CONNECTOR, FAKE, exported_once, made, run, staged  # noqa: F401 (fixture)
from test_starter_horizons2d import once  # noqa: F401 (fixture)

NOTHING = sa.NOTHING
LEFT_EMPTY, OMITTED = 'undefined left empty', 'undefined omitted'


def refused(fn, *args, **kw):
    with pytest.raises(Refused) as caught: fn(*args, **kw)
    return str(caught.value)


def said(defn, subject, value):
    for r in defn['decisions']:
        if (r['topic'], r['subject']) == ('nulls', subject): r['value'] = value
    defn['values'][('nulls', subject)] = value
    return defn


def test_the_words_are_by_form():
    assert (sa.NULLS['horizons'], sa.HORIZON_2D_NULLS) == (LEFT_EMPTY, OMITTED)


def test_a_3d_horizon_entry_counts_its_empty_rows_and_the_words_agree(tmp_path, exported_once):
    stage, doc, defn = staged(tmp_path, exported_once)
    (top,) = [f for f in doc['files'] if f['kind'] == 'horizons']
    assert (top['rows'], top['undefined']) == (16, 1)
    assert (stage / top['path']).read_text().splitlines()[1 + 1 * 4 + 2] == '500100.38,50.12,,12,24'  # node (12, 24), z empty
    sa.read_back(stage, doc, defn)
    sa.agreed(defn, doc)


def test_a_3d_horizon_said_to_omit_its_undefined_nodes_is_refused_naming_what_its_file_holds(tmp_path, exported_once):
    _, doc, defn = staged(tmp_path, exported_once)
    assert refused(sa.agreed, said(defn, 'Top', OMITTED), doc) == (
        'Decision nulls for Top is undefined omitted; the survey says undefined left empty.' + NOTHING)


def test_a_2d_horizon_said_to_leave_its_undefined_picks_empty_is_refused_naming_what_its_lines_hold(once):
    folder, _, report, export = once
    doc, defn = json.loads((export / 'files' / 'export.json').read_text()), sa.definition(folder / 'definition.json')
    sa.agreed(defn, doc)
    assert refused(sa.agreed, said(defn, 'Syn2DH', LEFT_EMPTY), doc) == (
        'Decision nulls for Syn2DH is undefined left empty; the survey says undefined omitted.' + NOTHING)


def test_an_export_that_does_not_count_its_empty_rows_is_refused_with_export_again(tmp_path, exported_once):
    stage, doc, defn = staged(tmp_path, exported_once)
    for f in doc['files']:
        if f['kind'] == 'horizons': del f['undefined']
    assert refused(sa.read_back, stage, doc, defn) == (
        'The export of horizon Top does not say how many of its nodes hold no value; export it again with this version of the connector.' + NOTHING)


@pytest.mark.parametrize('count', [0, 2])
def test_a_count_that_is_not_the_files_is_refused(tmp_path, exported_once, count):
    """The file's bytes and its digest are the export's own; only the entry's count is changed."""
    stage, doc, defn = staged(tmp_path, exported_once)
    for f in doc['files']:
        if f['kind'] == 'horizons': f['undefined'] = count
    assert refused(sa.read_back, stage, doc, defn) == 'horizons/Top.csv has 1 rows with z empty; export.json says %d.' % count + NOTHING


def test_a_pack_built_under_the_earlier_words_is_qualified_finalised_and_checked_as_it_stands(tmp_path, project, odbind, monkeypatch):
    """M7: a pack whose decision says "undefined omitted" for its 3D horizon (the words before this lane) is not judged
    again by the target, finalise or check: they read the pack, not the export."""
    with monkeypatch.context() as mp:
        mp.setitem(sa.NULLS, 'horizons', OMITTED)  # the earlier words, for the export and the build only
        folder, export = made(tmp_path / 'definition'), tmp_path / 'export'
        mp.setenv('PYTHONPATH', os.pathsep.join([str(FAKE), str(CONNECTOR)]))
        mp.delenv('FAKE_ODBIND_VARIANT', raising=False)
        run(folder, export)
        mp.setenv('PYTHONPATH', os.pathsep.join([str(FAKE), str(CONNECTOR)]))
        build(folder, export, project)
    assert sa.NULLS['horizons'] == LEFT_EMPTY
    doc = json.loads((folder / 'pack/starter.json').read_text())
    assert [r['value'] for r in doc['decisions'] if (r['topic'], r['subject']) == ('nulls', 'Top')] == [OMITTED]
    _, result = qualified(folder, survey_at(tmp_path), project)
    assert result['differences'] == 0
    derive(folder)
    starter.finalise(folder / 'pack', folder / 'custody')
    starter.check(folder / 'pack')
