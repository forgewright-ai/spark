"""The screens of `sk setup`: the language, what to install, a line for
each step while it runs, and the last page. In a pipe each step is one
row. setup.py decides and does; this module only asks and shows."""

import os
import re
import select
import shutil
import sys
import textwrap
import threading
import time
from contextlib import contextmanager

from . import config, hinted, say

LANGS = (("en", "English"), ("pt", "Português (Brasil)"), ("es", "Español"))
PARTS = ("keys", "read-aloud")          # what --with and --without take
MIN_COLS = 56
APACHE = "apache.org/licenses/LICENSE-2.0"
# one entry a phrase: English, Portuguese (Brazil), Spanish
WORDS = {
    "about": ("Local AI for your terminal", "IA local para o seu terminal", "IA local para tu terminal"),
    "license": ("AGPL-3.0-only, no warranty", "AGPL-3.0-only, sem garantia", "AGPL-3.0-only, sin garantía"),
    "language": ("Language", "Idioma", "Idioma"),
    "choose": ("What to install", "O que instalar", "Qué instalar"),
    "always": ("Always included", "Sempre incluído", "Siempre incluido"),
    "always-d": ("the sk command", "o comando sk", "el comando sk"),
    "line-in": ("one line in %s", "uma linha no %s", "una línea en %s"),
    "model": ("AI model", "Modelo de IA", "Modelo de IA"),
    "keys": ("Shell keys", "Teclas do shell", "Teclas del shell"),
    "keys-d": (hinted("ask, recall and more: sk keys"), hinted("perguntar, lembrar e mais: sk keys"), hinted("preguntar, recordar y más: sk keys")),
    "read-aloud": ("Read aloud", "Ler em voz alta", "Leer en voz alta"),
    "read-aloud-d": ("for low vision, %d MB", "para baixa visão, %d MB", "para baja visión, %d MB"),
    "read-aloud-here": ("for low vision", "para baixa visão", "para baja visión"),
    "machine": ("Machine name", "Nome da máquina", "Nombre del equipo"),
    "you": ("Your name", "Seu nome", "Tu nombre"),
    "none": (hinted("none, choose one later: sk model"), hinted("nenhum, escolha depois: sk model"), hinted("ninguno, elige uno después: sk model")),
    "own": ("your own server, already running", "seu próprio servidor, já em execução", "tu propio servidor, ya en marcha"),
    "shared": ("the model this machine shares", "o modelo que esta máquina compartilha", "el modelo que comparte este equipo"),
    "by": ("by %s", "da %s", "de %s"),
    "base": ("base %s", "base %s", "base %s"),
    "unstated": ("the converted file states no license of its own", "o arquivo convertido não informa licença própria",
                 "el archivo convertido no indica licencia propia"),
    "unconfirmed": ("converted files: terms not confirmed", "arquivos convertidos: termos não confirmados",
                    "archivos convertidos: términos sin confirmar"),
    "note": (hinted("Asks for your password once. To undo it: {sk uninstall}"), hinted("Pede sua senha uma vez. Para desfazer: {sk uninstall}"),
             hinted("Pide tu contraseña una vez. Para deshacer: {sk uninstall}")),
    "note-mac": (hinted("To undo it: {sk uninstall}"), hinted("Para desfazer: {sk uninstall}"), hinted("Para deshacer: {sk uninstall}")),
    "wrong": ("AI can be wrong: read a command before you run it.", "A IA pode errar: leia um comando antes de executá-lo.",
              "La IA puede equivocarse: lee un comando antes de ejecutarlo."),
    "bad-name": ("A name cannot hold ; ` $ ( ) | & < >", "Um nome não pode ter ; ` $ ( ) | & < >", "Un nombre no puede tener ; ` $ ( ) | & < >"),
    "k-pick": ("[ARROWS] move   [ENTER] choose", "[SETAS] mover   [ENTER] escolher", "[FLECHAS] mover   [ENTER] elegir"),
    "k-rows": ("[ARROWS] move   [SPACE] change   [ENTER] install", "[SETAS] mover   [ESPAÇO] mudar   [ENTER] instalar",
               "[FLECHAS] mover   [ESPACIO] cambiar   [ENTER] instalar"),
    "doing": ("Installing sk", "Instalando sk", "Instalando sk"),
    "release": ("Release", "Versão", "Versión"),
    "setup": ("Setup", "Configuração", "Configuración"),
    "nothing": (hinted("* nothing changed -- sk setup when you are ready"), hinted("* nada mudou -- sk setup quando quiser"),
                hinted("* nada cambió -- sk setup cuando quieras")),
    "packages": ("Packages", "Pacotes", "Paquetes"),
    "installed": ("installed", "instalados", "instalados"),
    "settings": ("Settings", "Ajustes", "Ajustes"),
    "saved": ("saved", "salvos", "guardados"),
    "verified": ("verified", "conferidos", "verificados"),
    "check": ("Check", "Verificação", "Comprobación"),
    "well": ("all is well", "tudo certo", "todo bien"),
    "speed": ("all is well, %d tokens a second", "tudo certo, %d tokens por segundo", "todo bien, %d tokens por segundo"),
    "look": (hinted("%d to look at: sk check"), hinted("%d para ver: sk check"), hinted("%d por revisar: sk check")),
    "silent": (hinted("the model gave no answer: sk check"), hinted("o modelo não respondeu: sk check"), hinted("el modelo no respondió: sk check")),
    "failed": ("failed", "falhou", "falló"),
    "below": ("see below", "veja abaixo", "ver abajo"),
    "of": ("of", "de", "de"),
    "ready": ("sk is ready.", "sk está pronto.", "sk está listo."),
    "installed-off": ("sk is installed. The model is off.", "sk está instalado. O modelo está desligado.",
                      "sk está instalado. El modelo está apagado."),
    "start": (hinted("Start the model first: {sk serve on}"), hinted("Ligue o modelo primeiro: {sk serve on}"), hinted("Enciende primero el modelo: {sk serve on}")),
    "card-off": (hinted("The graphics card did not answer: sk runs on the processor. Try again: {sk serve off}, then {sk serve on}"),
                 hinted("A placa de vídeo não respondeu: o sk usa o processador. Tente de novo: {sk serve off}, depois {sk serve on}"),
                 hinted("La tarjeta gráfica no respondió: sk usa el procesador. Prueba otra vez: {sk serve off}, luego {sk serve on}")),
    "card-silent": (hinted("The graphics card did not answer: {sk model auto} tries again"),
                    hinted("A placa de vídeo não respondeu: {sk model auto} tenta de novo"),
                    hinted("La tarjeta gráfica no respondió: {sk model auto} lo intenta de nuevo")),
    "left": ("Left for you to do:", "Falta você fazer:", "Te queda por hacer:"),
    "try": ("Open a new terminal. Type one of these, then press [ENTER]:",
            "Abra um novo terminal. Digite uma destas linhas e tecle [ENTER]:",
            "Abre una terminal nueva. Escribe una de estas líneas y pulsa [ENTER]:"),
    "ask": ("? how many files are here", "? quantos arquivos há aqui", "? cuántos archivos hay aquí"),
    "ask-d": ("puts a command on your line to read first", "põe um comando na sua linha; leia antes",
              "pone un comando en tu línea; léelo antes"),
    "chat-d": ("opens a chat with the AI; /q closes it", "abre uma conversa com a IA; /q fecha", "abre una charla con la IA; /q la cierra"),
    "list-d": (hinted("lists the models; sk model NAME downloads one"), hinted("lista os modelos; sk model NOME baixa um"),
               hinted("lista los modelos; sk model NOMBRE descarga uno")),
    "how": ("How ? works", "Como o ? funciona", "Cómo funciona ?"),
    "how-d": ("Type {?} and what you want in plain words, then press [ENTER]. The command appears on your line. Nothing runs until you "
              "press [ENTER] again. A command that deletes is marked {!}. If no command is needed, you get the answer in words.",
              "Digite {?} e o que você quer, em palavras simples, e tecle [ENTER]. O comando aparece na sua linha. Nada é executado até "
              "você teclar [ENTER] de novo. Um comando que apaga vem marcado com {!}. Se não precisar de comando, a resposta vem em "
              "palavras.",
              "Escribe {?} y lo que quieres, en palabras simples, y pulsa [ENTER]. El comando aparece en tu línea. Nada se ejecuta hasta "
              "que pulses [ENTER] otra vez. Un comando que borra lleva la marca {!}. Si no hace falta un comando, la respuesta llega en "
              "palabras."),
    "licenses": ("Licenses", "Licenças", "Licencias"),
    "devices": (hinted("To sign in from another device: {sk user token --new}"), hinted("Para entrar de outro dispositivo: {sk user token --new}"),
                hinted("Para entrar desde otro dispositivo: {sk user token --new}")),
    "old-threads": (hinted("%d older chats are not encrypted yet: {sk user claim}"), hinted("%d conversas antigas ainda sem criptografia: {sk user claim}"),
                    hinted("%d charlas antiguas aún sin cifrar: {sk user claim}")),
    "running": ("You are running %s. Press Enter to list the models.", "Você está usando o %s. Tecle Enter para ver os modelos.",
                "Estás usando %s. Pulsa Enter para ver los modelos."),
    "stopping": ("waiting for the engine to finish its answer", "esperando o motor terminar a resposta",
                 "esperando a que el motor termine su respuesta"),
    "loading": ("waiting for the model to load", "esperando o modelo carregar", "esperando a que cargue el modelo"),
    "changes": ("Every change: %s", "Todas as mudanças: %s", "Todos los cambios: %s"),
}
# the voice's parts: name, owner, license, link
VOICE = (("Kokoro", "hexgrad", "Apache-2.0", APACHE), ("Whisper", "OpenAI", "MIT", "github.com/openai/whisper"),
         ("Silero", "snakers4", "MIT", "github.com/snakers4/silero-vad"),
         ("espeak-ng", "espeak-ng", "GPL-3.0", "github.com/espeak-ng/espeak-ng"))
