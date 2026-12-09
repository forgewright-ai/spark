"""vault -- the sealed-file format and the per-user key custody.

One format for every encrypted file spark keeps:

    line 1:   spark-sealed-v1 <kind> <name>          ASCII header
    lines 2+: base64( nonce[12] || ct || tag[16] )   one record per line

The header is the AAD of every record, so a sealed thread cannot be
renamed into another thread or replayed as a memory file. The nonce is
os.urandom(12) per record: append-safe, no counter state. A thread
holds one record per message (appends stay cheap), and so does the
audit trail; memory and chat-history are one whole-blob record,
rewritten wholesale.

Key custody: each user owns a random 32-byte data key (DK). The box
stores only sha256(token) as a lookup verifier and the DK wrapped by a
KDF-derived key -- the wrap's own tag proves the token. No token, no
DK, no plaintext: a lost token is lost history, by design.
"""
import base64
import hashlib
import os
import tempfile

from . import bounded, chacha
from .chacha import SealError  # noqa: F401  -- the vault's error is the cipher's

MAGIC = "spark-sealed-v1"
KEY_MAGIC = "spark-key-v1"
KINDS = ("thread", "memory", "chathist", "ledger", "audit")
# PBKDF2-HMAC-SHA256, not scrypt: Apple's system python (the 3.9 floor)
# links an OpenSSL without scrypt, and pbkdf2_hmac is guaranteed on both
# OSes. The token is a 256-bit random spark minted -- never a human
# password -- so the KDF is belt-and-braces, not the wall. The iteration
# count lives in the key file so it can rise without a format break.
PBKDF2_ITERS = 200_000
ITERS_MAX = 10_000_000   # a count past this is a tampered key file, not a slow one
DK_LEN = 32


def header(kind, name):
    assert kind in KINDS, kind
    return "%s %s %s" % (MAGIC, kind, name)


def is_sealed(path):
    """True when the file starts with the sealed magic (no key needed)."""
    try:
        with open(path, "rb") as f:
            return f.read(len(MAGIC) + 1) == (MAGIC + " ").encode()
    except OSError:
        return False


def new_key():
    return os.urandom(DK_LEN)


def token_hash(token):
    """The lookup verifier: sha256 hex of the token. The token is 256-bit
    random, so a fast hash is sound here; pbkdf2 only gates the wrap."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _kek(token, salt, iters):
    return hashlib.pbkdf2_hmac("sha256", token.encode("utf-8"), salt, iters,
                               dklen=DK_LEN)


def wrap_key(dk, token, name):
    """The key-file line: DK sealed under pbkdf2(token). One line, ASCII."""
    salt, nonce = os.urandom(16), os.urandom(chacha.NONCE_LEN)
    kek = _kek(token, salt, PBKDF2_ITERS)
    sealed = chacha.seal(kek, nonce, dk, ("%s %s" % (KEY_MAGIC, name)).encode())
    return "%s pbkdf2 %d %s %s\n" % (
        KEY_MAGIC, PBKDF2_ITERS,
        base64.b64encode(salt).decode(), base64.b64encode(nonce + sealed).decode())


def unwrap_key(path, token, name):
    """The DK back out of the key file, or SealError (wrong token, wrong
    user, tampered or malformed file alike)."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            parts = f.readline().split()
        magic, kdf, iters, salt_b64, blob_b64 = parts
        if magic != KEY_MAGIC or kdf != "pbkdf2":
            raise ValueError(magic)
        # the count is the file's word: a non-number is a refusal, and so
        # is one that would pin a CPU for an hour
        iters = int(iters)
        if not 1 <= iters <= ITERS_MAX:
            raise ValueError(iters)
        salt = base64.b64decode(salt_b64, validate=True)
        blob = base64.b64decode(blob_b64, validate=True)
    except (OSError, ValueError):
        raise SealError("unreadable key file: %s" % path)
    kek = _kek(token, salt, iters)
    nonce, sealed = blob[:chacha.NONCE_LEN], blob[chacha.NONCE_LEN:]
    dk = chacha.unseal(kek, nonce, sealed, ("%s %s" % (KEY_MAGIC, name)).encode())
    if len(dk) != DK_LEN:
        raise SealError("key file holds no data key")
    return dk


