"""Build and verify release bytes against an annotated SSH-signed Git tag."""

import argparse
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile


MANIFEST = "release-manifest.json"


class Refused(Exception):
    pass


def git(*args, input=None):
    # A partial clone must fail on a missing object without fetching it.
    env = dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="")
    return subprocess.run(["git", "--no-replace-objects", *args], capture_output=True,
                          env=env, input=input, check=True, timeout=30).stdout


def source(tag, signers):
    if not re.fullmatch(r"v[0-9]+\.[0-9]+(?:\.[0-9]+)?", tag):
        raise Refused("expected a version tag")
    tag_object = git("rev-parse", "--verify", "refs/tags/" + tag + "^{tag}").decode().strip()
    raw = git("cat-file", "tag", tag_object)
    header, _, _ = raw.partition(b"\n\n")
    match = re.fullmatch(rb"object ([0-9a-f]{40})\ntype commit\ntag " + re.escape(tag.encode())
                         + rb"\ntagger [^\n]+", header)
    if not match or not raw.endswith(b"-----END SSH SIGNATURE-----\n"):
        raise Refused("expected an SSH-signed tag with its own matching name and a commit target")
    commit = match[1].decode()
    try:
        git("-c", "gpg.ssh.allowedSignersFile=" + str(signers.resolve()),
            "-c", "gpg.openpgp.program=false", "-c", "gpg.x509.program=false",
            "verify-tag", tag_object)
    except subprocess.CalledProcessError:
        raise Refused("tag signature is not trusted by the supplied SSH allowlist") from None
    if git("rev-parse", "--verify", tag_object + "^{commit}").decode().strip() != commit:
        raise Refused("the signed tag does not peel to its named commit")
    return {"tag": tag, "tag_object": tag_object, "commit": commit}


def blobs(commit):
    """Read raw Git objects in tree order. Only object IDs go into the batch."""
    listing = git("ls-tree", "-r", "-z", "--full-tree", commit)
    entries = []
    for entry in listing.rstrip(b"\0").split(b"\0"):
        metadata, _, path = entry.partition(b"\t")
        blob = re.fullmatch(rb"(100644|100755|120000) blob ([0-9a-f]{40})", metadata)
        if not blob:
            raise Refused("expected only files and links in the signed Git tree")
        entries.append((blob[1], blob[2], path.decode("utf-8")))

    requests = b"".join(oid + b"\n" for _, oid, _ in entries)
    # The entire tree must fit in memory and finish within git()'s single
    # 30 second timeout for this batch. The clock does not reset per blob.
    batch = io.BytesIO(git("cat-file", "--batch", input=requests))
    for mode, oid, name in entries:
        header = batch.readline().split()
        if len(header) != 3 or header[:2] != [oid, b"blob"] or not header[2].isdigit():
            raise Refused("could not read a blob in the signed Git tree")
        data = batch.read(int(header[2]))
        if batch.read(1) != b"\n":
            raise Refused("incomplete blob in the signed Git tree")
        yield mode, name, data


def export(commit, root):
    """Hash every blob, but materialize only regular installer and SBOM inputs."""
    files = ("get", "bin/spark", "engine.env", "models.env", "voice.env")
    dirs = ("lib/", "distro/", ".github/workflows/")
    hashes = {}
    for mode, name, data in blobs(commit):
        # A link's blob is the link text. Never follow it or create it.
        hashes[name] = hashlib.sha256(data).hexdigest()
        if name not in files and not name.startswith(dirs):
            continue
        parts = name.split("/")
        if (mode == b"120000" or any(part in ("", ".", "..") for part in parts)
                or "\\" in name or any(ord(c) < 32 or ord(c) == 127 for c in name)):
            raise Refused("expected a regular file at an allowed path in the signed Git tree")
        dest = root.joinpath(*parts)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("xb") as out:
            out.write(data)
    return hashes


def json_bytes(obj):
    return (json.dumps(obj, indent=2) + "\n").encode("utf-8")


def artifacts(src):
    commit = src["commit"]
    with tempfile.TemporaryDirectory(prefix="spark-release-assets-") as tmp:
        root = Path(tmp)
        tree = root / "tree"
        hashes = export(commit, tree)
        # Keep host configuration, user model rows, version caches and
        # ambient Python packages out of the release's declared inventory.
        env = {"HOME": str(root / "home"), "PATH": os.defpath, "LC_ALL": "C"}
        p = subprocess.run([sys.executable, "-I", "-S", "-B", "-X", "utf8", str(tree / "bin/spark"),
                            "ver", "--sbom"], cwd=tree, env=env, capture_output=True, check=True, timeout=30)
        bom = json.loads(p.stdout)
        installer = (tree / "get").read_bytes()
    timestamp = int(git("show", "-s", "--format=%ct", "--no-show-signature", commit))
    utc = datetime.fromtimestamp(timestamp, timezone.utc).isoformat(timespec="seconds")
    bom["metadata"]["timestamp"] = utc.replace("+00:00", "Z")
    bom["metadata"]["component"]["version"] = src["tag"][1:]
    bom["metadata"].setdefault("properties", []).append({"name": "spark:inventory", "value": "declared"})
    files = {"get": installer, "sbom.cdx.json": json_bytes(bom)}
    files[MANIFEST] = json_bytes({"schema": 2, "source": src, "inventory": "declared",
                                  "tree_sha256": hashes,
                                  "sha256": {name: hashlib.sha256(data).hexdigest()
                                             for name, data in files.items()}})
    return files


def same_bytes(path, expected):
    # Schema 1 is shorter, so the current size bounds either format.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return False
        data = f.read(len(expected) + 1)
    # Read only the canonical schema prefix from the download. Rebuild the
    # earlier format from trusted bytes and still compare every byte.
    if path.name == MANIFEST and data.startswith(b'{\n  "schema": 1,\n'):
        legacy = json.loads(expected)
        legacy["schema"] = 1
        del legacy["tree_sha256"]
        expected = json_bytes(legacy)
    return data == expected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    for mode in ("build", "verify"):
        sub = modes.add_parser(mode)
        sub.add_argument("tag")
        sub.add_argument("directory", type=Path)
        sub.add_argument("--allowed-signers", required=True, type=Path)
    args = parser.parse_args()
    try:
        src = source(args.tag, args.allowed_signers)
        if args.mode == "build" and git("rev-parse", "HEAD^{commit}").decode().strip() != src["commit"]:
            raise Refused("the signed tag is not at the checked-out commit")
        files = artifacts(src)
        if args.mode == "build":
            args.directory.mkdir(parents=True)
            for name, data in files.items():
                (args.directory / name).write_bytes(data)
            (args.directory / "get").chmod(0o755)
        else:
            for name, expected in files.items():
                if not same_bytes(args.directory / name, expected):
                    raise Refused(name + " does not match the trusted signed source")
        print("release assets: %s %s (%s)" % ("built" if args.mode == "build" else "verified",
                                              src["tag"], src["commit"]))
    except Refused as e:
        print("release assets: %s" % e, file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        print("release assets: could not read the annotated tag, reproduce its assets, or read the bundle",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