OWNERS = {"google": "Google", "Qwen": "Alibaba", "ibm-granite": "IBM"}


def language(named=None):
    """The language to start in: --lang, else the environment's."""
    if named:
        return named
    for key in ("LC_ALL", "LC_MESSAGES", "LANG"):
        if os.environ.get(key):
            return {"pt": "pt", "es": "es"}.get(os.environ[key][:2], "en")
    return "en"


def drawn():
    """A terminal, and no --plain: SPARK_PLAIN carries the word to update's new version."""
    return sys.stdout.isatty() and not os.environ.get("SPARK_PLAIN")


def able():
    """The screens fit: a real terminal of MIN_COLS columns or more, no --plain."""
    return drawn() and os.environ.get("TERM", "dumb") != "dumb" and shutil.get_terminal_size((80, 24)).columns >= MIN_COLS


def title(row):
    """(name, owner, link) of a model row, read from its license's page:
    huggingface.co/google/gemma-4-E4B-it is Gemma 4 E4B, by Google."""
    page = (row["license"].split() or [""])[-1]
    m = re.search(r"huggingface\.co/([^/]+)/([^/\s]+)$", page)
    part = m and re.fullmatch(r"(.+?)-(E?\d+B(?:-A\d+B)?)(?:-.*)?", m[2], re.I)
    link = APACHE if "Apache-2.0" in row["license"] else re.sub(r"^https://", "", page)
    if row["source"] != "repo" or not part:
        return row["name"], "", link
    family = part[1].replace("-", " ")
    return "%s %s" % (family[:1].upper() + family[1:], part[2].upper()), OWNERS.get(m[1], m[1]), link


