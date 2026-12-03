"""h-cube-nulls-stated C3: the starter on a cube with positions without a trace. The fake odbind's variant `sparse`
leaves Syn's (12, 22) and (14, 26) without a trace and `sparse-edge` also its whole edge inline 16 (the connector's
C2 fixture); the real exporter (`ophiolite_opendtect.export`, its own process) writes them when the definition
chooses how, and the starter reads them back, states them in its report, its landings and the Python target.

Counted by hand: Syn's grid is inlines 10-16 step 2 by crosslines 20-26 step 2, 16 positions. The Python target reads
the middle inline 12: crosslines 20, 24 and 26 hold traces, 22 is a gap. With the edge cut the grid is inlines 10-14,
12 positions, of which (12, 22) and (14, 26) are without a trace; the source axes keep inline 16."""
import json
import os
import shutil

import pytest

from ophiolite import starter, starter_archive as sa
from test_starter_archive_pack import build, project  # noqa: F401 (project: a fixture)
from test_starter_export import CONNECTOR, FAKE, made, refused, run
from test_starter_python import both

LEFT, CUT = sa.NULLS_LEFT_OUT, sa.NULLS_EDGE_CUT
NOTE = 'OpendTect holds no trace there; the pack leaves those positions out'
FULL = {'inline': [10, 16, 2], 'crossline': [20, 26, 2]}


def chose(choices, source='chosen', note=NOTE):
    """A definition edit: the nulls decision of each cube in CHOICES set to its value, with SOURCE and NOTE."""
    def edit(d):
        both(d)
        for r in d['decisions']:
            if r['topic'] == 'nulls' and r['subject'] in choices:
                r.update(value=choices[r['subject']], source=source)
                if note is not None: r['note'] = note
    return edit


def exported(where, choices, variant='sparse', **kw):
    """(definition folder, export OUT, report) of the real exporter's run on the fake odbind of VARIANT."""
    folder, export = made(where / 'definition', edit=chose(choices, **kw)), where / 'export'
    export.mkdir()
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv('PYTHONPATH', os.pathsep.join([str(FAKE), str(CONNECTOR)]))
        mp.setenv('FAKE_ODBIND_VARIANT', variant)
        report, _ = run(folder, export)
    return folder, export, report


def cube(report, name):
    (f,) = [f for f in report['files'] if f['path'] == 'seismic/%s.sgy' % name]
    return f


@pytest.fixture(scope='module')
def left(tmp_path_factory):
    return exported(tmp_path_factory.mktemp('left'), {'Syn': LEFT})


def test_a_cube_left_out_is_stated_in_the_report_and_the_full_cube_beside_it_is_not(left):
    """Catches: the choice not passed to the export (it refuses Syn), the report dropping absent/source_axes/nulls, or the
    read-back's digest without the mask (the export would be refused as differing)."""
    _, _, report = left
    syn = cube(report, 'Syn')
    assert {k: syn[k] for k in ('axes', 'absent', 'source_axes', 'nulls')} == {
        'axes': {**FULL, 'z': syn['axes']['z']}, 'absent': 2, 'source_axes': {**FULL, 'z': syn['axes']['z']}, 'nulls': LEFT}
    assert set(cube(report, 'Syn2')) == {'path', 'kind', 'object'}


def test_the_edge_cut_states_the_written_and_the_asked_axes(tmp_path):
    """Catches: source_axes taken from the written file (inline 16 would be lost), or the cut not stated."""
    _, _, report = exported(tmp_path, {'Syn': CUT}, variant='sparse-edge')
    syn = cube(report, 'Syn')
    z = syn['axes']['z']
    assert (syn['axes'], syn['source_axes'], syn['absent'], syn['nulls']) == (
        {'inline': [10, 14, 2], 'crossline': [20, 26, 2], 'z': z}, {**FULL, 'z': z}, 2, CUT)


def test_no_choice_refuses_with_the_connectors_count(tmp_path):
    """Catches: the export run without its refusal, so a position without a trace would travel as a value."""
    said = refused(exported, tmp_path, {})
    assert 'The cube “Syn” has 2 positions without a trace. Choose how positions without a trace should be exported.' in said


