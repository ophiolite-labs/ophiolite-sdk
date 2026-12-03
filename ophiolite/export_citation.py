"""E147 s2 (strategy E147-s2-export-descriptors D1-D4): the citation of an export. The person gives words (title,
description, version); the records give the facts: who made each selected version (its story's root node), the
project's organisation (discovery) and the files' licences (each read's `acquisition.listed_in.licence`)."""
from datetime import datetime, timezone

from .errors import Refused

EXPORT_FIELDS = ('title', 'description', 'version')
MAX_CREATORS = 64
GIVEN = ('The citation of an export takes title, description and version; the writer adds creators, publisher, licence '
         'and date from the records.')
TOO_MANY = ('A citation names at most 64 creators; these versions were made by %d people. Export fewer versions, or '
            'export without a title.')
NO_PUBLISHER = 'A citation names its publisher: this project is not in an organisation you belong to. Export without a title.'
ORGANISATION_ONLY = 'No selected version names a person who made it, so the organisation is the creator.'  # R-3
DESCRIPTORS = ['ro-crate-metadata.json', 'croissant.json', 'datacite.json']
PUBLIC_DATASET = 'ophiolite.public-dataset-link/1'  # E212 s1: the link a describe answers as `public_dataset`
RECORD_KIND = 'public-dataset'  # E212 s1b: a `public_sources` record naming a public dataset (not an unchanged copy)
NOT_ONE = {'spdx': None, 'redistribution': 'mixed', 'attribution': 'required', 'share_alike': False}  # E212 s1b: the datasets differ: no open licence
MAX_NOTICE = 1000  # the citation's notice (citation-schema)
NOTICE_TOO_LONG = ('The credits of the public datasets in this export do not fit in a citation notice (%d of at most 1000 '
                   'characters). Export fewer datasets at a time, or export without a title.')
_clock = datetime  # tests freeze it


def given(citation):
    """The person's words, checked before anything is read (D1)."""
    if not isinstance(citation, dict) or not set(citation) <= set(EXPORT_FIELDS): raise Refused(GIVEN, code='citation-given')
    return dict(citation)


def publisher(client):
    """The name of the organisation holding CLIENT's project, read through the client's own transport and credential
    (D3). Every discovery page is followed; a discovery failure raises Unavailable."""
    from .account import Account
    account = Account(client.url, client.credential, http=client.http)
    row = next((p for p in account.projects() if p.get('id') == client.project), None)
    organisation = row and row.get('organization_id')
    name = next((o['name'] for o in account.organizations() if o['id'] == organisation), None) if organisation else None
    if not name: raise Refused(NO_PUBLISHER, code='citation-publisher')
    return name


def _person(made):
    """The person the story states made a version (D2.1): `by` for a person, `on_behalf_of` for an agent, else None."""
    if not isinstance(made, dict): return None
    if made.get('by_kind') == 'person': return made.get('by')
    if made.get('by_kind') == 'agent': return made.get('on_behalf_of')
    return None


def _instant(at):
    if not isinstance(at, str): return None
    try: return datetime.fromisoformat(at.replace('Z', '+00:00'))
    except ValueError: return None


def creators(pages, organisation):
    """The creators from each selected version's story page at limit=1, in selection order [((asset, revision), page)]
    (D2): named persons ordered by their earliest dated version, then the undated, ties in selection order; none left
    gives the organisation (R-3); more than 64 is refused."""
    found = {}  # person id -> [date or None, first selection index, name]
    for index, ((asset, revision), page) in enumerate(pages):
        root = next((n for n in page.get('nodes') or [] if n.get('asset_id') == asset and n.get('revision') == revision), None)
        made = (root or {}).get('made')
        person = _person(made)
        name = ((page.get('display') or {}).get('member_names') or {}).get(person) if person else None
        if not isinstance(name, str) or not name: continue
        at = _instant(made.get('at'))
        entry = found.setdefault(person, [None, index, name])
        if at is not None and (entry[0] is None or at < entry[0]): entry[0] = at
    if len(found) > MAX_CREATORS: raise Refused(TOO_MANY % len(found), code='citation-creators')
    ordered = sorted(found.values(), key=lambda e: (e[0] is None, e[0] or datetime.min.replace(tzinfo=timezone.utc), e[1]))
    return [{'name': name, 'kind': 'person'} for _, _, name in ordered] or [{'name': organisation, 'kind': 'organisation'}]


