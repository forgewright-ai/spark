#!/usr/bin/env python3
"""The cipher against RFC 8439's own vectors, then round-trips and refusals.

Every piece of lib/spark/chacha.py is pinned to the number the RFC
prints for it: the block function (2.3.2), the stream (2.4.2), Poly1305
(2.5.2), the one-time key (2.6.2) and the AEAD (2.8.2). Then property
tests: seal/unseal round-trips, a flipped bit, a wrong key, a swapped
AAD all refuse, and a throughput floor so a slow regression goes loud.
Then the stores built on the vault, in a throwaway HOME: a writer never
writes over a file it cannot open, a user name is validated before the
store is touched, a thread's bad record is skipped and the rest read, a
token change survives a crash at every step, and the plain fails index
carries no secret.
"""
import base64
import os
import shutil
import struct
import sys
import tempfile
import time

# a throwaway HOME before spark is imported: its paths are read at import
HOME = tempfile.mkdtemp(prefix="spark-vault-test-")
for _k in list(os.environ):
    if _k.startswith(("SPARK_", "XDG_", "SITE_")):
        del os.environ[_k]
os.environ.update({"HOME": HOME, "XDG_CONFIG_HOME": HOME + "/.config", "XDG_STATE_HOME": HOME + "/.local/state",
                   "XDG_DATA_HOME": HOME + "/.local/share", "SPARK_NO_REFRESH": "1", "SPARK_YES": "1"})
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))
from spark import chacha, vault  # noqa: E402

FAILED = 0


def check(name, got, want):
    global FAILED
    if got != want:
        FAILED += 1
        print("FAIL %s\n  got  %r\n  want %r" % (name, got, want))
    else:
        print("ok   %s" % name)


def refuse(name, fn, exc=chacha.SealError):
    """fn() raises exactly `exc` -- any other exception (a ValueError out
    of a tampered field) is a failure with a name, not a crash."""
    global FAILED
    try:
        fn()
    except exc:
        print("ok   %s" % name)
    except Exception as e:
        FAILED += 1
        print("FAIL %s -- %s instead of %s: %s" % (name, type(e).__name__, exc.__name__, e))
    else:
        FAILED += 1
        print("FAIL %s -- went through instead of refusing" % name)


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def corrupt(path):
    """Flip the first character of the first record: still base64, so
    the refusal is the tag's, not the parser's. Returns the new bytes."""
    head, body = read_bytes(path).split(b"\n", 1)
    body = (b"B" if body[:1] == b"A" else b"A") + body[1:]
    with open(path, "wb") as f:
        f.write(head + b"\n" + body)
    return head + b"\n" + body


SUNSCREEN = (b"Ladies and Gentlemen of the class of '99: If I could offer "
             b"you only one tip for the future, sunscreen would be it.")


def test_block_2_3_2():
    key = struct.unpack("<8I", bytes(range(32)))
    nonce = struct.unpack("<3I", bytes.fromhex("000000090000004a00000000"))
    got = chacha._block(key, 1, nonce)
    want = bytes.fromhex(
        "10f1e7e4d13b5915500fdd1fa32071c4c7d1f4c733c068030422aa9ac3d46c4e"
        "d2826446079faa0914c2d705d98b02a2b5129cd1de164eb9cbd083e8a2503c4e")
    check("2.3.2 block function", got, want)


def test_stream_2_4_2():
    key = bytes(range(32))
    nonce = bytes.fromhex("000000000000004a00000000")
    got = chacha._chacha20(key, 1, nonce, SUNSCREEN)
    want = bytes.fromhex(
        "6e2e359a2568f98041ba0728dd0d6981e97e7aec1d4360c20a27afccfd9fae0b"
        "f91b65c5524733ab8f593dabcd62b3571639d624e65152ab8f530c359f0861d8"
        "07ca0dbf500d6a6156a38e088a22b65e52bc514d16ccf806818ce91ab7793736"
        "5af90bbf74a35be6b40b8eedf2785e42874d")
    check("2.4.2 chacha20 stream", got, want)


def test_poly1305_2_5_2():
    key = bytes.fromhex("85d6be7857556d337f4452fe42d506a8"
                        "0103808afb0db2fd4abff6af4149f51b")
    got = chacha._poly1305(key, b"Cryptographic Forum Research Group")
    want = bytes.fromhex("a8061dc1305136c6c22b8baf0c0127a9")
    check("2.5.2 poly1305 tag", got, want)


def test_one_time_key_2_6_2():
    key = bytes(range(0x80, 0xA0))
    nonce = bytes.fromhex("000000000001020304050607")
    got = chacha._one_time_key(key, nonce)
    want = bytes.fromhex("8ad5a08b905f81cc815040274ab29471"
                         "a833b637e3fd0da508dbb8e2fdd1a646")
    check("2.6.2 one-time key", got, want)


def test_aead_2_8_2():
    key = bytes(range(0x80, 0xA0))
    nonce = bytes.fromhex("070000004041424344454647")
    aad = bytes.fromhex("50515253c0c1c2c3c4c5c6c7")
    sealed = chacha.seal(key, nonce, SUNSCREEN, aad)
    want_ct = bytes.fromhex(
        "d31a8d34648e60db7b86afbc53ef7ec2a4aded51296e08fea9e2b5a736ee62d6"
        "3dbea45e8ca9671282fafb69da92728b1a71de0a9e060b2905d6a5b67ecd3b36"
        "92ddbd7f2d778b8c9803aee328091b58fab324e4fad675945585808b4831d7bc"
        "3ff4def08e4b7a9de576d26586cec64b6116")
    want_tag = bytes.fromhex("1ae10b594f09e26a7e902ecbd0600691")
    check("2.8.2 aead ciphertext", sealed[:-16], want_ct)
    check("2.8.2 aead tag", sealed[-16:], want_tag)
    check("2.8.2 aead unseal", chacha.unseal(key, nonce, sealed, aad), SUNSCREEN)


def test_round_trips():
    key = os.urandom(32)
    for size in (0, 1, 15, 16, 17, 63, 64, 65, 1000, 20000):
        nonce = os.urandom(12)
        aad = b"spark-sealed-v1 thread 2000-01-01-000000"
        pt = os.urandom(size)
        got = chacha.unseal(key, nonce, chacha.seal(key, nonce, pt, aad), aad)
        check("round-trip %d bytes" % size, got, pt)


def test_refusals():
    key, nonce = os.urandom(32), os.urandom(12)
    aad = b"spark-sealed-v1 thread a"
    sealed = chacha.seal(key, nonce, b"the plain truth", aad)
    flipped = bytes([sealed[0] ^ 1]) + sealed[1:]
    refuse("flipped bit refused", lambda: chacha.unseal(key, nonce, flipped, aad))
    refuse("wrong key refused",
           lambda: chacha.unseal(os.urandom(32), nonce, sealed, aad))
    refuse("wrong aad refused",
           lambda: chacha.unseal(key, nonce, sealed, b"spark-sealed-v1 memory a"))
    refuse("short record refused", lambda: chacha.unseal(key, nonce, b"x", aad))
    refuse("bad key size refused", lambda: chacha.seal(b"short", nonce, b"", aad))


def test_throughput_floor():
    # A chat message is < 4 kB; sealing one must stay imperceptible.
    # 100 kB/s is a 10x safety margin below the slowest box we support.
    key, nonce = os.urandom(32), os.urandom(12)
    blob = os.urandom(64 * 1024)
    t0 = time.time()
    chacha.seal(key, nonce, blob, b"h")
    per_sec = len(blob) / max(time.time() - t0, 1e-9)
    check("throughput floor (>= 100 kB/s)", per_sec >= 100 * 1024, True)


