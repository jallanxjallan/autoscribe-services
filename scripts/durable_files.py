"""Single-writer durable Dropbox records, using the existing rclone credential.

No synchronized filesystem locks or database files are used. Immutable objects
are committed before revision-conditional pointers/receipts. Callers own their
local application lock and must not acknowledge acceptance before these return.
"""
from hashlib import sha256
from pathlib import Path, PurePosixPath
import configparser
import json
import os
import re
import stat
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

LIMIT = 300 * 1024 * 1024
CHUNK = 8 * 1024 * 1024
NAMESPACES = {'websites': '/Data/Websites', 'publishing': '/Data/Publishing', 'operations': '/Data/Operations'}


class StorageError(RuntimeError):
    pass


class Conflict(StorageError):
    pass


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()


def content_hash(raw):
    return sha256(b''.join(sha256(raw[n:n+4*1024*1024]).digest() for n in range(0, len(raw), 4*1024*1024))).hexdigest()


def _credential():
    # Reuse the deployed secret mechanism. Never expose token/config contents in
    # errors, process arguments, records, logs or build provenance.
    configured_path = os.environ.get('RCLONE_CONFIG')
    path = Path(configured_path) if configured_path else Path.home() / '.config/rclone/rclone.conf'
    if not path.is_absolute():
        raise StorageError('Dropbox credential file path must be absolute')
    info = path.stat()
    if path.is_symlink() or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
        raise StorageError('Existing Dropbox credential file must be owner-only')
    parser = configparser.ConfigParser(interpolation=None)
    try:parser.read(path)
    except (configparser.Error,OSError):raise StorageError('Existing Dropbox credential could not be read') from None
    if parser.get('dropbox', 'type', fallback=None) != 'dropbox':
        raise StorageError('Existing Dropbox binding is unavailable')
    try:
        token = json.loads(parser.get('dropbox', 'token'))['access_token']
    except (ValueError, KeyError, configparser.Error):
        raise StorageError('Existing Dropbox credential is unavailable') from None
    if not isinstance(token, str) or not token:
        raise StorageError('Existing Dropbox credential is unavailable')
    return token


def _request(route, arguments, raw=None, *, download=False, missing_ok=False, _attempt=0):
    content = raw is not None or download
    headers = {'Authorization': 'Bearer ' + _credential()}
    if content:
        headers.update({'Content-Type': 'application/octet-stream', 'Dropbox-API-Arg': json.dumps(arguments, ensure_ascii=True)})
        data = b'' if raw is None else raw
    else:
        headers['Content-Type'] = 'application/json'
        data = encode(arguments)
    request = Request(('https://content.dropboxapi.com/2/' if content else 'https://api.dropboxapi.com/2/') + route,
                      data=data, headers=headers, method='POST')
    try:
        with urlopen(request, timeout=90) as response:
            payload = response.read(LIMIT + 1)
            if len(payload) > LIMIT:
                raise StorageError('Durable record exceeds the supported limit')
            if download:
                metadata = json.loads(response.headers['Dropbox-API-Result'])
                if metadata.get('content_hash') != content_hash(payload):
                    raise StorageError('Dropbox read-back content hash mismatch')
                return payload, metadata
            return json.loads(payload) if payload else None
    except HTTPError as error:
        if error.code==429 and _attempt<5:
            try:delay=max(1,min(30,int(error.headers.get('Retry-After','2'))))
            except ValueError:delay=2
            error.close();time.sleep(delay)
            return _request(route,arguments,raw,download=download,missing_ok=missing_ok,_attempt=_attempt+1)
        try:
            kind = json.loads(error.read(65536)).get('error_summary', '').split('/')[0:2]
        except (ValueError, AttributeError):
            kind = []
        if missing_ok and kind[:2] == ['path', 'not_found']:
            return None
        if error.code == 409:
            raise Conflict('Dropbox record conflict; reconcile original identity and revision') from None
        raise StorageError('Dropbox request failed with HTTP ' + str(error.code) + '; acceptance not established') from None
    except (URLError, TimeoutError, OSError):
        raise StorageError('Dropbox request outcome uncertain; reconcile the original identity before retry') from None


