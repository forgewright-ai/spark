# spark.users -- the named users of this FORGE, and this machine's login.
#
# Each user owns ~/.local/state/spark/users/<name>/ (0700): key (the
# data key, wrapped by the token -- vault.py -- and on its second line
# the token's lookup verifier), token.hash (a copy of that verifier, the
# only one a store from before v1.77 has), threads/, kept/ (the threads
# SPARK_HISTORY never ages), memory, chat-history. The box never stores
# a token or a data key in the clear: only the user's token opens their
# data, and a lost token is lost history, by design.
#
# A token change is one atomic replace of the key file: the wrap and the
# verifier move together, so a crash leaves the old token or the new one
# in force, never a verifier that does not match the wrap (write_key).
#
# The local login is two 0600 files beside it: `account` (name and
# token: who this machine acts as) and `account-key` (the unwrapped
# data key, so the hot paths never pay the KDF). The key is a cache of
# the account, bound to its name and token in one atomic cache replace.
# Readers hold that identity fixed across both reads (account_key). On
# the box that means your OS login can read your own chat data -- and
# nobody else's; a stolen disk is ciphertext plus the full-disk story
# (spark check's encryption row).

import base64
import os
import re
import shutil
import time

from . import (ACCOUNT_FILE, ACCOUNT_KEY_FILE, MARK, THREADS_DIR, USERS_DIR,
               confirm, say, state_dir, vault)

NAME_RE = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
# the key file's second line: `verifier <sha256 hex of the token>`
VERIFIER = "verifier"
HEX64 = re.compile(r"^[0-9a-f]{64}$")

USAGE = """%s user -- the users of this machine

  spark user                  who you are, and the users here
  spark user list             the users: threads, last seen
  spark user add NAME         add a user; shows the token and a QR once
                              (--no-qr)
  spark user remove NAME      delete a user and all they kept (asks;
                              SPARK_YES=1 for a script)
  spark user login [NAME]     log in with a token
       NAME --peer            bind an existing login to the selected peer
  spark user logout           log out (your data stays)
  spark user token --new      a new token; other logins end
  spark user claim            move older chats into your account

  A name is a-z, 0-9 and -, starting with a letter, at most 32 characters.
  The token is the only key to your data: keep it, there is no reset.
""" % MARK


def legacy_threads():
    """How many pre-v1.4 plaintext thread files still sit in the old dir."""
    try:
        return sum(1 for f in os.listdir(THREADS_DIR) if f.endswith(".jsonl"))
    except OSError:
        return 0


# ------------------------------------------------------------ the store
def user_dir(name):
    return os.path.join(USERS_DIR, name)


def valid_name(name):
    return bool(NAME_RE.match(name or ""))


def sanitize(name):
    """A display name folded into a valid user name, else 'owner'."""
    base = re.sub(r"[^a-z0-9-]+", "-", (name or "").lower()).strip("-")[:32]
    return base if valid_name(base) else "owner"


def list_users():
    try:
        return sorted(n for n in os.listdir(USERS_DIR)
                      if os.path.isdir(os.path.join(USERS_DIR, n)))
    except OSError:
        return []


def exists(name):
    return os.path.isfile(os.path.join(user_dir(name), "key"))


def make_dirs(name):
    """The user's store directories, every level 0700 -- os.makedirs
    applies its mode only to the leaf, so each level is made and
    chmodded explicitly."""
    state_dir()
    d = user_dir(name)
    for p in (USERS_DIR, d, os.path.join(d, "threads")):
        os.makedirs(p, mode=0o700, exist_ok=True)
        os.chmod(p, 0o700)
    return d


def add(name):
    """Mint the account; returns the token -- shown once, never stored."""
    import secrets
    if os.path.isdir(user_dir(name)):
        raise FileExistsError(user_dir(name))
    make_dirs(name)
    token = secrets.token_urlsafe(32)
    write_key(name, vault.new_key(), token)
    return token


def write_key(name, dk, token):
    """The data key wrapped by `token`, and the token's verifier, as ONE
    change: both lines of the key file land in one atomic replace,
    fsynced (the commit). token.hash is written after it, a copy for an
    older spark; a crash between the two leaves a stale copy, and
    verifier() reads the key file's own line first."""
    d = user_dir(name)
    h = vault.token_hash(token)
    vault.write_private(os.path.join(d, "key"),
                        (vault.wrap_key(dk, token, name) + "%s %s\n" % (VERIFIER, h)).encode(),
                        durable=True)
    vault.write_private(os.path.join(d, "token.hash"), (h + "\n").encode())