def test_vault():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        # the key file: wrap, unwrap, wrong token and wrong name refused
        dk = vault.new_key()
        keyfile = os.path.join(d, "key")
        vault.write_private(keyfile, vault.wrap_key(dk, "tok-1", "alice").encode())
        check("wrap/unwrap round-trip", vault.unwrap_key(keyfile, "tok-1", "alice"), dk)
        refuse("wrong token refused", lambda: vault.unwrap_key(keyfile, "tok-2", "alice"))
        refuse("wrong user refused", lambda: vault.unwrap_key(keyfile, "tok-1", "bob"))
        check("mode 0600 on write_private", os.stat(keyfile).st_mode & 0o777, 0o600)

        # a sealed thread: append, read, tail, and the AAD binding
        t = os.path.join(d, "t.sealed")
        msgs = [b'{"role":"user","text":"m%d"}' % i for i in range(9)]
        for m in msgs:
            vault.append_sealed(t, dk, "thread", "2000-01-01-000000", m)
        check("append/read_sealed", vault.read_sealed(t, dk), msgs)
        tail = vault.read_sealed_tail(t, dk, len(msgs[0]) * 3)
        check("tail is the newest", tail, msgs[-3:])
        check("tail of a big cap", vault.read_sealed_tail(t, dk, 10 ** 6), msgs)
        check("is_sealed", vault.is_sealed(t), True)
        check("header read back", vault.read_header(t), ("thread", "2000-01-01-000000"))
        renamed = os.path.join(d, "r.sealed")
        with open(t, encoding="utf-8") as f:
            body = f.read().split("\n", 1)[1]
        with open(renamed, "w", encoding="utf-8") as f:
            f.write(vault.header("thread", "2001-01-01-000000") + "\n" + body)
        refuse("renamed thread refused", lambda: vault.read_sealed(renamed, dk))
        # a file renamed ON DISK keeps its own header: trusted, it reads
        # as another thread and the next append fails its AAD in silence.
        # The caller's expectation refuses it by name instead.
        moved = os.path.join(d, "9999-01-01-000000.sealed")
        with open(t, encoding="utf-8") as f:
            whole = f.read()
        with open(moved, "w", encoding="utf-8") as f:
            f.write(whole)
        refuse("a renamed sealed file is refused by the caller's expectation",
               lambda: vault.read_sealed(moved, dk, "thread", "9999-01-01-000000"))
        check("the matching expectation still reads",
              vault.read_sealed(t, dk, "thread", "2000-01-01-000000"), msgs)

        # a whole-blob file (memory, chat-history)
        m = os.path.join(d, "memory")
        vault.write_sealed(m, dk, "memory", "alice", b"a fact\nanother\n")
        check("whole-blob round-trip", vault.read_sealed(m, dk), [b"a fact\nanother\n"])
        check("plaintext is not sealed", vault.is_sealed(keyfile), False)


def test_audit_kind():
    # the audit trail's kind seals and opens, and is held apart from the
    # other kinds by the header
    with tempfile.TemporaryDirectory() as d:
        dk = vault.new_key()
        p = os.path.join(d, "audit")
        recs = [b'{"action":"do/run","digest":"0123456789ab","rc":0}', b'{"action":"run","rc":1,"verb":"model"}']
        for r in recs:
            vault.append_sealed(p, dk, "audit", "owner", r)
        check("audit kind seals and opens", vault.read_sealed(p, dk, "audit", "owner"), recs)
        check("audit header", vault.read_header(p), ("audit", "owner"))
        refuse("an audit file read as a ledger is refused", lambda: vault.read_sealed(p, dk, "ledger", "owner"))
        refuse("an append onto it as a thread is refused",
               lambda: vault.append_sealed(p, dk, "thread", "owner", b"x"))


def test_key_file_iterations():
    # the iteration count is the key file's word: a tampered one is a
    # refusal, never a traceback (abc) or a CPU pinned for an hour
    with tempfile.TemporaryDirectory() as d:
        dk = vault.new_key()
        parts = vault.wrap_key(dk, "tok-1", "alice").split()
        p = os.path.join(d, "key")
        for bad in ("abc", "0", "-5", "99999999999", "1e6", ""):
            line = parts[:2] + ([bad] if bad else []) + parts[3:]
            with open(p, "w", encoding="utf-8") as f:
                f.write(" ".join(line) + "\n")
            refuse("iteration count %r refused" % bad, lambda: vault.unwrap_key(p, "tok-1", "alice"))
        line = parts[:2] + [str(vault.ITERS_MAX)] + parts[3:]   # inside the bound: tried, fails its tag
        with open(p, "w", encoding="utf-8") as f:
            f.write(" ".join(line) + "\n")
        refuse("a count inside the bound is tried and fails its tag", lambda: vault.unwrap_key(p, "tok-1", "alice"))


def test_append_expects_the_header():
    # an append onto a file that is there holds it to the caller's header
    # first: an empty or foreign file takes no record nobody will open
    with tempfile.TemporaryDirectory() as d:
        dk = vault.new_key()
        empty = os.path.join(d, "empty.sealed")
        open(empty, "w").close()
        refuse("append onto an empty file refused", lambda: vault.append_sealed(empty, dk, "thread", "a", b"m"))
        check("the empty file stays empty", os.path.getsize(empty), 0)
        plain = os.path.join(d, "plain")
        with open(plain, "w", encoding="utf-8") as f:
            f.write("not sealed\n")
        refuse("append onto a plaintext file refused", lambda: vault.append_sealed(plain, dk, "thread", "a", b"m"))
        check("the plaintext file is as it was", read_bytes(plain), b"not sealed\n")
        t = os.path.join(d, "t.sealed")
        vault.append_sealed(t, dk, "thread", "2000-01-01-000000", b"m1")
        before = read_bytes(t)
        refuse("append as another thread refused",
               lambda: vault.append_sealed(t, dk, "thread", "2001-01-01-000000", b"m2"))
        refuse("append as another kind refused",
               lambda: vault.append_sealed(t, dk, "ledger", "2000-01-01-000000", b"m2"))
        check("the thread is byte-for-byte as it was", read_bytes(t), before)
        vault.append_sealed(t, dk, "thread", "2000-01-01-000000", b"m2")
        check("the matching header still appends", vault.read_sealed(t, dk), [b"m1", b"m2"])


def test_stores_never_write_over():
    # the ledger and the memory, in the throwaway HOME: a file that does
    # not open (a flipped byte, a stale account-key) refuses every writer
    # and is left byte-for-byte as it was; a reader sees it as empty
    import base64
    from spark import ACCOUNT_KEY_FILE, ledger, memory, users
    token = users.add("alice")
    users.write_login("alice", token, users.unlock("alice", token))
    check("keep writes the ledger", ledger.keep(ledger.KIND_EDIT, "t.md", "the first note"), "the first note")
    lpath = ledger.path()
    good = read_bytes(lpath)
    bad = corrupt(lpath)

    def keep():
        ledger.keep(ledger.KIND_EDIT, "t.md", "another note")
    refuse("a corrupted ledger refuses keep", keep, ledger.Refused)
    refuse("a corrupted ledger refuses clear", ledger.clear, ledger.Refused)
    refuse("a corrupted ledger refuses drill_grade",
           lambda: ledger.drill_grade("t.md", "q", "a", True), ledger.Refused)
    check("the corrupted ledger is byte-for-byte as it was", read_bytes(lpath), bad)
    check("a corrupted ledger reads as empty", ledger.entries("t.md"), [])
    try:
        keep()
    except ledger.Refused as e:
        check("the refusal names the remedy", "does not open -- spark user login again" in e.hint, True)
    with open(lpath, "wb") as f:
        f.write(good)
    users.cache_key("alice", token, os.urandom(32))
    refuse("a stale account-key refuses keep", keep, ledger.Refused)
    check("the ledger under a stale key is byte-for-byte as it was", read_bytes(lpath), good)
    users.write_login("alice", token, users.unlock("alice", token))
    check("the right key writes again", ledger.keep(ledger.KIND_EDIT, "t.md", "another note"), "another note")
    check("both notes are there", [e["note"] for e in ledger.entries("t.md")], ["the first note", "another note"])

    check("remember writes the memory", memory.remember("the sky is blue"), "the sky is blue")
    mpath = memory._store()[0]
    bad = corrupt(mpath)
    refuse("a corrupted memory refuses remember", lambda: memory.remember("another fact"), memory.Refused)
    refuse("a corrupted memory refuses forget_n", lambda: memory.forget_n(1), memory.Refused)
    check("spark forget on a corrupted memory says so", memory.cmd_forget(["sky"]), 1)
    check("the corrupted memory is byte-for-byte as it was", read_bytes(mpath), bad)
    check("a corrupted memory reads as empty", memory._all_facts(), [])


