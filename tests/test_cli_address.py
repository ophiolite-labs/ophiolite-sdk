"""E231 s0 C2: `--address` on login, check, get, made-for and send. The address gives the pair a configuration file
gives, so the browser sign-in saved for one is the sign-in the other finds. The provider is test_auth.Provider (the
real `auth.device_login` runs over its transport); the exchange verbs run through `cli.main` with the CLI's client
replaced by one over the in-memory project of test_cli_made_for, which records the headers the saved sign-in gives.
Every expectation is a literal; the file name is the one counted by hand in fixtures/project-address/cases.json.
Each test names the mutation it catches."""
import functools
import json
from pathlib import Path

import pytest

from ophiolite import auth, cli
from ophiolite.errors import Refused
from ophiolite.exchange import Exchange
from test_auth import Provider
from test_cli_made_for import Project, REV5, SAID

ADDRESS = 'http://127.0.0.1:8765/project/p'
FILE = 'd3576ee276180d58fe91d2884b8c08bb87e2f58ab056b41ef39d1df0eaa2a3af.json'  # cases.json: http://127.0.0.1:8765, p
SIGNED_IN = {'Authorization': 'Bearer fresh-access', 'X-Ophiolite-Application-Grant': 'fresh-grant'}
ENVELOPE = ['credential', 'family', 'generation', 'schema']
SAVED = ['access_token', 'client_id', 'expires_at', 'grant_id', 'issuer', 'project', 'refresh_token', 'revocation_endpoint',
         'token_endpoint', 'url']
ASKED = {'project_id': 'p', 'scopes': ['read', 'write'], 'capability': 3, 'label': 'Local Python curve application'}
CHECKED = 'You hold nothing yet. This first check noted the 2 items you can see; the next check lists what is new.\n'
GOT = 'Got Porosity, version 1 by Alice Example, 2 hours ago. You now hold it; saved in %s.\n'
SENT = 'Sent Estimate as a new item; it is private until you share it.\n'
KEY = 'oph_key_' + 'k' * 40


class Sent(Project):
    def __init__(self):
        super().__init__(); self.sent = []

    def publish(self, data, request, resolved, command_id, attribution=None):
        self.sent.append((data, request['name'], request.get('based_on')))
        return super().publish(data, request, resolved, command_id, attribution)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.delenv('OPHIOLITE_ACCESS_KEY', raising=False); monkeypatch.delenv('OPHIOLITE_CREDENTIAL', raising=False)
    return tmp_path / 'home' / '.config/ophiolite/sdk/v1/projects'


@pytest.fixture
def provider(monkeypatch):
    """The real device_login over Provider's transport; its approval link is on the address's own server."""
    def here(route, value):
        if route.endswith('/request'): value['approval_url'] = 'http://127.0.0.1:8765/approve?code=APP'
    made = Provider(monkeypatch, errors=['tokens'], state=['approved'], change=here, label='Local Python curve application')
    real = auth.device_login
    monkeypatch.setattr(cli.auth, 'device_login', functools.partial(real, http=made.http))
    return made


@pytest.fixture
def served(monkeypatch):
    """The CLI's client: what it was opened with, and the headers the credential it was given sends."""
    project, opened = Sent(), []

    class Client:
        def __init__(self, url, name, credential): opened.append((url, name, credential.headers(url, name)))
        def __enter__(self): return self
        def __exit__(self, *exc): pass
        def exchange(self, work, sentences=None): return Exchange(project, work, sentences=sentences, clock=lambda: 1000.0 + 7200)
    monkeypatch.setattr(cli, 'Client', Client)
    return project, opened


def configuration(folder):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / 'configuration.json'
    path.write_text(json.dumps({'schema': 'ophiolite.local-configuration/1', 'url': 'http://127.0.0.1:8765', 'project': 'p'}))
    return path


def asked(provider):
    return [json.loads(r.content) for r in provider.calls if r.url.path.endswith('/request')]


def test_login_with_an_address_saves_the_sign_in_a_configuration_file_finds(home, provider, tmp_path, monkeypatch):
    """Mutation: the address ignored for configuration.json -> no configuration.json, refused; the file keyed by
    anything but (url, project) -> another name; a field added to what is saved -> the key lists differ."""
    monkeypatch.chdir(tmp_path)
    cli.main(['login', '--address', ADDRESS, '--write', '--no-browser'])
    assert [p.name for p in home.glob('*.json')] == [FILE]
    saved = json.loads((home / FILE).read_text())
    assert (sorted(saved), sorted(saved['credential'])) == (ENVELOPE, SAVED)
    assert ADDRESS not in (home / FILE).read_text()
    assert asked(provider) == [ASKED]


