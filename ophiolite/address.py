"""E231 s0: the project address, one string that carries the server and the project, read in one place.

An address is the Workspace's own address of a project, as Connect shows it and the browser's address bar holds it:
https://<server>/org/<organization>/projects/<project> or https://<server>/project/<project>, optionally followed by a
page of the project, a query and a fragment, which are dropped. Parsing reads no file, makes no network call and has no
environment default. The server keeps the spelling it was typed with (no case folding, no default port removed), so an
address and a configuration file naming the same server and project choose the same saved sign-in (auth.default_path).
"""
from dataclasses import dataclass
import re
from urllib.parse import quote, unquote_to_bytes, urlsplit
from ._core import origin
from .errors import Refused

NOT_AN_ADDRESS = 'That is not a project address.'
REMEDY = 'Copy it from Connect in the Workspace; it looks like https://<server>/org/<organization>/projects/<project>.'
_ESCAPE = re.compile(r'%[0-9A-Fa-f]{2}')
_URI_COMPONENT = "-_.!~*'()"  # what encodeURIComponent leaves as it is, besides letters and digits


@dataclass(frozen=True)
class ProjectAddress:
    """A project's address: `url` (the server's origin), `project` (the API's project id) and `organization` (or None).
    The organization is carried for the canonical form only; membership of the project decides every request."""
    url: str
    project: str
    organization: str | None = None

    def __str__(self):
        def part(text): return quote(text, safe=_URI_COMPONENT)
        if self.organization is None: return self.url + '/project/' + part(self.project)
        return self.url + '/org/' + part(self.organization) + '/projects/' + part(self.project)


def _refused():
    return Refused(NOT_AN_ADDRESS, REMEDY)


def _segment(raw):
    """One organization or project segment, percent-decoded once as strict UTF-8."""
    if '%' in _ESCAPE.sub('', raw): raise _refused()
    try: text = unquote_to_bytes(raw).decode('utf-8')
    except UnicodeDecodeError: raise _refused() from None
    if text in ('', '.', '..') or '/' in text or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in text):
        raise _refused()
    return text


def parse(text):
    """The ProjectAddress TEXT names, or Refused with one sentence and where to copy an address from."""
    if not isinstance(text, str): raise _refused()
    text = text.strip()
    if not text or any(c.isspace() for c in text): raise _refused()
    try:
        parts = urlsplit(text)
        parts.port  # a port that is not a number, or out of range, raises here
    except ValueError: raise _refused() from None
    server = text[:len(parts.scheme) + 3 + len(parts.netloc)]
    if not parts.scheme or not parts.netloc or server[len(parts.scheme):len(parts.scheme) + 3] != '://': raise _refused()
    url = origin(server)  # https, or http on loopback; no user name or password (its own sentence)
    names = parts.path.split('/')
    if names[:2] == ['', 'org'] and len(names) >= 5 and names[3] == 'projects':
        return ProjectAddress(url, _segment(names[4]), _segment(names[2]))
    if names[:2] == ['', 'project'] and len(names) >= 3:
        return ProjectAddress(url, _segment(names[2]))
    raise _refused()