class Page:
    """Words in one language, drawn on one terminal."""

    def __init__(self, lang="en", out=None):
        self.lang, self.out = lang, out or sys.stdout
        self.cols = shutil.get_terminal_size((80, 24)).columns
        self.color = not os.environ.get("NO_COLOR")
        self.bar_cells = 20 if self.cols >= 60 else 16

    def w(self, key, *values):
        text = WORDS[key][[code for code, _ in LANGS].index(self.lang)]
        return text % values if values else text

    def c(self, code, text):
        return "\033[%sm%s\033[0m" % (code, text) if self.color else text

    def marked(self, text):
        """[KEYS] in bold, {these words} in gold."""
        text = re.sub(r"\[[^\]a-z/]*\]", lambda m: self.c("1", m[0]), text)
        return re.sub(r"\{([^}]*)\}", lambda m: self.c("1;33", m[1]), text)

    def para(self, text):
        # each word marked alone, so a mark holds over a line's end
        text = re.sub(r"\{([^}]*)\}", lambda m: " ".join("{%s}" % x for x in m[1].split()), text)
        return ["  " + self.marked(line) for line in textwrap.wrap(text, min(72, self.cols - 4), break_on_hyphens=False)]

    def row(self, label, lines, here=False):
        """A label and its words beside it, or below in a narrow window."""
        head = "  " + self.c("1;33", "> " + label) if here else "    " + label
        at = 26 if self.cols >= 80 else 6
        lines = [part for text in lines for part in textwrap.wrap(text, self.cols - at, break_on_hyphens=False)]
        lines = ["\033[%dG%s" % (at, text) for text in lines]
        return [head + lines[0]] + lines[1:] if self.cols >= 80 and lines else [head] + lines

    def example(self, command, words):
        return ["    $ " + self.c("1;33", command) + "  " + self.marked("[ENTER]"), "      " + words]

    def terms(self, name, owner, license_, link):
        head = "  %s%s: %s" % (name, ", " + self.w("by", owner) if owner else "", license_)
        return [head + ", " + link] if self.cols >= 80 else [head, "    " + link]

    def put(self, lines):
        # each line returns by itself: sudo holds the terminal raw while a package manager works
        self.out.write("".join(line + "\033[K\r\n" for line in lines))
        self.out.flush()

    def up(self, n):
        self.out.write("\r\033[%dA" % n if n else "\r")