def test_concurrent_writers():
    # the server is threaded: two threads of one process writing one path
    # once shared a pid-named temp, and the second one's O_EXCL raised. And
    # the memory's load-modify-save holds a lock, so writers at once lose
    # no fact under another's save
    import threading
    from spark import memory, users
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "key")
        errors = []

        def write(n):
            try:
                for i in range(20):
                    vault.write_private(path, ("writer %d pass %d\n" % (n, i)).encode())
            except Exception as e:  # noqa: BLE001
                errors.append(repr(e))
        ts = [threading.Thread(target=write, args=(n,)) for n in range(16)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        check("16 threads writing one path through write_private: none collides", errors, [])
        check("the file is one writer's whole bytes, 0600", (read_bytes(path).startswith(b"writer ")
                                                            and read_bytes(path).endswith(b"\n"),
                                                            os.stat(path).st_mode & 0o777), (True, 0o600))
        check("no temp is left beside it", sorted(os.listdir(d)), ["key"])
    token = users.add("carol")
    st = memory.store_of("carol", users.unlock("carol", token))
    errors = []

    def keep(n):
        try:
            memory.remember("fact number %d" % n, st)
        except Exception as e:  # noqa: BLE001
            errors.append(repr(e))
    ts = [threading.Thread(target=keep, args=(n,)) for n in range(12)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    check("12 threads remembering at once: no error", errors, [])
    check("12 threads remembering at once: every fact kept", sorted(memory._all_facts(st)),
          sorted("fact number %d" % n for n in range(12)))
    gone = []
    ts = [threading.Thread(target=lambda: gone.append(memory.forget_n(1, st))) for _ in range(5)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    check("5 threads forgetting fact 1 at once: 5 different facts gone, 7 left",
          (len(set(gone)), None in gone, len(memory._all_facts(st))), (5, False, 7))


def test_audit_store():
    # the trail in the throwaway HOME (alice logged in by the test before):
    # a record lands and reads back newest last, the reader's lines, a
    # trail that does not open is one signed line and exit 2, a foreign
    # file at its path takes no record and stays as it was, no login
    # keeps nothing and says so
    import contextlib
    import io
    from spark import ACCOUNT_FILE, audit, users
    apath = os.path.join(users.user_dir("alice"), "audit")
    check("a record is kept", audit.record("user add", name="bob"), "")
    check("a record from an address is kept", audit.record("do/run", "192.0.2.10", digest="0123456789ab", rc=0), "")
    recs = audit.records()
    check("two records, newest last", [(r["action"], r["ip"]) for r in recs], [("user add", "cli"), ("do/run", "192.0.2.10")])
    check("a record's keys", set(recs[1]), {"ts", "ip", "action", "digest", "rc"})
    check("the newest N", [r["action"] for r in audit.records(1)], ["do/run"])
    check("the trail is 0600", os.stat(apath).st_mode & 0o777, 0o600)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = audit.cmd_audit(["--porcelain"])
    lines = out.getvalue().splitlines()
    check("spark forge audit --porcelain: exit 0, a tab line a record",
          (rc, len(lines), lines[-1].split("\t")[1:]), (0, 2, ["192.0.2.10", "do/run", "digest=0123456789ab rc=0"]))
    good = read_bytes(apath)
    bad = corrupt(apath)
    refuse("a corrupted trail refuses to read", audit.records, audit.Refused)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = audit.cmd_audit([])
    check("spark serve --audit on a trail that does not open: one signed line, exit 2",
          (rc, out.getvalue().strip()), (2, "spark serve -- " + audit.NO_OPEN))
    check("the corrupted trail is byte-for-byte as it was", read_bytes(apath), bad)
    with open(apath, "wb") as f:
        f.write(b"not sealed\n")
    check("a foreign file at the trail's path takes no record", audit.record("user add", name="c"), audit.NO_OPEN)
    check("and is as it was", read_bytes(apath), b"not sealed\n")
    with open(apath, "wb") as f:
        f.write(good)
    check("the trail reads again", len(audit.records()), 2)
    os.rename(ACCOUNT_FILE, ACCOUNT_FILE + ".aside")
    try:
        check("no login: the record is not kept, and says so", audit.record("user add", name="d"), audit.NO_STORE)
        refuse("no login: the reader refuses", audit.records, audit.Refused)
    finally:
        os.rename(ACCOUNT_FILE + ".aside", ACCOUNT_FILE)
    check("the trail took nothing meanwhile", len(audit.records()), 2)


def test_chat_history_never_written_over():
    # the chat history (a whole-blob sealed file): a save onto one that
    # does not open is skipped with one line on stderr, the file kept
    import contextlib
    import io
    from spark import forge, users

    class _RL:
        def __init__(self, lines):
            self.lines = lines

        def get_current_history_length(self):
            return len(self.lines)

        def get_history_item(self, i):
            return self.lines[i - 1]
    dk = users.account_key()
    cpath = os.path.join(users.user_dir("alice"), "chat-history")
    forge._write_chat_history(_RL(["ls", "pwd"]))
    check("the chat history is sealed", vault.read_sealed(cpath, dk, "chathist", "alice"), [b"ls\npwd\n"])
    bad = corrupt(cpath)
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        forge._write_chat_history(_RL(["ls", "pwd", "cd"]))
    check("a chat history that does not open is kept as it is", read_bytes(cpath), bad)
    check("and one line on stderr says so", err.getvalue().strip(),
          "! this chat cannot be opened -- spark user login")


def test_remove_validates_the_name():
    # `spark user remove ../x`: refused before the store is touched, and
    # remove() itself never hands a path to rmtree
    from spark import STATE_DIR, users
    victim = os.path.join(STATE_DIR, "x")
    os.makedirs(victim, exist_ok=True)
    open(os.path.join(victim, "key"), "w").close()      # exists("../x") would say yes
    check("spark user remove ../x is refused, exit 2", users.cmd_remove(["../x"]), 2)
    check("the directory beside the store is untouched", os.path.isfile(os.path.join(victim, "key")), True)
    refuse("remove() refuses a path", lambda: users.remove("../x"), ValueError)
    refuse("remove() refuses an empty name", lambda: users.remove(""), ValueError)
    check("still untouched", os.path.isdir(victim), True)
    check("a valid name that is no user is exit 2", users.cmd_remove(["nobody"]), 2)


def test_a_bad_record_is_skipped():
    # one bad record in a sealed thread hid the WHOLE thread while new
    # turns went on landing in it. Now it is skipped and counted, the
    # records around it read, and stderr says so once; a record that
    # fails its tag is never text
    import contextlib
    import io
    import json
    from spark import config, forge, users
    token = users.add("gina")
    dk = users.unlock("gina", token)
    st = forge.store_for("gina", dk)
    cfg = config.load()
    tid = "2000-01-02-000000"
    st.open_thread(cfg, tid)
    for i in range(5):
        st.append(cfg, tid, "user" if i % 2 == 0 else "assistant", "message %d" % i)
    path = st._path(tid)
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines(True)
    rec = lines[3].rstrip("\n")                            # message 2, in the middle
    flipped = rec[:20] + ("A" if rec[20] != "A" else "B") + rec[21:]
    lines[3] = flipped + "\n"
    with open(path, "w", encoding="utf-8") as f:
        f.write("".join(lines))

    recs, skipped = vault.read_sealed_records(path, dk, "thread", tid)
    check("the records around a bad one still open", (len(recs), skipped), (4, 1))
    check("the bad one is not among them", any(b"message 2" in r for r in recs), False)
    refuse("read_sealed still refuses the file whole", lambda: vault.read_sealed(path, dk, "thread", tid))
    check("the tail skips it too", [json.loads(r)["text"] for r in vault.read_sealed_tail(path, dk, 10 ** 6)],
          ["message 0", "message 1", "message 3", "message 4"])
    refuse("a renamed file is still refused whole",
           lambda: vault.read_sealed_records(path, dk, "thread", "2000-01-02-000001"))

    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        got = [m["text"] for m in st.load(tid)]
        st.load(tid)                                       # read again: told once
    check("the thread reads, the bad record skipped", got, ["message 0", "message 1", "message 3", "message 4"])
    check("one line on stderr, once",
          err.getvalue(), "! 1 record in thread %s could not be read -- skipped\n" % tid)
    check("the line is ASCII", err.getvalue().isascii(), True)

    # a turn after the damage lands and reads, and a write torn short (no
    # line end) loses itself alone, never the record after it
    st.append(cfg, tid, "user", "message 5")
    with open(path, "a", encoding="utf-8") as f:
        f.write(vault.seal_line(dk, vault.header("thread", tid), b'{"role":"user","text":"torn"}')[:30])
    st.append(cfg, tid, "assistant", "message 6")
    with contextlib.redirect_stderr(io.StringIO()):
        got = [m["text"] for m in st.load(tid)]
    check("a turn after the damage and one after a torn write both read", got[-2:], ["message 5", "message 6"])
    check("two records are skipped now", vault.read_sealed_records(path, dk, "thread", tid)[1], 2)
    check("the thread is listed", [t["id"] for t in st.list_threads(5)], [tid])


class Crash(Exception):
    """The process dying at one step: nothing after it runs."""


def crash_at(when):
    """os.replace and os.remove, patched to die when `when(dst)` says so:
    the step before it is on disk, that one and every later one never
    happen. Returns the undo."""
    real_replace, real_remove = os.replace, os.remove

    def replace(src, dst, *a, **k):
        if when(str(dst)):
            raise Crash(dst)
        return real_replace(src, dst, *a, **k)

    def remove(p, *a, **k):
        if when(str(p)) and not os.path.basename(str(p)).count(".tmp."):
            raise Crash(p)
        return real_remove(p, *a, **k)
    os.replace, os.remove = replace, remove

    def undo():
        os.replace, os.remove = real_replace, real_remove
    return undo


def test_token_change_is_crash_safe():
    # a token change was two files, token.hash then key: a crash between
    # them left a verifier no wrap matched, and the account was locked out.
    # Now the key file carries both, one atomic replace, so a crash leaves
    # the old token in force or the new one, never neither
    from spark import ACCOUNT_FILE, ACCOUNT_KEY_FILE, forgeserve, users
    t0 = users.add("erin")
    d = users.user_dir("erin")
    dk = users.unlock("erin", t0)
    with open(os.path.join(d, "key"), encoding="utf-8") as f:
        lines = f.read().splitlines()
    check("the key file holds the wrap and the verifier", (len(lines), lines[1].split()[0]), (2, "verifier"))
    check("its verifier is the token's", users.verifier("erin"), vault.token_hash(t0))
    check("the token finds its user", users.find_by_token(t0), "erin")

    # a crash before the key file's replace: the old token is whole
    t1 = "t1-" + "x" * 40
    undo = crash_at(lambda p: p.endswith(os.sep + "key"))
    try:
        refuse("a crash at the commit", lambda: users.rewrap("erin", dk, t1), Crash)
    finally:
        undo()
    check("before the commit, the old token finds erin", users.find_by_token(t0), "erin")
    check("and opens her key", users.unlock("erin", t0), dk)
    check("the new one finds nobody", users.find_by_token(t1), "")
    check("no temp file is left", sorted(f for f in os.listdir(d) if ".tmp." in f), [])

    # a crash after the key file, before token.hash: the new token is whole
    undo = crash_at(lambda p: p.endswith(os.sep + "token.hash"))
    try:
        refuse("a crash after the commit", lambda: users.rewrap("erin", dk, t1), Crash)
    finally:
        undo()
    with open(os.path.join(d, "token.hash"), encoding="utf-8") as f:
        check("token.hash is the stale copy", f.read().strip(), vault.token_hash(t0))
    check("after the commit, the new token finds erin", users.find_by_token(t1), "erin")
    check("and opens her key", users.unlock("erin", t1), dk)
    check("the old token finds nobody", users.find_by_token(t0), "")
    check("a session of the old token is dead", forgeserve._hash_current("erin", vault.token_hash(t0)), False)
    check("one of the new token lives", forgeserve._hash_current("erin", vault.token_hash(t1)), True)

    # a store from before v1.77: the key file is the wrap alone, and
    # token.hash is the verifier
    vault.write_private(os.path.join(d, "key"), vault.wrap_key(dk, t0, "erin").encode())
    vault.write_private(os.path.join(d, "token.hash"), (vault.token_hash(t0) + "\n").encode())
    check("an older store's token.hash still answers", users.find_by_token(t0), "erin")
    check("and its key file still opens", users.unlock("erin", t0), dk)
    with open(os.path.join(d, "key"), "a", encoding="utf-8") as f:
        f.write("verifier not-a-hash\n")
    check("a verifier line out of shape falls back to token.hash", users.verifier("erin"), vault.token_hash(t0))
    t2 = users.rotate("erin", t0)
    check("a rotation writes the new shape", users.verifier("erin"), vault.token_hash(t2))
    check("and the rotated token opens", users.unlock("erin", t2), dk)

    # the login: the cached key never outlives the account it belongs to
    t3 = users.add("frank")
    ddk = users.unlock("frank", t3)
    users.write_login("erin", t2, dk)
    check("the cached key is erin's", users.account_key(), dk)
    undo = crash_at(lambda p: p == ACCOUNT_KEY_FILE)
    try:
        refuse("a crash before the cached key goes", lambda: users.write_login("frank", t3, ddk), Crash)
    finally:
        undo()
    check("then the login is erin's still, her key cached", (users.account()[0], users.account_key()),
          ("erin", dk))
    undo = crash_at(lambda p: p == ACCOUNT_FILE)
    try:
        refuse("a crash at the account's replace", lambda: users.write_login("frank", t3, ddk), Crash)
    finally:
        undo()
    check("then the login is erin's, and no key is cached", (users.account()[0], users.account_key()),
          ("erin", None))
    users.write_login("erin", t2, dk)
    undo = crash_at(lambda p: p == ACCOUNT_KEY_FILE and os.path.exists(ACCOUNT_FILE) and users.account()[0] == "frank")
    try:
        refuse("a crash after the account, before the key", lambda: users.write_login("frank", t3, ddk), Crash)
    finally:
        undo()
    check("then the login is frank's, and erin's key is not cached for him",
          (users.account()[0], users.account_key()), ("frank", None))
    from spark import forge
    st = forge.local_store()
    check("the store unwraps frank's key once with his token", (st.name, users.account_key()), ("frank", ddk))
    users.write_login("erin", t2, dk)


def test_login_interleavings():
    from unittest.mock import patch
    from spark import ACCOUNT_FILE, ACCOUNT_KEY_FILE, config, forge, ledger, memory, users
    ta, tb = users.add("iris"), users.add("june")
    ka, kb = users.unlock("iris", ta), users.unlock("june", tb)
    real_write = vault.write_private

    # Pause writer A after its account replace; B completes before A's
    # cache replace. No scheduler timing or sleeps decide this ordering.
    def interleave(path, data, **kw):
        real_write(path, data, **kw)
        if path == ACCOUNT_FILE:
            with patch.object(vault, "write_private", real_write):
                users.write_login("june", tb, kb)
    with patch.object(vault, "write_private", interleave):
        users.write_login("iris", ta, ka)
    st = forge.local_store()
    check("interleaved writers keep june's identity and key", (st.name, st.dk), ("june", kb))
    tid = "20260101-120000"
    st.append(config.load(), tid, "user", "a new record")
    path = os.path.join(users.user_dir("june"), "threads", tid + ".sealed")
    check("the interleaved record opens with june's key",
          len(vault.read_sealed(path, kb, "thread", tid)), 1)

    # A reader captures A, then a complete login switches to B before it
    # reads the cache. It may keep A's snapshot or refuse, never mix them.
    real_account = users.account
    for label, reader in (("forge", forge.local_store), ("memory", memory._store),
                          ("ledger", ledger._store)):
        users.write_login("iris", ta, ka)
        def switch():
            snapshot = real_account()
            users.write_login("june", tb, kb)
            return snapshot
        with patch.object(users, "account", switch):
            result = reader()
        if label == "forge":
            coherent = isinstance(result, forge._NullStore) or (result.name, result.dk) == ("iris", ka)
        else:
            coherent = result is None or (result[2], result[1]) == ("iris", ka)
        check(label + " reader never pairs iris with june's key", coherent, True)
        check(label + " reader does not restore an earlier login", real_account(), ("june", tb))

    # A legacy cache has no identity. Recover through the token, even if
    # an older writer left another account's raw key in it.
    users.write_login("iris", ta, ka)
    vault.write_private(ACCOUNT_KEY_FILE, base64.b64encode(kb) + b"\n")
    st = forge.local_store()
    check("legacy cache is proven by the account token", (st.name, st.dk), ("iris", ka))
    memory.remember("a fact before migration")
    ledger.keep(ledger.KIND_EDIT, "note.md", "a note before migration")
    for cached in (ka, kb):
        vault.write_private(ACCOUNT_KEY_FILE, base64.b64encode(cached) + b"\n")
        check("legacy recovery keeps memory", memory._all_facts(), ["a fact before migration"])
        vault.write_private(ACCOUNT_KEY_FILE, base64.b64encode(cached) + b"\n")
        check("legacy recovery keeps ledger notes", [e["note"] for e in ledger.entries("note.md")],
              ["a note before migration"])

    # Recovery can finish after logout, but must not write the account
    # back. The captured store is still iris's, with iris's key.
    os.remove(ACCOUNT_KEY_FILE)
    real_unlock = users.unlock
    def logout_during_unlock(name, token):
        key = real_unlock(name, token)
        users.logout()
        return key
    with patch.object(users, "unlock", logout_during_unlock):
        st = forge.local_store()
    check("a reader completing after logout keeps its snapshot", (st.name, st.dk), ("iris", ka))
    check("cache recovery does not undo logout", users.account(), ("", ""))
    users.logout()
    vault.write_private(ACCOUNT_KEY_FILE, base64.b64encode(ka) + b"\n")
    check("a late cache write cannot revive a logout", users.account_key(), None)
    users.write_login("iris", ta, ka)
    new = users.rotate("iris", ta)
    check("rotation invalidates a cached old login", users.account_key(), None)
    check("an old token cannot recover the cache", isinstance(forge.local_store(), forge._NullStore), True)
    users.write_login("iris", new, ka)
    check("rotation preserves the data key", forge.local_store().dk, ka)


def test_fails_index_redacts():
    # the plain index the prompt hook reads: NAME=value where NAME smells
    # of a secret becomes NAME=...; PATH=/usr/bin stays
    from spark import ledger
    entries = [{"kind": "fail", "name": "env", "note": "env TOKEN=abc curl -s host", "shape": "a" * 16,
                "head": "env", "rc": "1"},
               {"kind": "fail", "name": "PATH=/usr/bin", "note": "PATH=/usr/bin make", "shape": "b" * 16,
                "head": "make", "rc": "2"}]
    ledger.write_fails_index(entries)
    with open(ledger.FAILS_INDEX, encoding="utf-8") as f:
        text = f.read()
    check("the fails index redacts TOKEN=abc", "env TOKEN=... curl -s host" in text and "abc" not in text, True)
    check("the fails index keeps PATH=/usr/bin", "PATH=/usr/bin make" in text, True)

    def red(s):
        return ledger.SECRET_RE.sub(r"\1=...", s)
    check("api key, password, --auth and a quoted value", red("export API_KEY=x PASSWORD='p q' --auth=t path=y"),
          "export API_KEY=... PASSWORD=... --auth=... path=y")
    check("a plain word survives", red("make target=all"), "make target=all")

    # the shapes every other text spark keeps or sends is held to: a
    # token given to a command as a word or in a header has no NAME= in
    # front, and the old NAME=... rule alone let both through to the
    # plain index
    gh = "ghp_" + "Q7" * 18                    # built here: the diff carries no token
    sk = "sk-" + "a1B2" * 6
    fix = "gh auth login --hostname github.com --with-token " + gh
    check("the old rule alone missed a GitHub token", red(fix), fix)
    entries = [{"kind": "fail", "name": "gh", "note": fix,
                "shape": "c" * 16, "head": "gh", "rc": "1"},
               {"kind": "fail", "name": "curl", "note": "curl -H 'Authorization: Bearer %s' host" % sk,
                "shape": "d" * 16, "head": "curl", "rc": "22"}]
    # the index drops a fix whose head word left PATH (ledger._retired):
    # a gh and a curl of the test's own, so the holding is proven on a
    # machine without them
    bindir = os.path.join(HOME, "fails-bin")
    os.makedirs(bindir, exist_ok=True)
    for tool in ("gh", "curl"):
        with open(os.path.join(bindir, tool), "w") as f:
            f.write("#!/bin/sh\n")
        os.chmod(os.path.join(bindir, tool), 0o755)
    path = os.environ.get("PATH", "")
    os.environ["PATH"] = bindir + os.pathsep + path
    try:
        ledger.write_fails_index(entries)
    finally:
        os.environ["PATH"] = path
    with open(ledger.FAILS_INDEX, encoding="utf-8") as f:
        text = f.read()
    check("the fails index holds a GitHub token back", gh not in text and "--with-token [held]\n" in text, True)
    check("the fails index holds an sk- key back", sk not in text and "Bearer [held]'" in text, True)
    check("a held fix stays one line", len(text.splitlines()), 2)
    check("the sealed ledger's note is untouched", entries[0]["note"], fix)


def test_claim_never_seals_over():
    # `spark user claim` once removed any sealed thread whose id a pre-v1.4
    # plaintext thread shared, as if a claim had crashed there. Now only a
    # sealed thread whose messages start the plaintext ones is sealed over;
    # any other stays as it is, the plaintext beside it, said in one line
    import contextlib
    import io
    import json
    from spark import THREADS_DIR, config, forge, users
    from spark import text as textmod
    token = users.add("hana")
    dk = users.unlock("hana", token)
    st = forge.store_for("hana", dk)
    cfg = config.load()
    os.makedirs(THREADS_DIR, exist_ok=True)

    def legacy(tid, texts):
        msgs = [{"ts": "2000-01-01 00:00:0%d" % i, "role": "user" if i % 2 == 0 else "assistant", "text": t}
                for i, t in enumerate(texts)]
        with open(os.path.join(THREADS_DIR, tid + ".jsonl"), "w", encoding="utf-8") as f:
            f.write("".join(json.dumps(m) + "\n" for m in msgs))
        return msgs

    # a claim that died after one message: its sealed part is a start
    crashed = "2000-01-03-000000"
    msgs = legacy(crashed, ["first", "second", "third"])
    st._dir()
    vault.append_sealed(st._path(crashed), dk, "thread", crashed,
                        json.dumps(textmod.clean(msgs[0]), ensure_ascii=False).encode("utf-8"))
    # the user's own thread that happens to share an id
    own = "2000-01-04-000000"
    legacy(own, ["older words", "older reply"])
    st.open_thread(cfg, own)
    st.append(cfg, own, "user", "my own words")
    st.append(cfg, own, "assistant", "my own reply")

    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        moved = forge.claim_legacy("hana", dk)
    check("the crashed claim's thread moved, the user's own did not", moved, 1)
    check("the crashed one is sealed whole", [m["text"] for m in st.load(crashed)], ["first", "second", "third"])
    check("its plaintext is gone", os.path.exists(os.path.join(THREADS_DIR, crashed + ".jsonl")), False)
    check("the user's own sealed thread is untouched", [m["text"] for m in st.load(own)],
          ["my own words", "my own reply"])
    check("the plaintext of that id stays", os.path.exists(os.path.join(THREADS_DIR, own + ".jsonl")), True)
    check("one line says so", err.getvalue(),
          "! thread %s is already sealed with other messages -- its older copy is left as it is\n" % own)
    os.remove(os.path.join(THREADS_DIR, own + ".jsonl"))


def test_state_files_private():
    # the look file, the bar's cache and the brain cache were written with
    # the process umask, and the look file could make the state dir 0755
    # when it ran first. Each is vault.write_private now, after state_dir()
    import subprocess
    home = tempfile.mkdtemp(prefix="spark-umask-")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SPARK_", "XDG_", "SITE_"))}
    env.update({"HOME": home, "XDG_CONFIG_HOME": home + "/.config", "XDG_STATE_HOME": home + "/.local/state",
                "XDG_DATA_HOME": home + "/.local/share", "SPARK_NO_REFRESH": "1"})
    code = ("import os, sys; os.umask(0o022); sys.path.insert(0, sys.argv[1])\n"
            "from spark import STATE_DIR, bar, config, look, wire\n"
            "look.render()\n"
            "wire._write_cache('k', 'http://192.0.2.1:8080', 'm', False)\n"
            "bar.line(config.load())\n"
            "print(oct(os.stat(STATE_DIR).st_mode & 0o777))\n"
            "for n in ('look', 'brain', 'bar'):\n"
            "    print(n, oct(os.stat(os.path.join(STATE_DIR, n)).st_mode & 0o777))\n")
    try:
        p = subprocess.run([sys.executable, "-c", code, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib")],
                           capture_output=True, text=True, env=env, timeout=60)
        check("the writers run under umask 022", (p.returncode, p.stderr), (0, ""))
        check("the state dir the look file made is 0700, the files 0600", p.stdout.split("\n"),
              ["0o700", "look 0o600", "brain 0o600", "bar 0o600", ""])
    finally:
        shutil.rmtree(home, ignore_errors=True)


def test_private_writers():
    """vault.open_private, the one opener of a private file: a symlink
    where the file should be is refused and its target untouched (the
    sealed appender goes through it), and a file left 0644 comes back
    0600."""
    d = tempfile.mkdtemp(dir=HOME)
    target = os.path.join(d, "target")
    with open(target, "w") as f:
        f.write("keep\n")
    link = os.path.join(d, "link")
    os.symlink(target, link)
    refuse("open_private refuses a symlink in the file's place",
           lambda: vault.open_private(link, os.O_WRONLY | os.O_CREAT | os.O_APPEND), OSError)
    check("the link's target is untouched", read_bytes(target), b"keep\n")
    wide = os.path.join(d, "wide")
    with open(wide, "w") as f:
        f.write("x")
    os.chmod(wide, 0o644)
    os.close(vault.open_private(wide, os.O_WRONLY | os.O_APPEND))
    check("a file left 0644 comes back 0600", oct(os.stat(wide).st_mode & 0o777), "0o600")
    fresh = os.path.join(d, "fresh")
    os.close(vault.open_private(fresh, os.O_WRONLY | os.O_CREAT))
    check("a file made here is 0600", oct(os.stat(fresh).st_mode & 0o777), "0o600")
    dk = vault.new_key()
    sealed = os.path.join(d, "one.sealed")
    vault.append_sealed(sealed, dk, "thread", "t1", b"one")
    before = read_bytes(sealed)
    link2 = os.path.join(d, "t1.sealed")
    os.symlink(sealed, link2)
    refuse("append_sealed refuses a symlink in the file's place",
           lambda: vault.append_sealed(link2, dk, "thread", "t1", b"two"), OSError)
    check("the linked sealed file took no record", read_bytes(sealed), before)


def test_bounded_context():
    """Synthetic files and sealed turns: cap work before decoding or parsing."""
    import contextlib
    import io
    import json
    import subprocess
    from unittest import mock
    from spark import bounded, forge

    reads = []
    real_regular = bounded.regular

    class Meter:
        def __init__(self, f):
            self.f = f

        def __getattr__(self, key):
            return getattr(self.f, key)

        def read(self, n=-1):
            assert n >= 0, "context read must have a byte limit"
            out = self.f.read(n)
            reads.append(len(out))
            return out

        def readline(self, n=-1):
            assert n >= 0, "context line read must have a byte limit"
            out = self.f.readline(n)
            reads.append(len(out))
            return out

    @contextlib.contextmanager
    def measured(path, **kw):
        with real_regular(path, **kw) as f:
            yield Meter(f)

    with tempfile.TemporaryDirectory(dir=HOME) as d, mock.patch.object(bounded, "regular", measured):
        path = os.path.join(d, "source.txt")
        for size in (40000, 64000, 64001, 4_000_000):
            for unit in (b"a", "\U0001f680".encode(), b"a\xff\xf0\x9f"):
                data = (unit * (size // len(unit) + 1))[:size]
                with open(path, "wb") as f:
                    f.write(data)
                reads.clear()
                got = forge.read_file(path)
                text = data.decode("utf-8", errors="replace")
                expected = forge.clip(text) if size <= 64000 else text[:4000] + "\n[... middle cut ...]\n" + text[-12000:]
                check("bounded file preserves Unicode edges (%d bytes)" % size, got == expected, True)
                check("file read stays within 64003 bytes", sum(reads) <= 64003, True)
        with open(path, "wb") as f:
            f.write(b"binary\0source")
        refuse("binary reference refused", lambda: forge.read_file(path), forge.RefError)
        refuse("directory reference refused", lambda: forge.read_file(d), forge.RefError)
        # Truncation between stat and read remains finite; atomic replacement
        # after open keeps the descriptor on the original complete file.
        with open(path, "wb") as f:
            f.write(b"a" * 100000)
        with real_regular(path) as opened:
            os.replace(path, path + ".old")
            with open(path, "wb") as f:
                f.write(b"replacement")
            check("opened inode survives atomic replacement", opened.read(3), b"aaa")
            os.truncate(path + ".old", 0)
            check("truncated descriptor ends", list(bounded.newest_lines(opened)), [])

        dk, tid = vault.new_key(), "context-test"
        st = forge.Store(d, dk)
        sealed = st._path(tid)
        hdr = vault.header("thread", tid)

        def rec(role, text, **extra):
            return vault.seal_line(dk, hdr, json.dumps(dict(role=role, text=text, **extra), ensure_ascii=False).encode()).encode() + b"\n"

        crlf = hdr.encode() + b"\n" + rec("user", "windows") + rec("assistant", "ok")
        with open(sealed, "wb") as f:
            f.write(crlf.replace(b"\n", b"\r\n"))
        check("CRLF keeps canonical authenticated header", [m["content"] for m in st.history(tid)], ["windows", "ok"])

        # A chat /read's file (`source`) rides its turn while it fits. Over
        # the budget the oldest files go first, their words and answers
        # kept; whole pairs go only after: two /reads both still answer
        # "compare the two", and a /read outlives later chat as it did
        # before files rode at all.
        reads2 = [("user", "/read @a.txt what is the fee", {"source": "File a.txt:\n" + "a" * 15990}),
                  ("assistant", '"The fee is $300."', {}),
                  ("user", "/read @b.txt what is the fee", {"source": "File b.txt:\n" + "b" * 15990}),
                  ("assistant", '"The fee is $450."', {})]
        chat2 = reads2[:2] + [("user", "x" * 2500, {}), ("assistant", "y" * 2500, {})]
        small = [("user", "/read @c.txt when", {"source": "File c.txt:\nIt opens at nine."}), ("assistant", "at nine", {})]
        for name, rows, want in (
                ("two /reads: the older file goes, both turns stay", reads2,
                 ["/read @a.txt what is the fee", '"The fee is $300."',
                  "/read @b.txt what is the fee\n\nFile b.txt:\n" + "b" * 15990, '"The fee is $450."']),
                ("a /read then chat: its file goes, the turn stays", chat2,
                 ["/read @a.txt what is the fee", '"The fee is $300."', "x" * 2500, "y" * 2500]),
                ("a /read within the budget keeps its file", small,
                 ["/read @c.txt when\n\nFile c.txt:\nIt opens at nine.", "at nine"])):
            with open(sealed, "wb") as f:
                f.write(hdr.encode() + b"\n" + b"".join(rec(r, x, **e) for r, x, e in rows))
            check("history: " + name, [m["content"] for m in st.history(tid)], want)
            said = [dict(role=r, text=x, **e) for r, x, e in rows]
            check("said_history: " + name, [m["content"] for m in forge.said_history(said)], want)

        pair = rec("user", "\U0001f680" * 5000, text_sha="fixture") + rec("assistant", "reply" * 1000)
        with open(sealed, "wb") as f:
            f.write(hdr.encode() + b"\n" + pair * 100)
        reads.clear()
        calls = []
        real_open = vault.open_line

        def counted(*args):
            calls.append(1)
            return real_open(*args)

        with mock.patch.object(vault, "open_line", counted):
            got = st.history(tid)
        check("history preserves newest complete pairs", [m["role"] for m in got], ["user", "assistant"] * 2)
        check("history decrypts only the needed boundary", len(calls), 6)
        check("history read bounded including header", sum(reads) <= bounded.HISTORY_BYTES, True)
        reads.clear()
        with mock.patch.object(forge, "local_store", lambda: st):
            check("same_text stops at first user", forge.same_text(tid, "fixture"), True)
            check("first-message comparison reads only its prefix", sum(reads) < 40000, True)
            check("an equal legacy text is no permission to project it", forge.same_text(tid, "fixture", "here"), False)

        # A giant malformed line cannot force allocation/decryption past the
        # window. Its following orphan assistant is left out with it.
        with open(sealed, "wb") as f:
            f.write(hdr.encode() + b"\n" + b"x" * 2_000_000 + b"\n" + rec("assistant", "orphan") + rec("user", "new") + rec("assistant", "answer"))
        reads.clear()
        check("giant first record still marks a written thread", st.last_thread(), tid)
        check("written check stops at first nonblank chunk", sum(reads) < bounded.BLOCK + bounded.HEADER_BYTES, True)
        reads.clear()
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            got = st.history(tid)
        check("cut prefix cannot expose orphan answer", [m["content"] for m in got], ["new", "answer"])
        check("cut prefix is reported without source", err.getvalue(), "! older thread context omitted -- input limit reached\n")
        check("giant line read bounded", sum(reads) <= bounded.HISTORY_BYTES, True)
        with open(sealed, "wb") as f:
            f.write(hdr.encode() + b"\n" + rec("user", "before") + b"broken\n")
            for payload in (b"\xff", b"null", b"[" * 2000 + b"]" * 2000):
                f.write(vault.seal_line(dk, hdr, payload).encode() + b"\n")
            f.write(rec("assistant", "after").rstrip(b"\n"))
        with contextlib.redirect_stderr(io.StringIO()):
            got = st.history(tid)
        check("bad records skipped; authenticated final line retained", [m["content"] for m in got], ["before", "after"])
        # A valid base64 record with a changed ciphertext fails its tag.
        # A following append isolates a torn line and keeps the next turn.
        intact = rec("assistant", "damaged")
        flipped = intact[:20] + (b"A" if intact[20:21] != b"A" else b"B") + intact[21:]
        with open(sealed, "wb") as f:
            f.write(hdr.encode() + b"\n" + rec("user", "before") + flipped + intact[:30])
        vault.append_sealed(sealed, dk, "thread", tid, b'{"role":"assistant","text":"recovered"}')
        with contextlib.redirect_stderr(io.StringIO()):
            got = st.history(tid)
        check("bounded reader skips tag failure and torn append", [m["content"] for m in got], ["before", "recovered"])
        # Empty content cannot keep selection running past its byte budget.
        empty_pair = rec("user", "") + rec("assistant", "")
        with open(sealed, "wb") as f:
            f.write(hdr.encode() + b"\n" + empty_pair * (2_000_000 // len(empty_pair)))
        reads.clear()
        with contextlib.redirect_stderr(io.StringIO()):
            got = st.history(tid)
        check("empty messages still obey input budget", sum(reads) <= bounded.HISTORY_BYTES, True)
        check("empty history tail starts with a user", got[0]["role"] if got else None, "user")
        with open(sealed, "wb") as f:
            f.write(hdr.encode() + b"\n" + b" \n" * 1_000_000 + rec("user", "new"))
        reads.clear()
        with contextlib.redirect_stderr(io.StringIO()):
            got = st.history(tid)
        check("whitespace scanning obeys input budget", sum(reads) <= bounded.HISTORY_BYTES, True)
        check("whitespace leaves newest user intact", [m["content"] for m in got], ["new"])
        refuse("wrong bounded AAD refused", lambda: list(vault.newest_sealed_records(sealed, dk, "thread", "other")))
        with open(sealed, "wb") as f:
            f.write(b"x" * 100000)
        reads.clear()
        with contextlib.redirect_stderr(io.StringIO()):
            check("oversized header refused", st.history(tid), [])
        check("header allocation bounded", sum(reads), bounded.HEADER_BYTES)

        # A process deadline proves opening a FIFO never waits for a writer.
        fifo = os.path.join(d, "pipe")
        os.mkfifo(fifo)
        code = "from spark import forge; import sys\ntry: forge.read_file(sys.argv[1])\nexcept forge.RefError: sys.exit(0)\nsys.exit(1)"
        env = dict(os.environ, PYTHONPATH=os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "lib")))
        result = subprocess.run([sys.executable, "-c", code, fifo], env=env, timeout=3, capture_output=True)
        check("FIFO refuses promptly", result.returncode, 0)
        os.symlink(fifo, fifo + "-link")
        refuse("FIFO symlink refused on opened inode", lambda: forge.read_file(fifo + "-link"), forge.RefError)
        refuse("device refused", lambda: forge.read_file(os.devnull), forge.RefError)


# the bare writers lib/spark may keep: "file: function -- why". Every
# other os.open with O_CREAT and every open(path, "w"|"a") is a private
# file and goes through vault.open_private; a new bare writer, or an
# entry here that matches nothing, fails the suite.
BARE_WRITERS = (
    "chaos.py: * -- the drills write scratch homes of their own",
    "do.py: _stdout_gone -- /dev/null, a device: where stdout goes once its reader is gone",
    "check.py: make_fixture -- fixtures in a scratch home",
    "check.py: _stub -- a stub program for the fixtures",
    "check.py: knowledge_fixture -- a fixture",
    "check.py: selftest -- the self test's scratch files",
    "handback.py: palette -- /dev/tty, a device",
    "text.py: hint_row -- /dev/tty, a device",
    "sandbox.py: _probe_linux -- the probe's scratch files",
    "sandbox.py: _probe_mac -- the probe's scratch files",
    "sandbox.py: _stage -- the run's copy keeps the project's modes; O_EXCL and O_NOFOLLOW under the root",
    "uninstall.py: strip_rc_line -- the user's own rc file, in place when its directory refuses a temp file",
    "voice.py: _write -- the engine's files keep the archive's modes; O_EXCL and O_NOFOLLOW",
    "voice.py: _stubbed -- the test's own file",
    "wire.py: _record -- SPARK_RECORD, a test seam: O_NOFOLLOW, and a hard link or another's file is refused before its mode is touched",
)


def bare_writers(root):
    """(file, function, line, what) for every os.open with O_CREAT and
    every open() with a writing mode under root, by the source."""
    import ast
    found = []
    for name in sorted(os.listdir(root)):
        if not name.endswith(".py"):
            continue
        path = os.path.join(root, name)
        with open(path, encoding="utf-8") as f:
            tree = ast.parse(f.read(), path)

        def walk(node, func):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                func = node.name
            if isinstance(node, ast.Call):
                fn = node.func
                if (isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name)
                        and fn.value.id == "os" and fn.attr == "open" and len(node.args) > 1):
                    flags = {n.attr for n in ast.walk(node.args[1]) if isinstance(n, ast.Attribute)}
                    if "O_CREAT" in flags:
                        found.append((name, func, node.lineno, "os.open O_CREAT"))
                elif isinstance(fn, ast.Name) and fn.id == "open":
                    mode = None
                    for kw in node.keywords:
                        if kw.arg == "mode" and isinstance(kw.value, ast.Constant):
                            mode = kw.value.value
                    if mode is None and len(node.args) > 1 and isinstance(node.args[1], ast.Constant):
                        mode = node.args[1].value
                    if isinstance(mode, str) and any(c in mode for c in "wax+"):
                        found.append((name, func, node.lineno, "open %r" % mode))
            for child in ast.iter_child_nodes(node):
                walk(child, func)
        walk(tree, "<module>")
    return found


def test_private_writers_source():
    """Every writer of a private file in lib/spark goes through
    vault.open_private: the source holds no other os.open with O_CREAT
    and no open(path, "w"|"a"), apart from BARE_WRITERS, each with its
    reason; and every reason names a writer that is still there."""
    root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib", "spark")
    allowed = []
    for line in BARE_WRITERS:
        head = line.split(" -- ")[0]
        f, func = head.split(": ")
        allowed.append((f, func))
    found = bare_writers(root)
    check("the scan sees the sweep's size", len(found) > 40, True)
    stray = [h for h in found if (h[0], h[1]) not in allowed and (h[0], "*") not in allowed]
    check("no bare writer outside BARE_WRITERS%s" % ("" if not stray else
          " (found %s)" % ", ".join("%s:%d %s" % (h[0], h[2], h[1]) for h in stray)), not stray, True)
    seen = {(h[0], h[1]) for h in found} | {(h[0], "*") for h in found}
    stale = [a for a in allowed if a not in seen]
    check("every BARE_WRITERS entry names a writer still there%s" % ("" if not stale else
          " (stale %s)" % ", ".join("%s: %s" % a for a in stale)), not stale, True)
    check("vault.open_private is the one opener in vault.py",
          not [h for h in found if h[0] == "vault.py"], True)


def test_module_writers_refuse_links():
    """The sweep, by behavior: a symlink where a module's private file
    should be is refused and its target untouched, in three families
    (the engine's state, the verify cache, the soul)."""
    from spark import engine, soul, verify
    d = tempfile.mkdtemp(dir=HOME)
    target = os.path.join(d, "target")
    with open(target, "w") as f:
        f.write("keep\n")
    for name, path, call in (
            ("engine.write_pid", os.path.join(d, "pid"), lambda p: engine.write_pid(p, 1)),
            ("engine.write_serve_url", engine.SERVE_URL_FILE, lambda p: engine.write_serve_url("http://127.0.0.1:9")),
            ("verify cache", verify.VERIFY_JSON, lambda p: verify._save_cache({"a": 1})),
            ("soul.write", soul.SOUL_FILE, lambda p: soul.write(None, "a soul"))):
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        if os.path.lexists(path):
            os.remove(path)
        os.symlink(target, path)
        refuse("%s refuses a symlink in the file's place" % name, lambda: call(path), OSError)
        with open(target) as f:
            check("%s left the target untouched" % name, f.read(), "keep\n")
        os.remove(path)
    # and the same writer, with the link gone, writes a 0600 file
    engine.write_pid(os.path.join(d, "pid"), 2)
    check("engine.write_pid writes 0600", os.stat(os.path.join(d, "pid")).st_mode & 0o777, 0o600)
    with open(os.path.join(d, "pid")) as f:
        check("engine.write_pid wrote the pid", f.read(), "2\n")



def main():
    test_block_2_3_2()
    test_stream_2_4_2()
    test_poly1305_2_5_2()
    test_one_time_key_2_6_2()
    test_aead_2_8_2()
    test_round_trips()
    test_refusals()
    test_vault()
    test_audit_kind()
    test_key_file_iterations()
    test_append_expects_the_header()
    test_stores_never_write_over()
    test_concurrent_writers()
    test_audit_store()
    test_chat_history_never_written_over()
    test_remove_validates_the_name()
    test_a_bad_record_is_skipped()
    test_token_change_is_crash_safe()
    test_login_interleavings()
    test_claim_never_seals_over()
    test_state_files_private()
    test_private_writers()
    test_private_writers_source()
    test_module_writers_refuse_links()
    test_fails_index_redacts()
    test_bounded_context()
    test_throughput_floor()
    if FAILED:
        print("%d failed" % FAILED)
        return 1
    print("all ok")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    finally:
        shutil.rmtree(HOME, ignore_errors=True)