@pytest.mark.parametrize('source', ['data', 'publisher'])
def test_a_choice_not_chosen_is_refused_before_anything_is_extracted(tmp_path, source):
    """Catches: chosen_nulls accepting a left-out value from the data or the publisher."""
    said = refused(exported, tmp_path, {'Syn': LEFT}, source=source, note=None)
    assert said == ('Decision nulls for Syn says “positions without a trace left out”, which only the person can choose: state it '
                    'as chosen, with a note saying why. Nothing was sent.')
    assert list((tmp_path / 'export').iterdir()) == []  # refused before the export folder is made


def test_a_chosen_value_without_its_note_is_refused_by_the_definition(tmp_path):
    said = refused(exported, tmp_path, {'Syn': LEFT}, note=None)
    assert 'a chosen value needs its note' in said


def test_each_cube_has_its_own_choice(tmp_path):
    """Catches: one choice applied to every cube (Syn2 has a trace everywhere, so the connector refuses it by name)."""
    said = refused(exported, tmp_path, {'Syn': LEFT, 'Syn2': LEFT})
    assert 'The cube “Syn2” has a trace at every position, so “positions without a trace left out” does not describe it.' in said


def derived_of(folder, export):
    """The derived files as `build` takes them: the report, read and inventoried by the starter itself."""
    defn = sa.definition(folder / 'definition.json')
    report, _, where = starter.exported(export, defn, (folder / 'definition.json').read_bytes())
    return starter.inventory(report, where, defn['inputs'][0], export)


def test_the_landing_is_segy_3_and_the_python_target_states_the_gap(left):
    """Catches: the profile left segy/1; absence not passed to the read (cube_inline refuses the sparse grid); the gap
    not stated or a sample read at the gap."""
    folder, export, _ = left
    derived = derived_of(folder, export)
    syn = next(d for d in derived if d['path'] == 'seismic/Syn.sgy')
    assert (starter.landing_profile(syn), syn['absent'], syn['positions']) == ('segy/3', 2, 16)
    assert starter.landing_profile(next(d for d in derived if d['path'] == 'seismic/Syn2.sgy')) == 'segy/1'
    want = starter.expected(derived)
    assert (want['cube'], want['inline'], want['crosslines'], want['gaps']) == ('seismic/Syn.sgy', 12, [20, 26, 2], [22])
    assert [s['crossline'] for s in want['samples']] == [20, 24, 26]


def test_the_pack_notebook_reads_the_gap_as_no_value(left, tmp_path):
    """The packaged notebook on the derived files and the Python target's expected values. Catches: the notebook reading
    the sparse cube by geometry (segyio refuses it), filling the gap with zeros (the gap is not found) or summing it."""
    from test_pack_notebook import notebook
    folder, export, _ = left
    derived = derived_of(folder, export)
    files = tmp_path / 'pack' / 'files'
    for d in derived:
        (files / d['path']).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(d['local'], files / d['path'])
    (files / 'targets/python').mkdir(parents=True)
    (files / starter.PY_EXPECTED).write_text(json.dumps(starter.expected(derived)))
    done, result = notebook(tmp_path, pack=tmp_path / 'pack')
    assert done.returncode == 0, done.stderr
    assert (result['inline'], result['gaps'], [s['crossline'] for s in result['samples']], result['differences']) == (12, [22], [20, 24, 26], [])
    oracle = starter.python_oracle(result)
    assert starter.PY_GAPS_LINE % (12, 1) in oracle['compared']


def test_over_the_positions_limit_is_refused_before_the_first_upload(left, project, tmp_path):
    """Catches: positions counted as traces (14 traces fit a limit of 15; the grid's 16 positions do not), or the
    check after an upload."""
    folder, export, _ = left
    shutil.copytree(folder, tmp_path / 'definition')
    said = refused(build, tmp_path / 'definition', export, project, limits={'max_traces': 15})
    assert said == starter.TOO_MANY_POSITIONS % ('seismic/Syn.sgy', '16', '15') + starter.NOTHING_SENT
    assert project.runs == {}