def test_login_with_the_configuration_file_writes_the_same_file(home, provider, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cli.main(['login', '--configuration', str(configuration(tmp_path / 'c')), '--write', '--no-browser'])
    assert [p.name for p in home.glob('*.json')] == [FILE]
    assert asked(provider) == [ASKED]


@pytest.mark.parametrize('route', ['address', 'configuration'])
def test_check_get_made_for_and_send_use_the_one_saved_sign_in(home, provider, served, tmp_path, monkeypatch, capsys, route):
    """Each route in its own folders, against the same literals. Mutation: --address wired on check only -> get, made-for
    and send do not parse; the saved sign-in not read -> no grant header."""
    monkeypatch.chdir(tmp_path)
    cli.main(['login', '--address', ADDRESS, '--write', '--no-browser'])
    project, opened = served
    given = ['--address', ADDRESS] if route == 'address' else ['--configuration', str(configuration(tmp_path / route))]
    work, got, estimate = tmp_path / route / 'held', tmp_path / route / 'got', tmp_path / route / 'estimate.csv'
    estimate.parent.mkdir(parents=True, exist_ok=True); estimate.write_bytes(b'estimate')
    outs = []
    for argv in (['check'], ['get', '--item', 'poro', '--output', str(got)], ['made-for', '--name', 'Design'],
                 ['send', str(estimate), '--name', 'Estimate', '--profile', 'points-csv/1', '--how', 'by hand', '--based-on', 'poro']):
        capsys.readouterr()
        cli.main(argv + ['--work', str(work)] + given)
        outs.append(capsys.readouterr())
    assert [(o.out, o.err) for o in outs] == [(CHECKED, ''), (GOT % got, ''), (SAID + '\ndesign@' + REV5 + '\n', ''), (SENT, '')]
    assert (got / 'data.bin').read_bytes() == b'porosity v1'
    assert project.sent == [(b'estimate', 'Estimate', ['poro'])]
    assert opened == [('http://127.0.0.1:8765', 'p', SIGNED_IN)] * 4


def test_a_key_in_the_environment_does_not_replace_the_saved_sign_in(home, provider, served, tmp_path, monkeypatch):
    """As today: the key is read only when nothing is saved. Mutation: the environment read first -> the key's bearer."""
    monkeypatch.chdir(tmp_path)
    cli.main(['login', '--address', ADDRESS, '--write', '--no-browser'])
    monkeypatch.setenv('OPHIOLITE_ACCESS_KEY', KEY)
    cli.main(['check', '--address', ADDRESS, '--work', str(tmp_path / 'held')])
    assert served[1] == [('http://127.0.0.1:8765', 'p', SIGNED_IN)]


def test_credentials_names_another_file_and_wins(home, provider, served, tmp_path, monkeypatch):
    """Mutation: --credentials ignored beside --address -> the saved sign-in's headers."""
    monkeypatch.chdir(tmp_path)
    cli.main(['login', '--address', ADDRESS, '--write', '--no-browser'])
    other = tmp_path / 'private' / 'key.json'
    auth.key_login('http://127.0.0.1:8765', 'p', KEY, path=other)
    monkeypatch.setenv('OPHIOLITE_ACCESS_KEY', 'oph_key_' + 'e' * 40)
    cli.main(['check', '--address', ADDRESS, '--credentials', str(other), '--work', str(tmp_path / 'held')])
    assert served[1] == [('http://127.0.0.1:8765', 'p', {'Authorization': 'Bearer ' + KEY})]


@pytest.mark.parametrize('verb', [['login'], ['check'], ['get', '--item', 'x', '--output', 'o'], ['made-for', '--item', 'x'],
                                  ['send', 'f.csv', '--name', 'n', '--profile', 'points-csv/1', '--how', 'h']])
def test_the_address_and_a_configuration_file_together_are_a_usage_error(verb, capsys):
    """Mutation: the two flags not exclusive -> parsed."""
    with pytest.raises(SystemExit) as caught:
        cli.parser().parse_args(verb + ['--address', ADDRESS, '--configuration', 'configuration.json'])
    assert caught.value.code == 2
    assert 'error: argument --configuration: not allowed with argument --address' in capsys.readouterr().err


@pytest.mark.parametrize('verb', [['login', '--write', '--no-browser'], ['check']])
def test_a_refused_address_stops_before_any_request(home, provider, served, tmp_path, monkeypatch, verb):
    """Mutation: the address parsed after the provider or the client is reached -> a call or a client."""
    monkeypatch.chdir(tmp_path)
    with pytest.raises(Refused) as refused:
        cli.main(verb + ['--address', 'http://workspace.example/project/p'])
    assert refused.value.message == 'Use HTTPS or a loopback origin without credentials or a path.'
    assert cli.exit_code(refused.value) == cli.EXIT['refused'] == 1
    assert (provider.calls, served[1], list(home.parent.parent.parent.rglob('*.json'))) == ([], [], [])