def verifier(name):
    """The sha256 verifier of a user's token, or '': the key file's second
    line, which changes with the wrap it belongs to; token.hash for a key
    file from before v1.77, which has none."""
    d = user_dir(name)
    try:
        with open(os.path.join(d, "key"), encoding="utf-8", errors="replace") as f:
            f.readline()
            parts = f.readline().split()
        if len(parts) == 2 and parts[0] == VERIFIER and HEX64.match(parts[1]):
            return parts[1]
    except OSError:
        pass
    try:
        with open(os.path.join(d, "token.hash"), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def remove(name):
    """The user's store, gone. Only a valid name reaches rmtree: `../x`
    is a path, not a user, whatever exists() says of it."""
    if not valid_name(name):
        raise ValueError("not a user name: %s" % name)
    shutil.rmtree(user_dir(name))


def find_by_token(token):
    """The user a token belongs to, by its hash, or ''."""
    import hmac
    h = vault.token_hash(token)
    for name in list_users():
        v = verifier(name)
        if v and hmac.compare_digest(h, v):
            return name
    return ""


def unlock(name, token):
    """The user's data key, or vault.SealError on a wrong token."""
    return vault.unwrap_key(os.path.join(user_dir(name), "key"), token, name)


def rewrap(name, dk, new=None):
    """A token wrapping an existing data key (the FORGE holds the key
    from the session): a fresh one, or `new` when a client re-locks its
    store to a box's token. The old token dies with its hash."""
    import secrets
    new = new or secrets.token_urlsafe(32)
    write_key(name, dk, new)
    return new


def rotate(name, token):
    """A new token for the same data key; the old token dies. Returns the
    new token or raises vault.SealError."""
    return rewrap(name, unlock(name, token))


# ------------------------------------------------------------ the login
def login_record():
    """Read the identity and its bound Forge together; old records lack an origin."""
    name = token = origin = ""
    try:
        with open(ACCOUNT_FILE, encoding="utf-8") as f:
            for line in f:
                k, _, v = line.strip().partition("=")
                if k == "name":
                    name = v
                elif k == "token":
                    token = v
                elif k == "origin":
                    origin = v
    except OSError:
        pass
    return (name, token, origin) if name and token else ("", "", "")


def account():
    """(name, token) for the local store, independent of outgoing trust."""
    return login_record()[:2]


def cache_key(name, token, dk):
    """Cache only: a delayed reader must never restore an earlier login.
    Identity travels in the same atomic replace as the key. A late write
    can evict a useful cache, but cannot become another account's key."""
    data = "spark-account-key-v1 %s %s %s\n" % (
        name, vault.token_hash(token), base64.b64encode(dk).decode("ascii"))
    vault.write_private(ACCOUNT_KEY_FILE, data.encode("ascii"), durable=True)


def account_key(identity=None):
    """The key for one captured (name, token), or None on a cache miss.
    Callers using an account name must pass that same snapshot. Legacy
    unbound bytes are never trusted: the account's token recovers the key.
    A rotation invalidates the old token's cache as well as its wrap."""
    name, token = identity if identity is not None else account()
    if not name or not token:
        return None
    digest = vault.token_hash(token)
    if verifier(name) != digest:
        return None
    try:
        with open(ACCOUNT_KEY_FILE, encoding="utf-8") as f:
            parts = f.read().split()
        if len(parts) == 1:
            # Older versions stored only base64(DK), possibly from a
            # different login. Prove ownership without using those bytes.
            dk = unlock(name, token)
            cache_key(name, token, dk)
            return dk
        magic, owner, verifier_hash, encoded = parts
        if (magic, owner, verifier_hash) != ("spark-account-key-v1", name, digest):
            return None
        dk = base64.b64decode(encoded, validate=True)
        return dk if len(dk) == vault.DK_LEN else None
    except (OSError, ValueError, vault.SealError):
        return None


def local_key(identity):
    """Recover a cache miss without changing the captured login."""
    dk = account_key(identity)
    if dk is None:
        name, token = identity
        dk = unlock(name, token)
        cache_key(name, token, dk)
    return dk


def drop_cached_key():
    try:
        os.remove(ACCOUNT_KEY_FILE)
    except FileNotFoundError:
        pass
    vault.sync_dir(os.path.dirname(ACCOUNT_KEY_FILE))


def write_login(name, token, dk=None, origin="local"):
    """This machine's login, and its cached data key when `dk` is given.
    Each file is replaced atomically. The cache binds its key to this
    name and token, so interleaved writers or a crash leave a matching
    cache or a miss. Readers recover a miss with the captured token."""
    state_dir()
    drop_cached_key()
    vault.write_private(ACCOUNT_FILE, ("name=%s\ntoken=%s\norigin=%s\n" % (name, token, origin)).encode(), durable=True)
    if dk is not None:
        cache_key(name, token, dk)


def logout():
    for p in (ACCOUNT_FILE, ACCOUNT_KEY_FILE):
        try:
            os.remove(p)
        except OSError:
            pass


# ------------------------------------------------------------ the verb
def _held_threads(d):
    """The thread ids in `d` that hold a turn, read without a key: the
    plaintext header must name the file's own thread (the store refuses
    a renamed file), and a record must follow it (a header alone is a
    first turn that failed)."""
    from . import forge
    out = []
    try:
        names = os.listdir(d)
    except OSError:
        return out
    for f in names:
        tid = f[:-7]
        if not f.endswith(".sealed") or not forge.valid_id(tid):
            continue
        try:
            with open(os.path.join(d, f), encoding="utf-8", errors="replace") as fh:
                if fh.readline().strip() != vault.header("thread", tid):
                    continue
                if any(line.strip() for line in fh):
                    out.append(tid)
        except OSError:
            pass
    return out


def _thread_stats(name, dk=None):
    """(count, newest mtime, kept) of a user's threads, counted the way
    spark status and spark history count them: the threads that hold a
    turn, the kept ones among them (kept/ beside threads/). With the
    user's key the store itself lists them; without it (the admin never
    holds another user's key) the plaintext headers decide."""
    d = os.path.join(user_dir(name), "threads")
    k = os.path.join(user_dir(name), "kept")
    if dk is not None:
        from . import forge
        ids = [(t["id"], t["kept"]) for t in forge.store_for(name, dk).list_threads(10**6)]
    else:
        ids = [(t, False) for t in _held_threads(d)] + [(t, True) for t in _held_threads(k)]
    newest = 0.0
    for tid, kept in ids:
        try:
            newest = max(newest, os.path.getmtime(os.path.join(k if kept else d, tid + ".sealed")))
        except OSError:
            pass
    return len(ids), newest, sum(1 for _, kept in ids if kept)


def _show():
    identity = account()
    me = identity[0]
    if me:
        say("account  this machine is %s" % me)
    else:
        say("account  no login -- spark user login NAME")
    names = list_users()
    if not names:
        say("users    none yet -- spark user add NAME")
        return 0
    say("users    %d" % len(names))
    dk = account_key(identity) if me else None
    for n in names:
        count, newest, kept = _thread_stats(n, dk if n == me else None)
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(newest)) if newest else "-"
        mark = " (you)" if n == me else ""
        say("  %-20s %3d thread%s%s  %s%s" % (n, count, "" if count == 1 else "s",
                                             " (%d kept)" % kept if kept else "", when, mark))
    return 0