def seal_line(dk, hdr, data):
    """One record line (no newline): data sealed under a fresh nonce."""
    nonce = os.urandom(chacha.NONCE_LEN)
    return base64.b64encode(nonce + chacha.seal(dk, nonce, data, hdr.encode())).decode()


def open_line(dk, hdr, line):
    try:
        blob = base64.b64decode(line.strip(), validate=True)
    except ValueError:
        raise SealError("record is not base64")
    if len(blob) < chacha.NONCE_LEN + chacha.TAG_LEN:
        raise SealError("record shorter than nonce and tag")
    return chacha.unseal(dk, blob[:chacha.NONCE_LEN], blob[chacha.NONCE_LEN:],
                         hdr.encode())


def read_header(path):
    """(kind, name) from a sealed file's first line, or SealError."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            parts = f.readline().rstrip("\n").split(" ", 2)
    except OSError:
        raise SealError("unreadable sealed file: %s" % path)
    if len(parts) != 3 or parts[0] != MAGIC or parts[1] not in KINDS:
        raise SealError("not a sealed file: %s" % path)
    return parts[1], parts[2]


def _expect(path, kind, name):
    """The file's own header, refused when it is not the caller's
    expectation: a renamed sealed file would otherwise read as another
    thread, and the next append would fail its AAD in silence."""
    fkind, fname = read_header(path)
    if (kind is not None and fkind != kind) or (name is not None and fname != name):
        raise SealError("sealed as '%s %s', expected '%s %s': %s"
                        % (fkind, fname, kind or fkind, name or fname, path))
    return fkind, fname


def _record_lines(path, kind, name):
    """(header, the record lines) of a sealed file, its header held to the
    caller's expectation first (_expect)."""
    kind, name = _expect(path, kind, name)
    with open(path, encoding="utf-8", errors="replace") as f:
        f.readline()
        return header(kind, name), [ln for ln in f if ln.strip()]


def read_sealed(path, dk, kind=None, name=None):
    """Every record of a sealed file, decrypted, newest last. `kind` and
    `name`, when given, are what the caller believes this file is. One
    record that does not open refuses the whole file: a whole-blob file
    (memory, chat-history, the ledger) is never written over by a writer
    that could not read it."""
    hdr, lines = _record_lines(path, kind, name)
    return [open_line(dk, hdr, line) for line in lines]


def read_sealed_records(path, dk, kind=None, name=None):
    """(records, skipped): every record of a sealed file that opens,
    newest last, and how many did not. A thread is one record a message,
    each sealed on its own, so one bad record (a flipped byte, a torn
    write) is skipped and counted and the records before and after it
    still read. A record that fails its tag is never returned as text.
    The header is held to the caller's expectation, as read_sealed
    holds it: a renamed file is still refused whole."""
    hdr, lines = _record_lines(path, kind, name)
    out, skipped = [], 0
    for line in lines:
        try:
            out.append(open_line(dk, hdr, line))
        except SealError:
            skipped += 1
    return out, skipped


def newest_sealed_records(path, dk, kind=None, name=None, newest=True):
    """Bounded authenticated records; False marks a corrupt record and
    None an omitted prefix (suffix with newest=False). Whole-file readers
    stay separate. The header and records come from one regular file."""
    with bounded.regular(path) as f:
        raw = f.readline(bounded.HEADER_BYTES)
        try:
            hdr = raw.decode("utf-8").rstrip("\r\n")
            magic, fkind, fname = hdr.split(" ", 2)
        except (UnicodeError, ValueError):
            raise SealError("not a sealed file")
        if (not raw.endswith(b"\n") or magic != MAGIC or fkind not in KINDS
                or (kind is not None and kind != fkind)
                or (name is not None and name != fname)):
            raise SealError("unexpected sealed header")
        budget = bounded.HISTORY_BYTES - len(raw)
        lines = bounded.newest_lines(f, len(raw), budget) if newest else bounded.oldest_lines(f, budget)
        for line in lines:
            if line is None:
                yield None
            elif line.strip():
                try:
                    yield open_line(dk, hdr, line)
                except SealError:
                    yield False


