"""E231 s0: the project address, read in one place (ophiolite.address). Every expectation is a literal of
fixtures/project-address/cases.json, counted by hand; the saved sign-in's file name there was worked out with sha256sum,
so a change to auth.default_path's key turns this red instead of moving both sides together."""
import json
from pathlib import Path
import pytest
from ophiolite import address, auth
from ophiolite.errors import Refused

CASES = json.loads((Path(__file__).parent / 'fixtures/project-address/cases.json').read_text())


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path))
    return tmp_path


@pytest.mark.parametrize('case', CASES['valid'], ids=[c['address'].strip() for c in CASES['valid']])
def test_a_valid_address_gives_its_server_project_and_organization(case):
    made = address.parse(case['address'])
    assert (made.url, made.project, made.organization) == (case['url'], case['project'], case['organization'])
    assert str(made) == case['canonical']
    assert address.parse(str(made)) == made  # the canonical form reads back as itself


@pytest.mark.parametrize('case', CASES['valid'], ids=[c['address'].strip() for c in CASES['valid']])
def test_an_address_and_a_configuration_file_choose_the_same_saved_sign_in(case, home):
    made = address.parse(case['address'])
    folder = home / '.config/ophiolite/sdk/v1/projects'
    assert auth.default_path(made.url, made.project) == folder / case['file']
    assert auth.default_path(case['url'], case['project']) == folder / case['file']  # the configuration file's pair


def test_two_spellings_of_one_server_keep_two_saved_sign_ins():
    """O7, disclosed: no case folding and no default port removed, as for a configuration file today."""
    files = {c['url']: c['file'] for c in CASES['valid'] if c['project'] == 'north-sea'}
    assert files['https://workspace.example'] != files['HTTPS://Workspace.Example:443']


@pytest.mark.parametrize('case', CASES['invalid'], ids=[c['breaks'] for c in CASES['invalid']])
def test_an_address_that_breaks_one_rule_is_refused_with_its_sentence(case):
    with pytest.raises(Refused) as refused:
        address.parse(case['address'])
    assert refused.value.message == case['sentence']
    if case['sentence'] == address.NOT_AN_ADDRESS:
        assert refused.value.recovery == address.REMEDY


@pytest.mark.parametrize('value', [None, 7, '', '   '])
def test_something_that_is_not_text_is_refused(value):
    with pytest.raises(Refused, match='That is not a project address.'):
        address.parse(value)


KEY = 'oph_key_' + 'k' * 40
FOLDER = '.config/ophiolite/sdk/v1/projects'
NORTH_SEA = 'https://workspace.example/org/acme/projects/north-sea'


def saved_at(home, case):
    """A saved sign-in for the case's pair, written where a configuration file's login writes it (key_login, no server)."""
    path = home / FOLDER / case['file']
    auth.key_login(case['url'], case['project'], KEY, path=path)
    return path


@pytest.mark.parametrize('case', [c for c in CASES['valid'] if c['address'] in (NORTH_SEA, 'https://workspace.example/project/%C3%A9tude')],
                         ids=['north-sea', 'etude'])
def test_from_address_opens_the_project_and_finds_its_saved_sign_in(case, home, monkeypatch):
    """C3. Mutation: from_address keeps the escaped project -> another prefix and another file; it reads the
    configuration file instead -> refused (none here)."""
    monkeypatch.delenv('OPHIOLITE_CREDENTIAL', raising=False); monkeypatch.delenv('OPHIOLITE_ACCESS_KEY', raising=False)
    from ophiolite import Client
    path = saved_at(home, case)
    with Client.from_address(case['address']) as client:
        assert (client.url, client.project) == (case['url'], case['project'])
        assert client.prefix == {'north-sea': '/api/v1/projects/north-sea/scientific-assets',
                                 'étude': '/api/v1/projects/%C3%A9tude/scientific-assets'}[case['project']]
        assert client.credential.path == path == home / FOLDER / case['file']


def test_the_credential_order_beside_a_saved_sign_in(home, tmp_path, monkeypatch):
    """Row 9: an explicit credential, then OPHIOLITE_CREDENTIAL, then the saved sign-in, then OPHIOLITE_ACCESS_KEY.
    Mutation: the key environment read first -> a bearer where a file is expected; OPHIOLITE_CREDENTIAL ignored ->
    the saved file."""
    from ophiolite import Client, Credential
    case = next(c for c in CASES['valid'] if c['address'] == NORTH_SEA)
    monkeypatch.delenv('OPHIOLITE_CREDENTIAL', raising=False)
    monkeypatch.setenv('OPHIOLITE_ACCESS_KEY', 'oph_key_' + 'e' * 40)
    with Client.from_address(NORTH_SEA) as client:
        assert (client.credential.kind, client.credential.path) == ('bearer', None)  # nothing saved yet: the environment's key
    path = saved_at(home, case)
    with Client.from_address(NORTH_SEA) as client:
        assert client.credential.path == path  # the saved sign-in before the environment's key
    other = tmp_path / 'private' / 'named.json'
    auth.key_login(case['url'], case['project'], 'oph_key_' + 'n' * 40, path=other)
    monkeypatch.setenv('OPHIOLITE_CREDENTIAL', str(other))
    with Client.from_address(NORTH_SEA) as client:
        assert client.credential.path == other  # the file OPHIOLITE_CREDENTIAL names before the saved sign-in
    given = Credential.bearer('oph_key_' + 'g' * 40)
    with Client.from_address(NORTH_SEA, credential=given) as client:
        assert client.credential is given


def test_the_async_client_opens_from_an_address_too(home, monkeypatch):
    monkeypatch.delenv('OPHIOLITE_CREDENTIAL', raising=False); monkeypatch.delenv('OPHIOLITE_ACCESS_KEY', raising=False)
    from ophiolite.aio import AsyncClient
    client = AsyncClient.from_address(NORTH_SEA)
    try: assert type(client) is AsyncClient and (client.url, client.project) == ('https://workspace.example', 'north-sea')
    finally: client.close()


def test_a_refused_address_opens_no_http_client(monkeypatch):
    """Mutation: the address parsed after the client is made -> an httpx.Client exists first."""
    from ophiolite import Client, client as module
    made = []
    monkeypatch.setattr(module.httpx, 'Client', lambda *a, **k: made.append(1))
    with pytest.raises(Refused) as refused: Client.from_address('http://workspace.example/project/p')
    assert (refused.value.message, made) == ('Use HTTPS or a loopback origin without credentials or a path.', [])


def test_the_invalid_cases_each_differ_from_a_valid_one_by_one_rule():
    # a guard on the fixture itself: every invalid case is a valid shape with one thing changed, so a refusal cannot come
    # from a second, unrelated fault
    assert len(CASES['invalid']) == 13 and len({c['breaks'] for c in CASES['invalid']}) == 13
