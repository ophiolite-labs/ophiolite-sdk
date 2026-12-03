"""h-demo-check-sees-items C2 (D6): after `ophiolite demo`, `data check`, `data get` and `exchange send` work in the demo folder, run as
subprocesses of the installed `ophiolite` (the candidate wheel's when OPHIOLITE_TEST_WHEEL_PYTHON is set). The bundle is
this test's own synthetic one: two named logs, tops, a trajectory and a grid. Each step names the mutation it catches."""
import json
import os
from pathlib import Path
import subprocess
import sys
from ophiolite.testing import read_las
from test_demo_bundle_server import ASCENDING, DESCENDING, Log, demo_bundle, typed

FIRST, SECOND = 'Gamma log A', 'Gamma log B'  # the names the bundle gives its logs
CHANGED = 22.25, 30.5  # one GR value of the first log, and what the second version says instead


def python():
    return os.environ.get('OPHIOLITE_TEST_WHEEL_PYTHON') or sys.executable


def ophiolite(folder, *argv, code=0):
    env = {k: v for k, v in os.environ.items() if not k.startswith('OPHIOLITE_')}
    if os.environ.get('OPHIOLITE_TEST_WHEEL_PYTHON'): env.pop('PYTHONPATH', None)  # the wheel's package, not the tree's
    env.update(HOME=str(folder), PATH=str(Path(python()).parent) + os.pathsep + env.get('PATH', ''))
    done = subprocess.run(['ophiolite', *argv], cwd=folder, env=env, capture_output=True, text=True, timeout=300)
    assert done.returncode == code, (argv, done.returncode, done.stdout[-2000:], done.stderr[-2000:])
    return done


def test_demo_check_get_send_in_a_row(tmp_path):
    """Mutations: the inventory empty again → step 1 notes 0 items and step 2 finds nothing; a bundle item listed as
    `native` → step 2 is refused (cannot read here); a publication not listed → step 4's get by name finds nothing;
    the derived head not advanced in the inventory → step 6 says nothing is newer; the upload refusal row removed →
    step 7 is the generic 404 (the same sentence: the server's answer is in `technical`)."""
    place, other = tmp_path / 'work', tmp_path / 'other'; place.mkdir(); other.mkdir()
    reads = [Log('log-b', 'SYN-A', DESCENDING), Log('log-a', 'SYN-B', ASCENDING), typed('tops'), typed('trajectory'), typed('grid')]
    ophiolite(place, 'demo', '--bundle', str(demo_bundle(tmp_path, reads, 'journey', names={'log-b': FIRST, 'log-a': SECOND})))
    demo = ('--configuration', str(place / 'ophiolite-demo' / 'configuration.json'), '--credentials', str(place / 'ophiolite-demo' / 'credential.json'))
    try:
        # 1. the first check notes the bundle's five items
        said = ophiolite(place, 'data', 'check', *demo).stdout
        assert said == 'You hold nothing yet. This first check noted the 5 items you can see; the next check lists what is new.\n'
        # 2. a log by its name, with its GR values as the bundle stores them
        got = json.loads(ophiolite(place, 'data', 'get', '--name', FIRST, '--curve', 'GR', '--output', 'got', '--json', *demo).stdout)
        assert (got['outcome'], got['facts']['name'], got['facts']['number'], got['technical']['asset_id']) == ('got', FIRST, 1, 'log-b')
        curve = json.loads((place / 'got' / 'curve.json').read_text())
        assert (curve['axis'], curve['values']) == ([104.0, 103.0, 102.0, 101.0, 100.0], [41.5, None, 22.25, 10.0, 0.0])
        # 3. a new item based on it
        raw = (place / 'got' / 'artifact.las').read_bytes()
        sent = json.loads(ophiolite(place, 'exchange', 'send', 'got/artifact.las', '--profile', 'las2/1', '--name', 'GR checked', '--how', 'demo journey',
                                    '--based-on', 'log-b', '--json', *demo).stdout)
        assert (sent['outcome'], sent['facts']) == ('sent-new', {'name': 'GR checked', 'number': 1})
        checked = sent['technical']['asset_id']
        # 4. a second folder sees it and holds version 1
        assert ophiolite(other, 'data', 'check', *demo).stdout.startswith('You hold nothing yet. This first check noted the 6 items you can see;')
        assert ophiolite(other, 'data', 'get', '--name', 'GR checked', '--curve', 'GR', '--output', 'v1', *demo).stdout.startswith('Got GR checked, version 1 by Demo')
        # 5. the first folder sends an edited file as version 2
        edited = raw.replace(b'102.0 %r' % CHANGED[0], b'102.0 %r' % CHANGED[1]); assert edited != raw
        (place / 'got' / 'edited.las').write_bytes(edited)
        said = ophiolite(place, 'exchange', 'send', 'got/edited.las', '--profile', 'las2/1', '--name', 'GR checked', '--how', 'demo journey', '--of', checked,
                         '--based-on', 'log-b', *demo).stdout
        assert said == 'Sent GR checked as version 2. Version 1 is kept.\n'
        # 6. the second folder is told of version 2, and gets exactly the edited bytes
        assert ophiolite(other, 'data', 'check', *demo).stdout == '1 newer: GR checked, version 2 by Demo, just now.\n'
        assert ophiolite(other, 'data', 'get', '--name', 'GR checked', '--curve', 'GR', '--output', 'v2', '--latest', *demo).stdout.startswith('Got GR checked, version 2 by Demo')
        assert (other / 'v2' / 'artifact.las').read_bytes() == edited
        assert read_las(edited)['columns']['GR'] == [41.5, None, CHANGED[1], 10.0, 0.0]
        # 7. a bundle item's next version is an upload's, refused as the gateway refuses a key that reads only
        refused = json.loads(ophiolite(place, 'exchange', 'send', 'got/artifact.las', '--profile', 'las2/1', '--name', 'x', '--how', 'x', '--of', 'log-b',
                                       '--based-on', 'log-b', '--rights-confirmed', '--json', *demo, code=3).stdout)['error']
        assert refused['sentence'] == ("The project did not allow this with this access key, so nothing was sent. "
                                       "Check that the key is for this project and can write, or ask the item's author.")
        assert refused['technical'] == {'code': 'PERMISSION_DENIED', 'status': 403, 'stage': None, 'server_message': 'Automation scope denied'}  # the upload route's own answer
    finally:
        ophiolite(place, 'demo', 'stop')