@contextmanager
def keys():
    """The terminal one key at a time, its cursor away; as it was after."""
    import termios
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    new = termios.tcgetattr(fd)
    new[3] &= ~(termios.ICANON | termios.ECHO)
    new[6][termios.VMIN], new[6][termios.VTIME] = 1, 0
    sys.stdout.write("\033[?25l")
    sys.stdout.flush()
    try:
        termios.tcsetattr(fd, termios.TCSADRAIN, new)
        yield lambda: _key(fd)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
        sys.stdout.write("\033[?25h")
        sys.stdout.flush()


def _key(fd):
    b = os.read(fd, 1)
    if b == b"\033":
        if not select.select([fd], [], [], 0.1)[0]:
            return "quit"
        return {b"[A": "up", b"OA": "up", b"[B": "down", b"OB": "down"}.get(os.read(fd, 2), "")
    return {b"": "quit", b"q": "quit", b"\x04": "quit", b"k": "up", b"j": "down", b" ": "space", b"\r": "enter", b"\n": "enter"}.get(b, "")


def _line(fd):
    """One line typed at the terminal; None when it is gone."""
    got = b""
    while not got.endswith(b"\n"):
        b = os.read(fd, 1024)
        if not b:
            return None
        got += b
    return got.decode("utf-8", "replace").strip()


def pick_language(page):
    codes = [code for code, _ in LANGS]

    def lines():
        return ["  " + page.c("1", page.w("language")), ""] + [
            "  " + page.c("1;33", "> " + name) if code == page.lang else "    " + name for code, name in LANGS
        ] + ["", "  " + page.marked(page.w("k-pick"))]
    # the keys first, then the page: a key pressed at once is a key
    with keys() as key:
        page.put(lines())
        while True:
            k = key()
            if k in ("enter", "quit"):
                break
            if k in ("up", "down"):
                page.lang = codes[(codes.index(page.lang) + (1 if k == "down" else -1)) % len(codes)]
            page.up(len(lines()))
            page.put(lines())
    page.up(len(lines()))
    page.out.write("\033[J")
    return k == "enter"


