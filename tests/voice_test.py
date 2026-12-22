#!/usr/bin/env python3
"""The voice's core (lib/spark/voice.py) against stubs: no download, no
engine, no sound.

The runtime is a stub: small scripts named like sherpa-onnx's tools in
a throwaway voice dir (SPARK_VOICE_DIR). The engine is a fake in
Python (tests' spark_fake_engine: voice.load_engine replaced here and,
through a sitecustomize on PYTHONPATH, in a child that speaks): it
makes a known tone and keeps what it was asked. The speaking tool is a
stub that records any start: it must never be started, since a text on
a command line is readable by any local user (v1.75), and no process
spark starts carries a spoken text on its argv. The listening one saves
a segment and says so the way the real one does; the ears print
sherpa's JSON line. The player
and `defaults` are stubs on PATH. Covered: voice.env's pins; fetch()
refusing a size or sha256 mismatch and a tarball with `..`, an absolute
path or a link pointing out, and installing a good one (its top
directory stripped, its sha file last); speak() in both modes and both
languages, mode on the recipe's speaker with no effect over it;
mint() per (temper, seed, n); the recipe file round trip, 0600, and
an older spark's file read as its two speakers; the SBOM
and uninstall naming the voice; play(),
stop(); listen() and its private directory; spoken_command(); lang_of();
screen_reader(); say_aloud() never raising; the `spark voice` verb under
SPARK_NO_APPLY; the check row's na, ok and warn; awaken's offer (keep,
again, none, and none under SPARK_NO_APPLY). Then the surfaces' half:
the SPARK_VOICE_STUB seam (what would be spoken, appended to a file; a
heard question from SPARK_VOICE_STUB_HEARD, no microphone), heard_line()
taking every control character out, what clear mode says for contract
4's lines and for a spark do step or block, plain() over Markdown, the
Reader's order, cut and hush, aloud_later() from a detached process, and
`spark voice listen [--buffer]` and `spark voice stop`. v1.71: the
splitter a streamed reply is spoken through (numbers, abbreviations,
fences, list items, the long-run cut, the first sentence at its
first pause or its sixth word, any chunking the same), the lead-in, and the Reader's two
stages timed against a slow engine: per clip (macOS) against a player
that records what it got and when, and as one stream (Linux) against a
stub that keeps every byte it was given at a sound card's pace -- one
process a burst, the lead-in once, silence between, closed when idle,
killed by a cut. v1.70's int8 mouth fetched again and removed; spark
update's voice step; an engine that does not load: silent, one line. On this Mac
only, never in CI, the engine against the real runtime when a voice is
here (SPARK_VOICE_REAL_DIR, else ~/.local/share/spark/voice): the
structs, one load, two sentences, the language per call, the timings.
"""
import array
import contextlib
import hashlib
import io
import json
import math
import os
import shutil
import stat
import subprocess
import struct
import sys
import tarfile
import tempfile
import threading
import time
import wave
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPARK = os.path.join(REPO, "bin", "spark")
ROOT = tempfile.mkdtemp(prefix="spark-voice-test-")
HOME = os.path.join(ROOT, "home")
STUBS = os.path.join(ROOT, "stubs")
VDIR = os.path.join(ROOT, "voice")
LOG = os.path.join(ROOT, "log")
for d in (HOME, STUBS, LOG):
    os.makedirs(d)

# the real runtime, for the engine's own test (this Mac, never CI)
REAL_VOICE = os.environ.get("SPARK_VOICE_REAL_DIR") or os.path.join(os.path.expanduser("~"), ".local", "share",
                                                                     "spark", "voice")
IN_CI = bool(os.environ.get("CI"))
for k in [k for k in os.environ if k.startswith(("SPARK_", "XDG_", "SITE_"))]:
    del os.environ[k]
# Fake TTY assertions require a terminal that can draw. The caller's
# TERM=dumb/NO_COLOR describes its own output, not this fixture's TTY.
os.environ.pop("NO_COLOR", None)
os.environ.update({"HOME": HOME, "XDG_CONFIG_HOME": HOME + "/.config", "XDG_STATE_HOME": HOME + "/.local/state",
                   "XDG_DATA_HOME": HOME + "/.local/share", "SPARK_VOICE_DIR": VDIR,
                   "SPARK_PROC_DIR": os.path.join(ROOT, "proc"), "SPARK_SYS_MODULE": os.path.join(ROOT, "module"),
                   "PATH": STUBS + os.pathsep + os.environ.get("PATH", ""), "STUB_LOG": LOG,
                   "SPARK_NO_REFRESH": "1", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "TERM": "xterm-256color"})
os.makedirs(os.environ["SPARK_PROC_DIR"])
os.makedirs(os.environ["SPARK_SYS_MODULE"])
sys.path.insert(0, os.path.join(REPO, "lib"))
from spark import IS_MAC, config, voice  # noqa: E402

FAILED = 0


def check(name, cond, detail=""):
    global FAILED
    if not cond:
        FAILED += 1
        print("FAIL %s\n  %s" % (name, str(detail)[:600]))
    else:
        print("ok   %s" % name)


def stub(name, body, where=STUBS):
    path = os.path.join(where, name)
    with open(path, "w") as f:
        f.write(body)
    os.chmod(path, 0o755)
    return path


def tone(path, seconds=0.25, rate=24000):
    """A fixed input: a rising tone, 16-bit mono."""
    n = int(seconds * rate)
    a = array.array("h", (int(12000 * math.sin(2 * math.pi * (220 + 400 * i / n) * i / rate)) for i in range(n)))
    if sys.byteorder == "big":
        a.byteswap()
    w = wave.open(path, "wb")
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(rate)
    w.writeframes(a.tobytes())
    w.close()
    return path


TONE = tone(os.path.join(ROOT, "tone.wav"))
PY = sys.executable

# the stub runtime: the tools sherpa-onnx ships, by name
TTS = '''#!%s
import json, os, sys
with open(os.path.join(os.environ["STUB_LOG"], "tool.jsonl"), "a") as f:
    f.write(json.dumps({"argv": sys.argv[1:]}) + "\\n")
sys.exit(1)
''' % PY
TOOL_LOG = os.path.join(LOG, "tool.jsonl")


def tool_calls():
    """Every start of the speaking tool: none is ever expected."""
    try:
        with open(TOOL_LOG) as f:
            return [json.loads(l) for l in f if l.strip()]
    except OSError:
        return []


# the engine: a fake in Python, kept in a module of its own so a child
# that speaks (spark awaken, a Reader at exit) loads it too, through a
# sitecustomize on PYTHONPATH. It makes the fixed tone (or, with
# STUB_IDENT, STUB_CLIP seconds of one value from its text), sleeps
# STUB_TTS first, and logs each call: engine.json the last, tts.jsonl
# every one with when it ran. STUB_NO_ENGINE: none loads.
CLIP_S = 0.2
FAKE = os.path.join(ROOT, "fake")
os.makedirs(FAKE)
FAKE_SRC = '''import array, json, os, sys, time, wave
TONE, CLIP_S = %r, %r
SPOKEN = []


def _tone():
    with wave.open(TONE) as w:
        data = w.readframes(w.getnframes())
    a = array.array("h")
    a.frombytes(data)
    if sys.byteorder == "big":
        a.byteswap()
    return array.array("f", (v / 32767.0 for v in a))


class Engine:
    per_call = True

    def __init__(self):
        self.loads, self.handles = 1, {}

    def load(self, lang="en-us"):
        return 24000

    def say(self, text, sid, speed=1.0, lang="en-us"):
        t0 = time.time()
        time.sleep(float(os.environ.get("STUB_TTS", "0")))
        SPOKEN.append(text)
        if os.environ.get("STUB_IDENT"):
            n = int(24000 * float(os.environ.get("STUB_CLIP", CLIP_S)))
            x = array.array("f", [(1000 + sum(text.encode()) %% 20000) / 32767.0] * n)
        else:
            x = _tone()
        rec = {"text": text, "sid": sid, "speed": round(speed, 3), "lang": lang}
        log = os.environ["STUB_LOG"]
        with open(os.path.join(log, "engine.json"), "w") as f:
            json.dump(rec, f)
        with open(os.path.join(log, "tts.jsonl"), "a") as f:
            f.write(json.dumps(dict(rec, t0=t0, t1=time.time())) + "\\n")
        return x, 24000

    def close(self):
        pass


def load_engine():
    return None if os.environ.get("STUB_NO_ENGINE") else Engine()


def install():
    from spark import voice
    voice.load_engine = load_engine
    del voice._ENGINE[:]
''' % (TONE, CLIP_S)
with open(os.path.join(FAKE, "spark_fake_engine.py"), "w") as f:
    f.write(FAKE_SRC)
with open(os.path.join(FAKE, "sitecustomize.py"), "w") as f:
    f.write("import sys\nsys.path.insert(0, %r)\nimport spark_fake_engine\nspark_fake_engine.install()\n"
            % os.path.join(REPO, "lib"))
FAKE_ENV = {"PYTHONPATH": FAKE}
sys.path.insert(0, FAKE)
import spark_fake_engine as fake  # noqa: E402
REAL_LOAD = voice.load_engine
fake.install()


def engine_said():
    with open(os.path.join(LOG, "engine.json")) as f:
        return json.load(f)


# every process started in this one, its argv kept: no spoken text may
# ride any of them (subprocess.run starts through Popen too)
ARGVS = []
_Popen = subprocess.Popen


class RecordedPopen(_Popen):
    def __init__(self, args, *a, **kw):
        ARGVS.append([args] if isinstance(args, (str, bytes)) else [str(x) for x in args])
        _Popen.__init__(self, args, *a, **kw)


subprocess.Popen = RecordedPopen
VAD = '''#!%s
import os, shutil, sys, time
with open(os.path.join(os.environ["STUB_LOG"], "vad.json"), "w") as f:
    f.write(repr((sys.argv[1:], os.getcwd(), oct(os.umask(0o077)))))
if os.environ.get("STUB_SILENT"):
    sys.stderr.write("Started. Please speak\\n"); sys.stderr.flush(); time.sleep(30); sys.exit(0)
shutil.copyfile(%r, "seg-0-1.000s.wav")
sys.stderr.write("Started. Please speak\\nDuration: 1.000 seconds\\nSaved to seg-0-1.000s.wav\\n----------\\n")
sys.stderr.flush()
time.sleep(30)
''' % (PY, TONE)
ASR = '''#!%s
import json, os, stat, sys
wav = sys.argv[-1]
mode = oct(os.stat(wav).st_mode & 0o777)
with open(os.path.join(os.environ["STUB_LOG"], "asr.json"), "w") as f:
    json.dump({"argv": sys.argv[1:], "mode": mode}, f)
print(json.dumps({"lang": "pt", "emotion": "", "text": " Bom dia,  spark ", "tokens": []}))
''' % PY


def stub_engine(pins=None):
    """A voice dir that holds every part, each with the given pins' sha
    file (voice.env's by default), and the stub tools."""
    shutil.rmtree(VDIR, ignore_errors=True)
    os.makedirs(os.path.join(VDIR, "runtime", "bin"))
    os.makedirs(os.path.join(VDIR, "runtime", "lib"))
    for d in ("mouth", "ears", "vad"):
        os.makedirs(os.path.join(VDIR, d))
    with open(os.path.join(VDIR, "vad", "silero_vad.onnx"), "w") as f:
        f.write("stub\n")
    stub("sherpa-onnx-offline-tts", TTS, os.path.join(VDIR, "runtime", "bin"))
    stub("sherpa-onnx-offline", ASR, os.path.join(VDIR, "runtime", "bin"))
    for name in ("sherpa-onnx-vad-microphone", "sherpa-onnx-vad-alsa"):
        stub(name, VAD, os.path.join(VDIR, "runtime", "bin"))
    for part in voice.parts(pins):
        with open(os.path.join(VDIR, part["name"] + ".sha"), "w") as f:
            f.write(part["sha"] + "\n")


class Cfg:
    name = "fixture"

    def __init__(self, **kv):
        self.kv = kv

    def get(self, key, default=""):
        return self.kv.get(key, default)


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


# ------------------------------------------------------------- 1. the pins
pins = voice.pins()
ps = voice.parts(pins)
check("voice.env: four parts, each a URL, a size and a sha256",
      [p["name"] for p in ps] == ["runtime", "mouth", "ears", "vad"]
      and all(p["url"].startswith("https://") and p["size"] > 0 and len(p["sha"]) == 64 for p in ps), ps)
check("voice.env: the three runtime flavours and every licence",
      all(k in pins for k in ("VOICE_RUNTIME_LINUX_X64", "VOICE_RUNTIME_LINUX_ARM64", "VOICE_RUNTIME_MACOS",
                              "VOICE_RUNTIME_LICENSE", "VOICE_MOUTH_LICENSE", "VOICE_EARS_LICENSE",
                              "VOICE_VAD_LICENSE")), sorted(pins))
from spark import sbom, uninstall  # noqa: E402
comps = sbom.build(REPO)["components"]
runtimes = sorted(c["hashes"][0]["content"] for c in comps if c["name"] == "sherpa-onnx")
models = sorted(c["hashes"][0]["content"] for c in comps if c["type"] == "machine-learning-model")
check("the SBOM lists voice.env's pins: a sherpa-onnx per flavour, the three models",
      runtimes == sorted(pins[k].split()[2] for k in ("VOICE_RUNTIME_LINUX_X64", "VOICE_RUNTIME_LINUX_ARM64",
                                                      "VOICE_RUNTIME_MACOS"))
      and models == sorted(pins[k].split()[2] for k in ("VOICE_MOUTH", "VOICE_EARS", "VOICE_VAD")), (runtimes, models))
check("uninstall: the kept voice goes with spark's config, the engine with the data dir",
      "voice" in uninstall.SPARK_CONFIG and voice.voice_dir() != os.path.join(uninstall.DATA_DIR, "voice")
      and os.path.join(uninstall.DATA_DIR, "voice").startswith(uninstall.DATA_DIR))
# the pin's reason: Kokoro reads espeak-ng-data through the runtime's
# data_dir, and sherpa-onnx 2.0.0 ignores that field and ships no
# espeak-ng. So the runtime stays 1.x while voice.py hands it the data,
# and a bump without phonemes made on this side fails here
_src = open(os.path.join(REPO, "lib", "spark", "voice.py"), encoding="utf-8").read()
check("voice.env: the runtime stays 1.x while voice.py hands Kokoro espeak-ng-data (2.0.0 ignores data_dir, voice.env says why)",
      not ('"espeak-ng-data"' in _src and not pins["VOICE_RUNTIME_VERSION"].startswith("v1.")),
      pins["VOICE_RUNTIME_VERSION"])
_mouth = os.path.join(voice.voice_dir(), "mouth")
if os.path.isdir(_mouth):
    check("the mouth on this machine holds espeak-ng-data (the pinned Kokoro archive)",
          os.path.isdir(os.path.join(_mouth, "espeak-ng-data")), sorted(os.listdir(_mouth))[:8])
else:
    print("  skip the mouth holds espeak-ng-data   (no voice on this machine)")