def stories(client, selections):
    """[((asset, revision), page)] of the story at limit=1 for each selected version."""
    return [((asset, revision), client.story(asset, revision, limit=1)) for asset, revision, _ in selections]


def _descriptor(read):
    if hasattr(read, '_wire_descriptors'): return read._wire_descriptors[0]
    descriptor = getattr(read, '_wire_descriptor', None)
    kept = getattr(read, 'kept_public_sources', None)  # E212 s1b: a kept wells table, credited by its package download
    return {**(descriptor or {}), 'public_sources': kept} if isinstance(kept, dict) else descriptor


def link_of(descriptor):
    """E212 s1: the public dataset a revision was restored from (its describe's `public_dataset`), or None."""
    link = (descriptor or {}).get('public_dataset')
    return link if isinstance(link, dict) and link.get('schema') == PUBLIC_DATASET else None


def records_of(descriptor):
    """E212 s1b: every public dataset an item records: its link (E212 s1) and each `public-dataset` record of its
    `public_sources` (a derived result's parents, a kept wells table's rows), once per (dataset, object) as the gateway
    keys them; in that order."""
    stated = (descriptor or {}).get('public_sources')
    records = [r for r in ((stated or {}).get('records') or []) if isinstance(stated, dict) and isinstance(r, dict) and r.get('kind') == RECORD_KIND]
    out, seen = [], set()
    for r in [link_of(descriptor)] + records:
        if r is None or (r.get('dataset'), r.get('object_sha256')) in seen: continue
        seen.add((r.get('dataset'), r.get('object_sha256'))); out.append(r)
    return out


def licences(items):
    """Each read's licence in item order (D4): the one licence every public dataset it records shares (E212 s1, s1b),
    or NOT_ONE when they differ; else the catalogue licence (`acquisition.listed_in.licence`), else None."""
    out = []
    for _, read in items:
        descriptor = _descriptor(read)
        recorded = records_of(descriptor)
        if recorded:
            first = recorded[0]['licence']
            out.append(first if all(r['licence'] == first for r in recorded[1:]) else dict(NOT_ONE)); continue
        listed = ((descriptor or {}).get('acquisition') or {}).get('listed_in')
        out.append(listed.get('licence') if isinstance(listed, dict) else None)
    return out


def credits(items):
    """E212 s1, s1b: what a null-licence notice says first: the statements of every public dataset object the items
    record, unioned in item order (each line once), and for an object with no SPDX id the notice its sources' licences
    state."""
    out, seen = [], set()
    for _, read in items:
        for r in records_of(_descriptor(read)):
            if (r['dataset'], r['object_sha256']) in seen: continue
            seen.add((r['dataset'], r['object_sha256']))
            said = list(r.get('statements') or [])
            if (r.get('licence') or {}).get('spdx') is None:
                said += [s['licence']['notice'] for s in r.get('sources') or [] if isinstance((s.get('licence') or {}).get('notice'), str)]
            out += [line for line in said if line not in out]
    return out


def complete(words, *, creators, publisher, licence, notice):
    """The citation block write_bundle takes: the person's words and the records' facts; `published` is the UTC date."""
    from .bundle import _descriptors_contract
    contract = _descriptors_contract()
    block = {'schema': contract.CITATION, **{k: words[k] for k in ('title', 'description') if k in words},
             'published': _clock.now(timezone.utc).date().isoformat(), **({'version': words['version']} if 'version' in words else {}),
             'creators': creators, 'publisher': {'name': publisher}, 'licence': licence, **({'notice': notice} if notice else {}),
             'doi': None, 'descriptors': list(DESCRIPTORS)}
    return block


def check(block):
    """Raise the reader's DescriptorRefused for a block the contract refuses (a missing description: citation-schema)."""
    from .bundle import _descriptors_contract, _refused
    contract = _descriptors_contract()
    try: contract.validate_block(block)
    except contract.DescriptorError as error: raise _refused(error) from None
    return block


