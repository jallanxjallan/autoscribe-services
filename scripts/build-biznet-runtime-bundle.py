#!/home/jeremy/Python3.13Env/bin/python
"""Assemble the offline Biznet candidate from GitHub checkouts and verified assets."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile

GIT = ["/home/jeremy/Python3.13Env/bin/python", "/home/jeremy/.local/bin/git.py"]
PINS = {
    "autoscribe-server": "9c6e80136fac916b8209a312ddca98dc45689059",
    "autoscribe-services": "8c8e1f217c1e766037e0936744e6aa11b59806e0",
    "biznet-common": "06afd89ad33f65f5d59dc79861f23e33f51f4acf",
    "post": "8759090c5e2ed0aed5f07bacf5fe690baa4ffdf6",
    "publish": "cb84efb86f30dc719ef57853822b31b872946706",
    "biznet-agent": "2aa931028823c4fe0263c4a871d7dd71855817b8",
}
RUNTIME = {
    "autoscribe-server": ("app", "release.py", "install-release.py", "systemd"),
    "autoscribe-services": ("Cargo.lock", "Cargo.toml", "bins", "config", "crates", "hooks", "scripts"),
    "biznet-common": ("pyproject.toml", "python"),
    "post": (
        "Cargo.lock", "Cargo.toml", "package-lock.json", "package.json", "site", "src",
        "boundary.py", "cloudflare.py", "durability.py", "durable_files.py", "page_content.py",
        "page_lifecycle.py", "post-submit", "publishing_config.py", "release.py", "review.py",
        "runtime.py", "runtime_paths.py", "shared-runtime.json", "website-policy.json",
        "website.py", "website_admin.py",
    ),
    "publish": ("epub", "hugo", "pandoc", "platforms", "schemas", "typst"),
}
RCLONE_SHA256 = "f66d8c1d552ad90296a11bc8b46d56a7fa5da1a7fa05e7ca522d95df92c4a4c0"
PANDOC_SHA256 = "10a980df73e7fea52904375d4de731c4ed61fd1c45fa0900facd2a5972ff0ee1"


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def command(repo, *args):
    return [*GIT, "-C", str(repo), *args]


def sources(checkouts, reference, root):
    for name, pin in PINS.items():
        repo = checkouts / name
        remote = subprocess.check_output(command(repo, "remote", "get-url", "origin"), text=True).strip()
        if remote != f"git@github.com:jallanxjallan/{name}.git":
            raise ValueError(f"Unexpected GitHub origin for {name}")
        subprocess.run(command(repo, "merge-base", "--is-ancestor", pin, "origin/main"), check=True)
        with subprocess.Popen(command(repo, "archive", pin, *RUNTIME.get(name, ())), stdout=subprocess.PIPE) as git:
            with tarfile.open(fileobj=git.stdout, mode="r|") as archive:
                for member in archive:
                    path = Path(member.name)
                    if (
                        any(part in {"test", "tests", "fixtures", ".git"} for part in path.parts)
                        or path.name.startswith("test_")
                        or (name == "biznet-agent" and path.suffix == ".md" and path.name != "instructions.md")
                        or (name == "publish" and path.suffix == ".md")
                    ):
                        continue
                    if not (member.isdir() or member.isfile()):
                        raise ValueError(f"Unexpected Git archive entry: {name}/{path}")
                    if path.suffix in {".key", ".pem", ".env", ".sqlite", ".ndjson"}:
                        raise ValueError(f"Unexpected credential or record path: {name}/{path}")
                    archive.extract(member, path=root / "source" / name, filter="data")
                    if member.isfile() and sha256(root / "source" / name / path) != sha256(reference / name / path):
                        raise ValueError(f"NUC offline source differs from GitHub: {name}/{path}")
            if git.wait():
                raise RuntimeError(f"Git archive failed for {name}")


def copy_verified(src, dst, checksum):
    if sha256(src) != checksum:
        raise ValueError(f"Unexpected checksum for {src}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def write_bundle(args, root):
    reference = args.nuc_offline_payload
    inventory = json.loads((reference / "release-inventory.json").read_bytes())
    if {name.replace("_", "-"): pin for name, pin in inventory["revisions"].items()} != PINS:
        raise ValueError("NUC offline payload does not identify the pinned revisions")
    reference_checks = {}
    for line in (reference / "SHA256SUMS").read_text().splitlines():
        checksum, name = line.split("  ", 1)
        reference_checks[Path(name).as_posix()] = checksum
    sources(args.checkouts, reference, root)
    requirements = (reference / "requirements.txt").read_text()
    if any(not re.fullmatch(r"[A-Za-z0-9_.-]+==[A-Za-z0-9_.+-]+", line) for line in requirements.splitlines()):
        raise ValueError("Expected only exact wheel requirements")
    asset_paths = [
        "requirements.txt", "tools/typst", "tools/git.py", "post/bin/post",
        "engine/bin/srv-control-ingest", "engine/bin/srv-plan-select",
        "engine/bin/srv-output", "engine/bin/srv-writeback",
        *(f"wheels/{wheel.name}" for wheel in sorted((reference / "wheels").glob("*.whl"))),
    ]
    if len([path for path in asset_paths if path.startswith("wheels/")]) != len(requirements.splitlines()):
        raise ValueError("Wheel count differs from the pinned requirements")
    for name in asset_paths:
        copy_verified(reference / name, root / "assets" / name, reference_checks[name])
    copy_verified(args.biznet_pandoc, root / "assets/tools/pandoc", PANDOC_SHA256)
    (root / "assets/tools/pandoc").chmod(0o755)
    copy_verified(args.rclone, root / "assets/tools/rclone", RCLONE_SHA256)
    post_tools = {
        component: {"sha256": value["sha256"], "version": inventory["post_versions"][component]}
        for component, value in inventory["post_dependencies"].items()
        if component in {"hugo", "node", "npm", "wrangler"}
    }
    manifest = {
        "schema": "biznet.runtime-parity.stage.v1",
        "revisions": PINS,
        "target": {"architecture": "x86_64", "python": "3.13.15", "glibc": "2.39"},
        "assets": {
            "typst": inventory["tools"]["typst"],
            "git.py": {"sha256": inventory["tools"]["git.py"]["sha256"],
                       "nuc_backend_version": inventory["tools"]["git.py"]["version"],
                       "biznet_backend_version": "git version 2.43.0"},
            "pandoc": {"version": "3.12.1", "sha256": PANDOC_SHA256},
            "rclone": {"version": "1.75.1", "sha256": RCLONE_SHA256},
            "post-native": {"version": inventory["post_versions"]["post"], "sha256": reference_checks["post/bin/post"]},
        },
        "existing_biznet_dependencies": post_tools,
        "existing_publish_extensions": inventory["publish_extensions"],
        "status_schema": "absent from verified NUC application pins",
    }
    (root / "release-inventory.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    files = sorted(path for path in root.rglob("*") if path.is_file())
    (root / "SHA256SUMS").write_text(
        "".join(f"{sha256(path)}  {path.relative_to(root).as_posix()}\n" for path in files)
    )
    with args.output.open("xb") as output, gzip.GzipFile(fileobj=output, filename="", mode="wb", mtime=0) as compressed:
        with tarfile.open(fileobj=compressed, mode="w|") as bundle:
            for path in sorted(root.rglob("*")):
                member = bundle.gettarinfo(str(path), arcname=path.relative_to(root).as_posix())
                member.uid = member.gid = member.mtime = 0
                member.uname = member.gname = ""
                if path.is_file():
                    with path.open("rb") as stream:
                        bundle.addfile(member, stream)
                else:
                    bundle.addfile(member)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("checkouts", "nuc-offline-payload", "biznet-pandoc", "rclone", "output"):
        parser.add_argument(f"--{option}", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="biznet-bundle-", dir="/tmp") as work:
        write_bundle(args, Path(work))
    print(f"{sha256(args.output)}  {args.output}")


if __name__ == "__main__":
    main()