def _audit(action, name):
    """One sealed audit record of a user minted, removed or rotated (the
    box account's trail, lib/spark/audit.py); a trail that cannot take
    it is one line here, never a failed verb."""
    from . import audit
    why = audit.record(action, name=name)
    if why:
        say("! the audit record was not kept -- %s" % why)


def _ask_token():
    import getpass
    try:
        if os.isatty(0):
            return getpass.getpass("token: ").strip()
        return input().strip()
    except (EOFError, KeyboardInterrupt):
        return ""


def cmd_add(args):
    show = "--show-token" in args
    names = [a for a in args if not a.startswith("-")]
    if len(names) != 1:
        say("spark user -- say one name: spark user add NAME")
        return 2
    name = names[0]
    if not valid_name(name):
        say("spark user -- a name is a-z, 0-9 and -, starting with a letter, at most 32 characters")
        return 2
    if exists(name):
        say("spark user -- %s already exists" % name)
        return 2
    token = add(name)
    say("ok     user         %s" % name)
    if os.isatty(1) or show:
        say("")
        say("  the token -- shown once, never stored; it is the only key:")
        say("  %s" % token)
        say("")
        if os.isatty(1) and "--no-qr" not in args:
            from . import forgeserve   # local: forgeserve imports users
            if forgeserve.print_qr(forgeserve.page_url() + "#t=" + token):
                say("* scan on %s's phone to sign in" % name)
                say("")
    else:
        say("* the token shows only at a terminal (--show-token prints it here)")
    # the first user on a machine with no login is its owner: log in.
    # later adds mint guests and leave the login alone.
    if not account()[0] and len(list_users()) == 1:
        try:
            write_login(name, token, unlock(name, token))
            say("ok     account      this machine is %s" % name)
        except vault.SealError:
            pass
    _audit("user add", name)
    n = legacy_threads()
    if n and account()[0] == name:
        # minting is minting: the older plaintext chats move only on the
        # explicit verb, never on a question asked in the middle of it
        say("* %d older plaintext thread%s here -- spark user claim moves them" % (n, "" if n == 1 else "s"))
    return 0