def licence_of(items):
    """(licence, notice): the contract's rule over each file's licence; with a null licence the notice names every
    linked public dataset's credits first, then the contract's sentence (E212 s1). Over MAX_NOTICE: refused."""
    from .bundle import _descriptors_contract
    licence, notice = _descriptors_contract().export_licence(licences(items))
    if licence is not None: return licence, notice
    text = ' '.join(credits(items) + [notice])
    if len(text) > MAX_NOTICE: raise Refused(NOTICE_TOO_LONG % len(text), code='citation-notice')
    return licence, text


def notice_text(link):
    """E212 s1: the NOTICE a download of a linked original is saved with: the dataset, its licence as linked, its credits,
    each source's licence as the store's index stated it, and the digests that tie the file to the dataset."""
    licence = link['licence']
    lines = ['This file is from the public dataset %s.' % link['dataset'], '',
             'Licence: %s' % (licence['spdx'] or "the publisher's own terms (no SPDX identifier); see each source below"),
             'Redistribution: %s. Attribution: %s. Shared alike: %s.' % (licence['redistribution'], licence['attribution'], 'yes' if licence['share_alike'] else 'no')]
    if link.get('statements'): lines += ['', 'Credits:'] + ['  ' + s for s in link['statements']]
    lines += ['', 'Sources:']
    for s in link['sources']:
        stated = s.get('licence') or {}
        words = [stated.get('spdx') or stated.get('name') or 'no licence name', stated.get('url'), stated.get('notice')]
        lines.append('  %s: %s' % (s['osd_record'], '; '.join(w for w in words if isinstance(w, str) and w)))
    lines += ['', 'Dataset object SHA-256: %s' % link['object_sha256'], 'This file SHA-256: %s' % link['member_sha256'], '']
    return '\n'.join(lines)


def _licence_lines(licence):
    return ['Licence: %s' % (licence['spdx'] or "the publisher's own terms (no SPDX identifier); see each source below"),
            'Redistribution: %s. Attribution: %s. Shared alike: %s.' % (licence['redistribution'], licence['attribution'], 'yes' if licence['share_alike'] else 'no')]


def notice_of(recorded):
    """E212 s1b: the NOTICE of a download whose revision records RECORDED (`records_of`): a lone link's as E212 s1 wrote
    it; otherwise one section per dataset, after every object's licence, credits and sources are unioned (none dropped:
    two objects of one dataset may state different terms)."""
    if len(recorded) == 1 and 'member_sha256' in recorded[0]: return notice_text(recorded[0])
    datasets = []
    for r in recorded:
        if r['dataset'] not in datasets: datasets.append(r['dataset'])
    lines = ['This file is from the public dataset %s.' % datasets[0] if len(datasets) == 1 else
             'This file is from %d public datasets: %s.' % (len(datasets), ', '.join(datasets))]
    for dataset in datasets:
        mine = [r for r in recorded if r['dataset'] == dataset]
        if len(datasets) > 1: lines += ['', '== %s' % dataset]
        stated = []
        for r in mine:
            if r['licence'] not in stated: stated.append(r['licence'])
        for licence in stated: lines += [''] + _licence_lines(licence)
        said = []
        for r in mine: said += [s for s in r.get('statements') or [] if s not in said]
        if said: lines += ['', 'Credits:'] + ['  ' + s for s in said]
        lines += ['', 'Sources:']
        sources = []
        for r in mine:
            for s in r['sources']:
                stated_licence = s.get('licence') or {}
                words = [stated_licence.get('spdx') or stated_licence.get('name') or 'no licence name', stated_licence.get('url'), stated_licence.get('notice')]
                line = '  %s: %s' % (s['osd_record'], '; '.join(w for w in words if isinstance(w, str) and w))
                if line not in sources: sources.append(line)
        lines += sources + ['']
        lines += ['Dataset object SHA-256: %s' % r['object_sha256'] for r in mine]
        lines += ['This file SHA-256: %s' % r['member_sha256'] for r in mine if 'member_sha256' in r]
    return '\n'.join(lines + [''])

