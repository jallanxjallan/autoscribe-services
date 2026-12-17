#!/bin/bash
# Stage the verified offline candidate behind the existing Biznet release boundary.
set -Eeuo pipefail
umask 077
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
unset PYTHONPATH PYTHONHOME BASH_ENV ENV CDPATH
die() { printf '%s\n' "$*" >&2; exit 1; }

root=/opt/autoscribe
python=$root/.venv/bin/python
expected_base=$root/python/cpython-3.13.15-linux-x86_64-gnu/bin/python3.13
releases=$root/services/releases
stage=$releases/.biznet-runtime-parity-001
usage='Usage: install-biznet-runtime.sh {--check|--stage} /absolute/bundle.tar.gz SHA256'
[[ $# == 3 && ( $1 == --check || $1 == --stage ) && $2 == /* && $3 =~ ^[a-f0-9]{64}$ ]] ||
    die "$usage"
[[ $EUID == 0 && $(hostname) == AutoScribe && $(uname -m) == x86_64 ]] ||
    die 'Use the existing root mechanism on Biznet (AutoScribe, x86_64).'
[[ $(readlink -e -- "$python") == "$expected_base" &&
   $("$python" -I -B --version) == 'Python 3.13.15' ]] ||
    die 'Biznet interpreter binding differs from the reviewed interpreter.'
[[ $(realpath -e -- "$releases") == "$releases" &&
   $(stat -c '%u:%a' -- "$releases") == 0:755 ]] ||
    die 'Biznet services release parent must be a root-owned 0755 directory.'
[[ $(stat -c '%u:%a' -- "${2%/*}") == 0:700 && -f $2 && ! -L $2 &&
   $(stat -c '%u:%a' -- "$2") == 0:600 ]] ||
    die 'Put the bundle in a root-owned 0700 directory as a root-owned 0600 file.'
exec 9>/run/lock/autoscribe-biznet-runtime-parity-001.lock
flock -n 9 || die 'Another Biznet runtime staging operation holds the lock.'

# Verify and extract from the same descriptor. Publish the entire candidate with
# one rename and leave the existing release pointers and configuration untouched.
"$python" -I -B - "$1" "$2" "$3" "$stage" <<'PY'
from pathlib import Path, PurePosixPath
import hashlib
import json
import os
import stat
import sys
import tarfile
import tempfile

mode, archive, expected, destination = sys.argv[1:]
destination = Path(destination)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify(root):
    if root.is_symlink() or not root.is_dir():
        raise SystemExit("Unsafe staging directory")
    index = root / "SHA256SUMS"
    if not index.is_file() or index.is_symlink():
        raise SystemExit("Missing package index")
    listed = {}
    for line in index.read_text().splitlines():
        checksum, name = line.split("  ", 1)
        path = PurePosixPath(name)
        if path.is_absolute() or ".." in path.parts or name in listed:
            raise SystemExit(f"Unsafe package index member: {name}")
        listed[name] = checksum
    actual = {}
    for path in root.rglob("*"):
        info = path.lstat()
        if info.st_uid or info.st_mode & 0o022:
            raise SystemExit(f"Unexpected package ownership or mode: {path}")
        if stat.S_ISREG(info.st_mode):
            name = path.relative_to(root).as_posix()
            if name not in {"SHA256SUMS", ".bundle-sha256"}:
                actual[name] = digest(path)
        elif not stat.S_ISDIR(info.st_mode):
            raise SystemExit(f"Unexpected staged file type: {path}")
    if actual != listed:
        raise SystemExit("Staged file inventory or checksum mismatch")
    inventory = json.loads((root / "release-inventory.json").read_bytes())
    if inventory["schema"] != "biznet.runtime-parity.stage.v1" or len(inventory["revisions"]) != 6:
        raise SystemExit("Unexpected release inventory")


with os.fdopen(os.open(archive, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
    if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
        raise SystemExit("Archive SHA-256 mismatch")
    stream.seek(0)
    if mode == "--stage" and os.path.lexists(destination):
        marker = destination / ".bundle-sha256"
        verify(destination)
        if marker.is_symlink() or marker.read_text().strip() != expected:
            raise SystemExit("An existing candidate has a different archive digest")
        print(f"Verified existing offline candidate at {destination}")
        sys.exit(0)

    with tempfile.TemporaryDirectory(prefix=".biznet-parity-", dir=destination.parent if mode == "--stage" else None) as temporary:
        candidate = Path(temporary) / "candidate"
        candidate.mkdir(mode=0o700)
        with tarfile.open(fileobj=stream, mode="r:gz") as package:
            seen = set()
            for member in package:
                name = PurePosixPath(member.name)
                if name.is_absolute() or name == PurePosixPath(".") or ".." in name.parts or name in seen:
                    raise SystemExit(f"Unsafe archive member: {member.name}")
                seen.add(name)
                target = candidate.joinpath(*name.parts)
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True, mode=0o700)
                elif member.isfile():
                    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                    with target.open("xb") as output, package.extractfile(member) as source:
                        while chunk := source.read(1024 * 1024):
                            output.write(chunk)
                    target.chmod(0o700 if member.mode & 0o111 else 0o600)
                else:
                    raise SystemExit(f"Unsupported archive member: {member.name}")
        verify(candidate)
        if mode == "--stage":
            (candidate / ".bundle-sha256").write_text(expected + "\n")
            candidate.rename(destination)
            print(f"Staged verified offline candidate at {destination}")
        else:
            print("Verified offline bundle inventory on Biznet")
PY