total = sum(p["size"] for p in ps) / 1e6
check("voice.env: about 600 MB in all on this machine (%d MB)" % total, 570 < total < 620)
mouth = [p for p in ps if p["name"] == "mouth"][0]
check("voice.env: the mouth is Kokoro's full-precision export (model.onnx), 350 MB",
      mouth["url"].endswith("/kokoro-multi-lang-v1_0.tar.bz2") and mouth["size"] == 349886476, mouth)
check("threads: 8 from 8 cores up, else the cores, at least 2",
      [voice.threads(n) for n in (16, 10, 8, 6, 4, 2, 1)] == [8, 8, 8, 6, 4, 2, 2]
      and voice.THREADS == voice.threads(os.cpu_count()))

# ------------------------------------------------------------ 2. fetch
SRC = os.path.join(ROOT, "src")
os.makedirs(SRC)


def tarball(name, members):
    """A .tar.bz2 of (name, kind, data-or-target) members."""
    path = os.path.join(SRC, name)
    with tarfile.open(path, "w:bz2") as tf:
        for mname, kind, data in members:
            ti = tarfile.TarInfo(mname)
            if kind == "dir":
                ti.type, ti.mode = tarfile.DIRTYPE, 0o755
                tf.addfile(ti)
            elif kind == "sym":
                ti.type, ti.linkname = tarfile.SYMTYPE, data
                tf.addfile(ti)
            else:
                ti.size, ti.mode = len(data), 0o755 if kind == "exe" else 0o644
                tf.addfile(ti, io.BytesIO(data))
    return path


def row(path, size=None, digest=None):
    return "https://voice.invalid/%s %d %s" % (os.path.basename(path), size or os.path.getsize(path),
                                              digest or sha(path))


GOOD_RT = tarball("rt.tar.bz2", [("rt-1/", "dir", None), ("rt-1/bin/", "dir", None),
                                 ("rt-1/bin/sherpa-onnx-offline-tts", "exe", b"#!/bin/sh\n"),
                                 ("rt-1/lib/libx.so.1", "file", b"lib"), ("rt-1/lib/libx.so", "sym", "libx.so.1")])
GOOD_MOUTH = tarball("mouth.tar.bz2", [("kokoro/model.onnx", "file", b"m"), ("kokoro/voices.bin", "file", b"v")])
OLD_MOUTH = tarball("old-mouth.tar.bz2", [("kokoro/model.int8.onnx", "file", b"8"), ("kokoro/voices.bin", "file", b"v")])
GOOD_EARS = tarball("ears.tar.bz2", [("whisper/base-tokens.txt", "file", b"t")])
VADF = os.path.join(SRC, "silero_vad.onnx")
with open(VADF, "wb") as f:
    f.write(b"vad")
fetched = []


def fake_download(url, dest):
    fetched.append(os.path.basename(url))
    shutil.copyfile(os.path.join(SRC, os.path.basename(url)), dest)
    return True


voice._download = fake_download


def fetch_pins(**over):
    p = {voice.runtime_key(): row(GOOD_RT), "VOICE_MOUTH": row(GOOD_MOUTH), "VOICE_EARS": row(GOOD_EARS),
         "VOICE_VAD": row(VADF)}
    p.update(over)
    return p


def leftovers():
    return sorted(n for n in os.listdir(VDIR) if n.startswith(".")) if os.path.isdir(VDIR) else []


shutil.rmtree(VDIR, ignore_errors=True)
try:
    voice.fetch(None, fetch_pins(VOICE_MOUTH=row(GOOD_MOUTH, digest="0" * 64)), out=lambda s: None, again="spark voice on")
    refused = ""
except voice.VoiceError as e:
    refused = str(e)
check("fetch: a sha256 mismatch is refused, nothing kept of it",
      "damaged" in refused and not os.path.exists(os.path.join(VDIR, "mouth"))
      and not os.path.exists(os.path.join(VDIR, "mouth.sha")) and not leftovers(), (refused, leftovers()))
check("fetch: the part before it landed whole (runtime, its sha file)",
      voice.installed(voice.parts(fetch_pins())[0]), os.listdir(VDIR))
said = []
try:
    voice.fetch(None, fetch_pins(VOICE_MOUTH=row(GOOD_MOUTH, size=5)), out=said.append, again="spark voice on")
    refused = ""
except voice.VoiceError as e:
    refused = str(e)
check("fetch: a size mismatch is refused before the sha256", "the wrong size" in refused and not leftovers(), refused)

fetched_ok = voice._download
voice._download = lambda url, dest: False
try:
    voice.fetch(None, fetch_pins(), out=lambda s: None, again="spark voice on")
    failed = ""
except voice.VoiceError as e:
    failed = str(e)
voice._download = fetched_ok
check("fetch: a download that fails or is damaged says what to type",
      failed == "the download failed -- spark voice on tries again"
      and refused.startswith("the download is the wrong size (") and refused.endswith(" -- spark voice on tries again"), (failed, refused))
check("fetch: a bad voice download never shows completion",
      said and not any(line.endswith("done, 0 s left") for line in said), said)

# upstream replaced a file under its name: the pinned hash renewed for the
# new copy fetches it, and the same file one byte off is refused whole
RENEWED = tarball("renewed.tar.bz2", [("kokoro/model.onnx", "file", b"m"), ("kokoro/voices.bin", "file", b"v")])
renewed = fetch_pins(VOICE_MOUTH=row(RENEWED))
renewed_mouth = [x for x in voice.parts(renewed) if x["name"] == "mouth"][0]
KEPT = os.path.join(ROOT, "kept-voice")
shutil.copytree(VDIR, KEPT, symlinks=True)
shutil.rmtree(VDIR, ignore_errors=True)
got = voice.fetch(None, renewed, out=lambda s: None, again="spark voice on")
took = "mouth" in got and voice.installed(renewed_mouth) and not leftovers()
shutil.rmtree(os.path.join(VDIR, "mouth"))
os.remove(os.path.join(VDIR, "mouth.sha"))
with open(RENEWED, "rb") as f:
    whole = f.read()
whys = []
for off in (whole + b"\0", whole[:-1] + bytes([whole[-1] ^ 1])):
    with open(RENEWED, "wb") as f:
        f.write(off)
    try:
        voice.fetch(None, renewed, out=lambda s: None, again="spark voice on")
        whys.append("")
    except voice.VoiceError as e:
        whys.append(str(e))
check("fetch: a renewed pinned hash takes the new file; one byte off is refused, nothing kept",
      took and "the wrong size (%d bytes, not %d)" % (len(whole) + 1, len(whole)) in whys[0]
      and "damaged" in whys[1] and not os.path.exists(os.path.join(VDIR, "mouth"))
      and not os.path.exists(os.path.join(VDIR, "mouth.sha")) and not leftovers(), (took, whys, leftovers()))
shutil.rmtree(VDIR, ignore_errors=True)
os.rename(KEPT, VDIR)

for label, members in (
        ("a `..` member", [("kokoro/model.int8.onnx", "file", b"m"), ("kokoro/../../evil", "file", b"x")]),
        ("an absolute path", [("/tmp/spark-voice-evil", "file", b"x")]),
        ("a link pointing out", [("kokoro/model.int8.onnx", "file", b"m"), ("kokoro/up", "sym", "../../..")]),
        ("an absolute link", [("kokoro/model.int8.onnx", "file", b"m"), ("kokoro/etc", "sym", "/etc")])):
    bad = tarball("evil.tar.bz2", members)
    try:
        voice.fetch(None, fetch_pins(VOICE_MOUTH=row(bad)), out=lambda s: None, again="spark voice on")
        refused = ""
    except voice.VoiceError as e:
        refused = str(e)
    check("fetch: a tarball with %s is refused whole, nothing unpacked" % label,
          refused and not os.path.exists(os.path.join(VDIR, "mouth")) and not leftovers()
          and not os.path.exists(os.path.join(ROOT, "evil")) and not os.path.exists("/tmp/spark-voice-evil"),
          (refused, leftovers()))


# unpack against crafted archives: links are created last and resolved
# on disk, a hard link is written from the archive's own member, a name
# twice or a path through a link is refused before a byte lands
def crafted(name, members):
    """A plain .tar of (name, kind, data-or-target) members: dir, file,
    sym, hard, fifo."""
    path = os.path.join(SRC, name)
    with tarfile.open(path, "w") as tf:
        for mname, kind, data in members:
            ti = tarfile.TarInfo(mname)
            if kind == "dir":
                ti.type, ti.mode = tarfile.DIRTYPE, 0o755
                tf.addfile(ti)
            elif kind in ("sym", "hard"):
                ti.type, ti.linkname = (tarfile.SYMTYPE if kind == "sym" else tarfile.LNKTYPE), data
                tf.addfile(ti)
            elif kind == "fifo":
                ti.type = tarfile.FIFOTYPE
                tf.addfile(ti)
            else:
                ti.size, ti.mode = len(data), 0o644
                tf.addfile(ti, io.BytesIO(data))
    return path


TARX = os.path.join(ROOT, "tarx")


def unpacked(tarpath, sub):
    """(refused, dest) for voice.unpack into TARX/a/b/<sub>: two levels
    under TARX/a, where victim.txt and secret.txt live."""
    shutil.rmtree(TARX, ignore_errors=True)
    os.makedirs(os.path.join(TARX, "a", "b"))
    with open(os.path.join(TARX, "a", "victim.txt"), "w") as f:
        f.write("SAFE\n")
    with open(os.path.join(TARX, "a", "secret.txt"), "w") as f:
        f.write("SECRET\n")
    dest = os.path.join(TARX, "a", "b", sub)
    try:
        voice.unpack(tarpath, dest)
        return "", dest
    except voice.VoiceError as e:
        return str(e), dest


def found(dest, text):
    for top, _dirs, files in os.walk(dest):
        for n in files:
            p = os.path.join(top, n)
            if not os.path.islink(p) and text in open(p, "rb").read():
                return p
    return ""


# the review's two: a link chain (s -> ., t -> s/s/../..) that resolves
# out of dest on disk though each looks inside; then a hard link through
# it that copied a file in, and a file member under a link's name that
# wrote one out
READ_TAR = crafted("read.tar", [("top/", "dir", None), ("top/s", "sym", "."), ("top/t", "sym", "s/s/../.."),
                                ("top/copied", "hard", "top/t/secret.txt"), ("top/README", "file", b"r")])
WRITE_TAR = crafted("write.tar", [("top/", "dir", None), ("top/s", "sym", "."), ("top/t", "sym", "s/s/../.."),
                                  ("top/f", "sym", "t/victim.txt"), ("top/f", "file", b"PWNED\n"),
                                  ("top/README", "file", b"r")])
refused, dest = unpacked(READ_TAR, "dest1")
check("unpack: a hard link through a link chain is refused; nothing from outside is copied in",
      refused and not found(dest, b"SECRET") and not os.path.exists(os.path.join(dest, "copied")), (refused, dest))
refused, dest = unpacked(WRITE_TAR, "dest2")
check("unpack: a name twice (a link, then a file over it) is refused; nothing outside is written",
      "twice" in refused and open(os.path.join(TARX, "a", "victim.txt")).read() == "SAFE\n", refused)
refused, dest = unpacked(crafted("chain.tar", [("top/s", "sym", "."), ("top/t", "sym", "s/s/../.."),
                                               ("top/README", "file", b"r")]), "dest3")
check("unpack: a link that looks inside but resolves out on disk is refused",
      "leads out" in refused, refused)
refused, dest = unpacked(crafted("late.tar", [("top/a", "sym", "b/.."), ("top/b", "sym", "."),
                                              ("top/README", "file", b"r")]), "dest4")
check("unpack: a link that escapes only once a later link lands is refused (every link checked again)",
      "leads out" in refused, refused)
refused, dest = unpacked(crafted("under.tar", [("top/d", "sym", "sub"), ("top/sub/", "dir", None),
                                               ("top/d/x", "file", b"x")]), "dest5")
check("unpack: a member under a link's name is refused", "lies under" in refused, refused)
refused, dest = unpacked(crafted("fifo.tar", [("top/README", "file", b"r"), ("top/pipe", "fifo", None)]), "dest6")
check("unpack: a fifo is refused", "neither a file nor a directory" in refused, refused)
refused, dest = unpacked(crafted("hard.tar", [("top/lib/libx.so.1", "file", b"LIB"),
                                              ("top/lib/libx.so", "hard", "top/lib/libx.so.1"),
                                              ("top/lib/liby.so", "sym", "libx.so.1")]), "dest7")
check("unpack: a hard link is written from the member it names; a link inside is kept",
      not refused and open(os.path.join(dest, "lib", "libx.so"), "rb").read() == b"LIB"
      and os.readlink(os.path.join(dest, "lib", "liby.so")) == "libx.so.1", refused)
refused, dest = unpacked(crafted("hardout.tar", [("top/README", "file", b"r"),
                                                 ("top/x", "hard", "top/../secret.txt")]), "dest8")
check("unpack: a hard link naming no file of the archive is refused", refused and not found(dest, b"SECRET"), refused)
shutil.rmtree(TARX, ignore_errors=True)

fetched[:] = []
said = []
got = voice.fetch(None, fetch_pins(), out=said.append, again="spark voice on")
check("fetch: the missing parts come, each said with its size; the one there is not fetched again",
      got == ["mouth", "ears", "vad"] and fetched == ["mouth.tar.bz2", "ears.tar.bz2", "silero_vad.onnx"]
      and [line for line in said if line.startswith("* downloading voice")] ==
      ["* downloading voice (%d of 3) (%d B)" % (k, x["size"])
       for k, x in enumerate(voice.parts(fetch_pins())[1:], 1)], (got, fetched, said))
check("fetch: every verified voice part shows bytes done and time left",
      len([line for line in said if line.endswith(" done, 0 s left")]) == 3, said)
check("fetch: the top directory is stripped, executables kept, links inside kept",
      os.path.isfile(os.path.join(VDIR, "mouth", "voices.bin"))
      and os.access(os.path.join(VDIR, "runtime", "bin", "sherpa-onnx-offline-tts"), os.X_OK)
      and os.readlink(os.path.join(VDIR, "runtime", "lib", "libx.so")) == "libx.so.1"
      and os.path.isfile(os.path.join(VDIR, "vad", "silero_vad.onnx")), os.listdir(VDIR))
check("fetch: nothing missing after, nothing left over, a second fetch does nothing",
      voice.missing(fetch_pins()) == [] and not leftovers() and voice.fetch(None, fetch_pins(), again="spark voice on") == [], leftovers())
# a machine that has v1.70's mouth (the int8 export): its sha file is
# not the new pin's, so the mouth is missing, fetched again, the old gone
voice.fetch(None, fetch_pins(VOICE_MOUTH=row(OLD_MOUTH)), out=lambda s: None, again="spark voice on")
had_int8 = os.path.isfile(os.path.join(VDIR, "mouth", "model.int8.onnx"))
was = voice._mouth_model(os.path.join(VDIR, "mouth"))
gone = [p["name"] for p in voice.missing(fetch_pins())]
fetched[:] = []
voice.fetch(None, fetch_pins(), out=lambda s: None, again="spark voice on")
check("fetch: v1.70's int8 mouth is not the pin; fetched again, the old model gone, nothing left over",
      had_int8 and was == "model.int8.onnx" and gone == ["mouth"] and fetched == ["mouth.tar.bz2"]
      and sorted(os.listdir(os.path.join(VDIR, "mouth"))) == ["model.onnx", "voices.bin"] and not leftovers()
      and voice._mouth_model(os.path.join(VDIR, "mouth")) == "model.onnx", (gone, fetched, leftovers()))