def model_lines(page, row):
    """What the page says of a model: its size, its owner and its terms."""
    if isinstance(row, str):
        return [page.w(row)]
    name, owner, link = title(row)
    lines = ["%s, %.1f GB%s" % (name, row["gb"], ", " + page.w("by", owner) if owner else "")]
    if row["base"]:
        return lines + ["%s, %s" % (page.w("base", "Apache-2.0"), link), page.w("unstated")]
    mine = [row["note"][:page.cols - 27]] if row["source"] == "user" and row["note"] else []
    return lines + ["%s, %s" % ((row["license"].split() or ["?"])[0], link)] + mine


def choose(page, want, valid):
    """The page of parts. `want` is setup's own: models, model, keys,
    voice, voice_mb, rc, machine, you; the person's answers go back into
    it. False when they leave. A part `want` gives as None is not shown."""
    names = ["model"] + [n for n, k in (("keys", "keys"), ("read-aloud", "voice")) if want[k] is not None] + ["machine", "you"]
    here, said = "model", ""

    def box(on, words):
        return ["%s %s" % (page.c("32", "[x]") if on else "[ ]", words if page.cols >= 80 else "")]

    def lines():
        out = ["  " + page.c("1", page.w("choose")), ""]
        out += page.row(page.w("always"), [page.w("always-d") + (", " + page.w("line-in", want["rc"]) if want["rc"] else "")]) + [""]
        for n in names:
            if n == "model":
                out += page.row(page.w(n), model_lines(page, want["models"][want["model"]]), n == here)
                continue
            if n == "keys":
                body = box(want["keys"], page.w("keys-d"))
            elif n == "read-aloud":
                body = box(want["voice"], page.w("read-aloud-d", want["voice_mb"]) if want["voice_mb"] else page.w("read-aloud-here"))
            else:
                body = [want[n]]
            head = "  " + page.c("1;33", "> " + page.w(n)) if n == here else "    " + page.w(n)
            out.append(head + "\033[26G" + body[0])
            if n == "read-aloud" and want["voice"]:
                out += page.row("", ["Kokoro (hexgrad) Apache-2.0, Whisper (OpenAI) MIT", "Silero (snakers4) MIT, espeak-ng GPL-3.0",
                                     page.w("unconfirmed")])[0 if page.cols >= 80 else 1:]
        out += [""] + (page.para(said) + [""] if said else [])
        out += page.para(page.w("note" if want["root"] else "note-mac")) + page.para(page.w("wrong"))
        return out + ["", "  " + page.marked(page.w("k-rows") if page.cols >= 80 else page.w("k-rows").replace("   ", "  "))]
    shown, k = [], ""
    while k not in ("enter", "quit"):
        with keys() as key:
            while True:
                page.up(len(shown))
                shown = lines()
                page.out.write("\033[J")
                page.put(shown)
                k, said = key(), ""
                if k in ("enter", "quit") or k == "space" and here in ("machine", "you"):
                    break
                if k in ("up", "down"):
                    here = names[(names.index(here) + (1 if k == "down" else -1)) % len(names)]
                elif k == "space" and here == "model":
                    want["model"] = (want["model"] + 1) % len(want["models"])
                elif k == "space":
                    part = "voice" if here == "read-aloud" else here
                    want[part] = not want[part]
        if k == "space":        # a name, typed on the last line as any line is
            page.out.write("\r\033[1A\033[J  %s: " % page.w(here))
            page.out.flush()
            typed = _line(sys.stdin.fileno())
            if typed and valid(typed):
                want[here] = typed
            elif typed:
                said = page.w("bad-name")
    page.up(len(shown))
    page.out.write("\033[J")
    return k == "enter"


