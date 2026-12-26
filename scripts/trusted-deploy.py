#!/opt/autoscribe/.venv/bin/python
"""Build and install explicitly selected, independently verified source releases."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile

TOOLS = Path(__file__).resolve().parent
PYTHON = "/opt/autoscribe/.venv/bin/python"
GIT = TOOLS / "deployment-git.py"
STATE = Path("/var/lib/biznet-deploy")
CONFIG = Path("/etc/biznet-deploy")
RELEASES = Path("/opt/autoscribe/services/releases")
ACCOUNT = "biznet-build"
OWNER = "jallanxjallan"
REPOSITORIES = frozenset({
    "autoscribe-server", "autoscribe-services", "autoscribe-pipeline",
    "biznet-agent", "biznet-common", "biznet-client-common", "publish", "post",
    "autoscribe-control", "extensions", "templates", "publication-typesetting",
    "pandoc-server", "documentation-index", "models",
})
COMMIT = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"[0-9a-f]{64}")
SCHEMA = "biznet.source-release.v1"
MAX_ARCHIVE_BYTES = 512 * 1024**2
COMMON_PINS = {
    "autoscribe-services": ("scripts/shared-runtime.json", "commit"),
    "biznet-agent": ("plan-manager.json", "common_commit"),
    "publish": ("typst/destination-guide/shared-runtime.json", "commit"),
    "post": ("shared-runtime.json", "commit"),
}
LOCKFILES = {
    "Cargo.lock", "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "uv.lock",
    "poetry.lock", "requirements.txt", "requirements-workbench.txt",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def canonical(repository):
    require(repository in REPOSITORIES, "Unknown deployment repository")
    return f"https://github.com/{OWNER}/{repository}"


def selected(repository, revision):
    canonical(repository)
    require(COMMIT.fullmatch(revision), "Select an exact 40-character GitHub commit")
    return repository, revision


def protected(path):
    for entry in (path, *path.parents):
        metadata = entry.lstat()
        require(metadata.st_uid == 0 and not metadata.st_mode & 0o022
                and not stat.S_ISLNK(metadata.st_mode), f"Unprotected path: {entry}")


def worker_git(*args, cwd=None, quiet=False):
    return subprocess.check_output([PYTHON, "-I", "-B", GIT, *args], cwd=cwd,
                                   stderr=subprocess.DEVNULL if quiet else None)


def worker(action, repository=None, revision=None):
    require(os.geteuid() != 0, "Source operations require an unprivileged sandbox")
    os.environ.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null",
                      GIT_TERMINAL_PROMPT="0", GIT_LFS_SKIP_SMUDGE="1")
    # Git, SSH and project files must not discover per-user development configuration.
    directory = Path(os.environ["RUNTIME_DIRECTORY"])
    os.environ["HOME"] = str(directory)
    if action == "permissions":
        for path in ("/home/jeremy", "/etc/autoscribe", str(CONFIG), str(STATE)):
            require(not os.access(path, os.R_OK), f"Unexpected build read access: {path}")
        for path in ("/opt/agents", "/opt/autoscribe", str(RELEASES), "/usr/local/sbin"):
            require(not os.access(path, os.W_OK), f"Unexpected build write access: {path}")
        require(os.access(directory, os.W_OK), "Build workspace is unwritable")
        print(f"UID {os.getuid()} groups {os.getgroups()} permissions verified")
        return
    remote = canonical(repository) + ".git"
    credentials = os.environ.get("CREDENTIALS_DIRECTORY")
    if credentials and (Path(credentials) / "source-key").is_file():
        remote = f"git@github.com:{OWNER}/{repository}.git"
        os.environ["GIT_SSH_COMMAND"] = (
            '/usr/bin/ssh -F /dev/null -o BatchMode=yes -o StrictHostKeyChecking=yes '
            '-o IdentitiesOnly=yes -o IdentityAgent=none -o ForwardAgent=no -o ConnectTimeout=20 '
            '-o GlobalKnownHostsFile=/dev/null -o UserKnownHostsFile="$CREDENTIALS_DIRECTORY/github-hosts" '
            '-i "$CREDENTIALS_DIRECTORY/source-key"'
        )
    if action == "access":
        print(worker_git("ls-remote", "--exit-code", remote, "refs/heads/main").decode().strip())
        return
    selected(repository, revision)
    checkout = directory / "source"
    worker_git("clone", "--quiet", "--single-branch", "--branch", "main",
               "--no-tags", "--no-checkout", remote, checkout)
    worker_git("merge-base", "--is-ancestor", revision, "refs/remotes/origin/main", cwd=checkout)
    require(worker_git("rev-parse", "--verify", revision + "^{commit}", cwd=checkout)
            .decode().strip() == revision, "GitHub commit identity differs")
    entries = worker_git("ls-tree", "-rz", revision, cwd=checkout).split(b"\0")
    require(not any(entry.startswith(b"160000 ") for entry in entries), "Submodules require a reviewed release recipe")
    worker_git("checkout", "--quiet", "--detach", revision, cwd=checkout)
    require(not worker_git("status", "--porcelain", "--untracked-files=all", cwd=checkout),
            "GitHub checkout is dirty")
    subprocess.run([PYTHON, "-I", "-B", GIT, "-c", "tar.umask=0022",
                    "archive", "--format=tar", revision], cwd=checkout, check=True)


def sandbox(action, repository=None, revision=None, independently=False, output=None):
    unit = "biznet-source-" + os.urandom(8).hex()
    command = ["/usr/bin/systemd-run", "--quiet", "--pipe", "--wait", "--collect",
               f"--unit={unit}", f"--property=RuntimeDirectory={unit}",
               "--property=RuntimeDirectoryMode=0700", "--property=WorkingDirectory=/",
               "--property=UMask=0077", "--property=NoNewPrivileges=yes",
               "--property=ProtectHome=yes", "--property=ProtectSystem=strict",
               "--property=PrivateTmp=yes", "--property=PrivateDevices=yes",
               "--property=ProtectKernelTunables=yes", "--property=ProtectControlGroups=yes",
               "--property=RestrictSUIDSGID=yes", "--property=CapabilityBoundingSet=",
               "--property=RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6",
               "--property=InaccessiblePaths=-/etc/autoscribe -/var/lib/autoscribe "
               "-/opt/agents/releases -/opt/autoscribe/production -/opt/autoscribe/staging "
               "-/opt/autoscribe/publish -/opt/autoscribe/post "
               "-/var/lib/biznet-deploy -/etc/biznet-deploy",
               "--property=RuntimeMaxSec=600", "--property=MemoryMax=768M",
               "--property=TasksMax=32"]
    command += ["--property=DynamicUser=yes"] if independently else [f"--property=User={ACCOUNT}"]
    if repository:
        canonical(repository)
        key = CONFIG / f"{repository}.key"
        if key.exists() or key.is_symlink():
            known_hosts = CONFIG / "github_known_hosts"
            for path in (key, known_hosts):
                protected(path)
                require(path.is_file() and path.stat().st_mode & 0o077 == 0,
                        f"Expected root-only credential file: {path}")
            command += [f"--property=LoadCredential=source-key:{key}",
                        f"--property=LoadCredential=github-hosts:{known_hosts}"]
    command += [PYTHON, "-I", "-B", str(Path(__file__).resolve()), "_worker", action]
    command += [value for value in (repository, revision) if value is not None]
    if output is None:
        subprocess.run(command, check=True, stdin=subprocess.DEVNULL)
        return
    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE) as process:
        try:
            with output.open("xb") as stream:
                total = 0
                while chunk := process.stdout.read(1024 * 1024):
                    total += len(chunk)
                    require(total <= MAX_ARCHIVE_BYTES, "Source artifact exceeds size limit")
                    stream.write(chunk)
            require(process.wait() == 0, f"Source sandbox failed for {repository}")
        finally:
            if process.poll() is None:
                process.stdout.close()
                process.terminate()


def validate(path, destination=None):
    """Inspect the complete archive before any member is installed."""
    lockfiles = {}
    names = {}
    total = 0
    with tarfile.open(path, mode="r:") as archive:
        for member in archive:
            name = PurePosixPath(member.name)
            require(name.parts and not name.is_absolute() and
                    all(part not in {".", "..", ".git", ".biznet-provenance.json"}
                        for part in (x.casefold() for x in name.parts)) and
                    name.as_posix() == member.name.rstrip("/") and
                    not any(ord(character) < 32 for character in member.name),
                    f"Unsafe archive path: {member.name!r}")
            require(name not in names and len(names) < 100_000, "Duplicate or excessive archive entries")
            require(member.type in {tarfile.REGTYPE, tarfile.DIRTYPE} and not member.issparse(),
                    f"Unsupported archive member type: {name}")
            require(member.uid == member.gid == 0 and not member.mode & 0o7022 and
                    not member.linkname and set(member.pax_headers) <= {"comment", "path"},
                    f"Unexpected archive metadata: {name}")
            total += member.size
            require(total <= MAX_ARCHIVE_BYTES, "Unpacked source exceeds size limit")
            names[name] = member
            if member.isfile() and name.name in LOCKFILES:
                with archive.extractfile(member) as stream:
                    lockfiles[str(name)] = hashlib.file_digest(stream, "sha256").hexdigest()
        for name in names:
            for parent in name.parents:
                require(parent not in names or names[parent].isdir(), f"File used as archive parent: {parent}")
        require(names, "Empty source archive")
        if destination is not None:
            for name, member in names.items():
                target = destination.joinpath(*name.parts)
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with archive.extractfile(member) as source, target.open("xb") as stream:
                        shutil.copyfileobj(source, stream)
                    target.chmod(0o555 if member.mode & 0o111 else 0o444)
    return lockfiles


def declared_pins(repository, source):
    if repository not in COMMON_PINS:
        return {}
    entry, field = COMMON_PINS[repository]
    with tarfile.open(source, mode="r:") as archive:
        member = archive.getmember(entry)
        require(member.isfile() and member.size <= 1024**2, f"Invalid dependency declaration: {entry}")
        with archive.extractfile(member) as stream:
            declaration = json.load(stream)
    if field == "commit":
        require(declaration["repository"] == f"{OWNER}/biznet-common",
                "Unexpected shared runtime repository")
    name, revision = selected("biznet-common", declaration[field])
    return {name: revision}


def write_manifest(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def tooling():
    revision = (TOOLS / "SOURCE-REVISION").read_text(encoding="ascii").strip()
    require(COMMIT.fullmatch(revision), "Deployment tools lack a pinned source revision")
    return {"repository": canonical("autoscribe-services"), "commit": revision,
            "sha256": sha(Path(__file__))}


def build(repository, revision, dependencies):
    primary = selected(repository, revision)
    pins = {}
    for dependency in dependencies:
        name, separator, commit = dependency.partition("=")
        require(separator, "Dependencies must use REPOSITORY=COMMIT")
        selected(name, commit)
        require(name != repository and name not in pins, "Duplicate source or dependency repository")
        pins[name] = commit
    with tempfile.TemporaryDirectory(prefix=".build-", dir=STATE) as temporary:
        stage = Path(temporary)
        sources = []

        def package(name, commit):
            artifact = stage / f"{name}.tar"
            sandbox("archive", name, commit, output=artifact)
            sources.append({"repository": canonical(name), "name": name, "commit": commit,
                            "sha256": sha(artifact), "lockfiles": validate(artifact)})
            return artifact

        declared = declared_pins(repository, package(*primary))
        for name, commit in declared.items():
            require(pins.get(name, commit) == commit, f"Conflicting dependency pin for {name}")
            pins[name] = commit
        for name, commit in sorted(pins.items()):
            package(name, commit)
        manifest = stage / "manifest.json"
        write_manifest(manifest, {"schema": SCHEMA, "kind": "source-only", "source_dirty": False,
                                  "builder": ACCOUNT, "build_tool": tooling(), "declared_pins": declared,
                                  "sources": sources})
        key = sha(manifest)
        bundle = STATE / key
        if not bundle.exists():
            stage.rename(bundle)
        print(f"{repository} {revision} {key}")


def install(repository, revision, key):
    selected(repository, revision)
    require(DIGEST.fullmatch(key), "Select the manifest SHA-256 printed by build")
    bundle = STATE / key
    manifest = bundle / "manifest.json"
    protected(manifest)
    require(sha(manifest) == key, "Manifest differs from authorized digest")
    record = json.loads(manifest.read_bytes())
    require(record["schema"] == SCHEMA and record["kind"] == "source-only" and
            record["source_dirty"] is False and record["builder"] == ACCOUNT and
            record["build_tool"] == tooling(), "Unexpected build provenance")
    sources = record["sources"]
    require(sources and (sources[0]["name"], sources[0]["commit"]) == (repository, revision)
            and len({item["name"] for item in sources}) == len(sources), "Authorized source differs")
    final = RELEASES / f"source-{repository}-{revision}-{key}"
    with tempfile.TemporaryDirectory(prefix=".source-", dir=RELEASES) as temporary:
        stage = Path(temporary)
        extracted = stage / "release"
        extracted.mkdir()
        for item in sources:
            name, commit = selected(item["name"], item["commit"])
            require(item["repository"] == canonical(name), "Noncanonical repository in provenance")
            candidate = bundle / f"{name}.tar"
            independent = stage / f"{name}.tar"
            protected(candidate)
            require(sha(candidate) == item["sha256"], "Artifact digest mismatch")
            sandbox("archive", name, commit, independently=True, output=independent)
            require(sha(independent) == item["sha256"], "Independent GitHub artifact differs")
            destination = extracted / name
            destination.mkdir()
            require(validate(candidate, destination) == item["lockfiles"], "Lockfile provenance differs")
        declared = declared_pins(repository, stage / f"{repository}.tar")
        require(record["declared_pins"] == declared and
                all({item["name"]: item["commit"] for item in sources}.get(name) == commit
                    for name, commit in declared.items()), "Required GitHub dependency pin differs")
        receipt = extracted / ".biznet-provenance.json"
        write_manifest(receipt, {"build": record, "manifest_sha256": key,
                                 "installation_tool": tooling(),
                                 "installed_at": datetime.now(timezone.utc).isoformat()})
        receipt.chmod(0o444)
        for directory, _, _ in os.walk(extracted, topdown=False):
            Path(directory).chmod(0o555)
        require(not final.exists() and not final.is_symlink(), "Release is already installed")
        extracted.rename(final)
    print(final)


def main():
    if sys.argv[1:2] == ["_worker"]:
        worker(*sys.argv[2:])
        return
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("permissions")
    access = commands.add_parser("access")
    access.add_argument("repository", choices=sorted(REPOSITORIES))
    access.add_argument("--independent", action="store_true", help="Use the installation verifier identity")
    for action in ("build", "install"):
        command = commands.add_parser(action)
        command.add_argument("repository", choices=sorted(REPOSITORIES))
        command.add_argument("commit")
        if action == "build":
            command.add_argument("--dependency", action="append", default=[], metavar="REPO=COMMIT")
        else:
            command.add_argument("manifest_sha256")
    args = parser.parse_args()
    require(os.geteuid() == 0, "Run via an authorized administrative session")
    os.umask(0o077)
    for path in (Path(__file__).resolve(), GIT, TOOLS / "SOURCE-REVISION", CONFIG, STATE, RELEASES):
        protected(path)
    if args.action == "build":
        build(args.repository, args.commit, args.dependency)
    elif args.action == "install":
        install(args.repository, args.commit, args.manifest_sha256)
    else:
        sandbox(args.action, getattr(args, "repository", None),
                independently=getattr(args, "independent", False))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError, tarfile.TarError) as error:
        sys.exit(str(error))