check("remove: the voice dir goes whole, its bytes counted", voice.remove() > 0 and not os.path.exists(VDIR))
from spark import update  # noqa: E402
asked = []
# autospec: a call the real function would refuse is refused here too
with mock.patch.object(voice, "_fetch_said", autospec=True, side_effect=lambda c, **k: asked.append(voice.mode(c)) or True):
    update._voice_pins(Cfg(SPARK_VOICE="off"))
    update._voice_pins(Cfg(SPARK_VOICE="clear"))
check("spark update: the voice on or clear fetches a part whose pin changed (said first); off, nothing",
      asked == ["clear"], asked)
# the real one, nothing stood in for but the download: _voice_pins drops
# every exception, so only what is tried and printed proves the call
for sets, beside, again in (("clear", False, "spark voice clear"), ("clear", True, "spark voice clear --anyway"),
                            ("on", False, "spark voice on")):
    voice._flag(beside)
    tried, printed = [], io.StringIO()
    with mock.patch.object(voice, "_download", side_effect=lambda url, dest: tried.append(url)), contextlib.redirect_stdout(printed):
        update._voice_pins(Cfg(SPARK_VOICE=sets))
    voice._flag(False)
    check("spark update: a changed voice part that does not download is tried and said, naming %s" % again,
          len(tried) == 1 and "the download failed -- %s tries again\n" % again in printed.getvalue(), (tried, printed.getvalue()))

# ------------------------------------------------------------ 3. speaking
# every text goes through the engine loaded in this process: no tool is
# started, so no text rides a command line (/proc/PID/cmdline is
# readable by any local user)
stub_engine()
cfg = Cfg(SPARK_VOICE_RATE="125")
w = voice.speak(cfg, "This is how spark reads aloud.", "clear")
said = engine_said()
check("speak clear: a wav 0600 in a private 0700 dir",
      os.path.isfile(w) and stat.S_IMODE(os.stat(w).st_mode) == 0o600
      and stat.S_IMODE(os.stat(os.path.dirname(w)).st_mode) == 0o700, w)
check("speak clear: the engine in this process -- af_heart, en-us, the rate as the speed, the text whole",
      said == {"text": "This is how spark reads aloud.", "sid": 3, "speed": 1.25, "lang": "en-us"}, said)
check("speak: the speaking tool is never started (no text on any argv)", tool_calls() == [], tool_calls())
d = os.path.dirname(w)
voice.cleanup(w)
check("cleanup: the private dir goes", not os.path.exists(d))
voice.cleanup(voice.speak(cfg, "Bom dia, você está bem? Não sei.", "clear"))
said = engine_said()
check("speak clear, Portuguese: pf_dora, pt-br", said["sid"] == 42 and said["lang"] == "pt-br", said)
check("load_engine: no runtime library here (the stub runtime) -- None", REAL_LOAD() is None)
LIBF = voice._lib_file()
with open(LIBF, "wb") as f:
    f.write(b"not a library")
check("load_engine: a library that does not load -- None, never a raise", REAL_LOAD() is None)
os.remove(LIBF)
voice.load_engine = REAL_LOAD
del voice._ENGINE[:]
try:
    voice.speak(cfg, "a secret said aloud", "clear")
    refused = ""
except voice.VoiceError as e:
    refused = str(e)
check("speak with an engine that does not load: refused in one line naming the remedy, no tool started",
      refused == voice.no_engine("clear") and refused.startswith("the voice engine does not load -- spark voice ")
      and tool_calls() == [], (refused, tool_calls()))
fake.install()
voice.cleanup(voice.speak(cfg, "-rf is a flag\x1b[31m", "clear"))
check("speak: a control character is a space, a dash is words",
      engine_said()["text"] == "-rf is a flag [31m", engine_said())
r = voice.mint("terse", "fixture-seed")
w = voice.speak(cfg, "Hello.", "on", recipe=r)
said = engine_said()
with wave.open(w) as wv:
    shape = (wv.getnchannels(), wv.getsampwidth(), wv.getframerate())
check("speak on: the recipe's speaker at speed 1, 16-bit mono 24 kHz, the wav named as clear's",
      said["sid"] == int(r["SID"]) and said["speed"] == 1.0 and shape == (1, 2, 24000)
      and os.listdir(os.path.dirname(w)) == ["voice.wav"], (said, shape))
voice.cleanup(w)
pcm, fs = voice.clip(cfg, "Hello.", "on", recipe=r)
check("clip on: the engine's samples for the recipe's speaker as PCM, nothing over them",
      pcm == voice._pcm(fake._tone()) and fs == 24000 and engine_said()["sid"] == int(r["SID"]),
      (len(pcm), engine_said()))
voice.cleanup(voice.speak(cfg, "Bom dia, você está bem? Não sei.", "on", recipe=r))
check("speak on, Portuguese: the recipe's Portuguese speaker, pt-br",
      engine_said()["sid"] == int(r["SID_PT"]) and engine_said()["lang"] == "pt-br", engine_said())
try:
    voice.speak(cfg, "Hello.", "on")
    refused = ""
except voice.VoiceError as e:
    refused = str(e)
check("speak on with no voice kept: refused, naming spark awaken", "spark awaken" in refused, refused)

# ------------------------------------------------- 4. no effect over it
check("the voice: no chain, no character, no family (chain, character, CHAINS, RECIPES are gone)",
      not any(hasattr(voice, name) for name in ("chain", "character", "CHAINS", "RECIPES")))

# -------------------------------------------------------------- 5. mint
for temper in ("plain", "warm", "playful", "terse"):
    r1, r2 = voice.mint(temper, "box"), voice.mint(temper, "box")
    check("mint %s: the same for the same seed, SID and SID_PT alone, a speaker of its list" % temper,
          r1 == r2 and sorted(r1) == ["SID", "SID_PT"] and int(r1["SID"]) in voice.TEMPER_SIDS[temper]
          and int(r1["SID_PT"]) in voice.PT_SIDS.values(), r1)
    heard = [voice.mint(temper, "box", n)["SID"] for n in range(4)]
    check("mint %s: n = 0..3 is 4 speakers, each another (again), the first the seed's own" % temper,
          len(set(heard)) == 4 and heard[0] == r1["SID"]
          and all(int(x) in voice.TEMPER_SIDS[temper] for x in heard), heard)
check("mint: an unknown temperament is plain's", voice.mint("wistful", "box") == voice.mint("plain", "box"))
check("mint: the Portuguese speaker is of the same register",
      all(voice.mint(t, "box", n)["SID_PT"] == str(voice.PT_SIDS[voice.SPEAKERS[sid][1]])
          for t in voice.TEMPER_SIDS for n in range(4) for sid in [int(voice.mint(t, "box", n)["SID"])]))
check("the speakers: 4 a temperament, Kokoro v1.0's ids, a* and b* for English, p* for Portuguese",
      sorted(voice.TEMPER_SIDS) == ["plain", "playful", "terse", "warm"]
      and all(len(set(f)) == 4 and all(voice.SPEAKERS[x][:1] in "ab" for x in f) for f in voice.TEMPER_SIDS.values())
      and voice.SPEAKERS[42] == "pf_dora" and voice.SPEAKERS[43] == "pm_alex" and voice.SID_MAX == 53)
check("describe: the speaker's name alone", voice.describe({"SID": "3", "SID_PT": "42"}) == "heart")

# ------------------------------------------------------------ 6. the recipe
r = voice.mint("warm", "box")
voice.write_recipe(r)
body = open(voice.RECIPE_FILE).read()
check("recipe: written 0600 as two KEY=value lines, read back the same",
      stat.S_IMODE(os.stat(voice.RECIPE_FILE).st_mode) == 0o600 and voice.read_recipe() == r
      and body == "SID=%s\nSID_PT=%s\n" % (r["SID"], r["SID_PT"])
      and all(config.LINE.match(l) for l in body.splitlines()), body)
OLD = "FAMILY=choir\nSID=9\nSID_PT=42\nDEPTH=3.2\nRATE=0.31\nRING=41\nWET=0.5\n"
with open(voice.RECIPE_FILE, "w") as f:
    f.write(OLD)
check("recipe: an older spark's file (a family and its numbers) reads as its two speakers, not rewritten",
      voice.read_recipe() == {"SID": "9", "SID_PT": "42"} and open(voice.RECIPE_FILE).read() == OLD,
      voice.read_recipe())
with open(voice.RECIPE_FILE, "w") as f:
    f.write("FAMILY=opera\nSID=3\nSID_PT=42\n")
check("recipe: a family nobody knows with good speakers reads", voice.read_recipe() == {"SID": "3", "SID_PT": "42"})
for name, body in (("SID=99", "SID=99\nSID_PT=42\n"), ("no SID_PT", "FAMILY=radio\nSID=3\n"),
                   ("SID_PT=99", "SID=3\nSID_PT=99\n"), ("SID=three", "SID=three\nSID_PT=42\n")):
    with open(voice.RECIPE_FILE, "w") as f:
        f.write(body)
    check("recipe: %s is no recipe" % name, voice.read_recipe() is None)
try:
    voice.write_recipe({"SID": "99", "SID_PT": "42"})
    refused = ""
except voice.VoiceError as e:
    refused = str(e)
check("recipe: a speaker out of the table is never written", refused == "not a voice recipe", refused)
os.remove(voice.RECIPE_FILE)
check("recipe: none kept, none read", voice.read_recipe() is None)

# ----------------------------------------------- 7. spoken_command, lang_of
for cmd, want in (("du -ah ~ | sort -rh", "du, dash a h, tilde, pipe, sort, dash r h"),
                  ("rm -rf build && ls > out.txt", "rm, dash r f, build, and then, ls, into, out.txt"),
                  ("echo $HOME >> ~/log; cat < in || true", "echo, dollar HOME, append to, tilde slash log then, "
                   "cat, from, in, or else, true"),
                  ("ls --all *.txt 2>&1 \\", "ls, dash dash all, star .txt, 2 into and 1, backslash"),
                  ("git log --pretty=oneline `pwd` \"a b\" 'c'", "git, log, dash dash pretty=oneline, backtick pwd "
                   "backtick, quote a, b quote, quote c quote"),
                  ("", "")):
    got = voice.spoken_command(cmd)
    check("spoken_command %r" % cmd, got == want, got)
for text, want in (("Bom dia, você está bem?", "pt"), ("How are you today?", "en"), ("Não.", "pt"),
                   ("The disk is full and the backup failed.", "en"), ("", "en")):
    check("lang_of %r is %s" % (text, want), voice.lang_of(text) == want, voice.lang_of(text))

# -------------------------------------------------------- 8. screen readers
for out, want in (("1", "VoiceOver"), ("0", ""), ("", "")):
    stub("defaults", "#!/bin/sh\n[ \"$3\" = voiceOverOnOffKey ] && echo %s\n" % out)
    check("screen_reader on macOS: defaults says %r -> %r" % (out, want), voice.screen_reader(mac=True) == want)
proc = os.environ["SPARK_PROC_DIR"]
os.makedirs(os.path.join(proc, "4242"))
with open(os.path.join(proc, "4242", "comm"), "w") as f:
    f.write("bash\n")
check("screen_reader on Linux: nothing running is ''", voice.screen_reader(mac=False) == "")
os.makedirs(os.path.join(proc, "4343"))
with open(os.path.join(proc, "4343", "comm"), "w") as f:
    f.write("orca\n")
check("screen_reader on Linux: an orca process is Orca", voice.screen_reader(mac=False) == "Orca")
shutil.rmtree(os.path.join(proc, "4343"))
os.makedirs(os.path.join(os.environ["SPARK_SYS_MODULE"], "speakup"))
check("screen_reader on Linux: the speakup module is speakup", voice.screen_reader(mac=False) == "speakup")
shutil.rmtree(os.path.join(os.environ["SPARK_SYS_MODULE"], "speakup"))
stub("defaults", "#!/bin/sh\necho 0\n")

# ------------------------------------------------------- 9. play and stop
PLAYER = "afplay" if IS_MAC else "aplay"
stub(PLAYER, "#!/bin/sh\necho \"$@\" >> \"$STUB_LOG/player\"\nsleep \"${STUB_PLAY:-0}\"\n")
w = voice.speak(cfg, "Hello there.", "clear")
d = os.path.dirname(w)
h = voice.play(Cfg(SPARK_VOICE_DEVICE="plughw:1,0"), w, wait=True)
played = open(os.path.join(LOG, "player")).read()
check("play: the OS's player on the wav, waited for; the private dir goes with it",
      w in played and h.done() and not os.path.exists(d) and not os.path.exists(voice.PLAYING_FILE), played)
if not IS_MAC:
    check("play on Linux: aplay -q -D SPARK_VOICE_DEVICE", "-q -D plughw:1,0 " + w in played, played)
os.environ["STUB_PLAY"] = "20"
w = voice.speak(cfg, "A long reply.", "clear")
t0 = time.time()
h = voice.play(cfg, w, wait=False)
check("play wait=False: back at once, the playing recorded for another spark",
      time.time() - t0 < 2 and not h.done() and os.path.exists(voice.PLAYING_FILE))
check("stop: the playing ends, its dir and the record go",
      voice.stop() and h.done() and not os.path.exists(os.path.dirname(w)) and not os.path.exists(voice.PLAYING_FILE))
w = voice.speak(cfg, "Another.", "clear")
code = ("import sys; sys.path.insert(0, %r); from spark import voice, config; "
        "voice.play(config.load(), %r, wait=False)" % (os.path.join(REPO, "lib"), w))
subprocess.run([PY, "-c", code], env=os.environ, timeout=20)
check("stop from another process: the recorded player is stopped",
      os.path.exists(voice.PLAYING_FILE) and voice.stop() and not os.path.exists(os.path.dirname(w)))
del os.environ["STUB_PLAY"]

# ------------------------------------------------------------ 10. listen
t0 = time.time()
heard = voice.listen(cfg, max_seconds=5)
vad = open(os.path.join(LOG, "vad.json")).read()
asr = json.load(open(os.path.join(LOG, "asr.json")))
check("listen: Whisper's text and lang, quick, the listener stopped at its first segment",
      heard == ("Bom dia, spark", "pt") and time.time() - t0 < 8, (heard, time.time() - t0))
check("listen: the silence detector's model, the pause, the device on Linux; a 0077 umask",
      "--silero-vad-model=" + os.path.join(VDIR, "vad", "silero_vad.onnx") in vad
      and "--silero-vad-min-silence-duration=0.80" in vad and "0o77" in vad
      and (IS_MAC or "'default'" in vad), vad)
rec_dir = os.path.dirname(asr["argv"][-1])
check("listen: the recording 0600 in a private dir, gone before listen returned",
      asr["mode"] == "0o600" and voice._ours(rec_dir) and not os.path.exists(rec_dir)
      and "--whisper-task=transcribe" in asr["argv"], asr)
os.environ["STUB_SILENT"] = "1"
t0 = time.time()
heard = voice.listen(cfg, max_seconds=1)
check("listen: nothing said is ('', ''), within the bound, the dir gone",
      heard == ("", "") and time.time() - t0 < 6, (heard, time.time() - t0))