def read_sealed_tail(path, dk, max_chars, kind=None, name=None):
    """Newest whole authenticated records within the byte/work ceiling.
    The output cap counts plaintext bytes, with at least one fitting input
    record even when it exceeds max_chars, as before."""
    out, total = [], 0
    for rec in newest_sealed_records(path, dk, kind, name):
        if rec is False:
            continue
        if rec is None or (out and total + len(rec) > max_chars):
            break
        out.append(rec)
        total += len(rec)
    out.reverse()
    return out


def sync_dir(path):
    """fsync a directory, so a rename or a removal in it is on disk before
    the next step; a filesystem that refuses a directory fsync is let be."""
    try:
        fd = os.open(path or ".", os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


# every writer of a file that is the user's alone opens it here: made
# 0600, never through a symlink standing where the file should be
# (O_NOFOLLOW), never inherited by a child (O_CLOEXEC), and one an older
# spark or an umask left wider is brought to 0600
PRIVATE_FLAGS = getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)


def open_private(path, flags):
    """os.open for a private file: `flags` plus PRIVATE_FLAGS, mode 0600
    on creation and set on an existing file too. A symlink in the file's
    place is an OSError, nothing opened and nothing written through it."""
    fd = os.open(path, flags | PRIVATE_FLAGS, 0o600)
    try:
        if os.fstat(fd).st_mode & 0o077:
            os.fchmod(fd, 0o600)
    except OSError:
        os.close(fd)
        raise
    return fd


def write_private(path, data, durable=False, *, sync_parent=None):
    """A 0600 file that was never world-readable: private temp beside the
    target, then an atomic replace. The temp's name is mkstemp's, unique
    per call: two threads of one process (the threaded server) writing
    the same path no longer collide on one pid-named temp. `durable`
    fsyncs the temp before the replace and attempts a directory sync
    after it. The default directory sync is best-effort; a caller may
    supply its own to report a post-rename error."""
    fd, tmp = tempfile.mkstemp(prefix=os.path.basename(path) + ".tmp.", dir=os.path.dirname(path) or ".")
    try:
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "wb", closefd=False) as f:
                f.write(data)
                if durable:
                    f.flush()
                    os.fsync(f.fileno())
        finally:
            os.close(fd)
        os.replace(tmp, path)
        if durable:
            (sync_parent or sync_dir)(os.path.dirname(path))
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def write_sealed(path, dk, kind, name, blob):
    """A whole-blob sealed file (memory, chat-history): header + one record."""
    hdr = header(kind, name)
    write_private(path, ("%s\n%s\n" % (hdr, seal_line(dk, hdr, blob))).encode())


def append_sealed(path, dk, kind, name, record):
    """One record onto a sealed file, creating it (0600, header first) on
    first use. O_APPEND keeps concurrent writers whole. A file that is
    there is first held to the caller's header: an empty or foreign file
    would take records no reader will ever open."""
    hdr = header(kind, name)
    if os.path.exists(path):
        _expect(path, kind, name)
    else:
        fd = open_private(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_APPEND)
        with os.fdopen(fd, "w") as f:
            f.write(hdr + "\n")
    fd = open_private(path, os.O_RDWR | os.O_APPEND)
    with os.fdopen(fd, "r+b") as f:
        # a write torn short (a crash, a full disk) leaves a line with no
        # end: the next record starts on a line of its own, so only the
        # torn one is lost, never the one after it too
        torn = f.seek(0, os.SEEK_END) > 0 and os.pread(f.fileno(), 1, f.tell() - 1) != b"\n"
        f.write((("\n" if torn else "") + seal_line(dk, hdr, record) + "\n").encode())