class Steps:
    """The steps of a run. At a terminal every step has its line, drawn in
    place by a thread; in a pipe a step is one row once it is over; with
    --quiet only what went wrong is said."""

    def __init__(self, page, drawn, quiet=False):
        self.page, self.drawn, self.quiet = page, drawn, quiet
        self.steps, self.state, self.words = [], {}, {}
        self.items, self.total, self.done = [], 0, 0
        self.began, self.pos, self.way = None, 0, 1
        self.stop, self.thread, self.lock = threading.Event(), None, threading.Lock()
        self.model, self.left, self.speed, self.ready, self.off = "", [], 0, False, False

    # what setup calls
    def begin(self, downloads, model="", voice=False):
        self.model = model
        self.steps = ["packages"] + (["model"] if model else []) + ["settings"] + (["read-aloud"] if voice else []) + ["check"]
        self.state = {s: "wait" for s in self.steps}
        self.fetching([(d.total, d.measure) for d in downloads])
        if self.drawn:
            self.page.put(["  " + self.page.c("1", self.page.w("doing")), ""])
            self._draw()
        self.go("packages")

    def _draw(self):
        self.page.out.write("\033[?25l")
        self.page.put(self.lines())
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def fetching(self, items):
        """The files on their way: [(bytes, measure)], fetched in order."""
        with self.lock:
            self.items, self.total, self.done, self.began = items, sum(n for n, _ in items), 0, None

    def go(self, step):
        """This step runs: the ones before it are over and well."""
        for s in self.steps[:self.steps.index(step)] if step in self.steps else []:
            if self.state[s] in ("wait", "go"):
                self.over(s)
        if step in self.steps:
            self.state[step] = "go"

    def over(self, step, words="", bad=False):
        if step not in self.steps:
            return
        plain = {"packages": "installed", "settings": "saved", "read-aloud": "verified", "check": "well"}
        with self.lock:
            self.words[step] = words or (self.model if step == "model" else self.page.w(plain[step]))
            self.state[step] = "bad" if bad else "ok"
        if not self.drawn and (bad or not self.quiet):
            row("todo" if bad else "ok", step, self.words[step], self.page.out)

    def fail(self):
        """The run stopped: the step it was in says so."""
        for s in self.steps:
            if self.state[s] == "go":
                self.over(s, self.page.w("failed"), bad=True)

    def end(self):
        if self.thread:
            self.stop.set()
            self.thread.join()
            self.thread = None
            self.page.up(len(self.steps))
            self.page.put(self.lines())
            self.page.out.write("\033[?25h")
            self.page.out.flush()

    # the drawing
    def _loop(self):
        while not self.stop.wait(0.1):
            self.pos += self.way
            if self.pos >= self.page.bar_cells - 4:
                self.way = -1
            elif self.pos <= 0:
                self.way = 1
            self._measure()
            self.page.up(len(self.steps))
            self.page.put(self.lines())

    def _measure(self):
        """The bytes here: a file counts whole once the next one has begun."""
        with self.lock:
            before = 0
            for n, measure in self.items:
                got = min(measure(), n)
                if got:
                    self.done = max(self.done, before + got)
                before += n
            if self.done and self.began is None:
                self.began = (time.monotonic(), self.done)

    def _bar(self, first, last):
        out = []
        cells = self.page.bar_cells
        for i in range(cells):
            lit = first <= i < last
            if not self.page.color:
                out.append("#" if lit else "-")
            else:
                out.append(self.page.c(("93", "33", "31")[min(2, i * 3 // cells)] if lit else "90", "▄"))
        return "".join(out)

    def _fill(self):
        share = min(99, self.done * 100 // self.total)
        text = self._bar(0, self.page.bar_cells * share // 100) + "  %3d%%" % share
        if self.page.cols < 78:
            return text
        giga = self.total >= 2**30
        unit = 2**30 if giga else 10**6
        text += ("  %.1f %s %.1f GB" if giga else "  %d %s %d MB") % (self.done / unit, self.page.w("of"), self.total / unit)
        now = time.monotonic()
        if self.began and now - self.began[0] >= 3 and self.done > self.began[1]:
            left = (self.total - self.done) * (now - self.began[0]) / (self.done - self.began[1])
            text += ", %d min" % round(left / 60) if left >= 60 else ", %d s" % left if left >= 1 else ""
        return text

    def lines(self):
        out = []
        for s in self.steps:
            state = self.state[s]
            mark = {"wait": "  ", "go": self.page.c("33", ".."), "ok": self.page.c("32", "ok"), "bad": self.page.c("31", "!") + " "}[state]
            text = self.words.get(s, "")[:self.page.cols - 26]
            if state == "go":
                text = self._fill() if self.total and self.done and s in ("model", "read-aloud", "setup") else self._bar(self.pos, self.pos + 4)
            label = self.page.w("model" if s == "model" else s)
            out.append("  %s  %s\033[26G%s" % (mark, label, "" if state == "wait" else text))
        return out


@contextmanager
def moving(name, downloads=(), page=None):
    """One step's line while the work under it runs; nothing stays."""
    ui = Steps(page or Page(), True)
    ui.steps, ui.state = [name], {name: "go"}
    ui.fetching([(d.total, d.measure) for d in downloads])
    ui._draw()
    try:
        yield
    finally:
        ui.end()
        ui.page.up(1)
        ui.page.out.write("\033[J")
        ui.page.out.flush()


def row(word, name, text, out=None):
    (out or sys.stdout).write("%-6s %-12s %s\n" % (word, name, text))


def license_rows(model, voice):
    """(name, owner, license, link, note) of what is downloaded. The note:
    a converted file with no license of its own, or the words the person
    gave a model of theirs, as they stand."""
    out = []
    if isinstance(model, dict):
        name, owner, link = title(model)
        note = "unstated" if model["base"] else model["note"] if model["source"] == "user" else ""
        out.append((name, owner, "base Apache-2.0" if model["base"] else (model["license"].split() or ["?"])[0], link, note))
    return out + [v + ("",) for v in (VOICE if voice else ())]


def finish(page, steps, model, voice, log, account, demo=True):
    """The last page: what is left, what to try, the licenses."""
    out = ["", "  " + page.c("1", page.w("installed-off" if steps.off else "ready")), ""]
    if steps.left:
        out += page.para(page.w("left")) + [""] + [line for text in steps.left for line in page.para(text)] + [""]
    if demo:
        out += page.para(page.w("try")) + [""]
        out += page.example(hinted("sk model list"), page.w("list-d")) if model == "none" else page.example(page.w("ask"), page.w("ask-d"))
        out += [""] + ([] if model == "none" else page.example(hinted("sk chat"), page.w("chat-d")) + [""])
        out += ["  " + page.c("1", page.w("how"))] + page.para(page.w("how-d")) + [""]
    terms = license_rows(model, voice)
    if terms:
        out.append("  " + page.c("1", page.w("licenses")))
        for name, owner, license_, link, note in terms:
            out += page.terms(name, owner, license_, link) + (["    " + (page.w(note) if note == "unstated" else note)] if note else [])
        out += (["    " + page.w("unconfirmed")] if voice else []) + [""]
    if account:
        out += page.para(page.w("devices"))
    page.put(out + page.para(page.w("changes", log)) + [""])


def rows_before(model, voice):
    """What a script's log says first: the terms, and the one warning."""
    row("note", "license", "sk: AGPL-3.0-only, no warranty")
    for name, owner, license_, link, note in license_rows(model, voice):
        note = WORDS["unstated"][0] if note == "unstated" else note
        row("note", "license", "%s%s: %s, %s%s" % (name, ", by " + owner if owner else "", license_, link, "; " + note if note else ""))
    if voice:
        row("note", "license", "read aloud: " + WORDS["unconfirmed"][0])
    row("note", "ai", WORDS["wrong"][0])


def rows_after(model, account, off=False):
    if off:
        row("todo", "serve", hinted("the model is off -- sk serve on starts it"))
    row("next", "try", "open a new terminal, then: " + (hinted("sk model list") if model == "none" else hinted("sk chat")))
    row("next", "ask", "type ? and what you want; nothing runs until a second Enter")
    if account:
        row("note", "account", hinted("to sign in from another device: sk user token --new"))