def _plain_lines(src):
    """The lines of a pre-v1.4 plaintext file, read through its own
    inode: a regular file, never a symlink or a FIFO standing in its
    place (OSError), so a claim seals only what an older spark wrote."""
    import stat
    fd = os.open(src, os.O_RDONLY | os.O_NONBLOCK | vault.PRIVATE_FLAGS)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("not a regular file: %s" % src)
        f = os.fdopen(fd, encoding="utf-8", errors="replace")
        fd = None
        with f:
            return f.read().splitlines()
    finally:
        if fd is not None:
            os.close(fd)


def _claim_files(name, dk):
    """Seal the pre-v1.4 plaintext memory and chat-history into a user's
    store (merging with anything already sealed), then remove them."""
    from . import CHAT_HISTORY_FILE, MEMORY_FILE
    moved = []
    for src, fname, kind in ((MEMORY_FILE, "memory", "memory"),
                             (CHAT_HISTORY_FILE, "chat-history", "chathist")):
        if not os.path.isfile(src):
            continue
        try:
            legacy = _plain_lines(src)
            path = os.path.join(user_dir(name), fname)
            have = []
            if os.path.isfile(path):
                recs = vault.read_sealed(path, dk, kind, name)
                have = recs[0].decode("utf-8", "replace").splitlines() if recs else []
            merged = have + [ln for ln in legacy if ln not in have]
            vault.write_sealed(path, dk, kind, name,
                               "".join(ln + "\n" for ln in merged).encode("utf-8"))
            os.remove(src)
            moved.append(fname)
        except (OSError, vault.SealError):
            continue
    return moved


def cmd_claim():
    name, token = account()
    if not name:
        say("spark user -- no login here; spark user login NAME first")
        return 2
    if not exists(name):
        # a logged-in client with no store yet: the login's token seals a
        # fresh local one, and the claim proceeds into it
        from . import forge
        forge.local_store(provision=True)
    if not exists(name):
        say("! no store for %s could be made here" % name)
        return 2
    dk = account_key((name, token))
    if dk is None:
        try:
            dk = unlock(name, token)
        except vault.SealError:
            say("! the stored token no longer opens %s's data -- spark user login again" % name)
            return 1
    from . import forge
    moved = forge.claim_legacy(name, dk)
    for what in _claim_files(name, dk):
        say("ok     claim        %s sealed into %s" % (what, name))
    left = legacy_threads()
    if moved or not left:
        say("ok     claim        %d thread%s sealed into %s%s"
            % (moved, "" if moved == 1 else "s", name,
               "" if not left else "; %d left as they are" % left))
        return 0
    say("! nothing moved -- %d older thread%s left" % (left, "" if left == 1 else "s"))
    return 1


def cmd_remove(args):
    if len(args) != 1:
        say("spark user -- say one name: spark user remove NAME")
        return 2
    name = args[0]
    if not valid_name(name):
        say("spark user -- a name is a-z, 0-9 and -, starting with a letter, at most 32 characters")
        return 2
    if not exists(name):
        say("spark user -- no user named %s" % name)
        return 2
    if not confirm("remove user %s and every sealed thread -- unrecoverable" % name):
        say("* nothing changed")
        return 0
    remove(name)
    if account()[0] == name:
        logout()          # the trail went with the store: nothing to record it in
    else:
        _audit("user remove", name)
    say("ok     user         %s removed" % name)
    return 0


def _box_user(url, token):
    """The name the box's page server gives this token (GET /api/me), or
    '' when it refuses, is down, or is no page server at all."""
    import json
    import urllib.request
    from . import wire
    if not wire.private_forge_transport(url):
        return ""
    req = urllib.request.Request(url.rstrip("/") + "/api/me",
                                 headers={"Authorization": "Bearer " + token})
    try:
        with wire.open_request(req, 10, forge=True) as r:
            me = json.loads(r.read().decode("utf-8"))
    except (OSError, ValueError):
        return ""
    return me.get("user", "") if isinstance(me, dict) else ""


def _accepted(peer, name, token):
    """Identify the Forge before offering a typed token to its account route."""
    from . import wire
    if not wire.private_forge_transport(peer):
        say("spark user -- " + wire.FORGE_TLS_HINT)
        return False
    if isinstance(wire.forge_health(peer), dict) and _box_user(peer, token) == name:
        return True
    say("! %s did not accept that token as %s -- nothing changed" % (peer, name))
    return False