class Store:
    def __init__(self, namespace, owner):
        if namespace not in NAMESPACES or not isinstance(owner, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,119}', owner) or owner in ('.', '..'):
            raise ValueError('Unknown durable namespace or owner')
        self.root = NAMESPACES[namespace] + '/' + owner
        self._folders=set()

    def path(self, name):
        if (not isinstance(name, str) or not name or name.startswith('/') or '\\' in name or ':' in name
                or any(p in ('', '.', '..') for p in name.split('/')) or any(ord(c) < 32 for c in name)):
            raise ValueError('Unsafe durable record path')
        return self.root + '/' + str(PurePosixPath(name))

    def metadata(self, name):
        return _request('files/get_metadata', {'path': self.path(name)}, missing_ok=True)

    def get(self, name, *, revision=None):
        args = {'path': self.path(name)}
        if revision is not None:
            args['rev'] = revision
        return _request('files/download', args, download=True, missing_ok=True)

    def _parents(self, path):
        parent = PurePosixPath(path).parent
        for folder in list(reversed(parent.parents)) + [parent]:
            if str(folder) == '/' or str(folder) in self._folders:
                continue
            try:
                _request('files/create_folder_v2', {'path': str(folder), 'autorename': False})
            except Conflict:
                existing = _request('files/get_metadata', {'path': str(folder)})
                if existing.get('.tag') != 'folder':
                    raise Conflict('Durable namespace collides with a file') from None
            self._folders.add(str(folder))

    def put(self, name, raw, *, expected_revision=None, immutable=False):
        if not isinstance(raw, bytes) or len(raw) > LIMIT:
            raise ValueError('Invalid durable record bytes or size')
        path = self.path(name)
        previous = self.metadata(name)
        if immutable and previous is not None:
            existing = self.get(name, revision=previous['rev'])
            if existing is None or existing[0] != raw:
                raise Conflict('Immutable durable identity belongs to different bytes')
            return previous
        # None means create-only, never an unconditional overwrite. The caller
        # carries the revision read under its application lock, not a fresh value
        # invented here. A replaced/deleted pointer must fail strict conflict.
        if previous is None:
            self._parents(path)
        mode = {'.tag': 'update', 'update': expected_revision} if expected_revision else {'.tag': 'add'}
        commit = dict(path=path, mode=mode, autorename=False, strict_conflict=True, mute=True)
        try:
            if len(raw) <= CHUNK:
                result = _request('files/upload', {**commit, 'content_hash': content_hash(raw)}, raw)
            else:
                session = _request('files/upload_session/start', {'close': False}, raw[:CHUNK])
                offset = CHUNK
                while len(raw) - offset > CHUNK:
                    _request('files/upload_session/append_v2', {'cursor': {'session_id': session['session_id'], 'offset': offset}, 'close': False}, raw[offset:offset+CHUNK])
                    offset += CHUNK
                result = _request('files/upload_session/finish', {'cursor': {'session_id': session['session_id'], 'offset': offset}, 'commit': commit}, raw[offset:])
        except (Conflict, StorageError):
            # A timeout after commit is not rejection. Reading the exact original
            # identity may establish this same write; differing bytes remain a
            # conflict and no generated replacement identity is permitted.
            observed = self.get(name)
            if observed is None or observed[0] != raw:
                raise
            result = observed[1]
        if result.get('content_hash') != content_hash(raw):
            raise StorageError('Dropbox committed content hash mismatch')
        observed = self.get(name, revision=result['rev'])
        if observed is None or observed[0] != raw:
            raise StorageError('Dropbox durable write read-back mismatch')
        return result

    def names(self):
        result = _request('files/list_folder', {'path': self.root, 'recursive': True}, missing_ok=True)
        if result is None:
            return []
        entries = list(result['entries'])
        while result['has_more']:
            result = _request('files/list_folder/continue', {'cursor': result['cursor']})
            entries.extend(result['entries'])
        prefix = self.root.lower() + '/'
        return sorted(x['path_display'][len(self.root)+1:] for x in entries
                      if x['.tag'] == 'file' and x['path_lower'].startswith(prefix))
