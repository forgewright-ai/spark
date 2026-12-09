"""Build and verify release bytes against an annotated SSH-signed Git tag."""

import argparse
from datetime import datetime, timezone
import hashlib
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


def git(*args):
    return subprocess.run(["git", "--no-replace-objects", *args], capture_output=True,
                          check=True, timeout=30).stdout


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


def export(commit, root):
    """Read the exact signed blobs, unaffected by the checkout or export attributes."""
    files = ("get", "bin/spark", "engine.env", "models.env", "voice.env")
    dirs = ("lib", "distro", ".github/workflows")
    listing = git("ls-tree", "-r", "-z", "--full-tree", commit, "--", *files, *dirs)
    for entry in listing.rstrip(b"\0").split(b"\0"):
        metadata, _, path = entry.partition(b"\t")
        blob = re.fullmatch(rb"100(?:644|755) blob ([0-9a-f]{40})", metadata)
        name = path.decode("utf-8")
        parts = name.split("/")
        if (not blob or any(part in ("", ".", "..") for part in parts) or "\\" in name
                or any(ord(c) < 32 or ord(c) == 127 for c in name)
                or not (name in files or any(name.startswith(d + "/") for d in dirs))):
            raise Refused("expected a regular file at an allowed path in the signed Git tree")
        dest = root.joinpath(*parts)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("xb") as out:
            out.write(git("cat-file", "blob", blob[1].decode()))


def json_bytes(obj):
    return (json.dumps(obj, indent=2) + "\n").encode("utf-8")


def artifacts(src):
    commit = src["commit"]
    with tempfile.TemporaryDirectory(prefix="spark-release-assets-") as tmp:
        root = Path(tmp)
        tree = root / "tree"
        export(commit, tree)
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
    files[MANIFEST] = json_bytes({"schema": 1, "source": src, "inventory": "declared",
                                  "sha256": {name: hashlib.sha256(data).hexdigest()
                                             for name, data in files.items()}})
    return files


def same_bytes(path, expected):
    # Check at most the expected length and one byte; downloaded data is
    # not executed or parsed. A coordinated replacement cannot self-vouch.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        return stat.S_ISREG(os.fstat(fd).st_mode) and f.read(len(expected) + 1) == expected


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