def _relock(peer, name, token):
    """A client whose box was reinstalled: the box minted NAME a new
    token, and this machine's sealed store is still locked by the old
    one. The current login opens it, so the data key is wrapped under
    the new token and the threads stay. A client only: on the machine
    that serves, a token is minted there, never pasted in."""
    cur, old = account()
    if cur != name:
        return False
    try:
        dk = unlock(name, old)                       # the cipher proves the key; a cached one could be stale
    except vault.SealError:
        return False
    if not _accepted(peer, name, token):
        return False
    rewrap(name, dk, token)
    say("ok     store        %s's sealed threads now open with the new token" % name)
    return True


def cmd_login(args):
    explicit = "--peer" in args
    names = [a for a in args if a != "--peer"]
    if len(names) > 1 or (explicit and (not names or args.count("--peer") != 1)):
        say("spark user -- spark user login NAME [--peer]")
        return 2
    name = names[0] if names else ""
    if name and not valid_name(name):
        say("spark user -- a name is a-z, 0-9 and -, starting with a letter, at most 32 characters")
        return 2
    from . import config, wire
    cfg = config.load()
    # Capture the destination before asking. Do not read it again after
    # the person has chosen which token to supply for that destination.
    peer = cfg.peer_ai_url.rstrip("/") if cfg.client else ""
    origin_url = wire.origin_url(peer)
    if (cfg.client and (not origin_url or "?" in peer or "#" in peer)) or (explicit and not peer):
        say("spark user -- set a valid peer with spark client URL first")
        return 2
    local = list_users()
    if peer:
        if not wire.private_forge_transport(peer) and (explicit or not local):
            say("spark user -- " + wire.FORGE_TLS_HINT)
            return 2
        say("peer     %s" % origin_url)
    token = _ask_token()
    if not token:
        say("spark user -- no token given")
        return 2
    if not local:
        # With no local store, a named, verified login belongs to this peer.
        if not name:
            say("spark user -- say who you are: spark user login NAME")
            return 2
        if peer and not _accepted(peer, name, token):
            return 1
        write_login(name, token, origin=origin_url or "local")
        say("ok     account      this machine is %s" % name)
        return 0
    found = find_by_token(token)
    if name and found and name != found:
        say("! that token belongs to %s, not %s" % (found, name))
        return 1
    owner, saved, origin = login_record()
    if (found, token) != (owner, saved):
        origin = ""
    if found and explicit:
        if not _accepted(peer, found, token):
            return 1
        origin = origin_url
    elif not found and peer and name and exists(name) and _relock(peer, name, token):
        found, origin = name, origin_url
    name = name or found
    if not name or not exists(name):
        say("! no user here has that token -- this machine is %s's (spark user remove %s frees it)"
            % (", ".join(local), local[0]))
        return 1
    try:
        dk = unlock(name, token)
    except vault.SealError:
        say("! the token does not open %s's data" % name)
        return 1
    write_login(name, token, dk, origin=origin or "local")
    if peer and not wire.same_origin(origin, peer):
        say("* local login only; spark user login %s --peer selects %s" % (name, origin_url))
    say("ok     account      this machine is %s" % name)
    return 0


def cmd_logout():
    if not account()[0]:
        return 0
    logout()
    say("ok     account      logged out (the sealed data stays)")
    return 0


def cmd_token(args):
    if args != ["--new"]:
        say("spark user -- spark user token --new makes a new token")
        return 2
    name, token = account()
    if not name:
        say("spark user -- no login here; spark user login NAME first")
        return 2
    if not exists(name):
        say("spark user -- %s's data is not on this machine; make the new token there" % name)
        return 2
    try:
        new = rotate(name, token)
    except vault.SealError:
        say("! the stored token no longer opens %s's data -- spark user login again" % name)
        return 1
    write_login(name, new, unlock(name, new))
    _audit("user token", name)
    say("ok     token        rotated -- shown once, never stored:")
    say("  %s" % new)
    say("  other machines and browsers must log in again")
    return 0


def main(args):
    sub = args[0] if args else ""
    rest = args[1:]
    if sub in ("-h", "--help", "help"):
        say(USAGE.rstrip())
        return 0
    if sub in ("", "status"):
        return _show()
    if sub == "list":
        return _show()
    if sub == "add":
        return cmd_add(rest)
    if sub == "remove":
        return cmd_remove(rest)
    if sub == "login":
        return cmd_login(rest)
    if sub == "logout":
        return cmd_logout()
    if sub == "token":
        return cmd_token(rest)
    if sub == "claim":
        return cmd_claim()
    say("spark user -- no word %s; spark user -h lists them" % sub)
    return 2