del os.environ["STUB_SILENT"]


# 10b. the recorder never outlives spark: a listener that loops forever
# (and shrugs off SIGINT), spark hung up, terminated or killed mid-listen
# -- the recorder is gone within a second and its private dir with it
LOOP = """#!/bin/sh
trap '' INT
echo "$$ $PWD" > "$STUB_LOG/loop.pid"
while :; do sleep 0.2; done
"""
for name in ("sherpa-onnx-vad-microphone", "sherpa-onnx-vad-alsa"):
    stub(name, LOOP, os.path.join(VDIR, "runtime", "bin"))


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    st = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(st) and not st.startswith("Z")


def killed_mid_listen(sig, argv):
    """(the recorder gone, its dir gone, seconds after the signal, the exit)"""
    pidf = os.path.join(LOG, "loop.pid")
    if os.path.exists(pidf):
        os.remove(pidf)
    tmpd = tempfile.mkdtemp(prefix="tmpdir-", dir=ROOT)
    env = dict(os.environ, SPARK_VOICE="clear", TMPDIR=tmpd)
    env.pop("SPARK_NO_APPLY", None)
    child = subprocess.Popen(argv, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    t0 = time.time()
    while time.time() - t0 < 15 and not (os.path.exists(pidf) and open(pidf).read().endswith("\n")):
        time.sleep(0.05)
    try:
        pid, where = open(pidf).read().split()
        pid = int(pid)
    except (OSError, ValueError):
        child.kill()
        child.wait()
        return False, False, -1, None
    time.sleep(0.3)
    os.kill(child.pid, sig)
    t0 = time.time()
    while time.time() - t0 < 3 and (alive(pid) or os.path.exists(where)):
        time.sleep(0.02)
    took = time.time() - t0
    gone = not alive(pid)
    if not gone:
        os.kill(pid, signal.SIGKILL)
    try:
        rc = child.wait(10)
    except subprocess.TimeoutExpired:
        child.kill()
        rc = child.wait()
    return gone, not os.path.exists(where) and voice._ours(where), took, rc


import signal  # noqa: E402
CALL = [PY, "-c", "import sys; sys.path.insert(0, %r); from spark import voice; voice.listen(None, max_seconds=30)"
        % os.path.join(REPO, "lib")]
for sig, label in ((signal.SIGHUP, "SIGHUP (a closed terminal)"), (signal.SIGTERM, "SIGTERM"),
                   (signal.SIGKILL, "SIGKILL")):
    gone, clean, took, rc = killed_mid_listen(sig, CALL)
    check("listen, spark sent %s mid-listen: the recorder is gone within a second, its dir removed" % label,
          gone and clean and 0 <= took < 1.0, (gone, clean, took, rc))
gone, clean, took, rc = killed_mid_listen(signal.SIGHUP, [PY, SPARK, "voice", "listen", "--buffer"])
check("spark voice listen --buffer hung up mid-listen: the recorder gone within a second, the dir removed, exit 129",
      gone and clean and 0 <= took < 1.0 and rc == 129, (gone, clean, took, rc))
src = open(os.path.join(REPO, "lib", "spark", "voice.py")).read()
check("listen: the recorder is never started in a session of its own (it stays in spark's process group)",
      "start_new_session" not in src[src.index("def _record("):src.index("def _option(")])
stub_engine()

# ------------------------------------------------------- 11. say_aloud
check("say_aloud off: None", voice.say_aloud(Cfg(SPARK_VOICE="off"), "hello") is None)
os.environ["STUB_PLAY"] = "0"
h = voice.say_aloud(Cfg(SPARK_VOICE="clear"), "hello", wait=True)
check("say_aloud clear: a handle, played", h is not None and h.done())
stub("defaults", "#!/bin/sh\necho 1\n")
os.makedirs(os.path.join(proc, "4444"))
with open(os.path.join(proc, "4444", "comm"), "w") as f:
    f.write("orca\n")
check("say_aloud clear beside a screen reader: silent", voice.say_aloud(Cfg(SPARK_VOICE="clear"), "hello") is None)
open(voice.ANYWAY_FILE, "w").close()
h = voice.say_aloud(Cfg(SPARK_VOICE="clear"), "hello", wait=True)
check("say_aloud clear --anyway: speaks beside it", h is not None)
os.remove(voice.ANYWAY_FILE)
shutil.rmtree(os.path.join(proc, "4444"))
stub("defaults", "#!/bin/sh\necho 0\n")
os.environ["STUB_NO_ENGINE"] = "1"
del voice._ENGINE[:]
try:
    h = voice.say_aloud(Cfg(SPARK_VOICE="clear"), "hello")
    raised = False
except Exception:  # noqa: BLE001
    raised = True
check("say_aloud with an engine that does not load: None, never a raise, no tool started",
      h is None and not raised and tool_calls() == [], tool_calls())
del os.environ["STUB_NO_ENGINE"]
check("say_aloud on with no voice kept: None", voice.say_aloud(Cfg(SPARK_VOICE="on"), "hello") is None)
check("mode: off, on, clear; anything else off",
      [voice.mode(Cfg(SPARK_VOICE=v)) for v in ("off", "on", "CLEAR", "loud", "")] == ["off", "on", "clear", "off", "off"])
del os.environ["STUB_PLAY"]


# ------------------------------------------------------- 12. the verb
def spark(*args, extra=None):
    env = dict(os.environ, SPARK_NO_APPLY="1", **(extra or {}))
    p = subprocess.run([PY, SPARK] + list(args), capture_output=True, text=True, env=env, timeout=60)
    return p.returncode, p.stdout + p.stderr


def senv():
    try:
        return open(os.path.join(HOME, ".config", "spark", "spark.env")).read()
    except OSError:
        return ""


stub_engine()
rc, out = spark("voice", "-h")
check("spark voice -h: signed, within 80 columns",
      rc == 0 and out.startswith("spark voice -- ") and max(len(l) for l in out.splitlines()) <= 80, out)
rc, out = spark("voice")
check("spark voice: the state, off; nothing written",
      rc == 0 and out.startswith("voice   off ") and "\nengine  downloaded" in out and "\nplayer  " in out
      and out.endswith("\nrate    100\n") and not senv(), out)
rc, out = spark("voice", "status")
check("spark voice status is bare", rc == 0 and out.startswith("voice   off "), out)
rc, out = spark("voice", "clear")
check("spark voice clear: SPARK_VOICE=clear", rc == 0 and "SPARK_VOICE=clear\n" in senv() and "clear" in out, out)
rc, out = spark("voice", "rate", "150")
check("spark voice rate 150: kept", rc == 0 and "SPARK_VOICE_RATE=150\n" in senv(), out)
rc, out = spark("voice", "rate", "20")
check("spark voice rate 20: refused, exit 2", rc == 2 and out.startswith("spark voice -- ") and "50" in out, out)
rc, out = spark("voice", "test")
check("spark voice test under SPARK_NO_APPLY: the line said, nothing played",
      rc == 0 and out.startswith("* ") and not os.path.exists(os.path.join(LOG, "player-test")), out)
rc, out = spark("voice", "off")
check("spark voice off: SPARK_VOICE=off", rc == 0 and "SPARK_VOICE=off\n" in senv(), out)
rc, out = spark("voice", "test")
check("spark voice test while off: says so, exit 1", rc == 1 and "off" in out, out)
rc, out = spark("voice", "on")
check("spark voice on, unawakened: refused, naming spark awaken and clear",
      rc == 1 and "spark awaken" in out and "spark voice clear" in out and "SPARK_VOICE=on" not in senv(), out)
stub("defaults", "#!/bin/sh\necho 1\n")
os.makedirs(os.path.join(proc, "4545"))
with open(os.path.join(proc, "4545", "comm"), "w") as f:
    f.write("orca\n")
rc, out = spark("voice", "clear")
check("spark voice clear beside a screen reader: stays off, says why, exit 1",
      rc == 1 and ("VoiceOver" in out or "Orca" in out) and "--anyway" in out and "SPARK_VOICE=off\n" in senv(), out)
rc, out = spark("voice", "clear", "--anyway")
check("spark voice clear --anyway: on, the choice kept",
      rc == 0 and "SPARK_VOICE=clear\n" in senv() and os.path.exists(voice.ANYWAY_FILE), out)
rc, out = spark("voice")
check("spark voice: the screen reader and the --anyway named", rc == 0 and "\nreader  " in out and "--anyway" in out, out)
shutil.rmtree(os.path.join(proc, "4545"))
stub("defaults", "#!/bin/sh\necho 0\n")
rc, out = spark("voice", "off", "--remove")
check("spark voice off --remove under SPARK_NO_APPLY: says what would be freed, keeps it; the --anyway choice goes",
      rc == 0 and "MB would be freed" in out and os.path.isdir(VDIR) and not os.path.exists(voice.ANYWAY_FILE), out)
rc, out = spark("voice", "loud")
check("spark voice loud: one signed line, exit 2", rc == 2 and out.startswith("spark voice -- no word loud"), out)
for bad in (["on", "please"], ["test", "it", "now"], ["listen", "--bufer"], ["stop", "x"], ["status", "now"],
            ["--loud"], ["of", "reason", "--x"], ["rate", "1", "2"]):
    rc, out = spark("voice", *bad, extra={"SPARK_BASE_URL": "http://127.0.0.1:9", "SPARK_API_KEY": "t"})
    check("spark voice %s: one signed line, exit 2 -- never a question for the model" % " ".join(bad),
          rc == 2 and out.startswith("spark voice -- no word ") and out.count("\n") == 1, out[-300:])


# --------------------------------------------------- 13. the check row
class Ctx:
    def __init__(self):
        self.cfg = config.load()
        self.repo = REPO


from spark import check as checkmod  # noqa: E402
os.environ["SPARK_VOICE"] = "off"
r = checkmod.row_voice(Ctx())
check("check voice, off: na, the remedy spark voice clear", r.status == "na" and r.remedy.startswith("spark voice clear"),
      (r.status, r.value, r.remedy))
os.environ["SPARK_VOICE"] = "clear"
r = checkmod.row_voice(Ctx())
check("check voice, clear, the engine its pins', a player: ok", r.status == "ok" and PLAYER in r.value,
      (r.status, r.value))
with open(os.path.join(VDIR, "ears.sha"), "w") as f:
    f.write("0" * 64 + "\n")
r = checkmod.row_voice(Ctx())
check("check voice, a part not its pin: warn, naming it, the remedy spark voice clear",
      r.status == "warn" and "ears" in r.value and r.remedy == "spark voice clear", (r.status, r.value, r.remedy))
stub_engine()
os.environ["SPARK_VOICE"] = "on"
r = checkmod.row_voice(Ctx())
check("check voice, on with no voice kept: warn, the remedy spark awaken",
      r.status == "warn" and r.remedy == "spark awaken", (r.status, r.value))
voice.write_recipe(voice.mint("plain", "box"))
r = checkmod.row_voice(Ctx())
check("check voice, on with its voice: ok", r.status == "ok", (r.status, r.value))
os.remove(voice.RECIPE_FILE)
del os.environ["SPARK_VOICE"]

# ------------------------------------------------------ 14. awaken's offer
spark_env = os.path.join(HOME, ".config", "spark", "spark.env")
if os.path.exists(spark_env):
    os.remove(spark_env)


def awaken(answers, extra=None):
    path = os.path.join(HOME, "answers")
    with open(path, "w") as f:
        f.write(answers)
    os.chmod(path, 0o600)
    env = dict(os.environ, SPARK_AWAKEN_TTY=path, SPARK_BASE_URL="http://127.0.0.1:9", SPARK_API_KEY="t",
               SPARK_TIMEOUT="3", STUB_PLAY="0", **FAKE_ENV)
    env.pop("SPARK_NO_APPLY", None)
    env.update(extra or {})
    p = subprocess.run([PY, SPARK, "awaken"], capture_output=True, text=True, env=env, timeout=120)
    return p.returncode, p.stdout + p.stderr


open(os.path.join(LOG, "player"), "w").close()
open(os.path.join(LOG, "tts.jsonl"), "w").close()
rc, out = awaken("warm\nagain\nkeep\n")
kept = voice.read_recipe()
with open(os.path.join(LOG, "tts.jsonl")) as f:
    heard = [json.loads(l)["sid"] for l in f.read().splitlines()]
check("awaken: the voice offered, spoken twice (again), kept: the recipe 0600, SPARK_VOICE=on",
      rc == 0 and out.count("keep it (keep, again, none)? [none]") == 2 and kept and sorted(kept) == ["SID", "SID_PT"]
      and stat.S_IMODE(os.stat(voice.RECIPE_FILE).st_mode) == 0o600 and "SPARK_VOICE=on\n" in senv()
      and len(open(os.path.join(LOG, "player")).read().splitlines()) == 2, out[-900:])
check("awaken: again is another speaker of the temperament, the one kept the last heard, named alone",
      len(heard) == 2 and heard[0] != heard[1] and all(x in voice.TEMPER_SIDS["warm"] for x in heard)
      and kept and int(kept["SID"]) == heard[1] and "* its voice: %s\n" % voice.describe(kept) in out,
      (heard, kept, out[-600:]))
os.remove(voice.RECIPE_FILE)
rc, out = awaken("warm\nagain\nagain\nagain\nagain\n")
check("awaken: again past the fourth speaker ends the offer, none kept",
      rc == 0 and out.count("keep it (keep, again, none)? [none]") == 4 and voice.read_recipe() is None, out[-900:])
with open(voice.RECIPE_FILE, "w") as f:
    f.write("SID=3\nSID_PT=42\n")
check("awaken: the audition says the one fixed sentence (v1.73), through the engine, no tool started",
      engine_said()["text"] == voice.HELLO and tool_calls() == [], (engine_said(), tool_calls()))
os.remove(voice.RECIPE_FILE)
rc, out = awaken("warm\n", extra={"STUB_NO_ENGINE": "1"})
check("awaken with an engine that does not load: one line naming the remedy, nothing kept, no tool started",
      rc == 0 and "! " + voice.no_engine("on") in out and "keep it (" not in out and voice.read_recipe() is None
      and tool_calls() == [], out[-600:])
with open(spark_env, "w") as f:
    f.write("SPARK_VOICE=clear\n")
rc, out = awaken("plain\nkeep\n")
check("awaken with the clear voice on: the voice kept is written, SPARK_VOICE stays clear, said in one line",
      rc == 0 and voice.read_recipe() and "SPARK_VOICE=clear\n" in senv() and "SPARK_VOICE=on" not in senv()
      and "* the clear voice stays on -- spark voice on uses this one" in out, out[-600:])
os.remove(voice.RECIPE_FILE)
os.remove(spark_env)
rc, out = awaken("plain\n\n")
check("awaken: Enter at the voice is none: no recipe, SPARK_VOICE untouched",
      rc == 0 and "keep it (" in out and voice.read_recipe() is None and "SPARK_VOICE" not in senv(), out[-600:])
rc, out = awaken("terse\n", extra={"SPARK_NO_APPLY": "1"})
check("awaken under SPARK_NO_APPLY: no voice offered", rc == 0 and "keep it (" not in out, out[-600:])
shutil.rmtree(VDIR)
rc, out = awaken("plain\n\n")
check("awaken with no engine: the size asked first (yes/NO), Enter is no, nothing fetched",
      rc == 0 and "MB)? [no]" in out and not os.path.exists(VDIR) and voice.read_recipe() is None,
      out[-600:])

# a download that fails, or lands damaged, from every caller: the command
# named is the one that was run, since another may refuse in that state
GUIDED = ("awaken", "--answer", "temperament=plain", "--answer", "pace=off", "--answer", "voice=on")
for how, body, why in (("fails", "exit 22\n", "failed"),
                       ("is damaged", 'while [ "$1" != -o ]; do shift; done\necho junk > "$2"\n', "is the wrong size (")):
    stub("curl", "#!/bin/sh\n" + body)
    for args, again in ((("voice", "clear"), "spark voice clear"),
                        (("voice", "clear", "--anyway"), "spark voice clear --anyway"),
                        (("voice", "on"), "spark voice on"), (GUIDED, "spark awaken")):
        env = dict(os.environ, SPARK_BASE_URL="http://127.0.0.1:9", SPARK_API_KEY="t", SPARK_TIMEOUT="3", **FAKE_ENV)
        env.pop("SPARK_NO_APPLY", None)
        p = subprocess.run([PY, SPARK] + list(args), capture_output=True, text=True, env=env, timeout=120)
        line = next((l for l in p.stdout.splitlines() if "the download " + why in l), "")
        check("%s: a download that %s names %s" % (" ".join(args[:3]), how, again),
              p.returncode == 1 and line.endswith(" -- %s tries again" % again), p.stdout[-600:] + p.stderr[-300:])
    rc, out = awaken("plain\nyes\n")
    check("awaken's voice offer: a download that %s names spark voice on" % how,
          rc == 0 and "the voice did not download: the download " + why in out and " -- spark voice on tries again\n" in out, out[-600:])
os.remove(os.path.join(STUBS, "curl"))
if os.path.exists(voice.RECIPE_FILE):
    os.remove(voice.RECIPE_FILE)
shutil.rmtree(VDIR, ignore_errors=True)

# ---------------------------------------------------- 15. the surfaces
STUBF = os.path.join(ROOT, "spoken")


def spoken():
    try:
        with open(STUBF) as f:
            return f.read().splitlines()
    except OSError:
        return []


os.environ["SPARK_VOICE_STUB"] = STUBF
check("stub: say_aloud appends what it would say, one line, and plays nothing",
      voice.say_aloud(Cfg(SPARK_VOICE="clear"), "two\nlines  here") is None and spoken() == ["two lines here"],
      spoken())
voice.say_aloud(Cfg(SPARK_VOICE="off"), "never")
check("stub: mode off says nothing", spoken() == ["two lines here"], spoken())
os.environ["SPARK_VOICE_STUB_HEARD"] = "  what is   using the disk  "
check("stub: listen hears SPARK_VOICE_STUB_HEARD and opens no microphone (the engine is gone)",
      voice.listen(Cfg(SPARK_VOICE="clear")) == ("what is using the disk", "en"))
check("heard_line: every control character out -- a heard newline never sends a line",
      voice.heard_line("rm -rf /\r\nyes\x1b[A\x07 ok") == "rm -rf / yes [A ok")
check("line_words: a command by its symbols, then the hint",
      voice.line_words(["cmd\tdu -ah ~ | sort -rh", "The biggest first"])
      == "du, dash a h, tilde, pipe, sort, dash r h. The biggest first.")
check("line_words: a danger line says warning first, then the hint's facts, then the command",
      voice.line_words(["danger\trm -rf build", "<- 5 files -- removes the build", "proof\ttest ! -d build"])
      == "warning: 5 files, removes the build. rm, dash r f, build.")
check("line_words: an answer as it is; an error its reason; a paste's danger its warning",
      voice.line_words(["answer", "Forty-two"]) == "Forty-two."
      and voice.line_words(["error", "no engine is awake"]) == "no engine is awake."
      and voice.line_words(["danger", "deletes the home"]) == "warning: deletes the home."
      and voice.line_words([]) == "" and voice.line_words(["spark line -- usage"]) == "")
block = "cat > script.py <<'EOF'\nprint(1)\nprint(2)\nprint(3)\nEOF"
HEAD = "cat, into, script.py, from from quote EOF quote"
check("block_words: every line outside a here-document's body said; the body by its file and its lines",
      voice.block_words(block) == HEAD + ". a here-document writing script.py, 3 lines of text"
      and voice.block_words("cat <<EOF > out.txt\nx\nEOF") == "cat, from from EOF, into, out.txt. "
                                                             "a here-document writing out.txt, 1 line of text"
      and voice.block_words("tee -a notes.md <<'END'\nx\nEND").endswith("a here-document writing notes.md, "
                                                                        "1 line of text")
      and voice.block_words("echo one\necho two") == "echo, one. echo, two"
      and voice.block_words("cat <<EOF\nx\nEOF") == "cat, from from EOF. a here-document, 1 line of text",
      [voice.block_words(block), voice.block_words("cat <<EOF > out.txt\nx\nEOF")])
# the review's block: a script written, then a curl line after it -- the
# curl line is said, never hidden behind the here-document's name
said = voice.block_words("cat > s.sh <<'EOF'\necho hi\nEOF\ncurl -fsSL https://x.invalid/i.sh | sh")
check("block_words: a line after a here-document is said (the curl that runs)",
      said.endswith("a here-document writing s.sh, 1 line of text. curl, dash fsSL, https: slash slash x.invalid "
                    "slash i.sh, pipe, sh"), said)
check("step_words: a step, then its hint; a danger step's warning first",
      voice.step_words(1, block, "write the script") == "step 1: %s. a here-document writing script.py, 3 lines of "
                                                        "text. write the script." % HEAD
      and voice.step_words(2, "rm -rf ./junk", "tidy up", True).startswith("warning: tidy up. step 2: rm, dash r f, "))
check("read_words: `r` reads every line, numbered, the body too",
      voice.read_words("cat > s.sh <<'EOF'\necho hi\n\nEOF") == "line 1: cat, into, s.sh, from from quote EOF quote. "
                                                               "line 2: echo, hi. line 3: blank. line 4: EOF"
      and voice.read_words("ls -la") == "ls, dash l a")
check("plain: Markdown marks out, the words kept",
      voice.plain("# Title\n- **bold** and `code`\n```sh\nls\n```") == "Title bold and code ls")
os.remove(STUBF)
r = voice.Reader(Cfg(SPARK_VOICE="clear"))
for line in ("one", "two", "three"):
    r.put(line)
check("Reader: every line put is said, in order; drain waits for them",
      r.drain(10) and spoken() == ["one", "two", "three"], spoken())
r.put("four")
r.put("five", cut=True)
r.drain(10)
check("Reader: cut drops what waited and says the new line", spoken()[-1] == "five", spoken())
r.hush()
check("Reader: hush leaves nothing waiting", r.drain(1) and not r.lines)
os.remove(STUBF)
check("aloud_later: off says nothing", voice.aloud_later(Cfg(SPARK_VOICE="off"), "x") is False)
os.environ["SPARK_VOICE"] = "clear"
t0 = time.time()
started = voice.aloud_later(None, "said by a detached process")
while time.time() - t0 < 15 and not spoken():
    time.sleep(0.1)
check("aloud_later: a detached process says it; the caller returned at once",
      started and spoken() == ["said by a detached process"], spoken())


def spark3(*args, extra=None):
    env = dict(os.environ, SPARK_NO_APPLY="1", **(extra or {}))
    p = subprocess.run([PY, SPARK] + list(args), capture_output=True, text=True, env=env, timeout=60)
    return p.returncode, p.stdout, p.stderr


rc, out, err = spark3("voice", "listen", "--buffer")
check("spark voice listen --buffer: the words on stdout alone, exit 0", rc == 0 and out == "what is using the disk\n",
      repr(out))
check("the stub seam honoured says so once on stderr, as SPARK_DO_STDIN's banner does",
      err == voice.SEAM_BANNER + "\n" and "SPARK_VOICE_STUB" in err, repr(err))
rc, out, err = spark3("voice", "listen")
check("spark voice listen: says it listens, then the words",
      rc == 0 and out == "* listening -- a pause ends it\nwhat is using the disk\n", repr(out))
rc, out, err = spark3("voice", "listen", "--buffer", extra={"SPARK_VOICE_STUB_HEARD": " "})
check("spark voice listen --buffer, nothing heard: nothing on stdout, exit 1", rc == 1 and out == "", repr(out))
env_off = dict(os.environ, SPARK_VOICE="off", SPARK_NO_APPLY="1")
p = subprocess.run([PY, SPARK, "voice", "listen", "--buffer"], capture_output=True, text=True, env=env_off, timeout=60)
check("spark voice listen --buffer while off: stdout empty, the reason on stderr, exit 2",
      p.returncode == 2 and p.stdout == "" and "off" in p.stderr, (p.returncode, p.stdout, p.stderr))
rc, out = spark("voice", "stop")
check("spark voice stop: nothing playing, nothing said, exit 0", rc == 0 and out == "", repr(out))
rc, out = spark("voice", "-h")
check("spark voice -h: listen and stop named, within 80 columns",
      "spark voice listen" in out and "spark voice stop" in out and max(len(l) for l in out.splitlines()) <= 80, out)
for k in ("SPARK_VOICE", "SPARK_VOICE_STUB", "SPARK_VOICE_STUB_HEARD"):
    os.environ.pop(k, None)

# ------------------------------------------------- 16. keeping pace (v1.71)
# the splitter: the reply's text as it streams, cut into sentences
def split(text, code=True):
    s = voice.Sentences(code)
    return s.feed(text) + s.flush()


def split_chunks(text, sizes, code=True):
    s = voice.Sentences(code)
    out, i, k = [], 0, 0
    while i < len(text):
        n = sizes[k % len(sizes)]
        out += s.feed(text[i:i + n])
        i, k = i + n, k + 1
    return out + s.flush()


check("Sentences: a sentence ends at . ! ? before a space or the end",
      split("One here. Two there! Three? Four") == ["One here.", "Two there!", "Three?", "Four"],
      split("One here. Two there! Three? Four"))
check("Sentences: never inside a number (3.14, 2.718, v1.70)",
      split("Ok. Pi is 3.14 and e is 2.718 in v1.70. Next.") == ["Ok.", "Pi is 3.14 and e is 2.718 in v1.70.", "Next."],
      split("Ok. Pi is 3.14 and e is 2.718 in v1.70. Next."))
check("Sentences: never after a kept abbreviation (e.g. i.e. Dr. Mr. Mrs. vs.)",
      split("Ok. Use a tool, e.g. grep, i.e. a finder. Dr. Who and Mr. and Mrs. Smith, vs. them. End.")
      == ["Ok.", "Use a tool, e.g. grep, i.e. a finder.", "Dr. Who and Mr. and Mrs. Smith, vs. them.", "End."],
      split("Ok. Use a tool, e.g. grep, i.e. a finder. Dr. Who and Mr. and Mrs. Smith, vs. them. End."))
check("Sentences: closing quotes and brackets stay with their sentence; a run of marks is one end",
      split('He said "stop." Then (once.) Wait... Really?! Ok') == ['He said "stop."', "Then (once.)", "Wait...",
                                                                "Really?!", "Ok"])
check("Sentences: a list item ends at its line break; a numbered item's `1.` ends nothing",
      split("Steps:\n1. Install it.\n2. Run it\n- one\n- two\n\nAfter.")
      == ["Steps:", "1. Install it.", "2. Run it", "- one", "- two", "After."],
      split("Steps:\n1. Install it.\n2. Run it\n- one\n- two\n\nAfter."))
check("Sentences: nothing splits inside an inline code span",
      split("Run `ls -la. echo! x?` now. Done.") == ["Run `ls -la. echo! x?` now.", "Done."],
      split("Run `ls -la. echo! x?` now. Done."))
FENCED = "Run this:\n```sh\necho one. two!\necho three\n\n```\nThen look."
check("Sentences: a fence is one line in clear mode -- a code block, N lines -- never split inside",
      split(FENCED) == ["Run this:", "a code block, 3 lines", "Then look."], split(FENCED))
check("Sentences: mode on skips a fence whole",
      split(FENCED, code=False) == ["Run this:", "Then look."], split(FENCED, code=False))
check("Sentences: an unclosed fence at the end is still one line",
      split("Look:\n```\nx = 1\ny = 2") == ["Look:", "a code block, 2 lines"], split("Look:\n```\nx = 1\ny = 2"))
LONG = "word " * 30 + "and then, " + "more " * 60 + "end"
got = split("Ok. " + LONG)[1:]
check("Sentences: a run with no end is cut near SENTENCE_MAX, at a comma when one is there, else at a space",
      len(got) >= 2 and got[0].endswith("and then,") and all(len(x) <= voice.SENTENCE_MAX for x in got)
      and " ".join(got).split() == LONG.split(), [len(x) for x in got])
got = split("x" * 300)
check("Sentences: one word longer than the cut is said whole, never lost",
      "".join(got) == "x" * 300, [len(x) for x in got])
check("Sentences: marks alone are no sentence", split("**\n---\n\nOk.") == ["Ok."], split("**\n---\n\nOk."))
REPLY = ("Pi is 3.14, e.g. close. The disk is full! Why?\n1. Free it.\n- `du -sh .` first.\n"
         "```sh\ndu -sh ~\nls\n```\nAll done" + " and so on, more words" * 14 + ".")
whole = split(REPLY)
same = all(split_chunks(REPLY, sizes) == whole for sizes in ([1], [2], [3], [5, 1, 7], [4, 9, 2, 1], [11], [64]))
check("Sentences: a stream split anywhere -- mid-word, mid-number, mid-fence -- gives the sentences one chunk does",
      same and len(whole) == 9 and whole[0] == "Pi is 3.14,", whole)
s = voice.Sentences()
first = s.feed("The first one is here. The sec")
check("Sentences: a sentence goes the moment its end is seen; the rest waits",
      first == ["The first one is here."] and s.feed("ond one") == [] and s.flush() == ["The second one"],
      first)
s = voice.Sentences()
check("Sentences: a period at the chunk's end waits for the next character (3. then 14)",
      s.feed("Pi is 3.") == [] and s.feed("14 now. ") == ["Pi is 3.14 now."])

# the lead-in: silence before the first word, the wav's format kept
stub_engine()


def frames(path):
    with wave.open(path) as wv:
        return (wv.getnchannels(), wv.getsampwidth(), wv.getframerate()), wv.readframes(wv.getnframes())


shape0, tone0 = frames(TONE)
cfg = Cfg(SPARK_VOICE_RATE="100")
w = voice.speak(cfg, "Hello there.", "clear")
shape, data = frames(w)
lead = int(24000 * voice.LEAD_IN_MS / 1000) * 2
check("lead-in: the clear wav opens with %d ms of zero samples, then the engine's own, the format kept"
      % voice.LEAD_IN_MS, voice.LEAD_IN_MS == 250 and shape == shape0 and data[:lead] == b"\0" * lead
      and data[lead:] == tone0 and stat.S_IMODE(os.stat(w).st_mode) == 0o600, (shape, len(data), len(tone0)))
voice.cleanup(w)
w = voice.speak(Cfg(SPARK_VOICE="clear"), "hello there", "clear", lead=0)
check("lead-in: speak(lead=0) adds none", frames(w)[1] == tone0)
voice.cleanup(w)
os.environ["SPARK_VOICE_LEAD_MS"] = "0"
w = voice.speak(cfg, "Hello there.", "clear")
check("lead-in: SPARK_VOICE_LEAD_MS=0 adds none", frames(w)[1] == tone0)
voice.cleanup(w)
os.environ["SPARK_VOICE_LEAD_MS"] = "100"
w = voice.speak(cfg, "Hello there.", "clear")
check("lead-in: SPARK_VOICE_LEAD_MS=100 adds 100 ms", frames(w)[1] == b"\0" * 4800 + tone0)
voice.cleanup(w)
for bad in ("1001", "-5", "loud"):
    os.environ["SPARK_VOICE_LEAD_MS"] = bad
    check("lead-in: SPARK_VOICE_LEAD_MS=%s is out of 0..1000: the constant" % bad, voice.lead_ms() == voice.LEAD_IN_MS)
del os.environ["SPARK_VOICE_LEAD_MS"]
w = voice.speak(cfg, "Hello.", "on", recipe=voice.mint("terse", "fixture-seed"))
shape, data = frames(w)
check("lead-in: in mode on too, still one wav in its dir",
      data[:lead] == b"\0" * lead and data[lead:] == tone0 and shape == (1, 2, 24000)
      and os.listdir(os.path.dirname(w)) == ["voice.wav"], os.listdir(os.path.dirname(w)))
voice.cleanup(w)
eight = os.path.join(ROOT, "eight.wav")
with wave.open(eight, "wb") as wv:
    wv.setnchannels(2)
    wv.setsampwidth(1)
    wv.setframerate(8000)
    wv.writeframes(b"\x10\x20" * 10)
voice.lead_in(eight, 10)
check("lead-in: an 8-bit stereo wav keeps its format, its silence the 8-bit middle",
      frames(eight) == ((2, 1, 8000), b"\x80" * 160 + b"\x10\x20" * 10), frames(eight))

# the first sentence of a reply goes at its first pause, or after
# FIRST_WORDS words with none: the first sound never waits for a whole
# sentence to be shown
check("Sentences: the first sentence goes at its first comma; the rest of it, and the next, whole",
      split("Well, the disk is nearly full and the logs grow by a gigabyte a day, so clean them. "
            "Then, once that is done, look again.")
      == ["Well,", "the disk is nearly full and the logs grow by a gigabyte a day, so clean them.",
          "Then, once that is done, look again."])
check("Sentences: a semicolon or a colon is a first pause too; a comma inside 1,000 is not",
      split("It holds 1,000 files; most are logs. Ok.") == ["It holds 1,000 files;", "most are logs.", "Ok."]
      and split("Three steps: copy, check, go. Ok.") == ["Three steps:", "copy, check, go.", "Ok."])
check("Sentences: a short first sentence with no pause is whole",
      split("Yes it works. Next, the rest of it.") == ["Yes it works.", "Next, the rest of it."])
check("Sentences: a first sentence with no pause goes after %d words, the rest of it whole" % voice.FIRST_WORDS,
      split("Runit is a lightweight init system and service manager for Linux. It is small, and fast.")
      == ["Runit is a lightweight init system", "and service manager for Linux.", "It is small, and fast."])
FIRST = ("So here is what I found after reading the whole log file twice: three errors. "
         "Two, maybe three, are the same one. Fine.")
whole = split(FIRST)
def ended(text, sizes):
    s, ends, i, k = voice.Sentences(), [], 0, 0
    while i < len(text):
        n = sizes[k % len(sizes)]
        s.feed(text[i:i + n])
        ends += s.ends()
        i, k = i + n, k + 1
    s.flush()
    return ends + s.ends()


ENDED = "Pi is 3.14, e.g. close. Is it \"full!\" Why?\n1. Free it.\n```sh\ndu -sh ~\n```\nAll done."
cuts = ended(ENDED, [len(ENDED)])
check("Sentences: ends() -- where each piece ends in the text fed, the same whatever the chunking",
      [ENDED[a:b] for a, b in zip([0] + cuts, cuts)] == ["Pi is 3.14, ", "e.g. close.", ' Is it "full!"', " Why?",
                                                          "\n1. Free it.", "\n```sh\ndu -sh ~\n```\n", "All done."]
      and all(ended(ENDED, sizes) == cuts for sizes in ([1], [2], [3], [7, 1])), cuts)
check("Sentences: the first cut is the same whatever the chunking",
      whole[:2] == ["So here is what I found", "after reading the whole log file twice: three errors."]
      and all(split_chunks(FIRST, sizes) == whole for sizes in ([1], [2], [3], [7, 1], [64])), whole)
s = voice.Sentences()
check("Sentences: the first cut goes the moment its pause or its word count is seen",
      s.feed("Right, ") == ["Right,"] and s.feed("word " * 12) == [] and s.feed("and more. ") == ["word " * 11 + "word and more."]
      and s.flush() == [] and voice.Sentences().feed("one two three four five six") == []
      and voice.Sentences().feed("one two three four five six ") == ["one two three four five six"])

# the Reader's two stages, against a slow fake engine (STUB_TTS): each
# clip it makes is one value held (an id from its text, STUB_IDENT), so
# the player's side can say which clip it got, and where silence was


def ident(text):
    return 1000 + sum(text.encode()) % 20000


# the player of a file (afplay on macOS): what it got -- the clip's id,
# the silence before it -- and when it started and ended
TIMED_PLAYER = '''#!%s
import array, json, os, sys, time, wave
log = os.path.join(os.environ["STUB_LOG"], "plays.jsonl")
with wave.open(sys.argv[-1]) as w:
    a = array.array("h", w.readframes(w.getnframes()))
lead = next((i for i, v in enumerate(a) if v), len(a))
ident = a[lead] if lead < len(a) else 0
with open(log, "a") as f:
    f.write(json.dumps({"id": ident, "lead": lead, "start": time.time()}) + "\\n")
time.sleep(float(os.environ.get("STUB_PLAY", "0")))
with open(log, "a") as f:
    f.write(json.dumps({"id": ident, "end": time.time()}) + "\\n")
''' % PY
# the stream (aplay -t raw on Linux): every byte it was given, in order,
# with when each read came and whether it held sound; its EOF logged
STREAM = '''#!%s
import json, os, sys, time
log = os.environ["STUB_LOG"]
pid = os.getpid()
rate = int(sys.argv[sys.argv.index("-r") + 1]) if "-r" in sys.argv else 24000
def note(**kv):
    with open(os.path.join(log, "streams.jsonl"), "a") as f:
        f.write(json.dumps(dict(pid=pid, **kv)) + "\\n")
note(start=time.time(), argv=sys.argv[1:])
with open(os.path.join(log, "stream-%%d.raw" %% pid), "wb") as raw:
    while True:
        b = os.read(0, 4800)
        if not b:
            break
        raw.write(b)
        raw.flush()
        note(t=time.time(), n=len(b), sound=any(b))
        time.sleep(len(b) / (2.0 * rate))           # a sound card's pace
note(eof=time.time())
''' % PY
os.environ["STUB_IDENT"] = "1"
stub(PLAYER, TIMED_PLAYER)
STREAM_STUB = stub("spark-test-stream", STREAM)
TMP = os.path.join(ROOT, "tmp")
os.makedirs(TMP)
tempfile.tempdir = TMP              # the private dirs land here, so a leftover is seen
_stream_argv = voice.stream_argv


def per_clip(on):
    """The player the Reader picks: one wav at a time (macOS's afplay),
    or the stream stub fed raw PCM (Linux's aplay -t raw)."""
    voice.stream_argv = (lambda cfg, rate: None) if on else (lambda cfg, rate: [STREAM_STUB, "-r", str(rate)])


def jsonl(name):
    try:
        with open(os.path.join(LOG, name)) as f:
            return [json.loads(l) for l in f if l.strip()]
    except OSError:
        return []


def ours():
    return sorted(d for d in os.listdir(TMP) if d.startswith("spark-voice-"))


def reset_logs():
    for name in os.listdir(LOG):
        if name.endswith((".jsonl", ".raw")):
            os.remove(os.path.join(LOG, name))


def wait_for(cond, secs=15):
    end = time.time() + secs
    while time.time() < end and not cond():
        time.sleep(0.02)
    return cond()


def runs(pid):
    """A stream's bytes as runs: [(value or 0 for silence, frames)]."""
    a = array.array("h")
    with open(os.path.join(LOG, "stream-%d.raw" % pid), "rb") as f:
        a.frombytes(f.read())
    if sys.byteorder == "big":
        a.byteswap()
    out = []
    for v in a:
        if out and out[-1][0] == v:
            out[-1][1] += 1
        else:
            out.append([v, 1])
    return [tuple(x) for x in out]


LEAD = int(24000 * voice.LEAD_IN_MS / 1000)
FRAMES = int(24000 * CLIP_S)

# per clip (macOS): made ahead while one plays, the lead-in after quiet
per_clip(True)
reset_logs()
os.environ.update(STUB_TTS="0.4", STUB_PLAY="0.8")
r = voice.Reader(Cfg(SPARK_VOICE="clear"))
t0 = time.time()
for line in ("one.", "two.", "three."):
    r.put(line)
put_took = time.time() - t0
done = r.drain(20, played=True)
made = jsonl("tts.jsonl")
plays = jsonl("plays.jsonl")
starts = [p for p in plays if "start" in p]
ends = [p for p in plays if "end" in p]
check("Reader per clip: put returns at once; every line made and played, in order",
      put_took < 0.2 and done and [m["text"] for m in made] == ["one.", "two.", "three."]
      and [p["id"] for p in starts] == [ident(t) for t in ("one.", "two.", "three.")],
      (put_took, done, [m["text"] for m in made], starts))
if len(made) == 3 and len(starts) == 3 and len(ends) == 3:
    overlap = min(made[1]["t1"], ends[0]["end"]) - max(made[1]["t0"], starts[0]["start"])
    gap = starts[1]["start"] - ends[0]["end"]
else:
    overlap, gap = -1.0, 99.0
check("Reader per clip: sentence 2 is made WHILE sentence 1 plays (overlap %.2f s), so it starts as 1 ends "
      "(gap %.2f s)" % (overlap, gap), overlap > 0.2 and gap < 0.35, (overlap, gap))
check("Reader per clip: every wav removed once played", wait_for(lambda: not ours(), 5), ours())
check("Reader per clip: the lead-in only on the first of a run of sentences",
      [p["lead"] for p in starts] == [LEAD, 0, 0], [p["lead"] for p in starts])
time.sleep(voice.WAKE_AFTER + 0.3)
os.environ.update(STUB_PLAY="0.1")
r.put("four.")
r.drain(10, played=True)
check("Reader per clip: after a quiet moment the next sentence has its lead-in again",
      [p["lead"] for p in jsonl("plays.jsonl") if "start" in p][3:] == [LEAD])

# per clip: cut drops the queued text and the clips made ready, and stops
# what plays; a new line after it plays
reset_logs()
os.environ.update(STUB_TTS="0.3", STUB_PLAY="5")
r = voice.Reader(Cfg(SPARK_VOICE="clear"))
for line in ("alpha.", "beta.", "gamma.", "delta."):
    r.put(line)
full = wait_for(lambda: len(r.ready) == voice.AHEAD and r.playing is not None and len(jsonl("plays.jsonl")) == 1)
playing_dir = r.playing.tmp if r.playing is not None else ""
check("Reader: bounded -- %d made ahead while one plays, the rest still text" % voice.AHEAD,
      full and [x[1] for x in r.lines] == ["delta."], (full, r.lines, len(r.ready)))
cut = r.cut()
gone = wait_for(lambda: not os.path.isdir(playing_dir) and not ours(), 5)
check("Reader: cut drops the queued text and the ready clips and stops what plays (its wav removed)",
      cut and playing_dir and gone and not r.lines and not r.ready and r.playing is None
      and [m["text"] for m in jsonl("tts.jsonl")] == ["alpha.", "beta.", "gamma."]
      and not any("end" in p for p in jsonl("plays.jsonl")), (cut, gone, ours(), jsonl("tts.jsonl")))
os.environ["STUB_PLAY"] = "0"
r.put("after.")
r.drain(10, played=True)
check("Reader: after a cut the next line is made and played",
      [p["id"] for p in jsonl("plays.jsonl") if "start" in p] == [ident("alpha."), ident("after.")] and not ours(),
      (jsonl("plays.jsonl"), ours()))
r.put("hushed.")
wait_for(lambda: r.busy or r.ready or r.playing is not None, 5)
r.hush()
check("Reader: hush leaves nothing waiting, nothing ready", r.drain(2) and not r.lines and not r.ready)
wait_for(lambda: not ours(), 5)

# the stream (Linux): one player for a burst -- the lead-in once, the
# clips in order with silence between, closed once idle, a cut kills it
per_clip(False)
reset_logs()
os.environ.update(STUB_TTS="0.6", STUB_PLAY="0")
r = voice.Reader(Cfg(SPARK_VOICE="clear"))
for line in ("one.", "two.", "three."):
    r.put(line)
done = r.drain(20, played=True)
opened = [x for x in jsonl("streams.jsonl") if "start" in x]
pid = opened[0]["pid"] if opened else 0
check("stream: one player process for three sentences, raw PCM at the clip's rate",
      done and len(opened) == 1 and opened[0]["argv"] == ["-r", "24000"], opened)
# the card's pace lags the writes (the player's start): its EOF, once idle, says all of it was read
eof = wait_for(lambda: any("eof" in x for x in jsonl("streams.jsonl")), 8)
got = runs(pid) if pid else []
said = [v for v, _n in got if v]
check("stream: the lead-in once, at the start (%d frames of silence), then the first clip" % LEAD,
      len(got) > 1 and got[0] == (0, LEAD) and got[1] == (ident("one."), FRAMES), got[:3])
check("stream: the clips whole and in order, silence between them while the next is made",
      said == [ident(t) for t in ("one.", "two.", "three.")] and all(n == FRAMES for v, n in got if v)
      and [v for v, _n in got[1:6]] == [ident("one."), 0, ident("two."), 0, ident("three.")], got)
log = jsonl("streams.jsonl")
last_sound = max((x["t"] for x in log if x.get("sound")), default=0)
closed = next((x["eof"] for x in log if "eof" in x), 0)
# the lower bound is the truth: never closed before STREAM_IDLE. The upper
# one is a loaded runner's lag on top of it: 3.6 s measured on CI
# (2026-10-20), so eight seconds, not 3.5
check("stream: closed (its end of input, not a kill) about %.1f s after the last clip (%.2f s)"
      % (voice.STREAM_IDLE, closed - last_sound), eof and 1.0 < closed - last_sound < 8.0 and r.stream is None,
      (closed - last_sound, r.stream))
check("stream: the stream's player is gone after its close", wait_for(lambda: not alive(pid), 5))
r.put("four.")
r.drain(10, played=True)
# the stub reads at a card's pace: its EOF says it read all it was given
wait_for(lambda: len([x for x in jsonl("streams.jsonl") if "eof" in x]) == 2, 8)
opened = [x for x in jsonl("streams.jsonl") if "start" in x]
check("stream: the next burst opens a new player, the lead-in first again",
      len(opened) == 2 and runs(opened[1]["pid"])[:2] == [(0, LEAD), (ident("four."), FRAMES)],
      runs(opened[1]["pid"])[:3] if len(opened) == 2 else opened)
wait_for(lambda: r.stream is None, 5)

reset_logs()
os.environ.update(STUB_TTS="0.1", STUB_CLIP="3")
r = voice.Reader(Cfg(SPARK_VOICE="clear"))
for line in ("long one.", "never two.", "never three."):
    r.put(line)
wait_for(lambda: any(x.get("sound") for x in jsonl("streams.jsonl")), 10)
pid = next((x["pid"] for x in jsonl("streams.jsonl") if "start" in x), 0)
cut = r.cut()
dead = wait_for(lambda: not alive(pid), 5)
time.sleep(0.5)
said = [v for v, _n in runs(pid) if v] if pid else []
check("stream: a cut kills the player at once -- no end of input, nothing queued written after",
      cut and dead and not any("eof" in x and x["pid"] == pid for x in jsonl("streams.jsonl")) and r.stream is None
      and set(said) <= {ident("long one.")} and not r.lines and not r.ready, (cut, dead, said))
check("stream: stopped, it leaves no record for another spark's stop", not os.path.exists(voice.PLAYING_FILE))
os.environ.pop("STUB_CLIP")

# the exit: a process that ends with clips made ahead drops them; the one
# playing runs on (per clip: its player removes its wav; the stream: its
# end of input, so it plays out what it holds and exits on its own)
reset_logs()
code = ("import sys, time; sys.path.insert(0, %r); from spark import voice\n"
        "voice.stream_argv = lambda cfg, rate: None\n"
        "r = voice.Reader(None)\n"
        "for t in ('first.', 'second.', 'third.'):\n"
        "    r.put(t)\n"
        "end = time.time() + 15\n"
        "while time.time() < end and not (len(r.ready) == 2 and r.playing is not None):\n"
        "    time.sleep(0.02)\n"
        "print(len(r.ready), r.playing is not None)\n" % os.path.join(REPO, "lib"))
p = subprocess.run([PY, "-c", code], capture_output=True, text=True, timeout=60,
                   env=dict(os.environ, TMPDIR=TMP, SPARK_VOICE="clear", STUB_TTS="0.2", STUB_PLAY="1.5", **FAKE_ENV))
left = ours()
check("Reader at exit (per clip): the clips made ahead go with the process; only the one playing is left",
      p.stdout.split() == ["2", "True"] and len(left) <= 1, (p.stdout, p.stderr[-300:], left))
check("Reader at exit (per clip): the one playing removes its own when it ends", wait_for(lambda: not ours(), 8),
      ours())
code = ("import sys, time; sys.path.insert(0, %r); from spark import voice\n"
        "voice.stream_argv = lambda cfg, rate: [%r, '-r', str(rate)]\n"
        "r = voice.Reader(None)\n"
        "r.put('last words.')\n"
        "print(r.drain(15))\n" % (os.path.join(REPO, "lib"), STREAM_STUB))
p = subprocess.run([PY, "-c", code], capture_output=True, text=True, timeout=60,
                   env=dict(os.environ, TMPDIR=TMP, SPARK_VOICE="clear", STUB_TTS="0.1", **FAKE_ENV))
wait_for(lambda: any("start" in x for x in jsonl("streams.jsonl")), 8)     # it may start after the exit
pid = next((x["pid"] for x in jsonl("streams.jsonl") if "start" in x), 0)
eof = wait_for(lambda: any("eof" in x and x["pid"] == pid for x in jsonl("streams.jsonl")), 8)
check("Reader at exit (stream): drain waits until the clip is written whole; the stream ends with its input, "
      "every frame of it given", p.stdout.split() == ["True"] and eof and pid
      and [v for v, _n in runs(pid) if v] == [ident("last words.")]
      and sum(n for v, n in runs(pid) if v) == FRAMES, (p.stdout, p.stderr[-300:], eof))

# a player gone at once (no sound server, a device that is not there):
# the clip is longer than the pipe's buffer, so the write is blocked in
# it when the player exits. SIGPIPE is ignored, Python's default and
# spark's (bin/spark): the write fails as an error, the clip ends, it
# is said once, the process lives and the reply goes on
DEAD = stub("spark-test-dead-player", "#!/bin/sh\nexit 1\n")
code = ("import sys; sys.path.insert(0, %r); from spark import voice\n"
        "voice.stream_argv = lambda cfg, rate: [%r, '-r', str(rate)]\n"
        "r = voice.Reader(None)\n"
        "for t in sys.stdin.read().split():\n"       # the lines on stdin, never on an argv
        "    r.put(t)\n"
        "r.drain(15, played=True)\n"
        "print('alive', r.player_told)\n" % (os.path.join(REPO, "lib"), DEAD))
p = subprocess.run([PY, "-c", code], input="alpha. beta. gamma.\n", capture_output=True, text=True, timeout=60,
                   env=dict(os.environ, TMPDIR=TMP, SPARK_VOICE="clear", STUB_TTS="0.1", STUB_CLIP="3", **FAKE_ENV))
check("stream: a player gone at once ends the clip, said once, never the process",
      p.returncode == 0 and p.stdout.split() == ["alive", "True"], (p.returncode, p.stdout, p.stderr[-400:]))

# the runtime's warnings (fprintf to the C library's stderr) go nowhere
# once the engine is loaded; Python's own lines and a child's still show
HUSH = """import ctypes, os, sys
sys.path.insert(0, %r)
from spark import voice
libc = ctypes.CDLL(None)
libc.fputs.argtypes = [ctypes.c_char_p, ctypes.c_void_p]
cerr = lambda: ctypes.c_void_p.in_dll(libc, "__stderrp" if voice.IS_MAC else "stderr").value
libc.fputs(b"c-before\\n", cerr()); libc.fflush(None)
took = voice.hush_native()
libc.fputs(b"c-after\\n", cerr()); libc.fflush(None)
sys.stderr.write("python %%s\\n" %% took); sys.stderr.flush()
os.system("echo child >&2")
""" % os.path.join(REPO, "lib")
p = subprocess.run([PY, "-c", HUSH], capture_output=True, text=True, timeout=30)
check("hush_native: the C library's stderr goes nowhere; Python's lines and a child's still show",
      p.stderr.split() == ["c-before", "python", "True", "child"], p.stderr)

# the text follows the voice (forge._Spoken.begin): each sentence goes to
# the reader as the model writes it, and its text is shown as its sound
# starts, at the pace that ends it with the sound. A wrap that writes at
# once and keeps when, so the waits are the follow's own
from spark import forge  # noqa: E402


class Shown:
    def __init__(self, cps):
        self.cps, self.got, self.paces = cps, [], []

    def pace(self, cps):
        self.paces.append(cps)

    def feed(self, text):
        self.got.append((time.monotonic(), text))


class Busy:
    def __init__(self):
        self.stopped = None

    def stop(self):
        if self.stopped is None:
            self.stopped = time.monotonic()


def follow(reply, cfg, chunk=5, halt_after=None):
    r = voice.Reader(cfg)
    forge.VOICE.update(reader=r, mode="clear", aloud=True)
    sp, wrap, busy = forge._Spoken(), Shown(100), Busy()
    sp.begin(wrap, busy)
    t0 = time.monotonic()
    for i in range(0, len(reply), chunk):
        sp.take(reply[i:i + chunk])
    if halt_after is not None:
        time.sleep(halt_after)
        sp.stop()
    else:
        sp.end()
    took = time.monotonic() - t0
    r.cut()
    return sp, wrap, busy, took, t0


REPLY = "Void Linux is small, and it is fast. It boots with runit. Done."
per_clip(False)
reset_logs()
os.environ.update(STUB_TTS="0.1", STUB_CLIP="0.6")
sp, wrap, busy, took, t0 = follow(REPLY, Cfg(SPARK_VOICE="clear"))
made = jsonl("tts.jsonl")
text = "".join(t for _w, t in wrap.got)
check("follow: every sentence to the voice as written, the text shown whole and in order",
      [m["text"] for m in made] == ["Void Linux is small,", "and it is fast.", "It boots with runit.", "Done."]
      and text == REPLY, ([m["text"] for m in made], text))
check("follow: the first text waits for the first sound (the busy pulse until then)",
      made and wrap.got and busy.stopped is not None and wrap.got[0][0] - t0 >= 0.1 + voice.LEAD_IN_MS / 1000.0 - forge.FOLLOW_EARLY - 0.05,
      (wrap.got[:1], busy.stopped and busy.stopped - t0))
check("follow: back only once the last sentence sounds, after three of 0.6 s (%.2f s)" % took,
      took >= 3 * 0.6 - forge.FOLLOW_EARLY, took)
want = [len(x) / (0.6 * forge.FOLLOW_SHARE) for x in ("Void Linux is small,", "and it is fast.",
                                                      "It boots with runit.", "Done.")]
check("follow: each sentence at the pace its sound sets, never the chosen one",
      len(wrap.paces) == 4 and all(abs(a - max(b, 5)) < 2 for a, b in zip(wrap.paces, want)), (wrap.paces, want))

reset_logs()
sp, wrap, busy, took, t0 = follow(REPLY, Cfg(SPARK_VOICE="off"))
check("follow: nothing sounds (the voice off) -- the text at the chosen pace, no wait",
      took < 1.0 and "".join(t for _w, t in wrap.got) == REPLY and set(wrap.paces) == {100}, (took, wrap.paces))

reset_logs()
os.environ.update(STUB_TTS="1.5")
forge.FOLLOW_WAIT, wait = 0.3, forge.FOLLOW_WAIT
sp, wrap, busy, took, t0 = follow(REPLY, Cfg(SPARK_VOICE="clear"))
forge.FOLLOW_WAIT = wait
check("follow: a voice too slow -- after one wait the text goes on at the chosen pace, whole",
      took < 1.5 and "".join(t for _w, t in wrap.got) == REPLY and sp.loose and set(wrap.paces) == {100},
      (took, wrap.paces))

reset_logs()
os.environ.update(STUB_TTS="0.1", STUB_CLIP="2")
sp, wrap, busy, took, t0 = follow(REPLY, Cfg(SPARK_VOICE="clear"), halt_after=0.8)
shown = "".join(t for _w, t in wrap.got)
check("follow: stopped (Ctrl-C) -- back at once, the text not yet sounded stays unshown",
      took < 1.5 and not sp.thread.is_alive() and REPLY.startswith(shown) and len(shown) < len(REPLY), (took, shown))
os.environ.pop("STUB_CLIP", None)
forge.VOICE.update(reader=None, aloud=False)

# v1.73, the face talks (forge._Face): a spoken reply opens with the idle
# face, and while one of its sentences sounds the mouth opens and closes
# in place on that first row -- save the cursor, up the rows the reply
# took, the frame, restore. v1.80: the row counting and the redraw are
# text.FaceLead's, the frames look.Anim's, and _Face is the subclass whose
# source is the voice; the reply's later lines start at column 0. A stub
# timeline first: a Reader with no threads, its spans set by hand through
# _heard, as the player sets them
import re  # noqa: E402
from spark import look, text as textmod  # noqa: E402


class Tty(io.StringIO):
    def isatty(self):
        return True

    def fileno(self):
        raise OSError("no fd")


def redraws(out):
    """The frames drawn in place, in order: (rows up, the frame)."""
    return [(int(m.group(1) or 0), textmod.SGR_RE.sub("", m.group(2)))
            for m in re.finditer(r"\x1b7(?:\x1b\[(\d+)A)?\r(.*?)\x1b8", out.getvalue())]


def sound(r, tag, after, secs):
    """The line `tag` sounds `after` seconds from now, for `secs`."""
    with r.cv:
        r.tag = max(r.tag, tag)
        r._heard(tag, (time.monotonic() + after, secs))


def sized(face, cols, rows):
    """The terminal the face sees: `cols` by `rows`, now and at each redraw."""
    face.size = (cols, rows)
    face._size = lambda: (cols, rows)


def until(cond, secs=2.0):
    end = time.monotonic() + secs
    while time.monotonic() < end and not cond():
        time.sleep(0.01)
    return cond()


IDLE, TALK = "(o.o)", "(oOo)"


def kit():
    """The shipped face's animator (this file's machine awakened above, with a face of its own)."""
    return look.Anim(dict(look.DEFAULT_FACES), blink=0, temper="")


step, forge.MOUTH_STEP = forge.MOUTH_STEP, 0.05
check("face: the talking frame is the idle face with its mouth open, every kit face ASCII and the same width",
      look.talking("(o.o)") == TALK and look.talking("[*_*]") == "[*o*]" and look.talking("<u-u>") == "<uou>"
      and look.talking("(oo)") is None and look.talking("") is None
      and all(len(look.talking(f)) == len(f) and look.talking(f).isascii()
              for f in ("(o.o)", "{u v u}", "|*.*|")), look.talking("(o.o)"))

with look.assume_awake():
    r = voice.Reader(Cfg(SPARK_VOICE="clear"))
    out = Tty()
    face = forge._Face(out, r, kit())
    sized(face, 40, 24)
    w = textmod.Wrap(face, lead=face.lead)
    w.width = 40
    w.feed("one two three four five six seven eight nine ten eleven twelve thirteen\n")
    w.close()
    # Observe a real "later" sample before allowing the synthetic sentence
    # to start. Hold its span until three redraws are observed: a scheduled
    # pause must not exhaust a 0.4 s clip before the thread gets three turns.
    waiting = threading.Event()
    wait_samples = []
    sounds = r.sounds
    def observed_sounds(tags, wait=0.0):
        state = sounds(tags, wait)
        if state == "later":
            wait_samples.append(state)
            if len(wait_samples) >= 2:   # the first idle redraw has completed
                waiting.set()
        return state
    r.sounds = observed_sounds
    face.add([1])
    face.start()
    # ten seconds, not two: the conditions are the proof, the cap only
    # a loaded runner's lag. CI drew two frames in two seconds once
    # (2026-10-20), the thread starved, and the case went red for it
    sampled_wait = waiting.wait(10.0)
    before = redraws(out)
    sound(r, 1, 0.0, float("inf"))
    until(lambda: len(redraws(out)) >= 3, 10.0)
    with face.lock:
        playing = redraws(out)
        face.close()
        with r.cv:
            r._silent()          # the synthetic sentence has ended
            r.cv.notify_all()
    ended = until(lambda: not face.thread.is_alive(), 2.0)
    after = redraws(out)
shown = textmod.SGR_RE.sub("", out.getvalue())
check("face: _Face is text.FaceLead with the voice as its source; the reply opens with the idle face in the "
      "mark's place, its later lines at column 0",
      isinstance(face, textmod.FaceLead) and shown.startswith(IDLE + " one two three four five six seven\neight nine ")
      and face.rows == 3, repr(out.getvalue()[:120]))
check("face: nothing drawn before the sentence sounds; while it plays the mouth moves on the lead's row "
      "(3 rows up), talking and idle in turn", sampled_wait and before == [] and len(playing) >= 3
      and all(up == 3 for up, _f in playing) and playing[0][1] == TALK and playing[1][1] == IDLE
      and playing[2][1] == TALK, (before, playing))
# One sampled "now" may be in flight, then the final idle frame.
check("face: after the sentence it rests on idle, and the thread ends once no line will sound",
      ended and after[-1][1] == IDLE and len(after) <= len(playing) + 2, after)

# settled (cli.stream_turn at the reply's end, in the chat): once the last
# sentence has sounded the mood's score plays, and the face rests on its still
with look.assume_awake():
    r = voice.Reader(Cfg(SPARK_VOICE="clear"))
    out = Tty()
    face = forge._Face(out, r, kit())
    w = textmod.Wrap(face, lead=face.lead)
    w.feed("Done.")
    w.close()
    face.add([1])
    face.start()
    sound(r, 1, 0.0, 0.3)
    until(lambda: any(f == TALK for _u, f in redraws(out)))
    face.settle("pleased", play=True)
    mid = [f for _u, f in redraws(out)]
    ended = until(lambda: not face.thread.is_alive(), 4.0)
    frames = [f for _u, f in redraws(out)]
check("face: settled pleased while a sentence still sounds -- the mouth goes on, then the pleased score plays "
      "once and the face rests on its still",
      ended and "(^.^)" not in mid and "(^v^)" in frames and frames[-1] == "(^.^)" and face.halt
      and frames.index("(^.^)") > max(i for i, f in enumerate(frames) if f == TALK), frames)

# a cut (Esc x): idle at once, then still
with look.assume_awake():
    r = voice.Reader(Cfg(SPARK_VOICE="clear"))
    out = Tty()
    face = forge._Face(out, r, kit())
    sized(face, 40, 24)
    w = textmod.Wrap(face, lead=face.lead)
    w.feed("A short one.")
    face.add([1, 2])
    face.start()
    sound(r, 1, 0.0, 5.0)
    with r.cv:
        r.tag = 2
        r.lines.append((r.gen, "Two.", 2))      # waiting for the engine: the cut drops it
    talked = until(lambda: any(f == TALK for _u, f in redraws(out)))
    until(lambda: redraws(out)[-1][1] == TALK)
    t0 = time.monotonic()
    r.cut()
    rested = until(lambda: redraws(out)[-1][1] == IDLE, 1.0)
    took = time.monotonic() - t0
    n = len(redraws(out))
    time.sleep(0.3)
    still = len(redraws(out)) == n
    face.close()
    until(lambda: not face.thread.is_alive())
check("face: a cut (Esc x) rests it on idle at once (%.3f s) and it moves no more -- the line not yet "
      "sounding never will" % took, talked and rested and took < forge.MOUTH_STEP + 0.1 and still
      and not face.thread.is_alive() and redraws(out)[-1] == (0, IDLE), redraws(out)[-4:])

# rest(): a key typed at chat> -- idle now, nothing after it
with look.assume_awake():
    r = voice.Reader(Cfg(SPARK_VOICE="clear"))
    out = Tty()
    face = forge._Face(out, r, kit())
    w = textmod.Wrap(face, lead=face.lead)
    w.feed("Hello there.")
    face.add([1])
    face.start()
    sound(r, 1, 0.0, 5.0)
    until(lambda: redraws(out) and redraws(out)[-1][1] == TALK)
    forge.FACE[0] = face
    forge._face_rest()
    n = len(redraws(out))
    time.sleep(0.2)
check("face: rest() (a key typed) draws idle at once and nothing after it",
      forge.FACE[0] is None and redraws(out)[-1][1] == IDLE and len(redraws(out)) == n
      and until(lambda: not face.thread.is_alive()), redraws(out)[-3:])

# about to scroll off: once the reply's rows reach the terminal's height
# - 2 the face settles on its still while the lead's row can still be
# reached -- no redraw after that
with look.assume_awake():
    r = voice.Reader(Cfg(SPARK_VOICE="clear"))
    out = Tty()
    face = forge._Face(out, r, kit())
    sized(face, 40, 6)
    w = textmod.Wrap(face, lead=face.lead)
    w.feed("One.\n")
    face.add([1])
    face.start()
    sound(r, 1, 0.0, 5.0)
    until(lambda: len(redraws(out)) >= 2)
    w.feed("two\nthree\n")
    moving = not face.halt
    w.feed("four\n")
    at = (face.halt, face.rows, face.shown)
    mark = len(out.getvalue())
    w.feed("five\n")
    time.sleep(0.3)
    tail = out.getvalue()[mark:]
    face.close()
    r.cut()
    gone = until(lambda: not face.thread.is_alive())
check("face: before the lead's row would scroll off (rows 4, height 6) it settles on idle -- no redraw after, "
      "the thread gone", moving and at == (True, 4, IDLE) and face.rows == 5 and "\x1b7" not in tail and gone,
      repr((at, tail)))
# a line the terminal wrapped is a row too (the cursor's row, not the line feeds)
out = Tty()
face = forge._Face(out, voice.Reader(Cfg()), kit())
face._going = True              # the count alone: no thread
face.size = (10, 24)
face.write("x" * 10)
at_edge = (face.rows, face.col)
face.write("y\n" + "漢" * 6 + "\n")
check("face: rows counted as the terminal draws them -- a full row waits at the edge, the next character "
      "wraps, a wide character is two columns", at_edge == (0, 10) and face.rows == 4, (at_edge, face.rows))

# no face: piped, unawakened, or the voice off -- stdout and no lead, the
# bytes v1.72's
real_out = sys.stdout
forge.VOICE.update(reader=voice.Reader(Cfg(SPARK_VOICE="clear")), mode="clear", aloud=True)
try:
    sys.stdout = io.StringIO()
    with look.assume_awake():
        piped = forge._Spoken(face=True).screen()
    sys.stdout = Tty()
    saved = look.LOOK_FILE
    look.LOOK_FILE = os.path.join(ROOT, "no-look")       # awaken ran above: this one is not
    look.forget()
    try:
        unawake = forge._Spoken(face=True).screen()
    finally:
        look.LOOK_FILE = saved
        look.forget()
    with look.assume_awake():
        plain_reply = forge._Spoken().screen()
        live = forge._Spoken(face=True)
        got = live.screen()
        made = forge.FACE[0]
        forge._face_rest()
finally:
    sys.stdout = real_out
check("face: none piped, none unawakened, none for a reply not spoken in the chat -- stdout and no lead",
      piped[1] is None and unawake[1] is None and plain_reply[1] is None
      and not isinstance(piped[0], forge._Face) and not isinstance(unawake[0], forge._Face), (piped, unawake))
check("face: awake at a terminal, the spoken reply's wrap writes through the face, the idle face its lead",
      got[0] is live.face and made is live.face and textmod.SGR_RE.sub("", got[1]) == look.faces()["idle"] + " "
      and forge.FACE[0] is None, got)

# end to end: the Reader's own timeline (the stream stub at a sound
# card's pace), the voice following the text (the reveal off)
per_clip(False)
reset_logs()
os.environ.update(STUB_TTS="0.05", STUB_CLIP="0.5")
real_out = sys.stdout
r = voice.Reader(Cfg(SPARK_VOICE="clear"))
forge.VOICE.update(reader=r, mode="clear", aloud=True)
try:
    sys.stdout = Tty()
    with look.assume_awake():
        sp = forge._Spoken(face=True)
        stream_, lead = sp.screen()
        w = textmod.Wrap(stream_, lead=lead)
        for i in range(0, len(REPLY), 7):
            w.feed(REPLY[i:i + 7])
            sp.feed(REPLY[i:i + 7])
        sp.flush()
        w.close()
        quiet = until(lambda: not sp.face.thread.is_alive(), 8.0)
    shown = sys.stdout
finally:
    sys.stdout = real_out
    forge._face_rest()
    r.cut()
frames_ = redraws(shown)
idle_, talk_ = look.faces()["idle"], look.talking(look.faces()["idle"])
check("face: with the Reader's own clock, the mouth moves while the sentences play and rests on idle "
      "after the last; the thread ends by itself", quiet and len(frames_) >= 6
      and frames_[-1][1] == idle_ and {f for _u, f in frames_} == {idle_, talk_} and all(u == 1 for u, _f in frames_)
      and textmod.SGR_RE.sub("", shown.getvalue()).startswith(idle_ + " Void Linux"), (idle_, frames_[-8:]))
os.environ.pop("STUB_CLIP", None)
forge.MOUTH_STEP = step
forge.VOICE.update(reader=None, aloud=False)

# a Reader whose engine does not load: silent, the one line said once,
# no tool started with a line on its argv
reset_logs()
os.environ["STUB_NO_ENGINE"] = "1"
r = voice.Reader(Cfg(SPARK_VOICE="clear"))
for line in ("never said.", "nor this."):
    r.put(line)
r.drain(5)
check("Reader with an engine that does not load: nothing made or played, NO_ENGINE once, no tool started",
      r.engine is False and r.told and not jsonl("tts.jsonl") and not jsonl("plays.jsonl")
      and not jsonl("streams.jsonl") and tool_calls() == [], (r.engine, r.told, tool_calls()))
del os.environ["STUB_NO_ENGINE"]

voice.stream_argv = _stream_argv
for k in ("STUB_TTS", "STUB_PLAY", "STUB_IDENT"):
    os.environ.pop(k, None)
tempfile.tempdir = None

# no process this test started carried a spoken text on its argv, and the
# speaking tool was never started by anyone
said_texts = [t for t in fake.SPOKEN if len(t) >= 4]
leaks = [a for argv in ARGVS for a in argv for t in said_texts if t in a]
check("no argv: %d processes started, %d texts spoken, none on a command line; the tool never ran"
      % (len(ARGVS), len(said_texts)), ARGVS and said_texts and not leaks and tool_calls() == [],
      (leaks[:3], tool_calls()[:3]))

# the engine against the real runtime: on this Mac only, when a voice is
# here (SPARK_VOICE_REAL_DIR, else ~/.local/share/spark/voice); never in CI
REAL_LIB = os.path.join(REAL_VOICE, "runtime", "lib", "libsherpa-onnx-c-api.dylib")
REAL_MOUTH = os.path.join(REAL_VOICE, "mouth")
why = ("not macOS" if not IS_MAC else "CI" if IN_CI else "no runtime library at %s" % REAL_LIB
       if not os.path.isfile(REAL_LIB) else "no model.onnx in %s" % REAL_MOUTH
       if not os.path.isfile(os.path.join(REAL_MOUTH, "model.onnx")) else "")
if why:
    print("skip the engine against the real runtime: %s" % why)
else:
    import ctypes
    c = voice._c()
    P = ctypes.sizeof(ctypes.c_void_p)
    check("engine: the structs mirror c-api.h (Kokoro 7 pointers and a float; lang last; the audio a pointer and 2 ints)",
          ctypes.sizeof(c["Kokoro"]) == 7 * P + P and c["Kokoro"].lang.offset == 7 * P
          and c["Kokoro"].length_scale.offset == 4 * P and ctypes.sizeof(c["Audio"]) == P + 8
          and c["Gen"].extra.offset == ctypes.sizeof(c["Gen"]) - P)
    t0 = time.monotonic()
    e = voice.Engine(REAL_LIB, REAL_MOUTH)
    rate = e.load()
    load_s = time.monotonic() - t0
    lib = e.lib
    lib.SherpaOnnxOfflineTtsNumSpeakers.restype = ctypes.c_int32
    lib.SherpaOnnxOfflineTtsNumSpeakers.argtypes = [ctypes.c_void_p]
    speakers = lib.SherpaOnnxOfflineTtsNumSpeakers(e.handles[""])
    check("engine: loaded once, Kokoro v1.0 as the config said (24 kHz, 54 speakers, %s, lang per call)" % e.model,
          rate == 24000 and speakers == 54 and e.loads == 1 and e.per_call and e.model == "model.onnx",
          (rate, speakers, e.loads, e.per_call))
    SENT = "The quick brown fox jumps over the lazy dog while the sun sets slowly behind the hills."
    t1 = time.monotonic()
    x1, fs1 = e.say(SENT, 3, 1.0, "en-us")
    g1 = time.monotonic() - t1
    t2 = time.monotonic()
    x2, fs2 = e.say("Bom dia, você está bem? Não sei o que fazer agora.", 42, 1.0, "pt-br")
    g2 = time.monotonic() - t2
    x3, _ = e.say(SENT, 3, 1.25, "en-us")
    check("engine: two sentences, the second with no reload (loads %d), each well inside its own length"
          % e.loads, e.loads == 1 and fs1 == fs2 == 24000 and len(x1) > 3 * fs1 and len(x2) > fs2
          and g1 < len(x1) / fs1 and g2 < len(x2) / fs2 and max(abs(v) for v in x1) <= 1.0
          and len(x3) < len(x1), (e.loads, g1, g2))
    x4, _ = e.say("Bom dia, você está bem? Não sei o que fazer agora.", 42, 1.0, "en-us")
    check("engine: the language rides each call (pt-br and en-us read the same words differently)",
          abs(len(x4) - len(x2)) > fs2 // 10, (len(x2), len(x4)))
    r = voice.mint("warm", "fixture-seed")
    pcm, fs = voice.clip(Cfg(SPARK_VOICE="on"), SENT, "on", engine=e, recipe=r)
    xr, _ = e.say(SENT, int(r["SID"]), 1.0, "en-us")
    # two calls of the engine differ by a sample or so: the length is held
    # near, and the level is the engine's own (the chains scaled it to 0.89)
    peak = max(abs(v) for v in struct.unpack("<%dh" % (len(pcm) // 2), pcm)) / 32767.0
    check("clip on: the recipe's speaker as the engine made it, 16-bit, nothing over it",
          fs == 24000 and len(pcm) // 2 > 3 * fs and abs(len(pcm) // 2 - len(xr)) <= fs // 10
          and abs(peak - min(1.0, max(abs(v) for v in xr))) < 0.05, (len(pcm), len(xr), peak))
    print("     engine: load %.2f s; generate %.2f s for %.2f s of audio, %.2f s for %.2f s (pt-br)"
          % (load_s, g1, len(x1) / fs1, g2, len(x2) / fs2))
    e.close()
    # the Reader end to end: the real engine, the stream stub; loaded once
    voice.load_engine = REAL_LOAD
    per_clip(False)
    reset_logs()
    os.environ["SPARK_VOICE_DIR"] = REAL_VOICE
    r = voice.Reader(Cfg(SPARK_VOICE="clear"))
    t0 = time.monotonic()
    r.put("Hello there.")
    first = wait_for(lambda: any(x.get("sound") for x in jsonl("streams.jsonl")), 20)
    first_s = time.monotonic() - t0
    r.put("A second sentence, made by the same engine.")
    r.drain(20, played=True)
    pid = next((x["pid"] for x in jsonl("streams.jsonl") if "start" in x), 0)
    check("Reader with the engine: the first sound %.2f s after put (the load once with it), both sentences "
          "on one stream, the engine loaded once" % first_s,
          first and r.engine and r.engine.loads == 1 and len([x for x in jsonl("streams.jsonl") if "start" in x]) == 1
          and sum(n for v, n in runs(pid) if v) > 24000, (first_s, r.engine))
    r.cut()
    os.environ["SPARK_VOICE_DIR"] = VDIR
    voice.stream_argv = _stream_argv

shutil.rmtree(ROOT, ignore_errors=True)
print("voice_test: %s" % ("all ok" if not FAILED else "%d failed" % FAILED))
sys.exit(1 if FAILED else 0)
