# sk -- maintainer's reference

This file is the full reference. `docs/CONTRIBUTING.md` is the short
guide: how to build and test, and which section here to read. The
reference describes how things are, not how they came to be.

sk is a local AI at the shell prompt. The model runs on your own
machine by default, with no account and no telemetry. Your words go to
the model server you chose: README.md, "What leaves this machine", says
what each command sends. sk runs on a fresh Debian-family, Arch,
Void, Fedora or openSUSE Linux, on macOS, and on Ubuntu under WSL 2. Its
spine is 3 lines. Choose your OS, run one line, sk is live. A tool
becomes an sk app as a client of `sk edit` (contract 10), in its
own `spark-<app>` repository. When apps ask for it, another contract is
defined and apps connect the same way. Inside, the `FORGE` is the
identity sk builds and keeps on this machine: the model, one soul,
one memory and the threads, served locally by `sk serve`. It is
one identity per machine, the same one for the prompt line, the page and
any program. `FORGE` is the code's name for it, and no verb carries the
word.

## Principles

- **Simple.** One command (`sk`), one bootstrap, one install script,
  one config format (`KEY=value`). The code is python3 stdlib, 3.9 or
  newer, and `sh`. Nothing else.
- **The spine, one command.** sk is the engine, the model, chat, the
  `?` prompt line, the `FORGE` and users. It is always installed: one rc
  line, and nothing else touched. An sk app is a client of one sk
  surface. The surfaces are text on stdin (`sk edit`, contract 10,
  and `sk line`, contract 4), the shell (`? words`, `sk do`,
  `explain`, `$EDITOR`) and the `FORGE` API (contract 9). sk is an
  MCP host too (contract 16): the servers on its list offer their tools
  to the prompt line and `sk do`, and `sk steps` plans with any
  program's tools. Its plugin
  lives in its own repository, named `spark-<app>`, installed the app's
  way. micro came first: forgewright-ai/spark-micro. sk ships no app,
  no app package, no app check row and no per-app verb. A machine's
  desktop, its prompt and its daily tools are not sk's business:
  `sk look` dresses sk's own lines alone. The console's palette
  and font and a quiet boot are the machine's look, not sk's. sk's
  side is generic: `~/.config/spark/theme.env` is a palette a look
  layer may write, and no shell code lives in this tree. The bar line
  is core, beside `sk serve boot`: the behaviour of an AI appliance.
  - **Privacy by design.** sk has no account and no telemetry. What
  leaves is what the package managers fetch and the downloads README.md
  names: sk itself, and the engine, the voice and the model, each
  checked by sha256. Your words go to the model server you chose, a
  `FORGE` or a llama-server you run, on this machine or another of
  yours. README.md, "What leaves this machine", names every sender and
  what each one carries. `persona.SENDS` is that list in code, and
  `tests/docs_test.py` holds the README to it. A program sk starts,
  an MCP server or an `sk do` step, may be a network client of its
  own. sk counts none of what it sends on. No doc makes the blanket
  claim that sk keeps everything on the machine: that is a promise
  sk cannot keep. docs_test refuses the words in the user's docs and
  in this file. The engine sk starts gets an
  environment of named lines, `engine.ENV_KEEP` and
  `engine.ENV_PREFIXES`: its path, its locale and the GPU variables. Its
  command carries `--offline`. So no `LLAMA_ARG_*` of a shell can point
  it at another host, and the `serve` row warns on a connection it holds
  out (`engine.outbound`). Identity lives in
  `~/.config/spark/site.env`, never in the repository. The soul is
  yours, under `~/.config/spark/`. The memory is yours, sealed in your
  store. Secrets are 0600 files, never config values. The words in
  `.privacy-terms` appear nowhere in this repository, and the pre-commit
  hook enforces it. The personal words are not published either. They
  live in `~/.config/spark/privacy-terms` (or `SPARK_PRIVACY_TERMS`),
  0600, one per line. The hook and the `privacy` row read the union of
  both lists.
- **Local help.** A bare question and chat use the OS in their
  existing machine context. The model is asked to use the interface
  the person describes, ask for a missing device type when it matters
  and cite supplied text. Both also answer general questions from
  what the model knows. They cannot see a connected device from these
  facts. A bare question leaves out the command modes' cross-platform
  translations and assumed system tools. Neither mode adds a probe.
- **Two paces.** A conversation can be paced for the reader. The prompt
  line is speed alone. Where you read a reply as it comes (chat,
  explain, a bare question), sk measures what the model writes. The
  measure is the newest turns' tokens a second and characters a token
  (`reveal.measured`). It offers the threshold a reveal stays under, so
  the hand never waits and never bursts: `reveal.auto_cps`, 85% of the
  measured pace, a reader's 40 a second at most. `sk stats` and a
  bare `/reveal` show the numbers. The choice is the reader's, never
  imposed: `--reveal N|auto|off`, `/reveal`, `SPARK_REVEAL`. Off is the
  default, the chunks as they come. On an awakened machine the reveal
  breathes at the punctuation (`text.Wrap._breath`). A comma or a
  semicolon waits `reveal.BREATH_COMMA` steps more, and a sentence's end
  or a blank line `reveal.BREATH_STOP`. The pace chosen
  is the average with the pauses in it: the base step shrinks by
  `reveal.BREATH_SCALE`. A code line has no breath, so it keeps the
  chosen pace itself, never faster. A breath is a later due, never a
  sleep, so a model stall swallows it and is never repaid. Unawakened,
  the pace is even. Where you type commands (the widget's line, `sk
  do`'s steps) nothing is paced. Piped, nothing is paced anywhere.
- **Text-first.** Plain text that pipes, `--porcelain` for programs, no
  curses, keyboard only. Long output pages at a terminal (`$PAGER`, else
  `less`) and is plain when piped: `page()` and `paged()` in
  `lib/spark/__init__.py`. A closed pipe is an error, never a signal.
  `SIGPIPE` stays ignored, Python's default. A write into a closed
  stdout, pager or child's stdin raises `BrokenPipeError` where the
  code can handle it. `bin/spark` ends quietly on one that reaches the
  top, with the status a process killed by `SIGPIPE` has. Every
  character sk prints draws on the Linux console. The mark is the
  word `sk`. A line sk says
  starts with one mark, on every OS and terminal: `* ` when sk
  speaks, `! ` for a warning or a failure. No `sk:` prefix and no
  other glyph starts a line. Where the look draws the face, it comes
  after the mark. A reply at a terminal is the one line a face opens:
  it stands in the mark's place. `sk check` is a table and keeps
  its row glyphs. On the console, inside a
  tmux running on it, or with `SPARK_ASCII=1`, the report and bar glyphs
  fall back to `+ x - | v ^ ->`. The docs are ASCII too, and the hook
  refuses anything else: they are read on that console as well. Colour
  comes at a terminal only, first from 6 optional environment variables
  an rc may export, SGR parameter strings, one per role:
  `SPARK_ACCENT_SGR`, `SPARK_MUTED_SGR`, `SPARK_WARN_SGR`,
  `SPARK_OK_SGR`, `SPARK_TROUBLE_SGR` and `SPARK_YOU_SGR`. An awakened
  machine whose colour part is active fills a role left unset from a
  built-in palette (`look.DEFAULT_SGR`). Accent is bold, muted dim, warn
  red, trouble bold red, ok green, and you plain (you is reserved:
  nothing paints with it yet). No hue reads on every
  background, so the accent is bold in the terminal's own foreground.
  Dim is decoration only: the dots, the scanner's brackets, the arrow,
  never text a person has to read. `sgr()` and `paint()` in
  `lib/spark/__init__.py` keep to 30-37 and 90-97 plus bold and dim.
  They also take `38;5;16` to `38;5;20`, five slots a desktop's
  terminal may set from the palette. Any other `38;5` or 24-bit value
  is dropped whole. A pipe never sees an escape.
  Unset and unawakened, every output is byte for byte what it was, but
  for one line at a terminal when a wait for the engine passes 2
  seconds (`text._told`). An
  input() prompt (`chat> `) is painted only under GNU readline,
  bracketed in `\001` and `\002`. libedit counts the escape bytes as
  columns, so there it stays plain. Every animation frame is ASCII:
  `text.Busy`, the pulse while a reply is on its way, its scanner and
  the waking bar (`text.Estimate`). So are the 5 progress kinds
  (`look.PROGRESS`), the faces (`faces.kit`) and every frame
  `look.Anim` derives from them. A reply's
  Markdown
  is drawn at a terminal, never stripped blind. `text.Wrap` renders
  `**bold**` as bold and a `# heading` line as bold. It drops the `*`
  marks of an emphasis only when they flank a word: a letter after an
  opening mark and none before it, the reverse to close. So `*.txt`,
  `**/`, `2*3*4` and `_names_` pass through. A ``` fence opens a block
  that passes through whole until the closing fence. The page's chat
  draws a reply's `**bold**` by the same rule, as a `strong` holding a
  text node: the reply is never parsed as markup. Awakened, `text.Wrap`
  also draws `inline code` in the accent, its backticks dropped, and a
  `- `, `* ` or `N. ` line as a bullet whose wrapped lines hang under
  its first word. The face is presence. It shows where the look's motion
  and words are active on the stream, and it says nothing: no line is
  printed for it, and no model is asked. In a wait it sits inside the
  pulse, the scanner and the waking bar. It leads a reply at a
  terminal: chat, explain, a bare question and `/read`. It follows the
  mark on a `!` line for a model failure, on `sk do`'s danger step
  and on its done line (`text.faced`). In the hint row it follows the
  mark on sk's lines, and it rests alone above an idle prompt
  (contract 4). `sk look` shows it too. No greeting or goodbye
  carries it. Each mood has several frames. `look.Anim` derives them
  from the stored idle face (`look.parts`, `look.scores`), and none is
  stored: the faces file and the look file keep one still a mood. A
  still edited by hand is drawn as written, one frame. A led reply
  opens with the idle face in the mark's place (`text.reply_face`,
  `text.Wrap`'s `lead`). Its later lines start at column 0, so a code
  block copies clean. `text.FaceLead`, a thread of its own, redraws
  the face on that first row. It talks while text flows, a write in
  the last `FaceLead.FLOW` seconds, and thinks while the stream
  pauses. A reply the chat reads aloud talks with the voice instead.
  `forge._Face`, a subclass, moves the mouth every `look.MOUTH_STEP`
  (0.15 s) while one of the reply's sentences sounds
  (`voice.Reader.sounds`), and rests on idle between them.
  The talking frame is the idle one with its mouth open
  (`look.talking`). The redraw saves the cursor, goes up the rows the
  reply has taken, writes the frame and restores, under one lock with
  the reply's writes, which count the rows. The reply ends on a mood's
  still (`FaceLead.settle`): pleased, puzzled when the cap cut it,
  alarmed when the model failed. Nothing is drawn after the verb
  returns. In the chat the mood's frames may play while `chat>` waits.
  There the face rests at the first key typed, on a cut (`Esc x`) and
  before the chat prints a line of its own. Before its row would
  scroll off, the reply's rows at the terminal's height less 2, the
  face settles where it is. A resized terminal stops it as it stands.
  A pipe, an unawakened machine and the look `off` keep the mark and
  their bytes.
  A reply's escapes and control characters never print, at a
  terminal or piped. `text.Printable` drops ESC and 8-bit CSI
  sequences, OSC, DCS, SOS, PM and APC whole, a sequence split across
  chunks too. It drops C0 but tab and line feed, DEL, C1 and the bidi
  controls. Printable text stays byte for byte. Text in is strict
  UTF-8 as well. stdin is decoded with the replacement mark
  (`text.stdin_text`). Every string bound for the wire or a store goes
  through `text.clean` first: a thread, the ledger, a turn record. A
  lone surrogate is an HTTP 500 from the engine's JSON parser and a
  crash at a store's strict encode. surrogateescape keeps one for a byte
  that was not UTF-8 in argv or the environment under the C locale. A
  w3m page title on the box was one.
- **Awake by choice.** After the install sk works as it did. `sk
  awaken` gives the machine a personality and a look. Until it runs
  nothing living happens: `look.part` answers `off` for every part, so
  every caller keeps its old bytes. Awaken is the one place sk asks
  the model about itself, never unasked. It makes only what shows: a
  personality and a face. Every mood of the face is made and kept, one
  still each. It sets the look, one
  switch (`SPARK_LOOK`), to `auto` and writes the look file with
  `AWAKE=yes`. Motion, colour and words follow the switch. Words is
  the face, wherever it shows (Text-first), and motion is what moves
  it. sk prints
  no canned line: no greeting, no goodbye, no news. A check row that
  turned worse is not one. The line is the row's own name, value and
  remedy, said once in each pane, and once more when it heals
  (contract 6). Four fixes
  reach every machine: setup's one suggestion line, the height (`sk
  height N`, `Esc k`), one text for every line, and the bugs.
  Precedence, strongest first: a pipe, `sk off`, the look `off`,
  `on`, then `auto`. A pipe never sees a frame or an escape. `on` wins
  over `NO_COLOR`. `auto` needs a tty, not `TERM=dumb`, and for colour
  `NO_COLOR` unset. The machine's personality never claims where data
  goes: awaken's brief forbids it, and `README.md` says what leaves. The
  voice follows the same door. Awaken offers the machine's own voice
  (`SPARK_VOICE=on`) where a player is. It is one of Kokoro's
  speakers, picked by the temperament and the seed, with no effect
  over it. The clear voice, for low
  vision, is accessibility, not a look: it works before awaken, and
  `sk setup` offers it.
- **Symmetric.** Every feature exists on both OSes, through each OS's
  native mechanism. That is apt, pacman, xbps, dnf or zypper for the
  packages, systemd, launchd or runit for the services, bash or zsh for
  the shell.
  Nothing OS-only ships. A Linux package family is one oracle beside
  `is_wsl()`: `distro()` reads `ID`, then `ID_LIKE`, from os-release,
  and `SPARK_OS_RELEASE` pins it. Fedora answers by its `ID`, and
  openSUSE Tumbleweed and Leap by the `ID_LIKE` word `opensuse`. Rocky
  and AlmaLinux say `ID_LIKE` `fedora` and so match that family. They
  are not proven, and their older glibc may not run the pinned engine.
  Fedora and openSUSE are systemd and glibc: the services, linger and
  `sk serve boot` work as on Debian and Arch. Their atomic systems
  are not supported. Both turn firewalld on, and sk never changes
  it: `docs/INSTALL.md` gives the line to open the page's port by
  hand. Its names are one data file,
  `distro/<id>.env`. The verbs that ask a package manager switch once on
  `PM`: bootstrap's `pkg_*` and `lib/spark/packages.py`. The init is one
  oracle too, `init_shape()` beside `distro()`. macOS uses launchd.
  On Linux, `/run/systemd/system` means systemd booted, even when a
  package such as Debian's openssh-server installed `/etc/runit`.
  Otherwise `/etc/runit` selects runit, with systemd the fallback.
  A user bus is checked separately. On runit the 3
  services are directories under `~/.config/spark/sv/`, rendered by
  `install.sh`. A root `runsvdir-USER` service, written once by
  bootstrap and linked into `/var/service`, supervises them from boot.
  sk runs sv for them in one place, `engine.svctl`. A verb that waits
  for the service (`restart`, `stop`, `start`) carries `sv -w 60`
  (`engine.SV_WAIT`): a big model takes longer than sv's own 7 seconds
  to unload. A systemctl verb that waits gets 120 seconds
  (`engine.SYSTEMD_WAIT`): systemd gives an engine in the middle of an
  answer 90 to stop. On runit the prompt line's prefix names `sv` and
  `ip`
  (`persona.runit_lines`). It names `svlogtail`, which reads the logs,
  only where that program is installed. Then it says the program
  follows the log and takes no option (`persona.SVLOGTAIL`): a small
  model wrote `svlogtail -f`. It never names `svlogd`, which writes
  them. One line there says how runit enables a service of the
  system (`persona.RUNIT_BOOT`): a link in `/var/service`, which `ls`
  lists.
  The engine pin is a glibc build, so Void's musl flavour refuses at
  `get`: `musl libc: the pinned engine is a glibc build -- Void's glibc
  flavour runs sk`. The voice's runtime is a glibc build too, and its
  fetch refuses on musl in one line. What a family lacks refuses in one
  signed line, and its rows say so, never fail. `check.ARCH_ROWS`,
  `check.VOID_ROWS`, `check.FEDORA_ROWS` and `check.OPENSUSE_ROWS` name
  those rows, none today, and the fifth to eighth selftest passes run
  there. Windows is reached through WSL 2. Ubuntu
  there is Linux to sk, minus what WSL cannot do. `is_wsl()` sits
  beside `os_pretty`. A verb WSL cannot serve refuses in one signed
  line, such as `sk serve boot`, and a row says so, never fails. CI
  has no WSL runner: `check.WSL_ROWS` and the fourth selftest pass pin
  the branch by fixture. A real run there is the maintainer's, by hand.
- **The user chooses.** Model, machine name, user, sk's own look:
  all keys with defaults. Nothing aesthetic or sized to hardware
  is baked in. A model is the user's own choice, never an sk change:
  `sk model add URL --license "NAME URL"` and `sk model --chat
  NAME` bring one in, and nothing credits it beyond its license. A new
  behaviour is measured and offered, never imposed: today's behaviour
  stays the default, and the measure names the choice. Nothing runs,
  routes or switches without the user's own action: which engine
  answers is a verb's choice (`sk client URL|off`, `sk model`),
  and a detection only informs.

## The four obligations

Every change lands in 4 places, or it is not done:

| # | obligation | where |
|---|---|---|
| 1 | apply | the live machine |
| 2 | reproduce | `bootstrap.sh` / `install.sh` / `templates/` / `home/` |
| 3 | detect | a row in `sk check` (`lib/spark/check.py`), fixture-tested by `--selftest` |
| 4 | explain | `README.md` / `docs/INSTALL.md` / `docs/CHEATSHEET.txt` / `CHANGELOG.md` / this file |

Then commit and push. `sk check` has a `git` row that warns while the
working tree is dirty or ahead of origin.

Skipping the third is the expensive one. A capability nobody checks is
one you discover broken by needing it. A check that has only ever
returned one answer has never been tested. Break the thing on purpose,
watch the row go red, put it back. `--selftest` automates this for
every row that can be fixture-tested. The rest are listed as untestable
with the reason.

## Layout

```
get             POSIX sh, both OSes: the one-liner. Clone (or pull) ~/.spark, exec sk setup
allowed-signers the release keys, ssh allowed-signers form -- one line per key,
                `spark-release namespaces="git" <keytype> <base64>`, never a
                real name: get, sk update and release.yml move to a
                tag only when a key here signed it
bootstrap.sh    POSIX sh, both OSes. --dry-run --list-packages --list-tools --list-models
install.sh      POSIX sh, both OSes. Links home/ + <os>/home/ into $HOME; renders templates/
lib/env.sh      the KEY=value reader for the two scripts (config.py is the python twin)
distro/         one KEY=value file per Linux package family (debian.env, arch.env,
                void.env, fedora.env, opensuse.env): the manager, its install
                line, the doc's name, the 3 package groups
site.env.example, models.env, engine.env, voice.env   KEY=value data
                (engine.env is the llama.cpp pin: version + one sha per flavour;
                voice.env the voice's: the sherpa-onnx runtime per flavour and
                its 3 models, each "<url> <bytes> <sha256>" with its licence)
bin/spark, bin/explain -> sk                  the one command
lib/spark/      __init__ config wire engine serve session persona cli check
                verify (sha256, cached: sk model verify, check's models row)
                bar (the status line)
                site (site.env custodian: set_keys/apply, rc custody,
                headless client share)
                model (sk model and --chat: the table, add, verify, budget)
                edit (sk edit: contract 10)
                facts (the machine's decisions as KEY=value for bootstrap's eval:
                distro, build, WSL, memory, engine home + flavour, model picks)
                packages (the family's names from distro/<id>.env, the manager's
                questions, switched once)
                sbom (sk ver --sbom: what the tree depends on, as CycloneDX
                1.5 JSON; the release's sbom.cdx.json)
                chaos (sk check --chaos: the rehearsed failures on a throwaway
                machine; a llama-server with a mood, as a real process)
                setup (sk setup: the guided first run)
                wizard (setup's screens in three languages, a line for each
                step, and its rows in a pipe)
                progress (first-run downloads, size and time left)
                keys (sk keys: the keys the widgets add to the shell --
                the list, what each replaced, a key moved through keys.env,
                the whole set off or on through its KEYS line)
                stats (turns -> numbers; --sends: recorded model request bytes)
                bench (llama-bench, bench tune [show|apply])
                soul memory (the identity files; memory's writers refuse a
                sealed file that does not open, never write over it)
                text (the streams: wrap, fence, Busy and its progress kinds,
                FaceLead, the face that leads a reply, faced, the face after
                a mark; the grounding law: anchor,
                Ground, Gate, shared by every contract that shows a text to a
                model; what a source holds back: SECRET_SHAPES, SOURCE_SHAPES,
                hold_secrets)
                ledger (what you have already weighed: one sealed file, a kind
                per contract, the retiring rule the contract's own; a writer
                refuses a file that does not open; the plain state/fails index
                it writes holds a fix to `text.hold_secrets`, each span
                `[held]`, and carries `NAME=...` where NAME smells of a
                secret)
                ask (sk ask: contract 12) read (sk read: contract 11)
                drill (sk drill: contract 13) watch (sk watch: contract 14)
                reveal (sk reveal: stdin at a reader's pace at a terminal, an exact
                copy piped; the same pace inside the streaming verbs: `--reveal
                [CPS]` on chat, explain and bare words, `/reveal` in chat --
                `text.Wrap(cps=)`, `cli.reveal_flag`)
                forge (identity, threads and the kept ones, reply, the chat
                loop, @FILE; the chat-history save skips a sealed file that
                does not open. The loop opens with one line, the thread it
                goes on with (`forge.continuing`) or the model it talks to
                (`forge.opening`), and closes with nothing. SLASH_VERBS:
                /help /new /resume /clear /keep /last /model /reveal, /copy (pbcopy, wl-copy,
                xclip, xsel), /save (0600, never overwrites), /read @FILE
                (contract 11 on the file, onto the chat's thread with the
                file it read), /do
                [--sandbox] (sk do's terminal loop; the chat runs
                nothing), /aloud /again (the voice: with it on or
                clear every reply is spoken, /aloud stops it; with it off
                /aloud speaks for that chat, voice.for_now; a reply spoken a
                sentence at a time as the reveal prints it; awake, every
                reply is led by the face, and a spoken one talks while
                the voice plays -- _Face). Esc on an empty line,
                Ctrl-D or /q ends it; Esc v listens onto the line, Esc x
                stops the speaking (_Keys: a getc hook under GNU readline,
                the first key read raw under libedit))
                forgeserve (the page's server under sk serve: the API, the page;
                ROUTES is the one table of every route and its role)
                tls (the page over https: the certificate readers, the
                listener's pair and its reload, a client's trust -- a CA
                file, a saved root, a pinned leaf -- and the own root)
                do (sk do: the one loop, a face per driver -- the terminal,
                --porcelain (contract 15) -- the budget, the hold, the man excerpt)
                intake grounding judge (the prompt line's knowledge, three
                contexts: intake reads what this machine can run -- its
                manuals, its apps, its services, sk's own verbs -- into
                the store outside the hot path, and a manual's list of
                commands whole or not at all: command_set, stored with its
                version, COMMANDS_V; grounding picks the entries that go
                with one question, and makes the map of sk's own
                commands the prefix carries from the help's rows:
                shell_map, a help row a line, within MAP_MAX; judge checks
                a proposed command against them: verdict and its findings,
                and own, a line that is sk's own, whole)
                sandbox (sk do --sandbox: the probe, the copy the kernel keeps
                the steps inside, the review, the apply bound to it, a run's
                life and its lock; every list that decides is a named line)
                audit (the sealed audit trail: one record per admin action in
                the box account's store, numbers and names only; sk serve
                --audit [N] reads it)
                mcp (sk mcp: contract 16's MCP client, stdio only -- the
                list, the server on its wire, the gate, the audit record, the
                tools file the prompt line reads; every list that decides a
                named line)
                mcp_schema (the bounded schema constraints shared by calls
                and planning; patterns match without backtracking)
                steps (sk steps: contract 16's planner, the tools on stdin,
                the steps out under a grammar made from them)
                version (the version, from git, cached: sk ver, check's
                header, forgeserve)
                update (sk update: the newest release tag signed by a key in
                allowed-signers, or main; converges, then lists the
                changelog since the version before; with the voice on or
                clear, a voice part whose pin changed is fetched again;
                `verified` is the one signature check, check's signed row
                reuses it)
                uninstall (sk uninstall: the plan, the word yes, then
                everything sk made goes; yours stays unless --purge; the
                clone last)
                chacha (ChaCha20-Poly1305 written from RFC 8439, pinned to its
                vectors in tests/vault_test.py: the sealed stores' cipher)
                qr (a QR encoder from ISO/IEC 18004, versions 1-5, pinned to the
                spec in tests/qr_test.py: the public guide, scannable at a terminal)
                vault (the sealed-file format and the key custody: a per-user
                data key wrapped by the token; an append holds an existing file
                to the caller's header first, so a foreign file takes no record,
                and starts a line of its own after a torn one; a thread's
                record that fails its tag is skipped and counted
                (`read_sealed_records`), never shown, and `Store.load` says so
                once on stderr: `! N records in thread ID could not be read --
                skipped`; a whole-blob file is still refused whole)
                bounded (bounded context reads: a regular file opened without
                waiting for a writer, the newest lines within a byte budget)
                users (the named users, their store under state/users/, and
                this machine's login: sk user)
                look (the living prompt's state: the one switch and the 3
                parts that follow it, the height, the six colour roles,
                look.clean for every line sk says, the look file the
                widgets read; Anim, the one animator: each mood's frames,
                derived from the stored face, and the 5 progress kinds,
                PROGRESS; sk look, sk height)
                awaken (sk awaken: the temperament, the birth -- one JSON
                object, `why` first, then the personality paragraph and
                the face's eyes and mouth -- the pace, its voice where a
                player is: keep, again or none)
                words (the temperament and the faces: the kit, every mood
                made from its parts, the faces file, the shipped
                personality; no verb. bin/spark answers an older shell's
                `sk words greet`, silent)
                voice (sk voice: the engine's fetch, size and sha256 before
                a byte unpacks; speak, the machine's own speaker, play and stop;
                Engine, Kokoro loaded once through the runtime's C API;
                Stream, one raw stream to the sound card a burst;
                listen, the recording removed before it returns; the clear
                reading of a command, a do step, a block; the screen reader;
                the lead-in, silence after quiet; Reader, the lines
                spoken in two threads of their own, the next made while one
                plays; Sentences, a streamed reply cut into sentences)
lib/spark/forge/  index.html spark.css spark.js manifest.webmanifest favicon.svg
                  mark.svg -- the page, ASCII, no inline script; tokens.css
                  (the colors and the fonts, the one source of sk's look,
                  which spark.forgewright.ai copies at the tag), theme.js
                  (the chosen theme before first paint), fonts/ (six woff2:
                  Atkinson Hyperlegible Next, Monaspace Neon and Xenon,
                  SIL OFL 1.1, CREDITS.md)
home/           the shared $HOME mirror, linked. .config/spark/ holds the two
                widgets (widget.bash widget.zsh), the two rc hooks (hook.bash
                hook.zsh: PATH, the widget, the blank row, completion), the
                two completion files
                (completion.bash completion.zsh: TAB completes the verbs and
                their names, offline), the banner, spark.env.example,
                words.d/ (the shipped personality, one file per temperament:
                plain, warm, playful, terse) and faces.kit (the parts a face
                is made of: eyes, mouth, body)
linux/home/     the systemd user units (.config/systemd/user: spark-serve spark-forge
                spark-check.service + spark-check.timer)
templates/      rendered, not linked: .config/spark/launchd/spark.{serve,forge,check}.plist
                (the 3 launchd agents); .config/spark/sv/spark-{serve,forge,check}/
                (the 3 runit service directories: run, finish, log/run; rendered
                only where init_shape() selects runit)
tests/          smoke.py (the spine end to end against a stub engine; its
                body is four parts, --part line|read|machine|tree, suites of
                their own in the gate, and bare runs the four in a row)
                serve_smoke.py forge_smoke.py bench_smoke.py
                policy_test.py (every row of forgeserve.ROUTES with 3
                callers: nobody, a user, the admin)
                vault_test.py (RFC 8439 vectors, round-trips, refusals)
                knowledge_test.py (the knowledge on a fixture machine: the
                readers, the store, a manual's commands on pages shaped by
                hand, the judge on the entries built from them)
                sandbox_test.py (the review, every named apply refusal, a run's
                life and its lock, and the real escapes where the probe says
                this machine has a sandbox)
                qr_test.py (ISO 18004 format table, the RS vector, a decode-back)
                mcp_test.py (contract 16 against a stub MCP server and a stub
                engine: every gate of the client, a named check each, and
                sk steps)
                voice_test.py (the voice: a stub runtime, player and recorder;
                the fetch's refusals, the speaker awaken picks, the clear reading;
                the splitter, the lead-in, the Reader's two stages timed)
                docs_test.py (the docs say what the tree holds: credits, counts,
                the voice)
                widget_pty.py (the widgets at a pty, in three parts the
                gate runs side by side -- the one long session, the living
                prompt, the shells of their own -- the pager, and completion)
                check_selftest.py (a standalone entry to sk check --selftest)
                install_test.sh get_test.sh update_test.sh uninstall_test.sh
                finish_test.sh (the runit finish scripts, sv and sleep stubbed)
                gate.sh (the one test list: `fast` is what a commit runs,
                `full [lint|smoke|serve|rest|sandbox]` what CI runs, one job per
                group, lint first and alone;
                the hooks and ci.yml name no test themselves; the selftest
                and chaos lead rest, and SPARK_GATE_FAIL_FAST=1, ci.yml's,
                stops full at the first suite that fails; full runs the
                suites side by side through gate_run.py, in CI too, and
                SPARK_GATE_JOBS=1 one at a time)
                gate_run.py (full's runner: the suites SPARK_GATE_JOBS at
                a time, the CPU count by default, the longest first by
                ~/.cache/spark/gate-times, else by gate.weights, the
                seconds measured once and shipped for a machine with no
                ledger; each log printed whole when its suite ends;
                --selftest on stand-ins)
                gate.weights (one row a suite of gate.sh, label and seconds;
                docs_test holds the two lists equal)
                land.sh (lands a commit: a try/ branch, CI, then main moved
                forward to the same commit; `--passed SHA` is the one check
                "ci.yml passed", asked by the pre-push hook and release.yml)
                land_test.sh (the pre-push hook and land.sh, against a stub gh,
                a stub curl and a bare repository)
                patch_test.py (a patch's limits: under a three-part
                heading no protected path changes, the help and the row count
                stay, the diff is under the cap, every bullet is
                `- S<n>: ... (#N)`; --selftest proves it on a scratch repository)
                audition.py + audition/ (the editor's briefs against a live
                model, lints as the judge; audition/ground/ holds the grounded
                contracts' set of 10 cases, run under --ground alone, scored
                the same blind way, the score written by hand as
                MODEL_<NAME>_GROUND; --selftest proves the lints with no
                model; not in the gate)
                model_validation.py (the pinned Linux CPU engine and the qwen3-5-2b
                weights, hashes checked, six synthetic requests on loopback, one
                JSON record of what was proved; not in the gate, bench_smoke.py
                runs its selftest)
                line_audition.py + line_audition/ (the prompt line per OS and on
                sk's own verbs against a live model; answers graded by each
                OS's command facts and sk's tree; cases.json holds the
                questions, 24 of those about sk held out and never tuned
                on, 24 more second phrasings to tune on; accepted.json
                holds commands the grader accepted: the
                line's judge may ask again about none of them (precision);
                its selftest in smoke)
                use_cases.py + use_cases/ (the tasks people bring to sk, end
                to end, against a live model: cases.json, 85 tasks for seven
                kinds of user, 21 held out and never tuned on; inputs/ the
                texts, code and logs they read; replies/ the model's replies a
                run --record kept, which replay serves from a stub engine in
                the gate; its selftest in smoke)
                forge_probe.py URL (the page's server's gates asked from the wire --
                wire.probe_gates, the hardening row's probes -- one line per
                gate, exit 1 when any does not hold; against a real server)
.githooks/      pre-commit (tests/gate.sh fast: the privacy gate, syntax one
                file per call, the cheatsheet's 80 columns, ASCII,
                shellcheck, docs_test), commit-msg (the privacy patterns
                over the message -- history is public too), pre-push (no
                test: main and a v* tag are refused unless ci.yml passed
                for that commit)
.github/        workflows/ci.yml: on a push to any branch and by
                hand, never a tag; on main lint's first step asks whether
                the commit, or one with the same files, passed on its
                branch already and, when it did, lint stops,
                every other job skips and green accepts it, so the landing
                skips the gate; lint
                runs first, alone
                (tests/gate.sh full lint and zizmor over the workflows), and
                every other job needs it; linux and macos run tests/gate.sh
                full, one job per group of suites (smoke, serve, rest), each
                job's gate-times ledger kept as an artifact, then a real
                bootstrap in the rest job; sandbox runs `tests/gate.sh full
                sandbox` and the `sandbox` row in debian:12 and ubuntu:24.04
                containers, the overlay (bwrap 0.12) and the copy mode
                (0.9) for real, each row naming the mode it expects;
                debian, arch, void, fedora
                and opensuse containers run the one-liner as a new user
                (void under a runsvdir started for the job: the supervised
                spark-check is proven there)
                workflows/release.yml: the GitHub Release from the CHANGELOG
                section, on a signed v* tag whose commit ci.yml passed
                workflows/codeql.yml: GitHub's static analysis over the python
                and the javascript, on a push to main, a pull request and weekly
                workflows/advisories.yml: checks published upstream advisories
                weekly for the pinned native llama.cpp and sherpa-onnx releases.
                .github/advisories.py reads LLAMA_VERSION in engine.env and
                VOICE_RUNTIME_VERSION in voice.env. It verifies each upstream
                tag and compares native build numbers (bNNN) or stable version
                triples with the published affected ranges. A match fails
                the run and names the advisory, pin and range in the summary.
                The summary lists unclear packages, ranges and conflicting
                fixes for review. A review item published after the pinned
                commit also fails the run. An older or undated item stays
                in the summary. A failed lookup fails the run. The job
                has read access only. It opens no issue and changes no pin.
                workflows/line-audition-help.yml: by hand, availability and option
                facts per OS; local search references stay outside the tree
                dependabot.yml: the workflows' action sha pins, kept current weekly
                PULL_REQUEST_TEMPLATE.md; ISSUE_TEMPLATE/bug.yml (the bug form,
                its fields required), config.yml (no blank issue) and model-row.md
LICENSE         GNU Affero General Public License version 3, verbatim
NOTICE          AGPL-3.0-only scope, separate works and earlier MIT terms
LICENSES/       the retained MIT notice and the CC BY-SA 4.0 terms
assets/         banner.svg -- the banner as rectangles, for the README and the project site
                (banner-light.svg is the site's light-theme variant; the site reads
                both from this tree at the newest release tag);
                banner-svg.py makes both from home/.config/spark/banner; icon-svg.py
                makes the favicon, the app icons and the social card the same way
CREDITS.md      every third-party project sk downloads or installs,
                with its license; sk's own code is LICENSE
CHANGELOG.md    every release; release.yml reads its top section as the notes
AGENTS.md       the rules an AI agent follows here, for GitHub Copilot and others
docs/           every other document. With a release (the
                landing rule): REFERENCE.md (this file, the maintainer's
                reference), INSTALL.md (every step and every key),
                CHEATSHEET.txt (one page, 80 columns, what `lp` prints),
                CONTRIBUTING.md (how a change lands, and the voice). The first
                hour and the apps are sections of README.md
```

Runtime paths. Config is `~/.config/spark/`: `site.env`, `spark.env`,
`theme.env`, `keys.env`, `mcp.env`, `models.env` (yours),
`privacy-terms`, `soul`, `personality`, `faces`, `voice` and `memory`
(the pre-v1.4 facts file, read until the first write). `voice` (0600)
is the machine's own voice, `KEY=value`: `SID` and `SID_PT`, its two
speakers. Awaken writes it, or `sk voice on` on a machine
that has none. `personality` (0600) is the paragraph
`sk awaken` writes after the soul's fixed core. `faces` (0600) is
`MOOD=frame` per line, every mood, plus `RATE=` and `TEMPER=`. Awaken
writes it, and every face passes `look.clean` when it is stored and
again when it is drawn. An older awaken's `words` file is read by
nothing.
`theme.env` is a palette a look layer may write, never sk (contract
3). `soul` is prose, 0600, yours, never linked from `home/`. `memory`
there is the pre-v1.4 fallback: the facts live sealed in your store
since v1.4, and the file is read until the first write.

State is `~/.local/state/spark/`, 0700:

- `api-token` 0600, `serve-url`, `serve.pid`, `serve.log`, `serve.lock`.
- `peer` 0600: what a client's other machine is, one JSON object
  `{url, kind, n_ctx}`, `kind` `spark` or `engine` (`wire.PEER_FILE`).
  The probes write it, and again when the kind they see differs.
  `sk client URL|off` removes it.
- `forge-token` 0600, `ember-token` 0600, `forge-url`, `forge.pid`,
  `forge.log`, `forge.lock`.
- `router/` (`spark.gguf`, `ember.gguf`, `presets.ini`): the router's
  models dir, written by `sk serve`.
- `mcp-tools` 0600: the tools `sk mcp` last listed, one line a tool
  and a stamp line a server (contract 16), read by the prompt line's
  prefix and by `sk do`.
- `mcp-values` 0600: each tool's purpose and its arguments' values, as
  a trusted server's list and rows said them (contract 16). The prompt
  line's prefix alone reads it.
- `machine/` 0700: `NAME.facts` and `NAME.now`, 0600, what a program
  of this machine such as the desktop writes for the prompt line
  (contract 4). sk reads it and never writes it.
- `line-seen` 0600, on a client: where its last line turn landed, and
  the `FORGE`'s newest thread and its turns then
  (`forge.LINE_SEEN`). A client's `??` reads it.
- `off`, `widgets/`, `turns/`, `chat-history` 0600, `brain` 0600,
  `check.json` 0600, `bar` 0600, `bench.jsonl`, `tune.json` 0600. The
  0600 files here are written by `vault.write_private`, after
  `state_dir()`.
- `check.lock` 0600: the flock a check holds while it merges its rows
  into `check.json`. `check-history.jsonl` 0600: one line per status
  change of a check row (contract 7). `alert` 0600: the rows that
  turned worse or healed, for the prompt to say once (contract 6).
- `proof.<pid>` 0600: the bash widget's proof for the next prompt. The
  prompt empties it, and the next question and the shell's exit remove
  it.
- `notice-shown` holds the program license identifier. An older empty
  marker triggers one notice on transition. The screens of `sk
  setup` and its rows in a pipe carry the terms and the warning, so
  both write the marker. `get` prints them itself with `--clone-only`,
  and before the setup of a release older than the screens. In a dumb or
  narrow terminal, `sk setup` prints its terms after the banner,
  before its first question and before any write. Without `--yes` it
  asks `* go on? [no]: ` once
  (`question()`). A no prints `* nothing changed` and ends setup, exit
  0, with no marker. With no terminal, `--yes` or `SPARK_YES=1` it
  prints the lines, asks nothing and goes on. Either way the marker is
  written, and a later setup says nothing. `get` runs such a setup with
  `SPARK_NOTICE_SHOWN=AGPL-3.0-only` in the environment. This internal
  value tells setup that the current terms were shown a moment ago.
  Setup asks only the question, or nothing where it would not ask.
  A no there prints `* nothing set up -- ~/.spark/bin/spark setup when
  you are ready`, the clone's own path, exit 0. `sk update` prints
  the lines once without a matching marker, a terminal or not,
  with no question, and does not read the seam. `sk ver --credits`
  prints them every time.
- `replaced.bash` and `replaced.zsh`: what each key did in that shell
  before the widget bound it, `NAME<TAB>KEY<TAB>binding` a line, `-` for
  nothing. The widget writes it only when it differs, and `sk keys`
  reads it.
- `look` 0600: the living prompt's state for the widgets (contract 6),
  written by `look.render` alone. `news`, `news-seen` and `last-seen`
  are gone: nothing reads or writes them, and an older machine's copies
  go with the state at `sk uninstall`. `loads.json` maps a model
  file to its last load in seconds (`engine.record_load`), for the
  waking bar's estimate.
- `threads/`: pre-v1.4 plaintext threads only. `sk user claim` seals
  them away. A sealed thread of the same id is replaced only when its
  messages start the plaintext ones, what a crashed claim leaves
  (`forge._claimed_part`). Otherwise that plaintext thread stays, said
  in one line.
- `runs/<id>/` 0700: a sandboxed run. `meta.json` 0600 holds numbers and
  names only. `lock` is the flock its driver or a `--review`, `--accept`
  or `--discard` holds. `up/` and `wk/` are the overlay's on Linux.
  Older Bubblewrap uses `copy/`, macOS uses `clone/`, and both record
  the initial copy in `manifest.json`. The macOS run also has `home/`,
  `tmp/` and `profile.sb`. During apply, private `staged.json` and
  `delete-*` records identify temporary files and track removals.
  The dir is removed whole once the run is applied or
  discarded. `runs/.lock` serialises a new run's count and mkdir.
  `runs/detach.lock` is the one detached run's flock.
- `sandbox/probe.json`: the probe's answer, keyed by the bwrap version,
  the kernel and the AppArmor userns switch.
- `users/<name>/` 0700 per user: `key` and `token.hash` 0600. `key` is
  the wrapped data key, and on its second line `verifier <sha256>`, the
  token's verifier. A token change is one atomic replace of `key`,
  fsynced (`users.write_key`), so a crash leaves the old token or the
  new one in force. `token.hash` is a copy written after it, the one
  verifier a store from before v1.77 has (`users.verifier`). Then that
  user's sealed
  `threads/`, `kept/`, `memory`, `chat-history` and `ledger`. `kept/`
  (0700, made on first use) holds the kept threads: the same sealed
  files, the same header, never pruned or cleared. The box account's
  store holds `audit` too, the admin actions.
- `account` 0600, this machine's login (name and token), and
  `account-key` 0600, the unwrapped data key, so the hot paths never pay
  the KDF. The cache holds its name and token hash beside the key in
  one atomic replace (`users.cache_key`). Readers pass the same captured
  name and token to `users.account_key`: an interleaved login or a token
  rotation leaves a matching key or a cache miss. A miss is recovered
  with that token, without changing the login. Older unbound caches
  are recovered through the token too; their bytes are never trusted.

Data is `~/.local/share/spark/{engine,models,voice}`, `voice` only
once the voice was turned on. Tools are linked into `~/.local/bin`:
`spark`, `explain`, and `sk` and `fsk`, two more names for `spark`.
Another program's `sk` or `fsk` is never replaced.
`sk uninstall` (`lib/spark/uninstall.py`) removes all of it but the
sealed stores, the account keys and your prose. The soul and its
personality stay. The faces and voice files go, and an older awaken's
words file.
`--purge` takes those too. It runs bootstrap once first, headless
undone through its row. It gives back a look an older sk set, as
the `handback` row does (contract 1). It never runs `site.apply` or
`check.refresh` after: each would put things back. Root steps become
`todo` rows when sudo refuses. The clone goes last, only when it is
`${SPARK_HOME:-~/.spark}` and clean.

## Contracts

These are the only interfaces between parts. Everything else is private
and may change freely.

1. `bootstrap.sh --list-packages` prints one package per line, after OS
   and site branching. `--list-tools` prints
   `repo-relative-path<TAB>name` per line. `--list-models` prints the
   model table with a RAM fit per row and marks the chosen one. Its
   header names the engine build this machine gets: `engine.backend`,
   metal, vulkan or cpu. Bootstrap evals every such decision from
   `lib/spark/facts.py`. With automatic settings on Linux, positive
   VRAM or an Intel i915 or xe render node selects the Vulkan build.
   Without VRAM counters on Intel, serve checks the engine's
   `--list-devices` under its render group before requesting automatic
   layer placement. A failed probe selects zero GPU layers. The build
   and the requested layers alone cannot confirm GPU use.
   The Intel path uses the detected render node for setup, device
   discovery, benchmarks and serving. A benchmark needs a number:
   it requests 0 layers after a failed probe and 999 for a full
   layer trial when automatic placement is available. The tune file
   keeps the server policy separately. Applying an unchanged layer
   count leaves `SPARK_NGL` alone, so startup can probe again.
   With `SPARK_THREADS` empty, Linux counts physical cores within
   process affinity and limits workers to the visible CPU quota.
   The engine uses the same count for prompt processing by default.
   A line of its own says what the speed cap held
   back, when it did. `--fetch URL DEST SHA` runs the download primitive
   alone: download, verify sha256, or die having removed its own partial
   file. `sk check --chaos` rehearses that. Nothing else calls it.
   `--dry-run` prints rows `ok|would|skip|todo <what>  <why>` and ends
   with `Nothing to do` or `N to do`. A `todo` needs the user, such as a
   placeholder in site.env. `--dry-run` never calls sudo. An apply run
   prints only what it changed and what needs the user, and ends with
   `Nothing to do`, `N changed`, `M need you` (`1 needs you` for one) or
   `N changed -- M need you`. Its `ok` and
   `skip` rows and its section headers are silent unless `--verbose`,
   because a converged machine has nothing to report. `--dry-run` stays
   the full report: `sk check`'s configs row and
   `tests/install_test.sh` read those rows. An apply run that will need
   root asks for sudo once, before it touches anything (`sudo_upfront`),
   and only at a terminal. Over ssh or a pipe there is nobody to answer,
   and a run needing no root, such as `sk update` on a converged
   machine, must not be made to ask. What needs root is what the dry run
   marks `(sudo)`: `root_pending` runs it first and names those rows in
   the ask, `sk needs sudo once, now, for packages.` With none
   pending there is no ask. So a user with no sudo, a standard account
   on a shared Mac, sets up a machine with no model. No sudo on the
   machine at all, with a root step pending, is one line and exit 1, up
   front. The `rc` row appends one marked line
   (marker `config/spark/hook.`) to the end of the login shell's rc
   file: `~/.bashrc` or `~/.zshrc`, by `$SHELL`, else the passwd entry.
   It creates the file if absent and never truncates it. A symlinked rc
   file is treated like any other file: the marker looked for, the line
   appended. Another shell, or a bash older than 4, is a `todo` naming
   the fix. On bash, a regular `~/.bash_profile` that neither sources
   `~/.bashrc` nor holds the marker shadows the hook on a console login.
   The `rc-login` row appends the same marked line there. The line is
   added whatever the keys are: it carries `PATH`, `TAB` completion,
   the `? words` line and the row above the prompt. `sk setup` asks
   at a terminal whether to add the keys too (`setup._keys`). A no is
   written as `KEYS=off` in `keys.env` with the other writes
   (`setup._write`), never before. So a setup that stops at a question
   leaves no file. `sk keys off` writes the same line and touches no
   rc file. `sk uninstall` removes the rc line, through a symlink
   too (`uninstall.strip_rc_line`). It reads and writes bytes, through
   a temp file renamed over the link's target. A link into a git work
   tree is another project's tracked file (`uninstall.rc_tracked`, a
   `.git` above the target). It is left as it is, and one `!` line
   names the file. `sk keys` says `off` and why when the rc file
   lacks the line or the shell has no prompt line (`keys.no_line`), and
   `sk keys on` never promises keys such a shell cannot load. Three
   hand-back
   rows cover what older sparks made. The `micro` row removes the plugin
   links a pre-v1.10 install left under `~/.config/micro` and names the
   app's own repository. The `agent` row removes the Pi runtime v1.104
   to v1.105.1 kept under the data directory, once, and says `the Pi
   runtime is off this machine now`. The `handback` row, run by `sk
   update`,
   gives back the look a pre-v1.62 sk set: the stock console palette
   and font, a loud boot, the motd and `/etc/issue`. On macOS it removes
   the Terminal.app spark profiles. It is idempotent, and once it acted
   it says `the look is off this machine now`.
2. `install.sh --dry-run` prints rows `ok|would link|would render|would
   back up  <path>` and the same final line. Apply is quiet the same
   way: an `ok` row, already in place, prints only with `--verbose`.
   Link is a symlink into the repository. Render is a regular file
   written from `templates/`, the launchd plists. An existing regular
   file, or a symlink that points outside the repository, moves to
   `<path>.bak`, never overwritten. A stale symlink into the repository
   is replaced. The rc file is contract 1's.
3. Config files are `KEY=value` lines. Every reader refuses any other
   non-blank, non-comment line (``^[A-Z_][A-Z_0-9]*=[^;`$()|&<>]*$``).
   Keys start with an uppercase letter or underscore; digits may
   follow. Unknown well-formed keys still load. Lines end with `LF` or
   `CRLF`; the last line needs no ending. Blank lines and comments may
   start with ASCII whitespace. Only a whole-line `#` starts a comment.
   One pair of surrounding double quotes is removed. Other quotes,
   backslashes, spaces and inline `#` are literal. A leading `~` or
   `~/` then expands to the home directory. Empty values are absent.
   Within each file, the first non-empty value of a key wins.
   Every line is checked, even a duplicate or a shadowed value; a bad
   line refuses the file before any of its values are applied.
   Writers using `site.set_keys` hold a private sibling lock from the
   read through the atomic replacement of one file. Setup combines
   its choices with the example only if the file is missing.
   Bootstrap seeds missing files from their examples through the same
   lock. It keeps existing settings and can make their mode private
   only on a regular file owned by the caller with no other hard links.
   A dry run neither takes the lock nor changes the mode or settings.
   A symlink or a file that cannot be read or validated is left alone.
   The empty lock file stays in place; remove
   it only after all writers have stopped. Other writers and external
   edits do not take this lock.
   Before replacement, the new file is synced. After replacement, its
   directory is synced. A failed or unsupported directory sync reports
   that the settings were published but durability is not confirmed;
   it is not a success. Applying settings to packages or services is a
   separate step. If it fails after a save, the setter reports that
   the settings were saved and setup may have applied only part of the
   change. It does not roll back the saved settings or outside effects.
   The keys:
   - `site.env`: `SITE_NAME SITE_USER SITE_SET_HOSTNAME SITE_PEER_AI_URL
     SITE_PEER_SSH SITE_AI_MODEL SITE_EMBER_MODEL SITE_AI_BUDGET
     SITE_AI_BUILD SITE_NVIDIA_MIB SITE_HEADLESS SITE_SHARE`.
     A key an older sk wrote, such as `SITE_THEME` or
     `SITE_QUIET_START`, still loads: a well-formed key sk does not know
     is not refused, and nothing reads it.
   - `spark.env`: `SPARK_PORT SPARK_BASE_URL SPARK_PREFER_URL
     SPARK_SERVE_HOST SPARK_ENGINE_DIR SPARK_MODELS_DIR SPARK_MODEL
     SPARK_NGL SPARK_CTX SPARK_FLASH_ATTN SPARK_KV SPARK_THREADS
     SPARK_EXTRA_ARGS SPARK_MEM_NEEDED_GB SPARK_API_KEY_FILE
     SPARK_API_KEY_ORIGIN
     SPARK_TIMEOUT SPARK_MAX_TOKENS SPARK_REVEAL SPARK_LOOK
     SPARK_HEIGHT SPARK_VOICE SPARK_VOICE_RATE SPARK_VOICE_DEVICE
     SPARK_HISTORY SPARK_MEMORY SPARK_KNOWLEDGE SPARK_SERVICE
     SPARK_FORGE SPARK_FORGE_HOST SPARK_FORGE_PORT
     SPARK_FORGE_TOKEN_FILE SPARK_FORGE_CERT SPARK_FORGE_KEY
     SPARK_FORGE_NAME SPARK_FORGE_NETWORKS SPARK_CA_FILE
     SPARK_SOURCE_URL`.
     `SPARK_CTX` is one request's room, 8192 by default and set by hand.
     The engine serves one slot (`-np 1`, `parallel = 1` in the router's
     presets). Left to itself llama-server opens four and shares one
     cache of that size among them, and a third 4k prompt purges a
     slot's warm prefix. The `serve` row says the slots and the cells.
     `SPARK_FORGE_CERT` and `SPARK_FORGE_KEY` are the page's
     certificate pair, PEM files, the key 0600, both or neither: with
     them the page serves https (`sk serve https`, contract 9).
     `SPARK_FORGE_NAME` is the name in the page's HTTPS links; otherwise
     links use the bound address. `SPARK_FORGE_NETWORKS` is an optional
     file-only list of approved profile and origin hashes, or `local`.
     `sk serve https --wifi add` checks the active protected Wi-Fi
     profile through NetworkManager and requires a matching .local name.
     The page and its certificate guide follow one approved private IPv4
     address. An unknown profile, missing tool, different name or fixed
     address mismatch gives loopback. The engine is separate.
     `SPARK_CA_FILE` is a PEM bundle beside
     the system store for every https request sk makes itself. The
     downloads run through curl, which does not read it. What `sk
     client URL --ca FILE` and `--pin FINGERPRINT` save lives under
     `~/.config/spark/trust/`, one file a host, 0600. A root
     verifies that host by name and no other host. `--pin` with the
     page's own fingerprint keeps that one certificate. With its root's
     fingerprint it saves the root, for that host only. The pair `sk
     serve https own` mints lives under `~/.local/state/spark/https/`.
     `SPARK_REVEAL_CPS` is optional: the reveal pace in characters a
     second (`sk reveal`).
     `SPARK_LOOK` is `auto`, `on` or `off`, `off` until `sk awaken`
     sets `auto` (`sk look on|off|auto`). Motion, colour and words
     follow it, each by its own `auto` rule (`look.active`): a terminal,
     not `TERM=dumb`, and for colour `NO_COLOR` unset. An older
     `SPARK_LOOK_*` key still loads, and nothing reads it.
     `SPARK_HEIGHT` is 1 to 5, default 1 (`sk height N`). The 6
     `SPARK_*_SGR` variables are environment only, never read from a
     file.
     `SPARK_VOICE` is `off`, `clear` or `on`, default `off`, anything
     else `off` (`sk voice clear|on|off`). `SPARK_VOICE_RATE` is the
     clear voice's speed, 50 to 300, default 100 (`sk voice rate
     N`). `SPARK_VOICE_DEVICE` is the ALSA device the voice plays to
     and listens on (Linux), such as `plughw:1,0`, default ALSA's own.
     `SPARK_VOICE_LEAD_MS`, 0 to 1000, is environment only, never read
     from a file. It is the silence in milliseconds a stream opens with,
     or a clip starts with after `voice.WAKE_AFTER` of quiet, 250 by
     default (`voice.LEAD_IN_MS`).
     `SPARK_PERSONA_EXTRA` is still read as the soul's fallback, and the
     `soul` row warns while it is set.
   - `models.env`, and `~/.config/spark/models.env` for your own rows:
     `MODEL_<NAME>="<file> <url> <bytes> <sha256> <ram_gb>"`, with
     `MODEL_<NAME>_LICENSE="<name> <url>"` on every row.
     `MODEL_<NAME>_TESTED="line"` marks a row proven on `sk line`.
     With an open license (`config.OPEN_LICENSES`: Apache-2.0 or MIT) it
     is a row `auto` may pick. The API's `open` reports this catalog
     rule. For three GGUF files with no quantizer declaration,
     `license` marks file terms unverified and names the base terms.
     Your rows keep your declaration and optional `MODEL_<NAME>_NOTE`
     even if the file matches one on the list. The SBOM records
     your declaration separately from the file review.
     `MODEL_<NAME>_GROUND="<kept>/<run> <YYYY-MM-DD>"` is the grounding
     audition's score, written by hand from a `tests/audition.py --json`
     run, the way `_TESTED` carries the line proof. `sk model list`
     shows it in the proof column and spark.forgewright.ai/models/
     renders it. The list's order is the priority: `auto` takes the
     first tested row that fits, for the prompt line and for the chat
     model beside it (`engine._choose`). A name in both files is
     refused, naming both.
   - `distro/<id>.env`, one per Linux package family the oracle
     `distro()` knows (`debian`, `arch`, `void`, `fedora`,
     `opensuse`): `PM PM_INSTALL
     PM_TARGET PKG_CORE PKG_ENGINE PKG_AI`, the same 6 keys in every
     file (`packages.KEYS`, and `tests/docs_test.py` asserts it).
     `distro()` lives in `lib/spark/__init__.py` beside `is_wsl()`,
     bootstrap.sh evals it from `lib/spark/facts.py`, and
     `SPARK_OS_RELEASE` pins it. `init_shape()` sits beside it, and
     `SPARK_ETC_RUNIT` and `SPARK_VAR_SERVICE` pin the runit answer.
   - `voice.env`: `VOICE_RUNTIME_VERSION`, then
     `VOICE_RUNTIME_LINUX_X64`, `VOICE_RUNTIME_LINUX_ARM64`,
     `VOICE_RUNTIME_MACOS`, `VOICE_MOUTH`, `VOICE_EARS` and `VOICE_VAD`,
     each `"<url> <bytes> <sha256>"`, and `VOICE_RUNTIME_LICENSE`,
     `VOICE_MOUTH_LICENSE`, `VOICE_EARS_LICENSE` and
     `VOICE_VAD_LICENSE`, each `"<name> <url>"`. `lib/spark/voice.py`
     and the SBOM read it, and `tests/docs_test.py` looks every licence
     up in `CREDITS.md`.
   - `~/.config/spark/voice`: the machine's own voice, `SID SID_PT`,
     the English speaker and the Portuguese one. Its reader takes
     these two keys and ignores any other line, so a file an older
     sk wrote keeps its speaker. A speaker that is missing or out
     of Kokoro's table reads as no voice.
   - `~/.config/spark/theme.env`: a palette a look layer may write,
     `THEME_BG THEME_FG THEME_ACCENT THEME_MUTED THEME_ANSI_0..15`.
     sk writes none. `THEME_LOGO` is optional: 6 colour names, one
     per banner row, `bright-` allowed. `sk ver` draws the logo in
     them (`cli.recolour`), and the bar line takes its accent slot from
     the file (`bar._accent`). Without the file both keep their own.
   - `~/.config/spark/keys.env`: the keys the widgets bind, written by
     `sk keys` alone: `KEYS_ASK KEYS_RECALL KEYS_HEIGHT KEYS_LISTEN
     KEYS_STOP`, each `Esc a`, `Ctrl-g` or `none` (`keys.NAMES`,
     `keys.CTRL_OK`). Both widgets read it line by line as the shell
     starts, never sourced. A value of another shape keeps the default.
     `KEYS` is `on` or `off`, absent is `on` (`sk keys on|off`,
     `keys.is_on`). With `off` the widgets bind none of the 5 and leave
     the Esc wait alone. Enter, Ctrl-U, Ctrl-L, paste, the `? words`
     line and the row work as with the keys on. The per-key lines are
     kept across off and on.
   - `~/.config/spark/mcp.env`: the MCP servers sk may start
     (contract 16), written by `sk mcp add`, `rm` and `trust`, 0600:
     `MCP_SERVER_<NAME>="<absolute path> [words]"`, `NAME` matching
     `[A-Z][A-Z0-9_]{0,31}`, and `MCP_SERVER_<NAME>_TRUST`, `yes` or
     `no`. `MCP_SERVER_<NAME>_PIN` is what `sk mcp trust NAME on`
     saw: the program's sha256, `launch=<sha256>` of its resolved path
     and argument vector, and `tool=flag` for each tool. The flag is
     `r` (reads), `d` (may destroy) or `-` (`mcp.pin_value`). A key that
     ends `_TRUST` or `_PIN` is no server.
   Precedence: non-empty environment, then `spark.env`, then `site.env`,
   then default. Empty values do not hide a lower-precedence value.
   `tests/config/cases.json`, run by `tests/smoke.py`, holds the shared
   shell and Python fixtures.
4. `sk line --cwd D --shell S` reads the prompt buffer on stdin and
   prints two lines. Line 1 is `cmd<TAB>command`, `danger<TAB>command`,
   `answer` or `error`. Line 2 is the hint, the answer or the reason:
   one line, cut at a word to a character budget. A hint or a reason is
   80 at most, an answer `cli.ANSWER_MAX`. Accepted command and proof
   text is kept exactly. Controls, line separators, lone surrogates and
   text past `cli.LINE_COMMAND_MAX` (1000 characters) are refused whole,
   never folded or shortened. Line 1 is written the moment
   the command is complete, and lines 2 and 3 follow; after line 1, a
   failure makes line 2 its reason and exits 1. The verdict
   (`judge.verdict`) runs before line 1 is written. A command it finds
   wrong is asked again once, with the tool's own manual lines as a
   Reference block in the user message. Line 1 is never repainted:
   still wrong, it lands and the hint names what to check.
   With knowledge on, the first question can name a single
   `sk VERB` directly. Its stored help then supplies the Reference
   block within the usual size limit. Other questions keep the
   search confidence threshold. The model is asked to write hints
   and answers in the language of the question unless asked otherwise,
   preserving command syntax and supplied values. When the command is
   `sk model`, line 2 names the model that answers, asked of that
   engine at that moment (`cli._running`), in English, Spanish or
   Portuguese. Without a name or a language it knows, the model's own
   hint stays.
   `SPARK_KNOWLEDGE=off` is the line without it. A `??` names the
   command it changes beside its words (`cli.MORE_ASK`). Its Reference
   block holds only a program its words bring in as a tool
   (`grounding.new_tools`), never its own command's manuals.
   The judge's shell reader finds the previous command's programs.
   Quoted operators stay in their arguments; wrappers lead to the
   command they run. An unreadable command supplies no program names.
   A finding has a kind (`judge.Finding`). `missing` is a program
   that is not on this
   machine, and `flag` an option its manual does not name. A
   `--no-FOO` counts as named where a program's manual names `--FOO`, as
   systemctl's `--legend=BOOL` takes `--no-legend`. After a
   sub-command, an option is held to the sub-command's own page where
   the store has one (`git log`). Where the synopsis puts the options
   after the command (`dnf5 <command> [options]`), the program's own
   are taken there too, and `dnf` reads dnf5's pages. A program whose
   manual lists its commands (`systemctl restart`) is checked to the
   end, and one that runs another command (`ssh HOST ls -la`) up to
   that command. `command` is a word the manual's list of commands
   lacks. `verb` is a word or an
   option sk does not take, and `placeholder` a `<name>` left in the
   line. `quote` is a quote, a `$(` or a backtick left open. `slot` is
   a capital word of sk's own help copied as it stands, such as
   `NAME` or `URL`. A slot is the user's own value, so it is never
   asked again: the line lands and its hint ends `type the NAME before
   Enter`. `value` is a tool call's value copied from the tool block's
   placeholder for it, `name=NAME` or `level=N`
   (`persona.tool_stand_ins`, #168), and it is asked again. Unknown is
   not wrong: a program with no
   entry, or a line the judge cannot read, earns no finding. On
   sk's own commands the judge reads the help's rows and the
   completion's words (`grounding.spark_tree`). A leading option must
   be one `bin/spark` answers, such as `--version`. A verb's options
   are held to its own
   `-h`, the store's `sk VERB` entry, and a verb with no entry is
   unknown. Where the words a verb takes first are a closed set, the
   word must be one its rows or the completion list. Where a row writes
   two words, the second is held too: `sk serve boot maybe` is a
   finding. So is a word after one its row ends with (`sk keys off
   x`). The words of `sk keys` are closed by the completion's own
   list. A manual's list of commands closes a program's first word
   only when it can be trusted whole (`intake.command_set`). The reader
   takes an alias in parentheses, as in `search (se)`, and a tag that
   ends in `...`. A list that holds a word of prose
   (`intake.PROSE_WORDS`) or a word a line break cut is no list.
   Neither is one over `intake.COMMANDS_MAX` words. A list keeps `seen`
   beside it: the other command words the page shows the program
   taking. The judge takes a word of either. The list is stored with a
   version (`intake.COMMANDS_V`). One of another version reads as no
   list, so it closes nothing until the store is built again. The
   line's prefix carries sk's own commands as a map
   (`grounding.shell_map`), made from the rows of `sk help`. It is
   one help row a line (`grounding._map_lines`): every form the row
   writes, in full, then ` -- ` and the row's own words. No `a|b` is
   written, because a model copies what it reads, and `<words>` is
   `WORDS`. `tests/smoke.py` holds the map within `grounding.MAP_MAX`,
   3800 characters. Its first line says the commands are for a
   question about sk itself, and that a word in capitals stands for
   the user's own text, written as they wrote it. The brief
   (`persona.MODE_LINE`) puts the machine first: every question about
   it takes the system's own command. Then it names the topics that
   are sk's own, and says the system's users, services, packages,
   files, logs and network are never sk's. It never says what the
   model itself can or cannot do: such a sentence bred answers that
   refused. It asks for the user's own words and names as written, and
   for the help's own word (`NAME`, `URL`) where the user gave no
   value. It
   says sk keeps the last answer and the facts it was told. Its
   last sentence is one rule. A check or an action on this machine
   (reach a host, download, remove, install, record, look up a
   setting) is always kind=cmd with the command that does it. It is
   never words, even when the facts above already hold the answer.
   With the machine picture, a small model had answered "download
   URL" and "remove the packages nothing needs" in words.
   The line's prefix (`persona.prefix`, `line`) knows the machine it
   runs on (#166). Its first line says what the session is, from the
   environment alone (`persona.session`). That is the terminal
   (`TERM_PROGRAM`, else `TERM`: `persona.TERMS`) and the desktop
   (`XDG_CURRENT_DESKTOP`, else a socket: `persona.COMPOSITORS`). It
   is Wayland or X11, or a text console or an ssh login with no
   graphical display. The other shell modes take that sentence too,
   where "Keyboard only, no GUI" stood. After sk's own commands
   comes the machine picture (`persona.machine_picture`). It names the
   apps from their desktop entries, and how each came: the folder its
   entry is in (`persona.APP_DIRS`). It says which of `persona.KNOWN`,
   the programs a question reaches for most, are not installed. It
   names the home folders and the services the init
   starts: `/var/service`, systemd's `.wants` folders, launchd's
   agents. It names the network interfaces by kind. Nothing is run to
   read it, and nothing in it is a state: no window, no level, no
   value in use. So the prefix is the same bytes until the machine
   changes. Of 348 wrong answers read one by one, four in five had
   lacked a fact. Then comes what a program of this machine, such as
   the desktop, says in the machine folder (#167,
   `persona.machine_said`). It is read on every request, with nothing
   started. A `NAME.facts` file holds while the machine stays as it
   is. Its lines ride here, sorted by `NAME`, each writer's under a
   line naming it, and the tool block gives way to them. A `NAME.now`
   file is true right now. Its lines ride the first request's user
   message alone, `[now]` and the lines after the `[cwd]` line, never
   the cached prefix. One older than 15 minutes is skipped: its writer
   stopped. A file counts only as a regular file, never a link, of the
   user's own that no group or other may write, in such a folder. Its
   control characters go, a span that looks like a secret is held back
   and an empty line is dropped. A file keeps 3,000 characters and all
   the `.facts` 4,500, a `.now` 1,200 and all 1,500, cut at a line's
   end (`persona.MACHINE_CAPS`). Then every MCP tool rides
   (`mcp.line_block`, contract 16). Under `SPARK_LINE_BENCH=1` the
   picture's system part is the JSON file `SPARK_LINE_BENCH_MACHINE`
   names, and its `facts` and `now` lists stand in for the folder,
   which is never read then. The tools are the directory
   `SPARK_LINE_BENCH_MCP` names, or none. So the line
   audition's picture is never the machine's that runs it. With no
   file a bench turn reads this machine: `sk bench --line` measures
   the person's own line. The request fits the line's slot
   (`persona.line_slot`). That is `engine.SPARK_LINE_CTX` where a chat
   model is served beside it, else `wire.ctx`. The system message gets
   the slot less `persona.LINE_ROOM` (1000) cells, at
   `persona.LINE_CHARS_PER_TOKEN` (3.3) characters a cell
   (`persona.line_tools`). So the words, a Reference block, a re-ask
   and the reply still fit. The tool block gives way first: its
   values, then its purposes, then whole servers from the end. A cmd
   reply may start with a listed tool's exact name, of one server
   alone, and no program here may answer to it. Then it is that tool's
   call: `out_mute` is `sk mcp call out out_mute`, the words after
   it kept (`cli._called`, `mcp.as_call`). So is `sk out_mute`,
   where the word is no verb of sk's own. A call's bare values,
   words with no `=`, go in order to the required arguments it lacks
   (`mcp.keyed`, #168), when there are no more of them: `sk mcp call
   apps apps_open mpv` is `name=mpv`. The command is rewritten where it
   is read, before the judge and the danger checks, so
   `persona.tool_danger` reads the call. An
   answer in words may name one of sk's own commands: `sk VERB`
   with a verb of the tree, never inside a noun phrase
   (`cli._own_named`). Or it may tell the user which program to run
   (`cli._tool_named`): the word after use, run, try, type, execute or
   via, when it is a program on this machine (`judge.present`). Such an
   answer is asked again once for the command itself
   (`cli._as_command`, `OWN_AGAIN`, `TOLD_AGAIN`). The second reply
   lands only when the judge clears it (`_Early.only`). It must be an
   sk command, or for a named program a command of the system. The
   answer may have named the wrong program. Else the answer
   stands as it came. Such an answer's line 1 waits for its words, and
   with `SPARK_KNOWLEDGE=off` no answer is asked again. A second ask
   about a program that is not installed names the installed ones that
   do its job. With none, or when the user asked for the program by
   name, it asks for the package manager's command that installs it
   (`cli.NOT_HERE`, `cli.BY_NAME`). The
   request
   asks the engine for slot 0 (`id_slot`), so the line's prefix stays
   warm; a server that refuses the field is asked again without it. The
   reply is one JSON object (`persona.LINE_SCHEMA`), held by a grammar:
   `wire.gbnf(schema)` rides the request as `grammar`. Every request a
   schema shapes sends it, and none sends `response_format`. Each one
   streams, `wire.chat_json` and `wire.chat_grammar` too. So
   `SPARK_TIMEOUT` is the wait for the next sign of life, never for
   the whole reply: a long here-document at 20 tokens a second still
   arrives. A token is one. So is the line the engine sends every 10
   seconds (`--sse-ping-interval`), which a long read of the prompt
   needs. An engine that hangs but still sends it is cut off after 30
   minutes (`wire.BODY_SECONDS`).
   llama-server binds a `response_format` schema only after the
   template's thought channel closes. So a model could open a thought,
   spend the whole cap there and answer nothing. A grammar binds from
   the first token. Measured on `gemma4-e4b`, on the questions that had
   come back empty: 0 of 120 asks were empty with the grammar, 15 of 72
   without. A net stays under it. A streamed request with a schema
   stops at the first reasoning delta (`wire.chat_stream`). When
   nothing of that reply had been written, the prompt line asks once
   more (`cli._line_ask`). The second ask is the same messages with
   `cli.LINE_RETRY_NUDGE` on a line of its own after the last user
   message, and `cli.LINE_RETRY_BODY` merged into the body. The system
   message stays byte for byte the same. The hint row says `no answer
   came -- asking again` meanwhile. When no answer comes, asked again
   or not, the reply is `error` with the reason in line 2, exit 1. That
   turn is recorded with the kind `empty`: numbers alone, on no thread.
   A turn records `empties`, its replies that were a thought and no
   answer. A reply the model ended after line 1, by a thought or the
   cap, says `cli.HINT_LOST` in line 2: `the reply was cut before its
   hint -- read the command before Enter`. A reply the cap cut before
   line 1 says so (`wire.CUT_OUT`), never the raw JSON. The wire's own
   failures keep their reasons. An engine's refusal is one plain line,
   never its JSON: a request the context cannot hold says its size and
   the context's (`wire._engine_error`). `SPARK_RECORD=FILE` is a test
   seam. Each reply read appends one JSON line there, 0600: `stream`,
   `content` and `finish`, nothing of the request (`wire._record`).
   `tests/use_cases.py` replays them.
   `SPARK_LINE_BENCH=1` (`sk bench --line`, the audition) keeps the
   turn's numbers, marked `bench`, and opens no thread. A `danger`
   line's hint may open with `<- <facts> -- `: `persona.blast`'s count
   for a recursive `rm`, the files, bytes and git-tracked, read from the
   command with nothing run. The facts lead, so the cut eats the
   model's words first.
   The widget previews the command in the hint row, then installs
   it only after the reply passes validation. Direct streaming
   consumers can display line 1 early. A final error and nonzero
   exit invalidate a preview, including a bad late hint or proof.
   The widget trims to the terminal's own width. An optional line 3,
   `proof<TAB>command` on a cmd or danger reply, is one read-only check
   that the command did what was asked: `test ! -d build` after `rm -rf
   build`. The brief asks for it. `persona.proof_ok` refuses a proof
   that is not read-only, so a refused proof is never printed. It reads
   argv (`shlex.split`, a bad quote refuses) against a named allowlist
   of head words: test, ls, stat, grep, git status, systemctl is-active
   and the like. No compound, no redirect, no control character, and
   none of `persona.PROOF_DENIED` anywhere in argv. That list holds the
   options that make a read-only head write or run something:
   `--output`, `-o`, `--ext-diff`, `--textconv`, `tail -f`, `git -c`,
   `-exec`, `-delete`, `file -C`, `sort --compress-program` and more.
   A one-letter option is caught inside a cluster too, with a value
   glued on or not. An unquoted glob or brace before `--` can expand
   to an option: beside a file named `-oMakefile`, `sort *` writes the
   Makefile. So it is no proof, past the heads whose every option reads
   (`persona.GLOB_READS`: du, ls, wc, grep, head and the like). The
   widgets show the proof in the hint row after the command runs and
   offer it on `Esc s`. `sk do` offers it after
   each confirmed step like a step of its own: Enter runs it,
   `do.PROOF_TIMEOUT` seconds at most. `e` edits it, and the edit runs
   when `proof_ok` still takes it, else it is skipped. `sk do` shows
   the result and sends the model the exit code alone: a proof's output
   never rides a request. `sk do` lands each step's feedback on the
   thread the moment the step ran (`do.land`). The feedback is the
   command that ran, `edited from` the proposal when the user changed
   it, its exit code, the proof that ran and its exit code. So the last
   step of a run is recorded like every other. After a step that is
   not read-only (`judge.read_only`), the feedback ends with what it
   changed, as sk read it (`do.told`). In a sandbox that is every
   path whose status or bytes moved in the copy (`sandbox.state`, the
   review's own reading), or `This step changed no file.` after a step
   that can destroy data. Outside one it is the paths the step names,
   at most `do.NAMED_MAX`: each one created, removed or changed, and
   each named file that kept its bytes after such a step. A named
   directory whose names stayed is not told. A step that moves its
   directory first tells no path: `cd`, `pushd`, a `-C`, `--directory`
   or `--chdir` option, `find -execdir`, a subshell (`do.CHDIR_WORDS`).
   Without it, a step that exits 0 and prints nothing, a sed whose
   pattern matched nothing, reads as done. A sandboxed run whose copy
   reads slower than `do.STATE_SECONDS` tells no more steps. A step
   that can destroy data is held to it: `do.danger`, or the model's
   flag past the lowering. When one ran and the copy holds nothing new,
   a done is asked again once (`do.NOTHING_CHANGED_AGAIN`), then shown
   as `nothing changed: HINT`. A run that only read ends as it said. A
   done after a failed step or proof is asked again once with
   its exit code. The event keeps the actual status. A simple test,
   bracket test, grep, egrep, fgrep, diff or cmp returning 1 is a
   negative observation. A proof returning 1 still fails. Other
   operational failures use the retry (`do.FAILED_AGAIN`). Only a
   successful repeat of the same command or check clears its failure.
   A later unrelated success leaves that failure pending. A second
   done reports the unresolved exit code and the run exits 1.
   A failed proof takes precedence. Otherwise the retry and final
   report use the last step's exit if it failed, or identify an
   earlier failure if the last step succeeded.
   The task grammar (`do.DO_SCHEMA`) separates an action from a result.
   A result has empty command and proof strings. An engine that returns
   an action with a result still fails validation. In a plain run,
   sk reports the recorded failure instead of repeating a claim of
   success. A run without an executed step, a last step that could not
   run or a skipped check still outstanding is incomplete. The model
   still judges whether successful steps meet the user's whole goal.
   For example, after a skipped command and an unrelated successful
   step, the model may claim the skipped work was completed. Check
   what ran before relying on its summary.
   A step is
   a line or a block: two or more lines, kept exactly as written and
   never joined
   (`do.step_text`). A here-document that writes a file is the block
   the brief allows (`persona.MODE_DO`). `do.refused` reads a step
   before any pattern does. A line may carry no `do.CONTROL` character:
   C0, DEL, C1 and the bidi controls U+200E/F, U+202A-E and U+2066-9.
   A block may carry the line feed alone (`do.BLOCK_CONTROL`). A line
   is `do.DO_LINE_MAX` (4096) characters at most, a block
   `do.DO_BLOCK_MAX` (16384). A control character in the model's
   command or proof or a step past its cap refuses the whole reply
   with an error and exit 1. The same applies to a terminal proposal
   carrying an action. An edit `do.refused` refuses is skipped. The
   terminal shows a block whole before the confirm: the step line with
   its first line and `(K lines)`, then every line numbered beneath
   it. A line break cannot carry a second command unseen. `e` on a
   line is readline's edit. On a block it opens `soul._editor`
   (`$VISUAL`, `$EDITOR`, else micro, nano or vi) on a 0600 temp file,
   removed after. No editor, an editor that fails or an empty edit is
   one line, and the step is unchanged. Danger is `do.danger`:
   `persona.is_dangerous` over the whole text and over each line, a
   line continued with a backslash read as one. `persona._read` cuts
   the text into commands as the shell does and judges each with its
   wrappers removed (`persona.WRAPPERS`, judge's list too). The text
   inside `sh -c`, `eval`, `trap`, `watch` and `find -exec` is read as
   commands. Three more things are danger. One is a command word the
   shell rewrites (`persona.REWRITTEN`: a quote, `$`, braces, a glob or
   a backslash). One is a command carrier (`persona.CARRIERS`: ssh with
   a command, a session's exec, a deferred run, a command inside an
   option or a variable, a tool's own script). The last is a text too
   deep to read (`TOO_DEEP`). `persona._DANGER` is the list of named
   lines, a pattern each. A package cache cleaned is one on every
   family: `apt`, `apt-get` and `aptitude` with `clean` or `autoclean`,
   `dnf` and `yum` with `clean`, and `zypper` with `clean` or `cc`.
   So are `pacman -Sc`, `paccache -r` and `brew cleanup`. Its options
   are read only before the
   command word, so `dnf search clean` stays plain. sk's own lines
   hold the verbs that destroy or end logins, and `sk serve off`,
   which stops the engine and the page. `sk client URL` stops them
   too and answers from another machine from then on, so it is one;
   `sk client off` is plain. They hold a sandboxed run
   applied unseen or dropped (`sk do --accept`, `--discard`) and a
   ledger cleared (`--ledger clear`) too. So `sk do` asks for the
   typed `yes` there, and the page for its confirm. On the prompt line
   `persona.is_dangerous` always wins. Past it the model's own flag
   marks a command, lowered when sk's read-only proof holds for
   every stage (`judge.read_only`). On a command whose every stage is
   `sk` (`judge.own`) that flag is dropped: sk's own list is the
   whole answer there (`cli._Know.flagged`). A line that mixes sk
   with another command, or whose effect cannot be read, is not sk's
   own and keeps the model's flag. So does `SPARK_KNOWLEDGE=off`.
   `sk do` lowers the model's flag the same way (`do.propose`): a
   step whose every stage reads, `du -sh * | sort -rh | head`, asks for
   Enter, not `yes`. `proof_ok` denies any abbreviation of a
   denied long option. `do.danger` reads past one shape alone
   (`do.heredoc_file`): the whole step is one here-document writing
   one file, with nothing before or after it. The file is named
   nowhere else, its directory is reached without a symlink, and the
   file is not there yet. An unquoted delimiter's body holds no `$(` or
   backtick. No other pattern is ever read past. `r` at the prompt
   prints a block again, numbered, and in clear mode speaks each line.
   A `sudo` step is a danger step: the typed `yes`. A
   goal is at most `do.DO_GOAL_MAX` (8 kB), else one signed line, exit
   2, nothing sent. The budget keeps the goal whole, so it must fit.
   The OS is `sk do`'s harness. An agent's harness is its tools, its
   permissions, its context, its triggers and its memory. sk brings
   only the last. The tools are the programs on PATH and their man
   pages: a step refused for an option brings back its own page's
   lines. The permissions are the kernel's sandbox (bubblewrap's
   namespaces and no_new_privs, `sandbox-exec` on macOS) and the user's
   Enter or `yes`. The context is the shell: the directory, the exit
   code, the output. The triggers are the OS's own timers starting
   `sk do --sandbox --detach`: a systemd user timer, launchd, cron, an
   `sk watch` line. The memory and the audit are the `FORGE`'s sealed
   threads. No tool schema rides a request: a small model's context
   holds the task, not the harness. The MCP tools `sk mcp` listed
   ride as `sk mcp call` lines, names and titles alone (contract 16).
   `sk do` is bounded, measured and
   held. A proposal's messages fit the served context (`do.budget`):
   `SPARK_CTX`, 8192 when unknown, at `reveal.CHARS_PER_TOKEN`, a
   `CTX_SHARE` of 0.8, less the system message and the reply's
   `DO_MAX_TOKENS`. `do.fit` keeps the goal and
   the newest step, shortens the oldest outputs to `(output trimmed,
   exit N)` first, then drops the oldest exchanges. Oversized newest
   feedback keeps its head, tail and a trim marker. A goal that cannot
   fit is refused whole. `forge.history`
   (mode `do`) cuts the same way and rebuilds each user message with its
   `[cwd]` line, so a replayed prefix is the one that was served. Every
   proposal is a turn record through `Session.record`: the server's
   timings, the stem that answered, and a kind. The kinds are `cmd`,
   `danger`, `done`, `skipped`, `reasked`, `missing`, `refused`,
   `stopped` and `quit`, with `held` and `man` as numbers on a step.
   What a step
   printed passes `do.hold` before a program sees it or it rides a
   request: `text.SOURCE_SHAPES`, plus sk's own secrets held by their
   contents wherever they appear (`do.own_secrets`). Those are the
   api-token, the file `SPARK_API_KEY_FILE` names, the forge-token, the
   ember-token, the shared engine's token, the account key and the
   login's token. Each is `OWN_SECRET_MIN` 16 characters at least. One
   stderr line says `held=N`. The one named exemption is
   `do.CHECKSUM_LINE`. When the step's argv[0] is one of
   `do.CHECKSUM_TOOLS` (md5sum through b2sum, and shasum), a line of the
   checksum shape whose digest length is in `DIGEST_LENGTHS` keeps its
   digest. The same line from any other command is held. A step that
   exits non-zero with an option refused (`do.BAD_OPTION`) brings back
   `do.man_excerpt`. That runs `man HEAD` as argv through
   `intake.man_page`, with `HEAD` a plain name. Both it and `man` must
   be found on `$PATH` with its empty and relative entries dropped
   (`intake.abs_path`): a `man` planted in the step's directory is not
   the machine's. man runs from `/` in one clean environment
   (`MANPAGER=cat`: `man -P cat` fails on the mandoc man Void ships) and
   `MANWIDTH=80`, on `MAN_TIMEOUT` 5 seconds with the process group
   killed. Overstrikes are stripped, and at most `MAN_MAX` 1500 bytes
   around the refused flag go back. The tool itself never runs for it,
   and `persona.SENDS` names it. A step nobody watches runs on
   `do.STEP_TIMEOUT` (120 seconds): rc 124, the process group killed,
   its pipe read `LEASH_GRACE` 0.5 seconds more and no longer. So a
   grandchild that left the group with `setsid` and holds the pipe
   cannot keep the step alive. That covers the page's steps, a sandboxed
   run's and a program's. Every step runs as `sandbox.shell_argv` says:
   the login shell with `-c`, and zsh with `+o nomatch` too. A model
   writes for bash, so an unmatched glob stays a word, as in bash.
   `sk do --sandbox` (`lib/spark/sandbox.py`)
   moves the user's Enter and never removes it: containment replaces
   the per-step Enter, and the Enter moves to the apply.
   `sandbox.probe()` answers first (the `sandbox` row). A no is one
   signed line with the reason and the install line, exit 2.
   `sandbox.new_run` refuses a run dir inside the cwd (`sk do -- the
   sandbox needs a project directory, not ~ or /`) and a sixth run
   running or waiting (`SANDBOX_MAX_WAITING` 5, the count and the mkdir
   hold `runs/.lock`). Linux is one bwrap a step: `--ro-bind / /`, the
   git config files read-only one by one, the project an overlay whose
   upper dir keeps every write, `--clearenv` and `sandbox.STEP_ENV`. A
   bwrap older than `sandbox.BWRAP_MIN` (0.11, where `--overlay`
   arrived) has no overlay. Ubuntu 24.04 ships 0.9, and Debian 12 has
   0.8 until its updates bring 0.12. With no overlay the run is the copy
   mode (`sandbox.linux_mode`, the run's `os` `copy`). The project is
   copied into the run with its manifest, as macOS's clone is, and bound
   over itself with `--bind`, so a step's paths are the project's. The
   review and the apply read the copy against the project as they read
   the clone. The probe proves the mode it will use, and a refusal under
   Ubuntu's AppArmor userns switch names the switch and the way round it
   (`sandbox.APPARMOR_REMEDY`). A Linux step runs under a seccomp filter
   too. `sandbox.SECCOMP` is the deny list, a named line each with its
   reason, 37 syscalls. They are ptrace, bpf, the keyring, perf,
   userfaultfd, the modules, mount, the clock, raw ports, file handles,
   setns and unshare, and device nodes. `sandbox.seccomp_filter`
   builds it as bytes from `sandbox.SYSCALLS`, the numbers per
   architecture (x86_64, aarch64). Another architecture's call kills
   the process, a named one is `EPERM`, and the rest is allowed, so a
   new syscall costs nothing until it is named. `new_run` writes it
   into the run. The step opens it and names the fd after `--seccomp`
   (`sandbox.popen_fds`, the caller's `pass_fds`), and the probe runs
   under it, its detail ending `, seccomp`. A step that sandboxes
   itself (bubblewrap inside, Playwright's Chromium) fails with a
   readable `EPERM`: a named choice. An
   empty tmpfs covers each of `sandbox.HIDDEN`: the homes, /root, /run,
   /tmp, /var/tmp, /media, /mnt and /etc/spark. `sandbox.BWRAP_FLAGS`
   gives fresh user, ipc, pid, net, uts and cgroup namespaces,
   `--disable-userns`, `--die-with-parent` and `--new-session`. bwrap
   sets no_new_privs, so sudo and setuid do not elevate. The rest of the
   system stays readable (/usr, /etc, /opt, /var): the review, a diff,
   is the gate there too. macOS is an `APFS` clone under `sandbox-exec`
   with `sandbox.PROFILE`: `cp -c` on the same volume,
   `SANDBOX_MAX_ENTRIES` listed within `SANDBOX_LIST_SECONDS`, a
   manifest at clone time. The
   profile is a named line each, every path a `-D` parameter, and
   `[cwd]` names the clone. It allows by default, because a deny-default
   profile breaks dyld. It denies every network socket, TCP and unix, so
   the ssh and gpg agents are out of reach. It denies reads of /Users,
   /Volumes, the home, sk's state and config, /private/etc/spark and
   the temp dirs (/private/var/folders, /private/tmp, /private/var/tmp).
   It denies reads of the system keychain, root's home and the package
   manager's service config (/opt/homebrew/etc, /usr/local/etc). The
   public files git, openssl, node and clang read stay readable. It
   denies every write but the clone, the run's own home and temp and the
   null devices, and it denies the terminal. zsh writes a here-document
   under `TMPPREFIX`, not `TMPDIR`, so the step's environment points
   both into the run's temp folder (`sandbox._step_env`). It denies the
   mach
   services, so a program the step builds cannot reach them either. They
   are Apple events, Launch Services, the clipboard, the keychain
   daemons, Shortcuts and the workflow runner, and login items and
   launchd jobs. The preferences daemons, recent items, plugins, mounts,
   file providers and consent are denied too. It denies the exec of
   osascript, osacompile, open, launchctl, sudo, security, pbcopy,
   pbpaste, shortcuts, automator, defaults and sfltool. It also denies
   screencapture, lsregister, lsappinfo, pluginkit, qlmanage, tccutil,
   hdiutil, diskutil, tmutil, crontab, at, fileproviderctl and brctl.
   setuid programs do not run. It does not make the machine private: a
   step reads everything else, sees the process list, and can talk to
   any system service the profile does not name. The review is the gate.
   sandbox-exec is Apple's, and its own man page tells developers to
   move off it. Steps and proofs run without asking, `proof_ok` still
   applying, `STEP_TIMEOUT` each, under `RLIMIT_FSIZE`
   (`sandbox.preexec`). The copy's total is weighed every
   `do.WATCH_SECONDS` (2 seconds) during a step: past
   `SANDBOX_MAX_BYTES` (1 GB) the step's group is killed (rc 124).
   Between steps the same cap stops the run (`cap`). A run is 8 steps. A
   danger step runs, contained, and is named. Only the goal is an
   instruction, and nobody reads a sandboxed step before it runs. So a
   step that deletes files (`persona.deletes`, a named line each) runs
   only when the goal asked for a deletion (`do.DELETE_WORDS`). Else it
   is held: one line says so, the model hears why (`do.UNASKED_DELETE`),
   and the turn's kind is `refused`. The same step again ends the run.
   `persona.deletes` is the cheap pre-check; the guard is the copy
   itself. After each step sk reads what the copy lost against the
   project (`sandbox.lost`: a file or link gone, or a file emptied,
   whose bytes are nowhere the copy added). On a keep run that stops the
   run and the review refuses those paths (`sandbox.KEPT`), so no apply,
   `--accept` or a program's accept ever drops them. A rename keeps the
   bytes, so it is no loss. A run whose goal asked for a deletion keeps
   none of this.
   A step's own group is
   killed when it ends, so a background writer cannot outlive it. Its
   echo passes `sandbox.visible`: output nobody confirmed cannot redraw
   the screen the review is read on, and a refusal's paths pass it too.
   The goal carries `do.SANDBOX_NOTE`.
   The system message stays byte-identical to plain do's. The review is
   `sandbox.changes`: entries sorted by path, each with a status from
   `sandbox.STATUSES` and its sha256. The statuses are added, changed,
   deleted, mode, link, binary, and the two that never apply, held and
   refused. `diff_text` (through `page()`) is a heading an entry and a
   unified diff under a changed text. Every control character is shown
   as an escape (`VISIBLE`: C0 but TAB, DEL, C1, the bidi controls, a
   lone surrogate). An entry whose name, link target or text holds one
   says `(control characters)`: a review cannot be redrawn by the text
   it reviews. A text over `DIFF_MAX` (256 kB) is a heading. Past
   `REVIEW_MAX` (2 MB of texts) every later entry is a heading, `too
   large to show`. Then `apply N changes to DIR? type yes:`. Git
   directories go by shape, not name (`GITDIR`). One is a directory
   named `.git`, case folded with the characters HFS+ ignores taken out,
   or one holding a `HEAD` file and an `objects/` directory. It counts
   in the project or the copy, and the project itself counts when it
   sits inside one. Every item inside is its own entry, under one count
   line per git directory. Only `sandbox.GIT_KEEP` applies: objects (but
   not `objects/info/alternates` and `http-alternates`), refs, logs,
   index, `HEAD`, `ORIG_HEAD`, `FETCH_HEAD`, `MERGE_HEAD`, packed-refs,
   `MERGE_MSG`, `COMMIT_EDITMSG`, description and `info/exclude`.
   Everything else is held with its reason (`GIT_WHY`): config and
   config.worktree, hooks, commondir and gitdir, worktrees and modules,
   anything else. A `.git` that is not a directory is held (`GITFILE`).
   `sandbox.apply(run, reviewed)` applies only what the review showed.
   The entries' fingerprint (path, status, kind, modes, sha256 and
   target identity) must still match. File bytes are hashed again as
   they are staged, before the project is touched. A copy changed after
   the review is `the copy changed after the review -- nothing applied`,
   and the run waits. `--accept` passes nothing, since nothing was
   shown, and applies what the copy holds. The apply masks setuid and
   setgid. It refuses a device, a fifo, a socket, an overlay metacopy or
   redirect, and a link that leaves the project. It marks an added `+x`.
   It writes fd-relative with `O_NOFOLLOW` at every component, staged
   temps renamed into place. It refuses whole on a git lock file in the
   change set. It refuses whole on a conflict too: a touched project
   path whose mtime or ctime is newer than the run's start. No step can
   set ctime back. The run then waits. Anything but `yes` leaves the run
   waiting. An I/O error stops apply at the failed operation and keeps
   the copy waiting. Staging finishes before any delete or placement;
   a staging error applies nothing. `ApplyError` carries the count of
   completed and remaining changes, the blocked path and the
   intentional exclusions separately. A failed operation can be partial,
   such as deleting a tree.
   Both interfaces report error, never done, and retain the run.
   A retry computes the remaining differences and needs a fresh review.
   Completed files already matching the copy are skipped. The original
   start time stays. Before deleting a tree, sk records its inventory
   and file identities. It records each intended removal and the parent
   directory's resulting metadata. After a crash the last removal
   can lack its receipt. Only that child may be absent with the same
   parent and an otherwise matching inventory. Other changes or missing
   evidence can require manual recovery. New runs record the project
   directory's device and inode. Cleanup checks each recorded temporary
   file's identity. An unverified file stays in place.

   At a terminal, `--review ID PATH` takes an exact project-relative
   change from the list. A changed parent brings its children with it.
   The full review fingerprint, lock and conflict checks still apply.
   Only the group shown can land, after a typed `yes`. Other changes
   wait. A deletion, type change, link, Git item or excluded path in
   the group requires a whole review. So does a move that preserves
   bytes on a run that must keep files. `--accept ID` always treats
   the run as a whole.
   A run that changed nothing is said and removed. Ctrl-C or
   `SIGTERM` leaves it waiting too. A run's life is `sandbox.STATES`:
   `running` while a process drives it and holds the run's flock,
   `runs/<id>/lock`, then `waiting`. Applied or discarded, its dir is
   removed whole. A run recorded running whose lock is free lost its
   driver and reads waiting. `runs/<id>/meta.json` holds numbers and
   names (id, thread, cwd, start, os, state, keep and, on new runs,
   project identity). The goal's words live in
   the sealed thread. `--detach` needs no tty. It holds
   `runs/detach.lock` (`sandbox.detach_lock`, an flock: one detached run
   at a time, refused in one signed line), prints the id and leaves the
   changes waiting. `--review` lists the runs: id, age, changes or
   `running`, and the goal's first words from the thread. `--review ID`
   is the diff and the typed `yes`, at a terminal only. Otherwise one
   line points at `--accept`. `--accept ID` applies without showing,
   every named refusal still holding. `--discard ID` drops it. Each
   claims the run first (`sandbox.claim`: its lock taken here) and
   refuses one still running (`run ID is still running`). Bare `sk`
   and the bar line say `N runs waiting` (`bar.waiting`), a running run
   not counted. `--` ends the options: a goal that starts with `-` or is
   `help` is words. Without it, a first word that starts with `-` and is
   not an option is refused (`no option -x`, exit 2). `sk line
   --paste` is the paste inspection: a multi-line paste on stdin, no
   command back. It answers one `answer` or `danger` line naming what
   the paste does, and a locally dangerous line forces `danger` whatever
   the model says. Over 8 kB it is one line and nothing is sent. A paste
   that looks like a secret is one `answer` line naming the shape, and
   nothing is sent either. `text.SECRET_SHAPES` holds a private key
   block, an AWS, GitHub, Slack or `sk-` token, a `password=` or
   `token:` line, and a 64+ run of base64 that mixes letters and
   digits. The widgets hook the
   bracketed paste: bash rebinds the paste-begin sequence, zsh wraps
   `bracketed-paste`. Both read until the closing marker, with no pause
   ending a paste. `Ctrl-C` cancels it. Two or more lines into an empty
   prompt get the
   answer in the hint row. The paste itself always lands in the buffer
   untouched, and nothing runs until the user's own Enter. `sk off`
   and `SPARK_OFF` disable it. Exit 0 for the first 3 kinds, 1 for
   error. A buffer starting with `??` continues the newest thread, kept
   or not. A file that is a header alone is skipped: a thread a program
   made and has not written yet is not a conversation to go on with.
   Any other starts a new one, no heuristics. On a logged-in client of a
   `FORGE`, `??` continues the newest thread on the `FORGE`
   (`forge.peer_newest`, the requester's own store over contract 9) and
   the turn lands there. The one exception is the client's own last line
   turn. A `?` there lands in its own store, and `state/line-seen` keeps
   the `FORGE`'s newest thread and turns of that moment. While the
   `FORGE`'s newest is still that, `??` goes on with the client's own
   turn (`forge.line_mine`). Once the page, the machine's prompt or
   another client moved it, `??` goes on there. No clock is compared.
   Any trouble falls back to the local store. A turn whose line 1 went
   out is on its thread even when the person moves on before the rest.
   The widgets stop `sk line` at the next Enter, key or prompt: a
   SIGTERM, a Ctrl-C's SIGINT, or line 2's write into a reader gone.
   Each keeps the question and the command handed over (`cli._Landing`),
   so `??` goes on with the newest answer. The fix after an explain (`?
   fix it`, `SPARK_EXPLAIN_CMD` and `_RC` set) goes on with that
   explain's thread when it is the newest. So the model reads why the
   command failed. It never lands the command that failed as its own
   fix: asked once more, then line 1 is an answer, `no other command
   fixes this`.
   Zsh returns the command to ZLE after line 1. A descriptor widget
   reads the hint and proof without waiting for another byte. Editing,
   cancelling or leaving the line stops the old request. Its callback
   checks the descriptor and buffer before painting; no stale reply
   can change a newer line.
   Its pulse stops before line 1: once editing resumes, the cursor can
   move to another row. The widget keeps the mark until its hint comes.
   `SPARK_HINT_ROW=N` in the environment, a digit 1 to 5, lets `sk
   line`, `sk line --paste` and `sk recall` draw the pulse
   (`text.Busy.hint_row`) N rows above the cursor on `/dev/tty` while
   the model answers. The widgets set it on those 3 calls, N the
   height. Each frame saves the cursor, goes up N rows,
   clears that row, draws the mark and the dots, and restores. Awake,
   the dots are the scanner with the face (grammar rule 6). After line
   1 the row keeps the mark, the face and the dots until line 2
   (`cli._Pulse`). The
   widgets' own lines (`_spark_say`) go to the same row. Where the
   face is on, each carries a face after its mark. It is pleased on an
   answer, a paste's too, and on the done line. It is alarmed on a
   danger and on the failure line. A check row's warning is alarmed
   and its heal pleased. It is puzzled when nothing came, listening
   on `Esc v`, and thinking before `sk line` and `sk recall`.
   Any other line carries the idle face. The face is on when the
   look file says `AWAKE=yes`, `MOTION` and `WORDS` are each `on`,
   or `auto` with
   `TERM` not `dumb`, and `sk off` is not set. At an idle prompt
   the resting face sits alone in that row. Enter erases it, so the
   scrollback keeps none. In zsh a `Ctrl-C` at a prompt leaves none
   either: the next prompt's hook erases the face still standing,
   when the line took one row. In bash a `Ctrl-C` can leave one,
   because bash has no safe hook for it. The face is drawn only where
   the blank row is known: the prompt opens with a newline and has as
   many lines as the height, or starship draws the row. In zsh it
   blinks at the temperament's rate, sleeps after 5 minutes without
   a key and wakes
   on the next one. That is zsh's own `sched` and `zselect`: no
   process is started, and it moves only at an empty line with no note
   in the row. In bash the face is still, because readline has no idle
   timer. Not awake, or with the look `off`, every byte is what it
   was. The row is the one
   place for sk's lines at the prompt. Each replaces the one before,
   never one above another. The failure line waits for the
   prompt and is drawn there by the line editor's start (zsh's
   `zle-line-init`, bash's next prompt), so a command's last output row
   is never eaten. The failure line is `* failed (N) -- Esc s asks
   why`, or `HEAD not found; Esc s gets the install line` for exit 127,
   or `last time this fixed it: FIX` from the failure memory.
   A key `sk keys` moved is named in these lines in place of `Esc
   s`, `Esc r`, `Esc k` and `Esc v`. The install request's failure
   context is local to that invocation. The CLI uses it only for
   `install it`; discarding the line cannot change a later question.
   With `ask` set to `none`, or the
   keys off, the failure line ends `? words asks about it` and the
   proof line is `* done -- check it: PROOF`. No line names a key that
   is not bound. The
   others are `* Enter explains the error`, `* Enter runs the check`
   (the proof), `* Enter remembers the fix`, `* type a question, then
   Esc s` and `* sk writes here -- Esc k moves it`. A check row
   that turned worse is `! ROW: VALUE -- REMEDY`, and its heal `* ROW:
   ok again, after N` (contract 6). Not awake, each is the same line
   with no face. A hint no longer names the manual it was checked
   against. A hand-run `sk line` never touches that row, and
   stdout stays the two lines either way. With `SPARK_VOICE=clear`,
   `sk line` reads its lines
   aloud once they are written, from a detached process
   (`voice.aloud_later`, `voice.line_words`). stdout stays this
   contract byte for byte, and the widget waits for no speech. Mode
   `on` never speaks here. The widgets bind `Esc v` and `Esc x` only
   when the voice is on or clear as the shell starts (SPARK_VOICE from
   the environment, else spark.env). `Esc v` is `sk voice listen
   --buffer`: the words heard land at the cursor, on an empty line as a
   `? ` question, and nothing runs until the user's Enter.
   `Esc x` is `sk voice stop`. In clear mode `sk do` at a
   terminal reads aloud too (`voice.Reader`, `voice.step_words`). It
   reads each step, a danger step's warning first. In a block it reads
   every line outside a here-document's body with its symbols, and the
   body as "a here-document writing F, N lines of text". Then the
   choices once a run, each output's last 3 lines and the end.
   Nothing spoken answers a prompt: a danger step stays the typed
   `yes`. The Reader is two stages. An engine thread makes each line's
   clip, 16-bit PCM in memory, at most `voice.AHEAD` ahead. A player
   thread plays them in order, so the next line is ready when one ends.
   The engine is `voice.Engine`: Kokoro loaded once, at the Reader's
   first line, through the runtime's C API by ctypes. Its structs are
   mirrored from the pinned `c-api.h`. Each call makes one sentence,
   its language and speed riding the call. Every text is made in the
   sk process (`voice.process_engine`): no tool is started, so no
   spoken text is on a command line. A runtime it cannot load is one
   line, `voice.NO_ENGINE`, and silence. Mode on is the kept speaker,
   with no effect over it (`voice.clip`). On Linux the player is one
   `voice.Stream` a burst:
   `aplay -t raw`, or `paplay --raw`, reading PCM on its stdin. It
   opens at the first clip with `voice.LEAD_IN_MS` of silence. It is
   fed `voice.STREAM_CHUNK` of silence while the next clip is made. It
   closes `voice.STREAM_IDLE` after the last clip with nothing to
   come. So the card is opened once a burst, and no sentence's start
   is clipped by its waking. macOS plays each clip with afplay, the
   lead-in before the first after `voice.WAKE_AFTER` of quiet. A cut
   drops the text that waits and the ready clips, and kills what plays,
   the stream with what it held. The chat speaks a reply as it streams,
   through `cli.stream_turn`'s `voice` (a `forge._Spoken`). With the
   reveal on at a terminal of this machine (no `SSH_CONNECTION`), the
   text follows the voice. Each chunk goes to `voice.Sentences` as it
   comes, and each sentence to the Reader at once. `Reader.when(tag)`
   says when its sound starts and how long it is. A thread of its own
   shows the sentence's text from then, `forge.FOLLOW_EARLY` ahead, at
   the pace that ends it with `forge.FOLLOW_SHARE` of its sound. A sound
   not known within `forge.FOLLOW_WAIT` lets the rest go at the reveal's
   pace. Otherwise the voice has each chunk once the wrap printed it.
   `Reader.sounds(tags)` says whether one of a reply's sentences sounds
   now, and the face talks while it does (`forge._Face`). A
   reply's first sentence goes at its first comma, semicolon or colon,
   or after `voice.FIRST_WORDS` words with none. The shell widgets
   depend on nothing else.
5. `sk brain --porcelain` prints `<url><TAB><model><TAB>forge|model`
   and exits 0, or exits 1. `<model>` is the `spark` role's model, the
   file stem. `forge` means `/api/health` there says `forge: true`. This
   is the check's only AI probe.
6. A live widget writes `~/.local/state/spark/widgets/<pid>` containing
   `<shell> <pid> <epoch> [hook]` and removes it on shell exit. The
   fourth field, the literal word `hook`, says that shell's exit-code
   hook is armed: the failure moment. Readers ignore fields they do not
   know, so old markers and old readers both survive. The marker is
   also the widget's stamp for `~/.local/state/spark/look`. A shell
   reads that file again only when it is newer than its marker. It reads
   it line by line, never sourced or eval'd, and drops a value with a
   control character. Its keys are `AWAKE`, `MOTION`, `COLOUR`,
   `WORDS` (each `SPARK_LOOK`'s value, `off` unawakened), `HEIGHT`,
   `SGR_<ROLE>` for the 6 roles, `FACE_<MOOD>`, `BLINK` and `TEMPER`
   (`look.content`). The widgets read `AWAKE`, `MOTION`, `COLOUR`,
   `WORDS`, `HEIGHT`, `SGR_ACCENT`, `SGR_WARN` and `FACE_<MOOD>`, and
   zsh reads `BLINK` too. A face is kept only as printable ASCII, 8
   characters at most. Where the face is on, a shell also stats `off`
   at each prompt and each line it draws. `SPARK_HEIGHT` in the
   environment wins over `HEIGHT`. The `look` row compares the file with
   what `spark.env` and the faces file say now. The marker is the
   stamp for `~/.local/state/spark/alert` too, the file `sk check`
   writes when a row changes (contract 7). A prompt pays one `-nt`
   test of it against the marker. A newer file is read with `read
   -r`, line by line, 8 lines at most, never sourced or eval'd. No
   pane writes it. A line is `<seq> <epoch> <mark> <mood> <row>
   <text>`, one a row, 8 at most (`check.ALERT_MAX`). A row that
   turned worse is the mark `!` and the mood `alarmed`: ok or na to
   warn or fail, or warn to fail. Its text is `ROW: VALUE -- REMEDY`,
   the remedy's command, or `sk check ROW` when the row names
   none. A heal is `*` and `pleased`, in the row's place: `ROW: ok
   again, after N`. A row that goes from warn or fail to na loses its
   line. One that goes from fail to warn has its text written again
   under the same seq, so nothing new is said. The text is one line
   of printable ASCII with no secret shape, 160 characters at most
   (`check.ALERT_CHARS`). One that is not becomes `ROW needs you --
   sk check ROW`. A seq only grows. A check's run drops a line 24
   hours after its change (`check.ALERT_HOURS`). The rows `prompt`
   and `failure` are recorded and never said (`check.ALERT_QUIET`):
   both turn warn when the last shell closes. The rows `serve`,
   `forge`, `ember`, `peer`, `sends` and `watchdog` settle
   (`check.ALERT_SETTLE`). They are red while a server starts or a
   model loads. The last two flap for a few seconds at a restart.
   Their turn for the worse is held in the row's `held` key, and said
   only when the row is still red 180 seconds later
   (`check.ALERT_SETTLE_SECONDS`). One that heals before that is never
   said. The history records both
   changes at once. A server may come up on a Wi-Fi backup at boot,
   before a slow wire. When the `serve` or `forge` row says the
   machine's address moved under it, the timer fixes it
   (`check.follow_address`). Once the
   same row has stood red 180 seconds, the timer's run restarts that
   unit, at most once an hour a unit (`check.MOVE_GAP`, the row's
   `moved` key). The line is `ROW: the address changed to IP --
   restarted`, said once and logged. A server started by hand has no
   unit and keeps the row's remedy. A person's run never restarts
   anything. A widget cleans each
   line. It keeps one whose seq is 1 to 12 digits, whose mark is `!`
   or `*` and whose row is a-z. The text must be printable ASCII, 200
   characters at most. Any other line is dropped. A line whose epoch
   is 24 hours or more from now is passed over, the age a check's run
   applies: a client has no check timer to drop it. It does not use
   the mood: the mark picks the face. It shows
   one line a prompt in sk's row (contract 4), once in each pane.
   What a pane has said lives in memory alone: the highest seq shown
   and the rows whose warning it showed. A heal shows only in a pane
   that showed its warning. A new shell reads the standing file once,
   so it shows a standing warning once. A failure line or the proof
   line goes first, and the warning waits one prompt. `sk off` is
   silent, and the lines wait for `sk on`. A terminal of a local
   desktop passes over the `battery` line, since the desktop warns:
   `WAYLAND_DISPLAY` or `DISPLAY` is set, or it is macOS, and neither
   `SSH_CONNECTION` nor `SSH_TTY` is. `sk check` says it everywhere.
7. `sk check` exits 0 when no row is `fail`, else 1. A `CAPABILITY`
   row never fails. Bare, it prints only the rows that need you, `warn`
   and `fail`, each with its remedy, then the totals line. No header, no
   categories, and `na` rows stay hidden. A machine with nothing to fix
   prints the totals line alone. `--all` prints every row by category
   under the header. `sk check NAME...` prints those rows, ok or
   not, then the totals. A name that is no row is `sk check -- no
   row named NAME`, exit 2. `--porcelain` prints
   `category<TAB>status<TAB>name<TAB>value<TAB>remedy`, every row. A
   run merges its rows into `~/.local/state/spark/check.json` for the
   bar (`check.write_snapshot`). The merge holds the flock
   `check.lock`, and the file is replaced whole. Each row there
   carries `at`, the start of the run that saw it, `since`, its last
   status change, and `red`, when it left ok. An ok or na row has no
   `red`. The newest observation of a row wins, so a slow run records
   no false heal. A full run sets `ts`. A named run replaces only its
   rows and keeps `ts`: the bar's age and the watchdog row go on
   meaning the last full run. With no snapshot yet, a named run
   writes none. The same step records each status change in
   `check-history.jsonl`, one JSON object a line:
   `{"ts","row","from","to"}`, and on a heal `red`, the seconds the
   row was red. It holds names, statuses and numbers, never a row's
   value. A change is read by row name, on the status alone. ok to na
   and back is none, and a row never seen before is the baseline.
   Every full run prunes the file to `SPARK_HISTORY` days and
   `check.HISTORY_MAX` (2000) records. With `SPARK_HISTORY` off none
   is kept, and `sk clear --history` removes the file. The step
   also rewrites `alert` (contract 6). `sk check --history [NAME]
   [--porcelain]` prints the changes kept, newest first, and runs no
   row. A line is the local date and time, the row, the two statuses
   as `ok -> fail`, and a note. The note is `red N` on a heal, and
   `still red, N` on the newest change of a row that is red now. The
   last line is `* N changes in D days`, or `* no changes kept in D
   days`. `--porcelain` there prints
   `epoch<TAB>row<TAB>from<TAB>to<TAB>red`, the last field empty when
   there is none. Any other option is `sk check -- --history takes
   a row name and --porcelain`, exit 2. A name that is no row is
   refused as above. With history off it prints `sk check --
   history is off (SPARK_HISTORY)` and exits 0. The `knowledge` row
   asks bootstrap's own question (`intake.fresh`), so its remedy,
   `sk update`, heals it. It warns `read N ago, this machine
   changed since`. Programs that wait their turn are ok, said in
   words: `37 waiting their turn`, or `still reading`. The `answers`
   row reads the prompt line's turns of the last `check.ANSWERS_DAYS`
   (7) days, for the model served now (`stats.answers`). It counts the
   questions that got no answer, the turns of kind `empty` (contract
   4). With no question asked it is `na`. It warns when those are
   `check.ANSWERS_MIN` (2) or more, and `check.ANSWERS_SHARE` (2 %) of
   the questions or more. Its remedy is `sk model list`, because a
   larger model answers more often. Below that it is ok and says the
   count. It is a `CAPABILITY` row and never fails.
8. Signing. The first line of `sk --help` and of every subcommand's
   help is `sk <sub> -- <one line>`, plain ASCII, so every terminal
   can draw it. A refusal signs the same way. An invocation mistake is
   `sk <verb> -- no word X; sk <verb> -h lists them`, exit 2, and
   an unknown verb `sk -- no command named X; sk help lists
   them`. A failure at run time (`die()`) is `! ` and the line on
   stderr, never an `sk:` prefix, and bootstrap's errors are the same
   `! `. A declined yes/no prints `* nothing changed`. `sk setup
   --` is the offer bare `sk` prints after the banner, on a clone
   with no `site.env` at a terminal. `sk bar` is core: it answers
   everywhere. `sk uninstall -- not a terminal: sk
   uninstall --yes runs it` is the refusal of a non-terminal without
   `--yes`: the plan printed, exit 2. On WSL 2 the same shape: `sk
   serve -- WSL 2 stops with its last window: it cannot stay on and
   answer (a Linux machine can)` (exit 2), from `sk serve boot on`.
9. The `FORGE` HTTP API. `lib/spark/forgeserve.py` serves it on
   `SPARK_FORGE_HOST:SPARK_FORGE_PORT`: loopback (127.0.0.1) by default.
   Off-host binds require HTTPS. With a certificate and key, the page
   uses the configured host or one LAN address. It never binds the
   unspecified address in any spelling. `bind_check` in
   `lib/spark/__init__.py` reads IPv4 the way the socket layer does, so
   `0`, `0.0` and `00.0.0.0` are `0.0.0.0` and refused like `::`. An
   public address under HTTPS is bound with a warning, said
   and logged. `sk serve` shares the check. `GET /api/health` answers
   without a token: `{status, forge: true, name, version, model,
   upstream, models, roles, names}`, where `models` is `{role:
   loaded|unloaded}`, `roles` is `{role: model file stem}` per served
   role and `names` the same roles by the list's name
   (`config.model_name`). A program reads `roles`. The page's header
   shows `names`: `line NAME`, then `chat NAME`. It is the client's
   `FORGE` detector and the `forge` row's probe. `GET /`, `/login`,
   `/static/<f>`, `/manifest.webmanifest` and `/apple-touch-icon.png`
   (a 180x180 PNG the server draws) are the page, no token. The page
   is chat-first, and both roles land in the chat view. The hash
   routes are chat, monitor, do, config and help, chat the default,
   and navigation is one header menu button. For a user only chat,
   config and help exist. Monitor and do redirect to chat.
   New invitations contain only the local guide or HTTPS address.
   Legacy login fragments are still accepted once.
   The page reads the fragment before routing, strips it with
   history.replaceState, and posts it to `/api/login` once. A stale link
   is one 401, never a retry loop. A browser never sends a fragment, so
   it cannot reach the server or its log, which drops query strings
   besides (`_dispatch` logs `urlsplit().path`). Auth. The forge-token
   is admin: the whole machine and the box account's own store. The box
   account is the code's name for this machine's own login. Every other
   caller is a named user (`sk user add NAME`) presenting a personal
   token, verified against its stored sha256, its data key unwrapped in
   memory only. Every non-human caller is a named user of its own with
   its own token: a script, an app, a CI job. The admin's forge-token is
   the machine's, never shared. The `FORGE` is the account authority,
   and a client never mints: `sk setup --model none` skips the
   account row, and `forge.local_store` keeps nothing on a client with
   no login. A client logs in with a token minted here, and the `peer`
   row there says whether this `FORGE` accepts it. `POST /api/login`
   takes `{token}`, goes through the write gate like every other POST,
   and answers `{ok, name, role, user}`, setting the cookie. So a page
   on another origin cannot log a browser in. The session id is minted
   at random for that login, the admin's included, never derived from
   the token: two logins hold two cookies, and a captured token yields
   none. Sessions live in memory only. One expires with its cookie (90
   days). It dies on logout (`POST /api/logout` drops the session, not
   only the cookie) and with its token's rotation or removal, and it is
   gone on a restart. A remembered browser renews its phone session
   over verified HTTPS. Other logins must sign in again.
   A wrong login costs 1 second and is counted: 401,
   then 429 after 10 wrong per minute from one address. While locked
   out, that address gets 429 on a bearer as well, before it is
   compared. A wrong bearer costs 1 second and is counted likewise. An
   unknown cookie is only a 401, because after a restart every browser
   holds one. The v1.3 shared ember-token is not accepted. Every route
   the server answers is one row of `forgeserve.ROUTES`: `(method,
   pattern): none|user|admin`, a `*` one path segment. `_route` consults
   nothing else, so a request off the table is 404. A method off it is
   the same 404 through the same path, never the stdlib's 501:
   `Handler.__getattr__` dispatches every `do_*` the table lacks. HEAD
   is not GET. It is off the table, a 404 with no body, and it opens no
   stream. `none` is open. `/api/login` and `/api/phone` use the
   write gate. `/v1/chat/completions` requires a bearer.
   `user` needs the cookie or a token as a bearer, else 401. `admin` is
   the forge-token. A user there is 403 `{error: {kind: role}}`, because
   the soul is the machine's one identity. `tests/docs_test.py` holds
   this table equal to the code, entry for entry, and
   `tests/policy_test.py` proves every row with 3 callers:

   ```
   GET     /                          none
   GET     /login                     none
   GET     /static/*                  none
   GET     /static/fonts/*            none
   GET     /manifest.webmanifest      none
   GET     /apple-touch-icon.png      none
   GET     /api/health                none
   POST    /api/login                 none
   POST    /api/phone                 none
   POST    /api/my-phone              user
   POST    /api/phones                admin
   GET     /api/me                    user
   GET     /api/check                 user
   GET     /api/stats                 admin
   GET     /api/events                user
   GET     /api/soul                  user
   GET     /api/memory                user
   GET     /api/models                user
   GET     /api/threads               user
   GET     /api/threads/*             user
   GET     /v1/models                 user
   POST    /v1/chat/completions       user
   POST    /api/logout                user
   POST    /api/chat                  user
   POST    /api/memory                user
   POST    /api/threads               user
   POST    /api/threads/*/append      user
   POST    /api/user/token            user
   DELETE  /api/threads               user
   DELETE  /api/memory/*              user
   GET     /api/serve                 admin
   GET     /api/gpu                   admin
   GET     /api/bench                 admin
   GET     /api/config                admin
   GET     /api/users                 admin
   POST    /api/users                 admin
   DELETE  /api/users/*               admin
   POST    /api/run                   admin
   POST    /api/do/propose            admin
   POST    /api/do/run                admin
   POST    /api/check/refresh         admin
   POST    /api/soul                  admin
   ```

   The phone writes use the same write gate and require HTTPS.
   A family browser needs either loopback on this computer or a peer
   on the approved private Wi-Fi subnet with the page's local name
   or address. A fixed address alone does not approve a network.
   Family model requests use numeric loopback directly. Check the
   model on this computer before inviting anyone. A local service
   that forwards requests elsewhere is unsuitable. Other logins keep
   their own model settings.
   The `scope` action of /api/phone reports `local` or `wifi` when
   available, or `network`, `model` or `guide` when paused. A change
   can pause a remembered or temporary login. Owners can still remove
   a phone. For an invitation, `link` is exactly what the QR opens.
   In own mode it opens instructions. `page` names the HTTPS sign-in
   address. With a supplied certificate pair the two addresses agree.
   An administrator opens one invitation at a time with /api/phones,
   checks the numbers in person and approves or cancels it. The same
   route lists, renames and removes individual browsers.
   /api/phone starts a request, checks its status, finishes the
   invitation or reopens a registered browser. Requests time out
   after ten minutes or when the server restarts. /api/my-phone
   needs a personal browser session. It registers an existing login,
   saves a private recovery card or approves another browser. Its
   `card-link` action returns `qr`, the card's code, and saves nothing.
   A new invitation alone cannot unlock existing chats.
   A phone gets a 12-hour session. The browser can open a fresh one
   using its own secret. A phones file beside the personal key holds
   independent wraps of the same data key, bound to the account,
   credential generation and device. Rotation ends those logins too.
   A device login cannot mint a general purpose personal token.

   On a plain listener only the loopback socket peer may sign in, send
   a token, or use the page. Other peers get 403 `boundary` before
   the route reads any credential or body; anonymous health is not an
   authentication check. Neither LAN membership nor forwarded headers
   grant an exception. A reverse proxy is the socket peer: do not
   publish the local HTTP port through one. Over TLS the route table
   decides who may act. `GET /v1/models` lists one entry a
   served role, in the shape the router lists: the file's stem as id,
   the role among its aliases, its status. Nothing of the engine's own
   listing passes, never a path. A `model` that is neither a role nor a
   name `/api/health` shows is 400 `{error: {kind: model}}`.

   `POST /api/soul` takes `{text, core?}` and answers `{chars, cut,
   part}`, `part` the one written: `personality` after an unchanged
   core once awaken gave one, else `soul`. A changed core there is 409
   `{error: {kind: core}}` unless `core` is true.
   `GET /api/me` answers `{role, user, name, version, faces, blink}`:
   how the page decides which console to draw and whom to greet. The
   faces are the machine's own (`look.faces`), with their blink rate,
   for the face in the page's bar. `computer` is true for the login of
   the computer's own account, which the page never offers to save on a
   phone. For the admin it carries `newest`
   too, the newest release tag this checkout knows (`version.newest`:
   the refs read, no subprocess). The page's header says `newest
   vX.Y` when that is past the version it runs. `update` under machine
   runs `sk update` through `/api/run`. `GET /api/stats?days=N` (1,
   7 or 3650) answers the turns' numbers for the window and `sends`,
   the rows of `sk stats --sends` for it. A row is day,
   destination, bytes and turns. Bytes count acknowledged model request
   bodies from recorded turns, not all network traffic. Only the admin
   sees this machine-wide report, under activity. A named user gets 403,
   with no baseline, path, runtime settings or activity numbers. There
   is no per-user activity ledger.
   `GET /api/models` answers this machine's model table:
   `{name, total_gb, budget_gb, budget_pct, backend, cap_note,
   models: model.model_rows}`, what
   `sk model` on a client prints instead of its own numbers. The
   server answers every route from site.env and spark.env as they are
   now: `ForgeServer.cfg` re-reads them when either changes, the
   forge-token's rule. `sk model NAME` on the machine restarts
   spark-serve, not the `FORGE`. The chat, thread and memory routes are
   scoped to the requester's own sealed store: a user's to their
   `users/<name>/`, the admin's to the box account's. Nobody holds a key
   to anyone else's. `GET /api/users` (admin) answers `{users: [{name,
   threads, kept, last, account}]}`: counts and stamps, never a title,
   a body or a token. `account` marks the box account's own store.
   `kept` counts the kept threads among `threads`, read from
   the plaintext headers without a key. That is the whole of admin
   visibility. `POST /api/users` (admin) takes `{name}` and mints a
   user as `sk user add NAME` does. It answers `{name, token, link,
   qr}` once. The compatibility fields `link` and `qr` are empty.
   The token is never stored in plaintext. A name
   the verb refuses is 400, one in use 409; it acts, with an audit
   record `user add`. `DELETE /api/users/*` (admin) removes that user
   as `sk user remove NAME` does: the store and every kept thread,
   gone, and their sessions die with the verifier. The box account is
   409 `{error: {kind: self}}`, removed at the terminal alone; an
   unknown name is 404; it acts, with an audit record `user remove`.
   `POST /api/user/token` (user) rotates the requester's own token,
   returned once as above. A remembered phone cannot mint a token.
   Rotation ends all phone access and recovery cards for this login.

   Phone enrollment requires HTTPS. `POST /api/phones` (admin) starts
   one ten-minute invitation, confirms the screen comparison or cancels,
   and lists, renames or removes one person's devices. The owner may
   request a change to always-on settings on systemd. Only local
   `sk serve boot --confirm` can apply that request. A request
   expires in five minutes or when the process stops.
   `POST /api/phone` starts, polls and claims the single invitation,
   or renews a browser login. `POST /api/my-phone` requires the user's
   own cookie. It approves another device, remembers a personal login
   or replaces an offline recovery card. The card's code opens the
   page with the card in the fragment, which no browser sends, and the
   page fills it in. Existing accounts always need their own approval
   or recovery card in addition to the invitation.
   Phone sessions last up to 12 hours. Temporary access has no reusable
   wrap. Sign-out removes the device. The server stores up to 20 named
   devices per account, each with a separate wrap of the same data key.
   The browser protects its secret with a non-exportable Web Crypto key
   in IndexedDB. Site storage can be lost. An unlocked browser or a
   running computer can read messages. Removal cannot erase copies a
   user has already read. No recovery secret is issued to the owner.

   If the model is loading or a reply times out before any text arrives,
   the phone explains how to retry. An empty message box gets the
   unanswered question back. Only the person can send it again.
   A newer draft or a saved partial reply takes precedence.

   `DELETE /api/threads` clears
   the
   requester's own regular threads and answers `{cleared, kept}`: the
   kept threads stay, and `kept` says how many. `GET /api/threads` rows
   are `{id, ts, title, turns, kept}`. `GET /api/threads/<id>` answers
   `{id, messages}`, each record as stored but its `source`: a chat
   `/read`'s file goes to the model, never to the page. Every known
   route needs one
   `Host` this machine answers to (400). Every `POST` and `DELETE`
   under `/api/`, `/api/login` included, also needs `X-Spark: 1` and,
   when sent, one `Origin` whose scheme, host and port are the
   request's own (403). An API client may omit the `Origin`. A second
   `Host` or `Origin`, or one that does not parse, is refused, and a
   forwarded header changes neither check. With a certificate pair
   (contract 3) the listener is TLS: 1.2 or newer, one port and one
   scheme, no plain listener beside it and no redirect. The pair is
   read again when its files change, at most once a minute, with no
   restart. A pair that does not load keeps the old one, and the
   `https` row says so. The cookie carries `Secure` there, and every
   answer to a Host that is a name carries `Strict-Transport-Security:
   max-age=604800`, one week. The names the page answers to grow by
   `SPARK_FORGE_NAME` and the certificate's DNS names. The links say
   `SPARK_FORGE_NAME` over HTTPS when set. `state/forge-url` keeps the
   bound address. In own mode (`sk serve https own`) a second, plain
   listener runs on the page's port plus one, with two routes and
   nothing else. `GET /` shows a static guide. `GET /ca` is the root in
   DER (`application/x-x509-ca-cert`). No cookie, no token, 404 to
   every other route and method. `lib/spark/tls.py` holds the readers,
   the contexts, the trust and the minting. A `POST` there needs a JSON
   object body sent as
   `Content-Type: application/json` besides (415 otherwise). A `DELETE`
   carries no body. `POST /v1/chat/completions` takes the bearer only. A
   cookie does not open it (401), so a browser's login cannot be ridden
   into the model from another origin. The forwarded body asks for at
   most `forgeserve.V1_MAX_TOKENS` (8192) completion tokens.
   `max_tokens` is set when absent, not a positive integer or larger,
   and `n_predict` and `max_completion_tokens` are capped the same when
   present. `POST /api/threads` makes a kept thread in the requester's
   own store with no model turn: how a program keeps what it must not
   lose. The body is `{id?}`. A thread id is `forge.valid_id`: 1 to 64
   letters, digits, `-` and `_`, checked before any path is joined, else
   400. No id mints a timestamp one the way `Store.new_thread` does
   (`-2`, `-3` on a clash), 201 `{id, kept: true}`. A new id is made,
   201. An id already kept answers 200 as it is. A regular thread of
   that id is moved to kept, a rename: the header is the AAD (`thread
   <id>`), so every record still opens, 200. An id in both directories
   is 409 `{error: {kind: both}}` and left as it is. A user keeps at
   most `forge.KEEP_MAX` (2000) threads, counted over `kept/*.sealed`:
   past it, 409 `{error: {kind: full}}`. It works with `SPARK_HISTORY`
   off. Kept threads live in `kept/` beside `threads/` in the same
   store. `Store.prune`, `forge.prune_stores`, the stale-header sweep
   and `Store.clear` read `threads/` alone. A kept thread leaves through
   `/keep off` in `sk chat` (a rename back to `threads/`) or `sk
   user remove NAME` (the whole store). Every store method that takes
   an id finds the thread in either directory, `kept/` first. `POST
   /api/threads/<id>/append` puts one message onto the requester's own
   thread: `{role: user|assistant, text}`, with `mode` and `kind` as
   short optional fields. That is how a client's `??` lands its turn
   here, so the machine's prompt line, a client's prompt line and the
   page share one thread. It is how a program writes its kept thread
   too. The answer tells the truth. Stored is 200 `{ok: true, chars,
   cut}`: `chars` the length stored, `cut` true when the text was cut at
   `forge.HISTORY_MAX_CHARS`. When credentials are held, the receipt
   adds `redacted: true` and `bytes`. Both counts describe the retained
   text regardless of caller-supplied mode. History off and the thread
   not kept is 409 `{error: {kind: off}}`, nothing stored. A kept thread
   takes appends with history off. A seal or disk failure returns
   500 `{error: {kind: store}}`. `Store.append` returns
   True or False to say which. `GET /api/check` returns `check.json` as
   written plus `age` in seconds to the admin, and `{ts, counts, age}`
   to a user. `POST /api/do/propose` answers
   `{thread, task, reply, ms, driver, unchecked}`. The driver is the
   `ember` role's model stem. `unchecked` lists numbers in the hint
   that no user message backs (`[]` otherwise). A new thread's text is
   the goal, `do.DO_GOAL_MAX` (8 kB) at most, 400 otherwise. On a
   continued thread the text is held before the model sees it
   (`do.hold`). The command is read from its `Output of` first line for
   the checksum exemption. The proposal is a turn record.

   The page passes the opaque `task` handle on subsequent proposals
   and runs, even with history off and a null thread. The admin
   server keeps up to 64 tasks in memory for up to one idle hour.
   Each tracks up to 64 unresolved checks by digest of folder and
   command, exit code and proof flag. Each new proposal consumes
   the preceding result once. The server matches a proposed step
   by command digest. A standalone run, a different command or a
   proof alone cannot verify that step. A task with history follows
   its file into kept storage. Reusing the name for a new file
   invalidates the task. Feedback text cannot change results.
   A failed proof needs a passing repeat. A normal
   predicate can also resolve an earlier error by returning a valid
   negative result. A done with unresolved failures or unverified
   feedback carries `reply.rc` 1. A lost handle returns 409. Start a
   new goal after a restart. Running without a task still returns
   the standalone command result.

   `POST /api/do/run` (admin) takes
   `{command, cwd?, confirmed?, task?, proof?}`. A separate click
   requests a proposed read-only check with `proof: true` under the
   proof timeout. An ordinary step runs the
   command as typed through the login shell on `do.STEP_TIMEOUT` (120
   seconds: rc 124, the process group killed) and answers `{rc, tail}`.
   When the step was refused for an option, `man` carries
   `do.man_excerpt`'s lines, and the page appends it to the feedback it
   proposes on, as the prompt line does. The command is a line or a
   block, as contract 4 says, and `do.refused` reads it before any
   pattern does. A control character (`do.CONTROL` in a line,
   `do.BLOCK_CONTROL` in a block) is 400, `a command is printable
   text: a line, or lines a line feed separates`. So is a line over
   `forgeserve.DO_COMMAND_MAX` (4096) characters or a block over
   `do.DO_BLOCK_MAX` (16384). The page shows a block whole in a `pre`,
   every line, before its Run button.
   Both do routes take `cwd` as sent (`HOME` when empty) and refuse one
   with a control character or that is not the absolute path of a
   directory (400). A command `do.danger` flags runs only
   with `confirmed: true`, else 400 `{error: {kind: confirm}}`,
   which the page sends after its second click. The log line carries a
   sha256 prefix of the command and its length, never its text, and a
   second line the rc. The server holds at most
   `forgeserve.MAX_CONNECTIONS` (64) connections, one more is 503. No
   request waits for the disk: the server's log lines go through a
   queue of `forgeserve.LOG_QUEUE_MAX` (1024) to one writer thread, in
   order. A line that finds the queue full is dropped, and the writer's
   next line says how many were. A stop writes every queued line. A
   user holds `EVENTS_PER_USER` (4) event streams, one more is 429. A
   name keeps `SESSIONS_PER_NAME` (20) sessions, the oldest dropped.
   Generation admission is shared by `/api/chat`, `/api/do/propose` and
   `/v1/chat/completions`, streaming or not. One generation runs at a
   time. At most four requests wait (`GENERATION_WAITERS`), and an
   account holds at most two outstanding requests
   (`GENERATIONS_PER_USER`), counting its running request. Cookies and
   bearers share the account's allowance; the admin is one account too.
   A full allowance or queue answers HTTP 429 `busy`, with `Retry-After:
   1`, before SSE headers. Admitted requests take the model in arrival
   order, without priority for a route or account. Admission when full
   is not guaranteed. Waiting ends after 30 monotonic seconds
   (`GENERATION_TIMEOUT`). A JSON or v1 request gets HTTP 504 `timeout`,
   with `Retry-After: 1`. A chat whose SSE headers are out gets `error
   {kind: timeout, hint, retry_after: 1}`. No inference or new thread
   starts for either. Waiting sockets are checked every 0.2 seconds and
   again at handoff; cancellation, expiry and completion free their
   slots. This deadline bounds waiting only, not the active reply.
   The two-request allowance keeps one active
   turn plus one queued turn. Four waiters use the existing small
   event-stream budget as a starting point, leaving most of the 64
   connections for other routes. Thirty seconds matches the HTTP socket
   timeout. No model parallelism changes.

   After HTTP headers, the response body has 30 minutes and 8 MiB.
   SSE has at most 32,768 lines and 256 KiB per frame, including line
   endings. The idle socket timeout
   still applies between reads. These limits cover the terminal and the
   page's v1 proxy, including a reply sent as one JSON object. Reads of
   `/v1/models`, `/props` and `/api/health` by `wire` use 1 MiB and
   at most 30 seconds. An HTTP generation error's detail uses
   16 KiB and at most 5 seconds. Neither exceeds its caller's timeout.
   Allowed redirects discard the intermediate body without reading it.
   The deadline interrupts the upstream socket, not DNS, connection
   setup, response headers or a blocked write to the reader. During a
   page generation, the body reader also checks for transport hangup
   every 0.2 seconds. A closed or reset downstream connection need not
   wait for the model to emit another token. A connected but idle
   reader, including one with pending TLS bytes, is not a disconnect.
   A cut, disconnected or expired response frees its slot. The proxy
   sends no success marker after a cut. A connected reader gets an
   error. Earlier tokens remain a partial answer, not a completed turn.

   Every JSON and SSE answer carries `X-Content-Type-Options:
   nosniff`. `POST /api/soul` writes an audit record too. Every admin
   action is one sealed record in the box account's `audit`
   (`lib/spark/audit.py`, kind `audit`,
   `vault.append_sealed`). The records are `do/run` `{ts, ip, action,
   digest, rc}`, `/api/run` `{ts, ip, action, verb, rc}`, a user minted,
   removed or rotated `{ts, ip|cli, action, name}` (`sk user
   add|remove|token --new`, `POST /api/users`, `DELETE /api/users/*`,
   `POST /api/user/token`), `sk serve
   --login --new` `{ts, cli, action}`, and a tools/call `{ts, cli,
   action, who, server, tool, args, error}` (`mcp/call`, contract 16).
   Numbers and names, never a
   command's text or its arguments. `sk serve --audit [N]
   [--porcelain]` prints the newest N (50 by default), one line each. A
   trail that does not open is one signed line, exit 2. The audit
   rotates at 500,000 bytes and keeps one previous segment. Reads
   authenticate newest records first. A failed audit write leaves
   the operation result intact. Look for `X-Spark-Audit` on the
   page response or the MCP warning on stderr. Do not retry a
   mutation just because its record failed.
   `GET /api/config` returns no key matching `KEY|TOKEN|SECRET`,
   whatever spark.env holds. It carries `https` too: the page's `mode`
   (`off`, `own` or `pair`) and its `link`. In own mode it adds the
   root's `ca` link on the port plus one and that link's QR (`ca_qr`).
   The machine card and a new user's card draw them for the phones.
   `https` under machine runs `sk serve https own` through
   `/api/run`.
   Streams are SSE. `/api/chat` (mode
   `chat|answer`) emits `queued` when the model is busy, `delta {t}`,
   `done {thread, ms, model}`, `model` the list's name, and `error
   {kind, hint, thread?}`. `talk`
   and `ask` are still accepted as aliases of `chat` and `answer`, and
   records write the new names. `thread` rides an error after content,
   including a timeout: the partial already landed once, so the page
   and terminal continue that thread. A timeout before content saves
   no turn. Only a `down` before content can retry once.
   A client that hangs up mid-stream (the stop button) still
   lands the turn. The user line and any partial answer (`partial:
   true`) go on the thread, and the log line says 499. A client that
   leaves while queued pays no prefill and lands nothing, 499 likewise.
   `/api/run` emits `line {s}` then `done {rc}`. A verb runs in a
   session of its own (`forgeserve.run_verb`), `RUN_CAP` seconds at most
   (rc 124). When it ends, times out or the page hangs up, its process
   group is killed and it is reaped. A service it starts in a session of
   its own stays. `/api/events` emits `check` and `serve` on change,
   and a `:keepalive` comment every 15 seconds. A verb that restarts
   the page (`update`, `serve https own`) ends its own stream: the
   page expects that and says what comes next.
   `/v1/chat/completions` and
   `/v1/models` are OpenAI-shaped and proxied to the llama-server with
   the api-token. The request's `model` field routes, and a missing
   `model` means `ember`. Only a served role routes: `spark`, `ember`,
   or a role's file stem or list name as `/api/health` shows them in
   `roles` and `names` (`Handler._v1_role`). A stem or a name goes
   upstream as its role. Any other value is 400 `{error: {kind:
   model}}`, and nothing is sent. The identity is injected into the
   system message only for an `ember` request. It is the soul, plus the
   requester's own remembered facts: a user's sealed memory, or the box
   account's for the admin. A `spark` request passes through untouched.
   A body with `"identity": false` keeps an `ember` request untouched
   too, for a program that brings its own system prompt. `true` or no
   field injects the identity, and any other value is a 400. The field
   never goes upstream. The identity is no security boundary, since a
   `spark` request is bare already. JSON or SSE bytes come back as they
   are. Every `/api/*` answer is `Cache-Control: no-store`. The page and
   its files are served with `Content-Security-Policy: default-src
   'self'`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer` and
   `X-Content-Type-Options: nosniff`, and depend on nothing else.
   Errors are `{error: {kind, hint}}`.
10. `sk edit` is the editor's protocol: the text on stdin. `--at N`
    prints what goes at byte offset N, a completion. Both it and
    `--sel A B` require UTF-8 byte boundaries within the input, in
    order.
    They convert to character indexes before slicing or masking source
    secrets. Invalid boundaries return exit 2 before any model request.
    A completion sends 4 kB before the
    cursor and 2 kB after it are sent. `<words>` prints the whole text
    rewritten, at most 12 kB, else refused: the output replaces the
    input, so head plus tail makes no sense. The rewrite is held until
    it ends and printed only once it is whole (`edit._place`): a small
    model asked about one part often answers with that part alone. A
    placement is sure or does nothing. The units are paragraphs, or
    lines when the text has no blank line. The reply prints as it came
    when it is all of the text's units unchanged, or has about as many
    units as the text. So does a reply that spans the text's first unit
    to its last, or holds a unit from outside its own run (a merge).
    So does a shorter whole. It opens with the text's opening unit and
    ends with its closing one, and it draws on more than half of the
    units between, two at least (`edit._draws_inner`). Fewer is a
    fragment with the rest gone: the opening, the part asked about and
    the closing are refused.
    Fewer of the text's own units, unchanged, is a deletion or a part
    left untouched, and the reply alone cannot tell which. The model
    hears so in one sentence (`persona.EDIT_PART_AGAIN`) and is asked
    once more (the turn records `again`). The same units again print as
    the deletion they are. A reply that is not part of the text goes
    through the placement, and another part is refused. A reply placed
    nowhere prints as it came when it draws on most of the text (a new
    text). A run of the text's units goes back in their place between
    the text before and after them (the turn records `spliced`), its
    carriage returns kept. Each unit of the run is found by a first line
    equal to exactly one unit's. Else it is clearly the most like one
    unit, by its characters or the share of its words. A tie never
    places it. Nothing of the text may be missing inside the run, and
    nothing new may sit at an edge the text goes on past. A reply that
    opens with a heading or a header (`def f():`) the text holds once,
    and stays inside that section, replaces the section. Anything else
    is refused in one line, exit 1, nothing printed (`unplaced`). A
    `--part` rewrite and a text written from nothing stream, since their
    reply is all there is. `? [words]` answers about it: head 4 kB plus
    tail 12 kB with a visible cut mark, and `?` alone reviews.
    `--type FT`, `--name NAME`, `--about TEXT` and `--part` are hints
    that ride in the user message. `--part` says the text is a selection
    from a larger file, so the rewrite replaces exactly it. The name is
    a basename, never a path, and no `[cwd]` line rides, ever. Output is
    raw text: no mark, no wrap, a code fence around the answer removed,
    a rewrite ending the way the input ended. A `?` answer ends with one
    newline, so the shell's next prompt starts a line of its own.
    Every chunk passes `text.Printable` first (`edit._printable_feed`):
    no escape or control character reaches the terminal or the buffer.
    A carriage return stays when the text on stdin has one. When every
    line of the text ends `CRLF`, every line of a rewrite does too,
    printed whole or streamed (`edit._crlf`), and no carriage return is
    doubled.
    An empty text with words is written from nothing (a new file in the
    editor), the reply ending with a newline. Exit 0, 1 when `?` or
    `--at` find no text, a rewrite cannot be placed, or no model
    answers, 2 for the usage. No thread
    is kept. The turn record is numbers (`kind`, the character count,
    `ms`). A `?` is two requests: the reading and the answer. The
    reading (`edit-read`) is a JSON `{language, kind}` from the first
    800 characters, restated as `You read this as: ...`. Any failure is
    silence. Its cost is a turn of its own, mode `edit-read`, kind
    `reading`, so `sk stats` shows what every grounded answer pays
    before it starts. When stderr is a terminal it says so there:
    `reading ...` while it runs, then the language and kind it named,
    one line. So the seconds before the first answer line are something
    to read. When stderr is a pipe, nothing: an editor's job,
    spark-w3m's capture and the tests keep stdout and stderr as the
    contract states them. Awake, with stdout and stderr both
    terminals, a pulse runs on stderr until the first chunk
    (`text.wait`, the `read` kind). An editor pipes stdout, so its
    plugin never sees a frame. A `?` answer streams line by line through
    `text.Anchors`. Every quoted span (double quotes, curly quotes,
    backticks, 3 to 200 characters) is checked against the text on
    stdin, both folded (whitespace, quote marks, case). Trailing
    punctuation may be stripped, and the span holds at word edges
    alone (`text.at_edges`). A quote that starts or ends inside a word,
    "answers 4" against "answers 422", anchors nowhere, in every
    grounded contract. One that does not anchor is followed by
    ` [not in the text]` where it stands. A span right after `->`, a
    Unicode arrow or `=>` is the model's proposal. So is one after an
    arrow and up to four words of instruction, `-> change to`
    (`text.PROPOSAL`). It is not checked, not counted, and followed by
    ` [proposed]`, so a reader can tell a quote from a proposal. Under
    `--source` a source proposes nothing, so such a span is checked and
    counted like any other quote. The turn records `quotes` and
    `unanchored`.
    `--sel A B` is a `?` with stdin the whole file. It sends one window
    of at most 16 kB (`edit._edit_window`). The selection goes whole,
    with head, cut and tail past 12 kB, between the lines `[selection
    starts]` and `[selection ends]` the brief knows. The file around it
    is split evenly, with cut marks where it goes on. The reading runs
    on the 800 characters from 200 before the selection. `--thread ID`
    (a `?`, the client names the id, `forge.valid_id`) keeps the
    exchange in the account's sealed store like a chat thread
    (`forge.open_thread`, `SPARK_HISTORY` prunes it, `sk history`
    lists it). The same id again rides the earlier pairs. It sends the
    words alone when the text on stdin is the one the first turn carried
    (`text_sha` on that message), else `File NAME, as it is now:` and
    the text. A selection's marked window rides every turn. Removing
    the selection sends the whole-file context again. The reading runs
    on the first turn only. Anchors always
    check the text on stdin now. Without `--thread`, or with history
    off, no thread is kept. `--source` (a `?`) picks the
    reading-discussion brief (`persona.MODE_EDIT_DISCUSS`, mode
    `edit-discuss`, the turn stays `kind` answer) over the editor's
    review brief. The text is a published source the reader discusses,
    not their draft, so the model answers the question and never
    suggests edits. The reading apps (spark-w3m, spark-newsboat) pass
    it. The editors never do. The flag is the caller declaring which
    posture, no auto-detection. A source is text that is not yours, so
    a `? --source` holds back every span that looks like a secret right
    after stdin is read. `text.SOURCE_SHAPES` is the paste's shapes plus
    two.
    A one-time code is its digits, whole or split once or twice by a
    space or a hyphen. It stands within 30 characters after or before
    code, otp, pin, passcode, verification, or the Portuguese codigo
    (with its accent) or senha. The word stands alone, never an option
    like `--pin` or the start of "pinned", though a name like `SMS-Code`
    counts. Digits right after a host's colon are its port, and digits
    right after a slash a URL's path: neither is a code. A link token is
    every token-like parameter of an http(s) URL. It is found as a pair,
    the URL first and then its parameters, so no one regex backtracks
    over a crafted megabyte. A named `s` group is the part held. Each
    becomes `[held]`. The reading, the context, `--sel`'s offsets, the
    anchors and the thread's `text_sha` all see the held text: what the
    model saw. `--name`, `--about` and `--type` ride in the same message
    and are held the same way. The ledger keeps the name as given. One
    stderr line says how many and which shapes. The turn records `held`,
    a number. A rewrite, `--at` and a `?` without `--source` send the
    author's own text as it is. `--` ends the options: every argument
    after it is a word, so a question that says `--name` cannot eat the
    flag after it. `--decline --name NAME` (the pane's `d`) keeps the
    note on stdin in the ledger: `lib/spark/ledger.py`, the account's
    sealed `users/<name>/ledger`, by file NAME, 300 characters a note,
    30 a name, 200 in all. A later `?` about NAME carries `Declined
    before -- do not raise these again:` and the notes, newest first,
    1200 characters at most. A note whose first quoted span is no longer
    in the text has retired, dropped there and then, and every note
    leaves after `SPARK_HISTORY` days. `--ledger [clear] --name NAME`
    lists or drops them (the pane's `ledger` and `ledger clear` at the
    `sk>` prompt). There is no shell verb. The micro plugin depends
    on nothing else. `sk edit --watch FILE` is the live form. It
    watches a draft on disk: poll by mtime, re-open by path so an atomic
    save is caught, and a read that fails mid-swap waits a tick. It runs
    the `?` review path over each fresh stanza as it is saved
    (`edit.stanzas`, `_review_context`, `text.Anchors`), and a
    whole-draft review after `EDIT_WATCH_IDLE` seconds idle. A non-empty
    draft owes itself a review rather than baselining its work into
    `seen`. A transient model gap skips a comment in silence
    (`session.once`). The writer answers back through the `Alt-s` ask
    key, not a built-in chat: the loop keeps to one concern.
11. `sk read` is the reader's protocol: the source on stdin (a page,
    a message, a document), a question in the words, the answer raw
    streamed text out. Never a path, never a `[cwd]` line. Bare asks
    what the source covers. The law is contract 12's turned from
    questions to claims, enforced after the model (`text.Gate`, line by
    line). A line whose quotes are not in the source is dropped
    (`text.UNGROUNDED`). Even with a matching quote, a line drops
    if another quote fails to match, including a name or a quote
    after an arrow. This includes one- and two-character names in
    double quotes, curly double quotes or backticks. These short
    spans cannot ground a claim alone. The parser checks spans up
    to 200 characters. Matching quotes cannot establish whether the
    model interpreted the source correctly. A line that quotes nothing
    also drops
    (`text.UNQUOTED`): an unquoted sentence about a source is the
    model's own knowledge wearing the source's clothes. A quote counts
    when it is two words or twelve characters, not all stop words
    (`text.substantial`). One word counts too when the source says it
    three times at most (`Ground.weighs`, `text.DISTINCT_MAX`). That is
    a value with a digit, such as `96%` or `/dev/sda1`, or a word, such
    as a login. A value the source lacks counts as well, so an invented
    figure is caught. A figure of two digits or more that a line states
    outside its quotes must be the source's own (`read.unsourced`). A
    sum the model worked out is its claim, not the text's, and drops the
    line. A line that is
    the source's own words copied whole, 5 words or more
    (`text.VERBATIM_WORDS`), quotes it with no marks
    (`Ground.verbatim`). It is found at word boundaries, from where a
    line or a sentence of the source starts. A double-quoted span may
    hold quotes escaped as `\"`, in pairs: it is one span, anchored
    unescaped and written between backticks. A lone backslash before a
    quote, a path's, escapes nothing. A line with a quote mark that
    opens no span is read with the next, 2 more lines at most
    (`Gate.JOIN_MAX`): a model hard-wraps near 70 columns. The lines
    are one unit only when every quote across the break anchors, and a
    line ending in `?` is never held. Otherwise each line is judged
    alone. Kept lines stream marked. One request a part read. The
    answer's first line is the model's reading of the source,
    `[Language, kind]`. `read.Reading` takes it out before the fence
    and the gate (`read.reading_of` knows the shape). At a terminal
    stderr shows it as `reading ... English, essay`; it is neither kept
    nor dropped. A first line that quotes is
    an answer line. When nothing survives, stdout stays untouched and
    the reply is one line on stderr, exit 1. That line shows the
    source's own opening words (`read.opening`), composed in code and
    never asked of the model. A client tells "no answer" from "an
    answer" by the exit code. Awake, with stdout and stderr both
    terminals, a pulse runs on stderr from the request to the first
    kept line (`text.wait`). A reader's wrapper pipes stdout and never
    sees a frame. At most `READ_MAX` (16000) characters a
    part. A longer source is parts, each opening with the last
    `PART_OVERLAP` (400) characters of the one before. `--part N` reads
    that part. Without it sk picks (`read.ranked`): BM25 over the
    parts' passages by the question's words, intake's tokenizer with a
    camelCase word split, no model. A passage is a paragraph, one longer
    than `PASSAGE` (600) characters cut at a space. A word is as rare as
    the passages that hold it, and a part scores the sum of its `BEST`
    (3) passages. So a man page's topic, said in every part, still
    counts, and one stray word in another part does not put that part
    first. A word's forms meet (`read._key`: "logging"
    and "log", "deleting" and "delete"). A reader's word and the text's
    word for the same thing count as one term (`read.SAME`, a named line
    each: computer and machine, folder and directory). The text's word
    counts at `SAME_WEIGHT` (0.5) of the reader's own, and the term is
    as rare as its whole line. The best part is read first, the next
    only when it does not answer, `TRIES` (2) at most. Each is a whole
    request, about 10 s of prefill on a CPU box. A bare question, or
    words no part holds, reads part 1. At a terminal the turn says
    `reading ... part 5 of 6, part 4 does not answer`. Two parts read
    and neither answering is one line, `parts 4 and 5 of 6 do not
    answer -- read another: --part N` (exit 1). The answer's first
    line is `[part N of M]`, written by the code before the first kept
    line. An answer from part 2 that does not say so cannot be told
    from an answer about the whole. Each part read is its own turn.
    `--name NAME` (a basename) is never sent. It names the
    ledger record (kind `read`, `ledger.RULES`) written after a kept
    answer: the questions asked of this source, so a second reader sees
    what has been asked. Nothing invalidates them but age and `--ledger
    clear`, and they never suppress: a question asked twice of a source
    is a fair question twice, unlike a note declined in a draft.
    `--ledger [clear] [--name NAME]` lists or drops them. Exit 2 for the
    usage, a bad `--part`, or empty stdin. At a terminal with nothing
    piped in, that is the usage plus where a question for sk itself
    goes. An empty pipe is one line on stderr naming `2>&1`, and stdout
    stays empty. The turn record is numbers: `kind`,
    the character count, `ms`, `part`, `parts`, `kept`, `dropped`,
    `quotes`, `unanchored`, and `first_ms`, the wait to the first kept
    line. That is the number the prompt cache moves, and `sk stats`
    shows it beside each mode's cache hit rate. Both times start before
    the answer's session setup. `ms` ends
    after the output gate closes; `first_ms` is absent when no line
    survives. Both use a monotonic clock and leave out ledger writes.
    The source stands first in the request under `Source:`, the words
    last under `The reader asks:` (`read.context_of`). So the served
    prompt's cached prefix holds the source across questions, and a
    second question about the same source costs its own tokens.
    `--warm` sends that request without the words, for one token, and
    prints nothing. A long source needs `--part N` for it, or it is
    refused with the count (exit 1, nothing sent): a warm has no words
    to pick a part by. Exit 0; a turn of kind `warm`, numbers only; no
    ledger record. A client calls it the moment the text is known,
    before the reader types. The question's request then processes
    only its own tokens. The source is always held back first
    (`text.hold_secrets`, contract 10's `--source` rule). Every span
    that looks like a secret becomes `[held]` before the parts are cut,
    one stderr line names the count and the shapes, and the turn records
    `held`. `/read @FILE [question]` in `sk chat` is a client inside
    the chat: the file is the source, the same law holds, and the
    exchange lands on the chat's thread. The user record carries the
    file's text as `source`, held back the same way: the part that
    answered, which `read.answer` returns. So the turn after it answers
    from the file, not from the kept lines alone. Some chats
    have no thread: history off, or a client not logged in. There a
    turn goes on with the chat's own turns this session (`forge.SAID`,
    in memory), capped as a thread is (`forge.said_history`).
12. `sk ask` is the questioner's protocol: the text on stdin (a plan,
    a draft, a decision) and questions about it out, raw, one per line.
    Never a path, never a `[cwd]` line. Mode comes from the argument
    shape, no mode flags: bare asks what the text does not answer,
    `<words>` says what the author is deciding. `--name NAME` (a
    basename) and `--about TEXT` are hints that ride in the user
    message. A reading pass runs first (`session.reading`, contract
    10's). `--thread ID` (the client names the id, `forge.valid_id`)
    keeps the exchange in the account's sealed store. The same id again
    rides the earlier pairs and sends the words alone when the text is
    the one the first turn carried (`forge.same_text`). A follow-up
    obeys the same law: the moment a reply may assert, this is `sk
    chat`. The law is enforced after the model, never by the brief
    alone. Every line of the output ends in a question mark or it never
    reaches stdout (`text.Gate`, line by line). Five filters run, in
    this order. The first drops a line that is not a question. The
    second drops one whose every quoted span is missing from the text
    (`text.UNGROUNDED`). The third drops anything past the cap of 3,
    a cap and never a target. The fourth drops a repeat, or a question
    the ledger holds as answered. The fifth drops a question that could
    be asked of any plan: `ask._GENERIC`, a named list, forgiven when
    the question shares a word of its own with the text. When nothing
    survives, stdout stays empty and the refusal is one line on stderr,
    exit 1. A client tells "no question" from "a question" by the exit
    code, never by reading prose. At most 12 kB in, else one line and
    exit 1. Exit 2 for the usage. stdin with no text prints it plus
    where a question for sk itself goes (`sk <words>`).
    `--answered --name NAME` keeps the question on stdin in the ledger
    (kind `ask`, `ledger.RULES`). Nothing invalidates it but age and
    `clear`: a plan moves, an answer stays an answer. `--ledger [clear]
    --name NAME` lists or drops them. A round where nothing survived is
    not written to the thread: a refusal is not a turn to follow up on.
    The turn record is numbers (`kind`, the character count, `ms`,
    `asked`, `dropped`, `quotes`, `unanchored`).
13. `sk drill` is the practice protocol: the source on stdin, one
    question at a time out, the answer at the terminal. Never a path.
    Both halves come from the source. The model proposes a verbatim span
    as the answer and a question that span answers
    (`persona.DRILL_SCHEMA`, a JSON reply). `drill._ground` drops any
    item whose answer does not `text.anchor` in the source before it is
    ever asked: a drill built on an invented answer teaches the
    invention. Awake, at a terminal, the same pulse runs on stderr
    while the items are made. `DRILL_MAX` in, `ITEMS_MAX` a session.
    Too little to
    drill is one line (the source's opening, `read.opening`) and exit 1,
    never padded from the model's own knowledge. It is self-graded: the
    learner sees the source's span and says whether they had it. Model
    grading is a second opinion, not the source. The answers are graded
    on this machine and never sent. The source comes on stdin, so the
    answers come from `/dev/tty`. The `SPARK_DRILL_TTY` seam points them
    at a file in tests. No tty is a signed refusal, exit 2. The ledger
    kind is `drill`, and it schedules rather than suppresses, the
    inversion `ledger.RULES` exists for. `--name` keeps a schedule
    (`ledger.drill_grade`, `drill_due`, records carrying `misses`,
    `streak`, `due`). A missed item comes back at `INTERVALS` days (1,
    3, 7, 21, 60), widening each miss, until `RIGHT_TWICE` in a row
    rests it. `drill.schedule` is the policy. Alone among the kinds
    these never age out (`age: False`): a schedule that expires is not
    one. `--ledger [clear] --name NAME` lists or drops. Without
    `--name`, a session is practice kept nowhere. The turn record is
    numbers (`kind`, the character count, `items`, `right`, `wrong`).
14. `sk watch` is the monitor's protocol. A live stream comes on
    stdin (log lines, build output, a running process), an instruction
    in the words, and one line goes out when a line matches it. Never a
    path. Bare, with no words, is refused. The law is the grounded one,
    and sk keeps it by construction. The window goes numbered, `[1]`
    the oldest. The model opens its reply with the number of the line
    that matches, then a few words of its own. sk prints that line
    from the window, so the line out quotes the stream, never the
    model's copy of it. A line with double quotes of its own, a web
    server's or a JSON log's, prints as it is. A number the window does
    not hold prints nothing, so "a 500 appeared" cannot fire when none
    did. A number anywhere but the reply's start is no line number: the
    model's prose, or a log line's own `worker [3]`. A quote the window
    holds wins over any number, at word boundaries (`text.anchor`).
    An escaped quote reads as a quote, and a quote the reply's
    cap cut short reads up to its last whole word. A log line the model
    copied whole, unquoted, is that line. A reply that says nothing
    matches names no line, whatever number it mentions (`watch.match`).
    Silence is the answer when nothing matches, and the healthy state. A
    window closes at `WINDOW_LINES` lines or `WINDOW_SECS` old,
    whichever comes first, at most `WATCH_MAX` characters to the model.
    Every line goes to the model once, the oldest first, so a backlog is
    several windows. No more than one call runs per `MIN_INTERVAL`, 10
    seconds since v1.45. A chatty journal is one look every 10 seconds,
    not a pinned GPU, so the watch is cheap enough to leave running. A
    live stream that outruns the model keeps `BACKLOG_LOOKS` windows
    waiting at most. The oldest lines past that go unseen, and one
    stderr line says how many. A file on stdin, or a pipe that ended
    before the first look, is a finished input. Its windows go back to
    back. One that needs more than `FILE_LOOKS_MAX` looks is refused
    before the first, exit 2, naming grep, `sk read --part N` and
    `tail -f`. The watcher never
    watches itself. sk's own units log into the journal, and
    spark-serve carries llama-server's every slot and task line. A
    `journalctl -f | sk watch` once fed the model's own inference
    back to it, each look writing the lines that triggered the next. So
    a journal line under sk's identifier and a bare llama-server log
    line are dropped before the window (`watch.own_line`, `OWN_LINE`). A
    window of only those is no call at all. A transient model gap (down,
    loading, busy, timeout, cut) keeps the window's lines for the next
    look (`session.once`, the shared recovery `sk edit --watch` uses
    too). At the end of the input such a look is tried `RETRIES` times
    more, and past that one stderr line names the lines never looked at,
    exit 1. Otherwise stdin closing ends it (exit 0), `SIGINT` 130. No
    ledger: a live
    stream has nothing stable to name. The stream goes to the same
    model server the prompt line uses, a window at a time. The turn
    record is numbers.
15. `sk do --porcelain [--sandbox] [--] <words>` is the task verb for
    a program: contract 4's `sk do`, driven over a pipe. No tty is
    needed. One stderr line (`do.PORCELAIN_BANNER`) says a program
    drives the run. stdout carries JSON Lines and nothing else, one
    object a line:
    - `{"ev":"start","thread","sandbox","run"}`, with `run` null outside
      the sandbox.
    - `{"ev":"step","n","command","hint","danger","proof","lines"}`:
      `lines` is 1 for a line and K for a block of K lines, whose
      `command` holds its line feeds.
    - `{"ev":"output","n","text"}`: the step's last 4 kB after
      `do.hold`, what the model reads.
    - `{"ev":"rc","n","rc"}`.
    - `{"ev":"note","text"}`: the driver line, a refusal, a skip, the
      man excerpt's count, an apply's result.
    - `{"ev":"review","run","files"}`, each file
      `{"path","status","old","new","exec","reason","control"}`. `path`
      is relative to the cwd and `status` one of `sandbox.STATUSES`.
      `old` and `new` are the whole texts, a
      link's targets, a mode's octal, or null where there is none or it
      is too large to show. `exec` is true when the file became
      executable. `reason` says why it is held or refused, else a note
      (the setuid bit dropped, a binary's size, too large to show), ''
      when none. `control` is true when its name, link target or text
      holds a control character. Every item inside a git directory is
      its own entry.
    - `{"ev":"end","reason","hint","rc"}`, `reason` one of done, cap,
      quit, refused, stopped and error.
    `stopped` is sk stopping the run: a skipped step proposed again,
    verbatim, after it was re-asked once, or a held delete proposed
    again. In a plain run an incomplete result is also `stopped`.
    A skip keeps exit 0. If the last command was unavailable or the
    model finished without a step, sk exits 1. Only `done` rc 0
    signals completion.
    A done after a failed step is `done` rc 1, its hint the exit
    code's line (contract 4). A held delete is a note. A sandboxed run's
    `end` is its
    review's, however the steps stopped, and a note says that: `done`
    (applied, discarded, nothing changed), `quit` (the run waits) or
    `error`. Only an `error` before the review skips it, the copy then
    waiting when it holds a change. `end` is always the last line:
    Ctrl-C is `quit` rc 130, `SIGTERM` `quit` rc 143, an exception
    `error` rc 1, and the event goes out before the exception does. `n`
    counts step events, a proof's included. stdin is read only when
    something waits, one word a line. Outside the sandbox a step waits
    for `run`, `skip`, `quit` or `edit <command>`. Its proof is a step
    of its own (hint `proof of step N`, danger false, proof null) that
    waits for `run`, `skip` or `quit`. Inside the sandbox nothing waits
    per step: steps and proofs run, and the review waits for `accept` or
    `discard`. On `quit` or EOF there, the run waits for `sk do
    --review`. `accept` applies only what the review event showed
    (`sandbox.apply`'s `reviewed`). A copy that changed after it applies
    nothing: a note, `end` reason `error` rc 1, and the run waits. There
    is no `yes` word. Outside the sandbox the line is all that is
    checked before a step runs. A step that can destroy data
    (`do.danger`, or the model's danger flag) is refused without
    waiting. So is one whose effect cannot be read from the line
    (`persona.OPAQUE`). The refusal is a note, and the model hears it
    was skipped. `persona.OPAQUE` is a command substitution, a backtick,
    eval, a backslash inside a word, an interpreter handed inline code
    or a script on stdin, and a curl or wget upload. It is also
    `REWRITTEN`, the 5 `CARRIERS` and `TOO_DEEP`, named before a danger
    reason. The `OFF_MACHINE` check recognizes some network transfers,
    reading through `persona._read` past wrappers and pipes. That
    is scp or rsync to a host, and nc, socat, ssh or mail fed a file or
    a pipe. It is a variable inside a URL or a header, wget's body from
    a file, and a /dev/tcp redirection. A download, git push and fetch,
    ssh HOST alone, a local rsync and nc -z are not. Like the upload
    line, it is no danger: it destroys nothing, and at a terminal a
    person reads the line before Enter. A block is read
    whole and line by line. An edit is held to the same two. `edit
    <command>` is one line: its whitespace folds, so an edit turns a
    block into a line. Anything else runs on the program's `run` with
    the user's own rights, environment and network access. Treat
    an approving app or ACP client as trusted. Registered MCP programs
    execute locally even for discovery and have network access too.
    A program that cannot vouch for every step
    drives the run with `--sandbox`. EOF while a step waits is quit.
    Every refusal before the run is one `end` event, reason `refused`,
    rc 2, and nothing else on stdout. The refusals are an option sk
    do does not take, no goal, a goal over 8 kB, `--detach`, the probe,
    the cwd and the waiting cap. `--review`, `--accept` and `--discard`
    are refused there too, because they are not runs. No model to drive
    the run is one `end`, reason `error`, rc 1. Outside the sandbox the
    steps run on `do.STEP_TIMEOUT`. `SIGTERM` ends the run and its step.
    The exit code is the `end` event's rc. Its first app is spark-acp
    (README.md, Apps), an Agent Client Protocol agent: a step is a
    Run or a Skip, a review one Accept or Discard.
16. `sk mcp` and `sk steps` are sk as an MCP host, stdio only
    (`lib/spark/mcp.py`, `lib/spark/steps.py`). A server is a named line
    in `~/.config/spark/mcp.env`, read by contract 3's reader:
    `MCP_SERVER_<NAME>="<absolute path> [words]"`. A server not on the
    list is never started. `sk mcp add NAME PATH [WORDS]` writes the
    line. It refuses a path that is not absolute, and a program that
    others may write, it or any directory above it, the link resolved
    (`mcp.program_problem`, ssh's StrictModes). A group may write one
    only when it is the owner's private group (`mcp.private_group`), and
    a root-owned sticky directory such as /tmp is safe. It refuses a
    word holding a quote, a space or ``;`$()|&<>`` too. `sk mcp rm
    NAME` removes it. A list that others may write is refused, never
    read. sk starts a server with no shell: argv, the program's
    resolved path, cwd `HOME`, the environment `mcp.ENV_KEEP` names and
    nothing else, a named line each. stdin and stdout are the wire,
    stderr is thrown away, and the server has its own process group.
    Closing it is stdin closed, then `SIGTERM` and `SIGKILL` to its
    whole group, 2 seconds apart, whatever its leader did. A server that
    fails its handshake is closed. The protocol is JSON-RPC 2.0, one
    message a line, `mcp.PROTOCOL` pinned: 2025-06-18. A server that
    answers initialize with another version is closed. sk declares
    `elicitation` alone: never sampling and never roots, and a sampling
    request is answered as no method. There is no HTTP transport. A line
    from a server over `mcp.LINE_MAX` (64 kB) closes it, but for the
    answer to a resources/read. So does one that is not a JSON-RPC 2.0
    object. A resource read is `RESOURCE_MAX` (256 kB) at most.
    initialize and tools/list wait 5 seconds, a resource read 10. A
    tools/call waits `mcp.CALL_TIMEOUT`, `do.STEP_TIMEOUT` (120
    seconds), including time spent answering a form. Neither progress
    nor a question extends it. Late answers are withheld. A timeout
    during initialize closes the connection without cancellation.
    A later timed-out request sends one `notifications/cancelled`
    when the transport allows and is refused. A tools/call that was sent
    and got no answer, for any reason, is refused with `mcp.MAYBE`: it
    may have happened. sk never sends it again by itself. A
    message to a server is written within `WRITE_TIMEOUT` (5 seconds). A
    server that sends more than `SERVER_ASKS_MAX` (64) requests of its
    own while sk waits on one is closed. Progress is heard for the
    call's own token alone, and only while it increases. A server's list
    is read `PAGES_MAX` (8) pages, `TOOLS_MAX` (128) tools. Resource
    discovery shares those caps and one five-second deadline across
    pages. Invalid, repeated or unfinished cursors refuse the call.
    Refresh shares its deadline across servers. Each tool and value
    cache takes at most 1 MiB of complete rows and warns on omission.
    A tool is
    offered only when its name matches `mcp.TOOL_NAME`
    (`^[a-z][a-z0-9_]{0,63}$`), its title as sent matches `mcp.TITLE`,
    and its input schema is an object whose property names match
    `mcp.ARG_WORD`. Every string a server hands on passes `mcp.scrub`:
    `text.printable`, then `mcp.ZERO_WIDTH`, a named line each. A tool's
    description never rides a record. The prompt line takes its first
    sentence. That is a trusted server's tool's purpose on the
    prompt line (`mcp.purpose`): `mcp.PURPOSE_WORDS` (10) words at most,
    its parentheses out, in `mcp.PURPOSE`'s shape. The planner takes
    up to 160 characters, as described below. Trust. A
    tool's annotations are believed only from an explicitly pinned
    server. Registration permits starting its program for discovery;
    it does not approve a tool call. Neither a family name nor a Git
    origin grants trust. `sk mcp trust NAME on` lists its tools and
    pins the program bytes, its resolved path and arguments, and each
    tool's flag. This records the approved launch, not provenance,
    sandboxing, or the integrity of scripts or dependencies the program
    loads. A changed executable or launch, or a `yes` with no current
    pin, leaves the server discoverable but not trusted. This includes
    older pins that covered the program alone. Review the launch and
    use `sk mcp trust NAME on` to approve it again; the `mcp` check
    names this remedy. A tool whose flag asks less than the pin's did,
    or one the pin never saw, takes the typed `yes` (`mcp.weakened`,
    `Tool.weak`); `sk mcp NAME` marks it. `off` drops the pin without
    removing the server.
    The spec's defaults hold: no
    readOnlyHint is false, and no destructiveHint is true. From a
    trusted server a tool that may destroy takes the typed `yes`. From
    any other server every tool does (`Tool.needs_yes`). The gate comes
    before every tools/call (`mcp.call_line`, `mcp.prepare`). The tool
    is in the server's tools/list now. The arguments validate against
    its input schema (`mcp.validate`): an object, no argument it does
    not name, every required one, each its type, enum, range and length.
    `mcp_schema` also checks constants, exclusive bounds, multiples,
    item counts, uniqueness and object counts. A string pattern accepts
    literals, character classes, anchors, repetitions and optional
    groups. It has at most 256 characters and 64 atoms; matching never
    backtracks.
    Repeated groups, alternatives, lookarounds and backreferences are
    unsupported. Format and content metadata are annotations; the
    password format still marks a credential.
    An unknown constraint or a malformed schema is an explicit
    refusal. Schema and argument names must be text. Types, depths and
    sizes are checked before choices are compared. Numeric multiples
    use exact decimal values. A refusal describes a very large bound
    without printing every digit.
    A string must encode as UTF-8 and carry no control, bidi or
    zero-width character. Without `maxLength` it is 4096 characters
    at most. An explicit limit can
    allow more, up to 65536. An array is 32 items
    at most. A server may list a resource named `rows`, in the rows
    schema of the desktop's providers. Where it names the tool with its
    required arguments, the call names one of those rows exactly,
    credentials aside (`mcp.rows_gate`). Discovery and dispatch share
    `mcp.row_documents`, which reads fresh roots and one level of
    children. Up to 12 distinct child reads share 80 seconds and
    2 MiB of text, with 10 seconds and 256 KiB per read. Unavailable
    pages count too. Only the navigation errors for a person-only
    device and no theme in use on colors (`-32002`) can be skipped.
    Neither reply authorizes a call.
    Five section links identify the system menu. Their identities and
    destinations must agree. Deeper lists are display only. Export,
    front and check again each require one explicit primary action on
    its own page. A program name must display unchanged. Reading the
    check page can start a background check. If the action is not
    ready, sk refuses without polling and names the provider's
    check command when available. Copy details stays unavailable
    because the clipboard can be lost when the provider closes.
    In Home, use Storage > System disk to measure again and System >
    Processes for end and force. sk refuses those actions here.
    Protected storage actions need approval in the native dialog.
    Incomplete discovery requires an explicit listed match. Other read
    failures refuse dispatch. A person saw the step on the command line
    they entered, then the typed `yes` where `needs_yes` asks it. With
    nobody at a terminal, a tool that asks the yes is refused. A
    credential (`mcp.CREDENTIAL_WORDS`, or `format: password`) is never
    a word on the line: `sk mcp call` refuses `password=...`, and a
    row's `ask` names the credential sk asks for through getpass.
    Form elicitation is answered at the prompt only during a tools/call.
    MCP 2025-06-18 forbids asking for sensitive information through
    elicitation. A form with recognized credential or sensitive-data
    indicators is declined before it is shown, even from a pinned
    server. This does not change explicit tool arguments, which are
    checked and asked for before the call. An ordinary, flat form has
    at most `ELICIT_FIELDS_MAX` (8) fields. Other elicitation modes
    are declined. Text shown to the person and typed enum choices
    are checked before the march stops and the form is shown. Responses
    are validated before they are sent. A server asks
    `ELICIT_PER_CALL` (3) questions a call and
    `ELICIT_PER_MINUTE` (6) a minute over every sk process
    (`mcp-asked` in the state dir), and the rest are declined. With
    nobody to ask, every one is declined. Every tools/call sent is one
    sealed audit record (`audit.record`, action `mcp/call`): `{ts, ip,
    action, who, server, tool, args, error}`. `args` is the first 16 hex
    digits of the sha256 over the arguments' JSON with every credential
    out (`mcp.digest`). Numbers and names, never an argument or a
    result. A trail that will not take the record never stops the call.
    `sk mcp` bare lists every server on the list and its tools, and
    writes `mcp-tools` in the state dir, 0600: one line a tool,
    `server<TAB>tool<TAB>flags<TAB>arguments<TAB>title`. The flags are
    `t`, trusted, `r`, read-only and believed, and `y`, the typed `yes`.
    A choice list too long for a line is `TEXT` there, so its tool is
    never dropped. A stamp line, `server<TAB>#<TAB>STAMP`, follows each
    server's tools: its program's sha256, its words and its trust,
    hashed (`mcp.stamp`). A server whose stamp is not its own now is
    stale (`mcp.stale`): its program changed since, as a desktop's
    update brings new tools. The timer's check lists a stale server
    again within a 5-second slice (`mcp.refresh`). A person's check
    says so, with `sk mcp` as the remedy, and starts no server.
    `sk mcp` writes `mcp-values` too, 0600, from a trusted server
    alone (`mcp.server_values`). One line is a tool's purpose,
    `server<TAB>tool<TAB>.<TAB>purpose`. One is each value its required
    arguments take, `server<TAB>tool<TAB>arg<TAB>value<TAB>label`. A
    value is a choice list's words past `mcp.ENUM_INLINE` (4). Or it is
    the argument of a call its rows resource names, or a child below
    that resource's own URI, `mcp.CHILDREN_MAX` (12) at most. When
    present, a child must be a nonempty URI below the root. Malformed
    or unsupported child metadata refuses dispatch. The
    reading is resources/list and resources/read, never tools/call. A
    row's group labels the value of a call of one argument: a
    palette's dark or light. Never a row's words or its sign: they say
    a state. Never a credential, an argument a row asks for, or
    `mcp.VOLATILE`. That is digits alone, a run of 16 hex digits or a
    uuid: an id or a level that moves while the file stands. An
    argument past `mcp.VALUES_MAX` (48) values keeps none. The timer's
    refresh runs outside the person's session, where a desktop's
    provider may see no screen. So an argument it reads no value for
    keeps the ones the last listing wrote.
    `sk mcp NAME` is one server, with its optional arguments and its
    resources. `sk mcp call NAME TOOL [KEY=VALUE ...]` is one call,
    each value typed by the schema: a number, `yes` or `no`, a comma
    list, else text. Exit 0 is the tool's result on stdout, 1 a refusal
    or the tool's own error on stderr, 2 the usage. At a terminal a call
    shows the march while it runs. `sk mcp read NAME [URI] [--watch]`
    lists the resources or reads one. `--watch` subscribes and reads it
    again on each `notifications/resources/updated`, until `Ctrl-C`. The
    prompt line never starts a server or talks to one (contract 4).
    The line's prefix carries `mcp.line_block()`: the tools file and
    the values file, read line by line and never sourced. Each line is
    held to its shape (`mcp._LINE`, `mcp._ARG`, `mcp._PURPOSE_LINE`,
    `mcp._VALUE_LINE`), and dropped when its server is off the list.
    One line is a server. Each tool comes with its required arguments:
    `KEY=N`, `KEY=a|b`, and `KEY=KEY` for text or a long choice list.
    From a trusted server comes its purpose (its title when it gave
    none), then `Values --` and its arguments' values. Arguments with
    identical values and labels share a list (`mcp._said_values`).
    When tools use one argument name for different choices, each list
    names its tools. A label rides only where a list holds two. A
    server not trusted rides its tools' names and arguments alone.
    Under `SPARK_LINE_BENCH=1` the block comes from the directory
    `SPARK_LINE_BENCH_MCP` names, or none. The other
    shell modes carry `mcp.brief_tools()` as before. That is the names,
    the required arguments and the titles of trusted servers as `sk
    mcp call` lines. It is `BRIEF_MAX` (1500) characters at most, and
    none under `SPARK_LINE_BENCH=1`. With no tools file each prefix is
    byte for byte what it was. An `sk mcp
    call` line whose tool asks the yes, or is not listed, is a danger
    line (`persona.tool_danger`) at the prompt and in `sk do`. `sk
    do` runs a step that is one `sk mcp call` line of plain words
    itself (`do.tool_step`, `mcp.call_words`), through the same gate.
    The typed `yes` of a danger step stands as the call's, and a tool
    that asks a yes nobody typed is refused. A call with no answer ends
    the run (`stopped`). So does one inside a longer shell line that
    shows its output. A call refused before it was sent is made good by
    a later call that works, when it is the same tool and repeats each
    value of the refused one. Numbers and empty values may change. When
    the refused call named a tool or server that does not exist, any
    tool may do it, and the numbers must match too. Without values it
    is never made good. Until then the run ends `incomplete`, exit 1.
    A call that was sent and failed stays a
    failure, as any command does. Over `--porcelain` a danger
    tool step is refused as any `do.danger` step is (contract 15). In
    the sandbox a tool step is refused, because a tool acts outside the
    copy (`do.TOOL_IN_SANDBOX`). A result rides the next turn as the
    step's output, after `do.hold`, as data: no call follows it without
    a person's Enter. `sk steps [--about TEXT] [--] <words>` is the
    planner's protocol: an MCP tools/list result, or its list, on stdin,
    256 kB at most, and one JSON object out, `{"answer", "steps",
    "refused"}`. A step is `{"name", "arguments"}`, and nothing runs.
    `sk steps --preflight < TOOLS` uses the same projection and
    limits without building a grammar, loading a model or starting a
    tool. It prints one JSON object: `status` is `ready` (exit 0) or
    `refused` (exit 2). `reason` is null on success; refusals use
    `limit_exceeded`, `invalid_json`, `invalid_catalog`,
    `no_plannable_tools`, `catalog_needed` or `unexpected_arguments`.
    `input_bytes`, `plannable_tools` and `brief_chars` name the counts
    in `limits` and any entries in `exceeded_limits`. Brief characters
    count tool lines and their separators, not the whole request.
    `dropped_tools` totals `dropped_reasons` (one fixed reason per
    dropped entry: `invalid_tool`, `duplicate_name`,
    `required_credential` or `required_unsupported`). When input is
    too large, the command stops at the byte limit plus one: the
    count is a lower bound and `input_bytes_exact` is false. Counts
    not measured are null. The report includes no catalog contents
    and creates no turn record. Ready is not model or tool approval.
    Before generation, the local llama-server renders the messages
    with its chat template and counts the prompt with special tokens.
    The whole prompt, including any cached prefix, plus 400 reply tokens
    must fit the `spark` role's reported context. A larger request or a
    failed count exits 1 without a plan. The Forge handles this check
    on its local upstream for requests marked `spark_steps`. Outside
    loopback, counting requires the exact address recorded by sk
    and a verified local engine still listening there. Other addresses,
    older Forges and loopback servers without a properties route retain
    server-side handling with no advance guarantee of fit.
    The request carries each tool as one line (`steps.PlanningTool`).
    It gives the name, arguments and up to 160 characters of the
    description (`STEPS_DESCRIPTION_MAX`), scrubbed by `mcp.short`.
    The title is used when there is no description. One explanation
    per tool leaves room for the request and response without dropping
    tools or changing their schemas.
    Tool lines are data, never instructions. Optional arguments are in
    brackets. The kinds name JSON types and each simple string choice.
    A complete range of decimal strings can be written `"1".."100"`.
    Sparse lists and values with leading zeros keep their own spellings.
    The brief fits 32768 characters (`STEPS_BRIEF_MAX`) and up to 256
    plannable tools (`STEPS_TOOLS_MAX`) across providers. A larger
    list returns exit 2 before asking the model. The tool lines stand
    first in the request and the words last. Reusing the same list
    preserves the served prompt's cached prefix. The words
    and `--about` are 2000 characters at most. The reply is held by
    `wire.tools_gbnf`:
    `{"answer": string, "steps": [...]}`, 8 steps at most, each one of
    the tools, its name a literal and its arguments typed by its schema.
    A nonempty answer permits no steps in the grammar. The brief asks
    for the whole request across tools. An unavailable
    part or ambiguous target gets an explanation or a question with
    no steps. The caller supplies current targets as data and rechecks
    them before execution. This is a planning check, not a transaction
    or proof that the model understood every part of the request.
    A required credential or a required argument the grammar cannot
    hold rules out the tool. Optional arguments of those kinds are
    omitted from the tool. Stderr gives the count of tools omitted.
    The client gates after: a step whose tool was not
    offered, whose arguments `mcp.validate` refuses or that writes a
    credential is a line in `refused`. So is a step whose required value
    is empty or a placeholder (`<...>`, `TEXT`, `NAME` or the argument's
    name in capitals), and the line names the argument. A value the
    person typed in the words stands, and so does a choice the tool
    lists. If any step is refused, the whole
    steps list is empty. An answer accompanied by steps is refused too.
    The brief is
    `persona.MODE_STEPS`, the `spark` role, with the machine line for
    its prefix. No path, no `[cwd]` line, no thread. Exit 0 with the
    object, 1 when no model answers, 2 the usage. A malformed
    response envelope, including a non-list or more than eight
    steps, returns no steps and an explicit JSON refusal, exit 0.
    The turn record is numbers:
    kind `steps`, `tools`, `steps`, `refused`, `chars` and `ms`.
    `persona.SENDS` names what leaves: the steps row, the line's tool
    block and machine picture, do's tool lines and a tool's result in
    do. The `mcp` check row reads the list
    and never starts a server. It is na with no server, and a warn when
    others may write `mcp.env`, a line is not `KEY=value`, or a program
    is one sk would refuse to start.

## The first run

`setup._run` takes one of two ways. `setup._guided` is the screens of
`wizard.py`. A terminal of 56 columns or more gets them drawn, a pipe
gets rows, and `--quiet` says only what went wrong. A dumb or narrow
terminal gets questions in four steps, each starting with `* step N of
4`. Both write nothing before the last answer, and the same steps apply
with your own engine.

On the screens, `wizard.Steps` draws a line for each step from a thread
of its own. The work under it prints to `setup.log` (0600), never to the
terminal. With `SPARK_STAGES=1`, `bootstrap.sh` says which part it is in
with `stage NAME` lines. The dry run names pending engine and model
downloads. The release sizes and model and voice tables give the totals
before transfer. Progress uses the partial file's size and elapsed time.
sudo is asked once, before the first line is drawn. `sk update` draws
its three steps with the same line.

The check step counts the warnings and failures `sk check` lists.
In the four-step questions it prints one plain line for each. The
command on each line opens the full check for that item. The usual
`sk check` report keeps its totals.

`sk setup --yes --no-demo` takes defaults without a terminal.
`--no-demo` skips the example question, its speed and the closing
hint. It keeps the account token out of the output. It still starts
the server where needed unless serving is off. `--no-serve` writes
`SPARK_SERVICE=none` and `SPARK_FORGE=off` before bootstrap. The
check timer is independent. On the first upgrade, inactive legacy
servers stay off until `sk serve on`. An implicit running network
bind requires a choice in `spark.env`. The engine defaults to
`127.0.0.1`. `SPARK_SERVE_HOST` selects one address for raw HTTP.
See Server upgrades in docs/INSTALL.md.

`sk awaken` alone needs a terminal. To give the answers directly,
repeat `--answer KEY=VALUE` once for each of these three keys.

- `temperament` takes `plain`, `warm`, `playful` or `terse`.
- `pace` takes `auto`, `off` or 5 to 200 characters a second.
- `voice` takes `on` or `off`. The choice sets the voice directly.
  With `on`, sk downloads missing parts and chooses a voice for
  the temperament. A clear voice stays clear until `sk voice on`.
  Neither choice plays a sample.

```sh
sk awaken --answer temperament=warm --answer pace=auto --answer voice=off
```

Missing, repeated or invalid answers exit 2 before a model call or
a write. The model still picks the face and personality when it can.
A soul file of your own stays as it is.

## The grammar

One grammar for every verb. A verb that breaks a rule is a bug.

1. A bare verb shows and never mutates, and `sk bar` piped still
   prints the bar line.
2. `on|off` is the only switch vocabulary at the CLI: serve, serve boot,
   serve share, memory. One verb holds the two servers: `sk
   serve on|off` writes `SPARK_SERVICE` and `SPARK_FORGE` together,
   through their units, and they answer as one. There is no
   `start`/`stop` pair beside it, and `--force` is a flag of `off`. A
   setting of the servers is a word after the verb (`serve boot`, `serve
   share`), and an action on them a flag (`serve --login`, `serve
   --audit`). Stored values are storage, not interface: `SITE_HEADLESS`
   and `SITE_SHARE` stay `yes|no` in `site.env`, and the verb
   translates. Choices keep their value grammars (`model
   NAME|auto|none`, `client URL|off`, `look on|off|auto`, `voice
   clear|on|off`). The one
   carve-out is bare `sk off` / `sk on`, which silences and
   restores the whole prompt: it is the global mute, and reads better
   without a noun in front of it.
3. `status` is an alias of bare for every stateful verb. The one
   exception is sk itself: bare `sk` is one line, what answers,
   and `sk status` is the full report, with what the engine answers
   (`sk brain --porcelain` stays contract 5). Its `check` row says
   what the last check found, read from the snapshot and never run
   (`cli._health`): `N need you -- sk check`, `ok, N ago` or `not
   run yet -- sk check`. `list` is the table
   word (`model list`, `model --chat list`). A noun keeps its own verbs
   as sub-words rather than taking top-level ones: `sk soul
   edit|reset`, `sk memory add|forget|clear`. A command reads verb
   first, its object a flag or a word after it: `sk clear
   --history`, with the old `sk history clear` kept as an alias
   named nowhere. The spellings `sk
   serve` and `sk model --chat` took over stay as aliases too, never
   in help or completion, named in `CHANGELOG.md` alone.
4. Every verb answers `-h|--help|help` first, before any gate or config
   read, signed per contract 8.
5. Setup and awaken ask every question through `question()` in
   `lib/spark/__init__.py`. The form is `* question? [default]: `.
   Enter and EOF keep the default, including for the voice audition.
   Other verbs confirm with `<question>? yes/NO: `. Only `y` or `yes`
   proceeds. Enter or EOF is no (`confirm()` in `lib/spark/__init__.py`,
   beside `say()`). The one deliberate second shape is the typed word
   `yes`: `sk do`'s danger step, the sandbox's apply (`apply N
   changes to DIR? type yes:`) and `sk uninstall`.
6. One progress vocabulary. Setup and the voice show bytes done and
   seconds left. Other downloads use curl's bar. One dot-spinner
   for every wait on a server coming up: `wait_ready(label, probe,
   timeout, interval)` in `lib/spark/__init__.py`, plain dots that
   survive in a log. One pulse for every wait on a reply: `text.Busy`,
   the mark and `.` `..` `...` redrawn in place, a tty only (the hint
   row, chat, explain, an answer, `sk do`, `sk recall`). Awakened,
   with the look
   active, the dots become the scanner, `* (o.O) [ = ]`: 8 cells with
   the face. What moves in the cells says what sk is doing, one of
   5 kinds (`look.PROGRESS`). `think` is a light that bounces: chat,
   explain, a question, the prompt line and `sk recall`. `read` is
   an arrow that crosses: `sk edit`, `read` and `drill`, a paste
   and `/read`. `steps` is one step after another: `sk do`'s
   proposal. `swell` is a bar that grows and shrinks: a model loading
   with no estimate, in `sk awaken` too. `march` is marks that
   move right: `sk update` and `sk model verify`. A frame is
   0.12 seconds, 0.10 for the playful temperament and 0.15 for the
   warm one (`look.STEPS`).
   `sk edit`, `read` and `drill` pulse on stderr only when stdout
   and stderr are both terminals (`text.wait`). It runs on every
   terminal:
   ssh on a LAN and the console keep up with it, and every frame is
   ASCII. The look `off` keeps the dots. The wait
   escalates, never louder: from 2 seconds the elapsed seconds, from 15
   seconds (or three quarters of the verb's timeout) one sentence. A
   model loading shows `text.Estimate`: a bar filled by the time over
   that model file's last load (`engine.last_load`), never past 95 %.
   Past the estimate it says `longer than last time (N s) -- sk check
   says why`. With no measure it is the `swell` and the seconds.
   Awakened, `sk check` counts its rows on stderr while they run,
   the thinking face first: `(o.O) checking 3/40`.
7. Exit codes: 0 ok or show, 1 the world (stderr), 2 the invocation
   (stdout, signed), 78 misconfiguration, 130 `SIGINT`.

## Adding things

Before adding a new verb, make `sk read` show its first line sooner
and measure grounding for every model `auto` can pick.

- **A doc.** The project site (spark.forgewright.ai) is the docs
  rendered outside this tree, at the newest signed release tag, never
  main:
  `docs/INSTALL.md`, `docs/CHEATSHEET.txt`, `models.env`,
  `CHANGELOG.md`, `docs/CONTRIBUTING.md`,
  and `CREDITS.md`. A change here reaches it with the
  next release, nothing to do, and nothing in this tree builds or
  publishes it (Releasing, step 3). Its look is this tree's: its build
  copies `lib/spark/forge/tokens.css`, `theme.js` and `fonts/` from the
  checkout at the tag, and its test holds its own copy equal to them.
  `tests/docs_test.py` keeps the docs true (pre-commit, CI). Every
  package and every model upstream is
  in `CREDITS.md`, the check-row and model counts the docs state are the
  tree's, and no retired word survives. A new fact a doc states that the
  tree can derive goes there as one more check: the test is the
  consistency, not a reviewer. What a new user reads (`README.md`,
  `docs/INSTALL.md`, `docs/CHEATSHEET.txt`, the site's front) is minimal
  and step by step and speaks two nouns, sk and sk apps. No
  `FORGE`, `ember` or `brain` as a noun there, no "smart app", and
  nothing private named anywhere in the tree's docs. docs_test holds the
  word list. This file keeps the contracts' names. Every document but
  `README.md`, `CHANGELOG.md`, `CREDITS.md` and `AGENTS.md` lives in
  `docs/`. Each is in the Layout and is pointed to, because a doc nobody
  is sent to is dead. `docs/CONTRIBUTING.md`, "Voice", is the style
  sheet every document, help and usage text follows.
- **A package.** Linux: the right `PKG_*` group in every
  `distro/<id>.env`, with a comment saying why, under the name that
  family's manager knows. Its credit goes in `CREDITS.md` (docs_test
  looks every name up). `PKG_CORE`, `PKG_ENGINE` and `PKG_AI` are the
  AI, always installed. sk installs no shell tool. The mac core
  needs nothing from Homebrew. No editor, no app and no contributor tool
  (shellcheck is the contributor's own). The `packages` row and `sk
  uninstall` read the same files through `lib/spark/packages.py`.
  Bootstrap's `pkg_installed`, `pkg_available` and `pkg_install` are the
  sh twin, the one place that switches on the manager. Nothing else to
  update.
- **A config file.** First ask whether the app rewrites its own config.
  If it only reads, put it in `home/` (shared) or `<os>/home/`, and
  `install.sh` links it. If it rewrites, it cannot be linked: write it
  once from `templates/` as a rendered regular file, and note it in
  `docs/INSTALL.md`. Test by changing a setting in the app and running
  `ls -l` on the path: still a symlink, or now a regular file?
- **The landing rule.** Nothing is done until it is in all of: `sk
  help` (`bin/spark`), an `sk` command, and an `sk check` row when
  it is a promise the machine makes. Add contract 3 above if it is a
  key, and `README.md`, `docs/INSTALL.md`, `docs/CHEATSHEET.txt` and
  `CHANGELOG.md`. A key without a command, or a command without a
  row and a doc line, is half a feature. A verb or an option lands in
  its help row, the verb's own `-h` and both completion files. The
  prompt line's map of sk is made from the help's rows
  (`grounding.shell_map`), and its judge reads that `-h` and the
  completion. A choice is a `SITE_*` key
  with a default in `site.env.example`, applied by `bootstrap.sh` or
  rendered by `install.sh`. Its `sk <verb>` sets and applies it
  (`site.set_keys`, `site.apply`): editing `site.env` by hand is the
  fallback, never the interface. The rule binds the core
  documentation, and core documentation moves with a release:
  `README.md`, `docs/INSTALL.md`, `docs/CHEATSHEET.txt`, `sk help`,
  this file and `CHANGELOG.md` are updated as a version ships,
  together.
- **A check row.** A function `row_<name>(ctx)` in `lib/spark/check.py`
  decorated `@row(CATEGORY, fixture=True)` or `@row(CATEGORY,
  fixture=False, reason="...")`. If it is fixture-testable, extend
  `make_fixture` so the row is ok in the good fixture and not ok in the
  bad one. `--selftest` refuses otherwise. `CAPABILITY` rows use `warn`
  or `na`, never `fail`, so `sk check`'s exit code keeps meaning
  "something reproducible is broken".
- **A chaos scenario.** A function `chaos_<name>(m)` in
  `lib/spark/chaos.py` decorated `@scenario(row=..., expect=..., ...)`.
  It breaks the throwaway machine `m` one way and returns `""` or why
  the break did not take. The runner then asks the row, runs the heal
  and asks again. The heal is the row's own remedy string wherever the
  remedy is a command (`heal="remedy"`, a parenthetical aside after two
  spaces is for the reader, not the shell). That is the point of the
  suite, and it is how a remedy naming a renamed verb gets caught.
  Where nothing here can run it, `heal=None` and `unhealed` must say
  why, so an unrehearsed half is visible instead of silent. `healed=NA`
  is for a remedy whose promise is to forget a thing, not bring it
  back. A scenario with no row (`row=None`) must say what it proves
  instead. `mood` picks the model's behaviour: `ok`, `slow`, `hang`,
  `loading`, `cut`, `garbage`, `blackhole`. A scenario is not a check
  row. Chaos is a prover, like `--selftest`, not a promise the machine
  makes: neither has a row, and obligation 3 is met by the row the
  scenario judges. Before trusting a new one, take the fix away and
  watch it go red.
- **A prose data file.** The soul is the pattern. It is user-owned text
  under `~/.config/spark/`, never linked from `home/`. After `sk
  awaken` it has two parts: the fixed core (`soul.DEFAULT`) and the
  personality paragraph in `personality`, sent after it. A bare `sk
  soul edit` then edits the paragraph, and `--core` the whole soul. A
  soul file of your own replaces both, whole, and awaken keeps it. A
  `sk` verb writes it 0600, and the page writes it through the same
  code. It is capped (`SOUL_MAX`), sent to the model on every request,
  and reported by its own check row (mode, size, cap). It is config, not
  state: pruning and `sk clear --history` never touch it. The memory
  follows the same rules but lives sealed in the account's store since
  v1.4 (`users/<name>/memory`, `FACT_MAX`, `FACTS_MAX`, `TOTAL_MAX`).
  The pre-v1.4 plaintext file is read as a fallback until the first
  write or `sk user claim` seals it away. Turns are the opposite
  pattern: telemetry, numbers only. `session.record` strips every
  free-text field (`session.TEXT_FIELDS`), and the words live only in
  the sealed threads. A thread lives `SPARK_HISTORY` days, unless it is
  kept. A kept thread sits in `kept/` beside `threads/`, and pruning and
  `sk clear --history` never touch it (`/keep` in `sk chat`, `POST
  /api/threads` for a program, contract 9). `sk clear --history`
  also removes the check's history, `check-history.jsonl` (contract
  7). `sk stats --sends` counts encoded model request bodies for
  recorded turns, not all network traffic. A stream counts a received
  HTTP response, including a refusal; JSON asks contribute returned
  timings. An observed HTTP response does not prove the server read the
  entire request body. An unacknowledged connection, an unrecorded turn,
  headers and response bytes are not counted; no receipt is not proof
  nothing was sent. No history means no new records. If a retry changes
  origin, `sends_by_origin` keeps the destination label, byte count and
  request count for each origin. A single-origin turn keeps `out_bytes`
  and `dest` as before. Loopback is always `local`, never an address or
  port. Reports group by day and destination (host[:port] or `local`); a
  turn counts once at each destination it touched. Today is the local
  calendar date; a week is today plus the preceding six dates. Activity
  records keep fixed completion and failure labels; other labels are
  recorded as `other`. A prompt-line question
  that got no answer is a turn of the kind `empty` (contract 4).
  `sk stats` prints `no answer N of M questions (asked again: K)`
  when N or K is above 0, and `--porcelain` always carries `line_empty`
  and `line_reasked_empty`. `sk last` says `(no answer came)` for
  such a turn. The `hardening` row asks
  contract 9's gates of the served `FORGE` (the other machine's, on a
  client) from the wire: `wire.probe_gates`, the probes
  `tests/forge_probe.py` runs against a real server.
- **A route.** In `forgeserve.py`: one row in `ROUTES` (`(method,
  pattern): none|user|admin`, plus the POST rules) and its handler in
  the matching branch of `_route`. Answer through `_json` or `_sse` so
  it is `no-store` and logged. Add the same row in contract 9's table
  (`docs_test` holds the two equal, `policy_test` proves the row) and a
  case in `tests/forge_smoke.py`. An admin action writes its audit
  record (`Handler._audit`). The page calls verbs through `/api/run`'s
  allowlist (`RUN_VERBS`) rather than writing config. The page is a
  door to the same identity, not a product of its own: a page change
  lands only when it is the client side of a contract change. A verb
  that restarts the page (`update`, `serve https own`) restarts it
  through its unit in one command, last (`forgeserve._restart_page`,
  `update._restart_units`). systemd stops a unit's whole cgroup, the
  verb's process in it, and a restart it was asked for happens all
  the same. A stop followed by a start would end at the stop.
- **A shell thing.** The look and the tools of a machine are not sk's
  business: the console's palette and font, a quiet boot, the prompt,
  the desktop. `sk look` dresses sk's own lines, never the
  prompt's own text. The resting face sits in sk's row above it.
  sk's side of any renderer is 3 things. `theme.env` is a palette a
  look layer may write, a `KEY=value` file sk reads for its logo and
  its bar accent (contract 3). The 6 `SPARK_*_SGR` variables are what an
  rc may export: colour at the prompt's marks, plain when unset. The
  bar line (`sk bar line`) is for any status bar to run. Nothing in
  this tree names a renderer as a dependency. A coexistence check for a
  prompt program (the hooks' `STARSHIP_SHELL` test) is not a coupling.
- **A grounded contract.** One law, 5 contracts (10, 11, 12, 13, 14):
  what a model says about a text is checked against that text before the
  reader sees it. The judge is `lib/spark/text.py`. `anchor()` works at
  the span level and `Ground` at the unit level. `Gate` is the stream
  that marks what it keeps and drops what it refuses, so a contract can
  refuse instead of invent. drill checks a single answer span with
  `anchor()` directly. watch and read run the `Gate`. A new one states
  5 things, in this file and in its module's own head. It names what
  grounds its output. It says what happens when grounding fails: one
  line, and the exit code that says so. It states its caps. It names its
  ledger kind and the rule that retires a record there, because
  `ledger.RULES` holds each contract's own rule, and a rule that
  generalised would fit none of them. It says what leaves the machine.
  Text on stdin, raw text out, never a path: that is what lets an editor
  with no plugin at all be a client.
- **An sk app.** Nothing in this repository. A tool becomes smart as a
  client of one sk surface (Principles, "The spine"). Its plugin
  lives in its own repository, `spark-<app>`, installed the app's way
  with its own keys, tests and channel. sk keeps the verb and its
  judge. The editor briefs live in
  `persona.MODES` (`edit-complete`, `edit-rewrite`, `edit-answer`,
  `edit-read`): no table routes by filetype or genre. The model reads
  what the text is, and for a `?` its own reading is restated to it,
  because small models drift otherwise. The audition
  (`tests/audition.py`) scores those briefs against a live model. micro
  is the first app, forgewright-ai/spark-micro. It spawns `sk edit`
  with the text on stdin and streams the answer back. It never speaks
  HTTP, never sees a token and never sends a path. Its pty test, its
  `Alt-s` line and its README are its own. Nine apps today: micro,
  neovim, vim, helix, nano, w3m, newsboat, aerc and acp. The editors
  take two shapes. A full plugin (micro, neovim, vim) carries the whole
  prompt and completes at the cursor. A prompt plugin (helix, nano,
  editors with no cursor hook) pre-fills the editor's own prompt with
  `sk edit `. It is proven the same way, by a pty test whose config
  is the shipped snippet itself. The readers (w3m, newsboat, aerc) are
  clients of contract 11, `sk read`: a keymap snippet and a
  stderr-folding wrapper, the same laws, their own repositories.
  spark-acp is the task verb's client (contract 15, `sk do
  --porcelain`). It is an Agent Client Protocol agent for Toad or Zed.
  It starts nothing but sk, never speaks HTTP, and has no `yes` to
  give. The README's Apps section lists the known apps, and every
  one of them is in `CREDITS.md` and on the site's front. docs_test
  reads the app names out of that section and looks them up in
  `CREDITS.md`. The site's front is checked the same way where it is
  rendered. A new one is one line in each. A pull request
  that adds an app, an app package or an app check row here is turned
  into a pointer to the app's repository.
- **The client shape.** `SITE_AI_MODEL=none` beside `SITE_PEER_AI_URL`
  (`config.client`, `sk client URL|off`, `site.cmd_client`) means
  nothing runs here. Bootstrap skips the `engine` and `services` rows
  (`$client`), `install.sh` links no unit and renders no plist, and the
  rows in `check.CLIENT_ROWS` (engine, services, watchdog, ai, serve,
  forge, ember) read `na`. `--selftest`'s third pass asserts that with
  the `peer` row ok. The `peer` row is where a client's health lives. A
  machine that served stops both of its servers when it becomes a
  client: `sk client URL` stops and removes the engine's unit and
  the page's unit, and says each. A client stays a client until `sk
  client off`. `sk model`, `model
  --chat list` and `model budget` there print the other machine's table,
  never this machine's RAM as a budget (`model.peer_models`, `GET
  /api/models` with the login token). When the other machine is down, a
  bare server or an older `FORGE`, they print the rows alone, without a
  fit. `bootstrap.sh --list-models` does likewise. `sk model
  NAME|auto|none`, `model budget N`, `model rm` and `sk model --chat
  NAME` are refused with one line (`model._client_no`): each would have
  made a server of the client in silence. `sk client off` is the one
  deliberate promotion. It ends the shape, then runs `sk model auto`.
  Off means off: from then on the other machine is never asked, even
  while it answers, until `sk client URL` names it again. The other
  machine may be this same machine's raw engine (`sk serve share on`
  there). The client injects its own soul and memory (forge=False), so
  it stays sovereign. `cmd_client` records
  `SPARK_API_KEY_FILE=$SHARE_TOKEN` when that group-readable token is
  present and the requested origin matches the published shared engine
  (or its default loopback origin when no URL is published).
  `config.token_file` also falls back to it for a user with none of
  their own. Bootstrap's `token` row mints nothing on a client: a
  client serves nothing, so it has no key to issue.
  A client has no check timer, so a row's change is
  recorded, and said at the prompt, when a check runs there. Its
  `sk update` reads the knowledge until nothing waits: bootstrap
  asks `python3 -m spark.intake fresh whole` there. A server's build
  runs `--help` for 30 seconds (`intake.HELP_BUILD_SECONDS`), and its
  timer reads the programs left, 16 a run.
- **Your own llama-server.** The other machine may be a `llama-server`
  the user runs, on this machine or another. `wire.peer_kind` says what
  the peer is, `spark` or `engine`. It reads the record in the state
  dir (`wire.PEER_FILE`), which the probes sk already makes keep:
  `resolve_brain`, `sk client` and the `peer` row. `wire.plain` is
  true on a client of a plain engine that is not this machine's shared
  engine. Four rules hold there. sk never signals a server it did
  not start. `engine.own_pids` is the pid in `serve.pid` and any
  `llama-server` on the port whose command line carries what only
  sk passes: `--api-key-file` with this user's token file
  (`engine.server_cmd`). Where the binary lives says nothing: with no
  engine of its own, sk's engine dir is the system's. On a client
  only the token sk mints counts, never a key file the user named.
  `sk client URL`, `sk uninstall` and `sk serve off` stop
  those alone. `sk serve off --force` is the one way to stop
  another. The engine check reads arguments from those same owned
  processes on the configured port (`engine.live_args`). It checks the
  command again after finding its process, since that process may exit.
  Shutdown waits use a monotonic deadline and reap only named
  children. Linux reads zombie state from `/proc/PID/stat`; macOS uses
  `ps` within the remaining budget. An unreadable state stays pending.
  Other parents must reap their own zombies. Scheduling and OS calls
  can overrun a deadline; it is not a hard real-time guarantee.
  This does not track descendants or remove the existing race between
  a PID identity check and a signal.
  `sk client off` refuses, exit 2, while another server
  holds `SPARK_PORT`. That is a `llama-server` in `ps` that is not
  sk's, or anything that answers `/health` there when sk runs
  none. A joiner of the shared engine is not refused. The client keeps
  its own sealed store, minted at the first write as on a machine that
  serves (`forge.local_store`). Its token never goes to the engine:
  `forge._peer_req` and `model.peer_models` require a known Forge,
  making a public probe when there is no record. The user names the
  key file: `sk client URL --key-file FILE` writes
  `SPARK_API_KEY_FILE` and `SPARK_API_KEY_ORIGIN`. Discovery sends no
  credential. The key is for that origin's raw engine only; the Forge
  instead uses a login bound to its origin. Changing peers never moves a
  key or login. An older key file or login without a binding must be
  selected again for remote use; local sealed history stays. A token
  already accepted by the local store is not sent elsewhere on login.
  Private Forge requests, even without a token, require verified HTTPS
  or direct HTTP on localhost or a literal loopback address. Only public
  discovery and gate probes run over a network HTTP connection. For an
  old HTTP Forge peer, switch to HTTPS and log in again. Raw engine
  keys and connections are separate.
  To bind it, use `sk user login NAME --peer`. The displayed peer
  must identify itself as a Forge and accept NAME before sk saves
  a new binding. Its health and account checks use that one origin.
  A one-off
  environment key (`SPARK_API_KEY` or `SPARK_FORGE_TOKEN`) can accompany
  an explicit environment URL such as `SPARK_BASE_URL`. The local admin
  file is never a fallback on another Forge. `sk client off` removes
  the saved key path and origin, not the file itself. The context
  size is the engine's own: `n_ctx` from `GET /props`, kept in the
  record, read by `wire.ctx` unless `SPARK_CTX` is set. Every message
  says `your engine`: no login line, no `run it there`, and `sk
  model` names the model the engine serves instead of printing the
  list. `sk setup --engine URL` writes the shape, and records the
  kind before it makes the account. It probes the URL before anything
  is written (`setup._engine_probe`). An sk machine there is
  refused in one line naming `sk client URL`, exit 2. So is a URL
  nothing answers at. At a terminal,
  setup offers it once when such a server answers on `SPARK_PORT` and
  no model is chosen. One model per server: router mode and Ollama are
  not supported. A raw engine on another sk machine cannot be told
  from the user's own `llama-server`, and that is accepted: both are a
  plain engine, local store and `--key-file` hint.
- **A shared engine.** `sk serve share on` (`SITE_SHARE=yes`,
  `site.cmd_share`) lets a machine's other OS users answer from its one
  engine instead of each loading the model. Bootstrap's `share` row
  ensures a `spark` OS group and a `0640 root:spark` copy of the
  api-token at `$SHARE_TOKEN` (`/etc/spark/token`, `SPARK_SHARE_TOKEN`
  overrides), re-synced each apply. It publishes the engine's address to
  `$SHARE_URL` (`/etc/spark/url`, `0644`) so a joiner finds it without
  reading the owner's `$HOME`. The owner's own token stays `0600`. The
  `share` check row (`CAPABILITY`, `fixture=False`, because the group
  needs root) reports the group, the token and the url, and warns if the
  copy drifts. A group member joins as a client with no root.
  Bootstrap's `share` row and `sudo_upfront` both short-circuit for a
  client (`$client`), so a joining user never trips a root step or
  removes the owner's token. `sk setup` on such a machine detects
  `$SHARE_TOKEN` and offers the join. It writes the client shape for
  them: `SITE_AI_MODEL=none`, `SITE_PEER_AI_URL` from `$SHARE_URL`,
  and `SPARK_API_KEY_FILE=$SHARE_TOKEN`. No model is downloaded, and
  their own soul and memory stay in `$HOME`. Identity
  stays per `$HOME`. Compute is shared and chosen explicitly. sk
  never routes to an engine the user did not name. Linux only in this
  version: macOS and WSL are one user per machine (`site.no_share`), a
  signed refusal from `sk serve share on` and a skip row.
- **A model.** One list, `models.env`. A row is `MODEL_<NAME>` with the
  5 fields, and its `_LICENSE` always. A `_NOTE` goes on when one
  line helps. A `_GROUND="<kept>/<run> <date>"` goes on once the
  grounding audition scored it here (`tests/audition.py --json`).
  `_TESTED="line"` goes on only once the row has answered `sk line`
  with valid JSON. `auto` reads only tested rows under an open license
  (`config.auto_rows`, `bootstrap.sh model_rows`). A row under another
  license is by name and asks before the download (`model._license_ok`,
  `config.is_open`). Size and sha256 come from the file's Hugging Face
  metadata: `x-linked-size` and `x-linked-etag` on the redirect
  `.../resolve/main/<file>?download=true` answers with. The CDN it
  points at knows neither. A name already in the other file
  (`~/.config/spark/models.env`, yours) is refused, naming both
  (`config.model_tables`, `bootstrap.sh model_rows_all`). `sk model
  add URL` writes your row for you: huggingface.co is auto-verified from
  that redirect, any other host needs `--sha256`, and `--license "NAME
  URL"` is always required there. `sk model verify` (and the `models`
  check row, cached) re-hashes every downloaded file
  (`lib/spark/verify.py`).
  `sk model rm` removes a direct regular inventory file. It keeps
  selected models and refuses while a local engine is visible or process
  state cannot be checked. Stop local engines first. Starts and removal
  in one sk state directory share a lock. Independent launches do not
  share it; do not start them during removal.

## Retention

| Local data | Lifetime and behavior with history off | `sk clear --history` |
|---|---|---|
| Regular threads | 30 days by default from last write. Off hides existing files and stops new recording. | Removes |
| Kept threads | Until released. Off stops automatic continuation and CLI chat selection. Explicit kept API and editor IDs can still read and append. | Keeps |
| Chat prompt recall | Up to 500 lines, subject to file age. Off disables automatic recall and saving. | Removes, including legacy recall. Open chats cannot save the old snapshot. |
| Turn statistics | Day files age with history. Off stops recording. | Removes |
| Check changes | Up to 2000 changes within the configured days. Off stops recording. | Removes |
| Ledger | Explicit notes and fixes have their own caps. A positive history period ages them. Drill schedules persist. | Keeps |
| Soul and remembered facts | Explicit settings independent of history. | Keeps |
| Admin and tool audit | Independent of history. Current and previous segments. | Keeps |
| User exports | Copies belong to the user wherever saved. | Keeps |

These controls act on the local account. A shell's own history and
copies made elsewhere are separate. Deletion does not guarantee secure
erasure. Expired regular files cannot supply a new turn, even before
the next pruning pass. Unlocked keys are unnecessary for age checks.
A reply in flight can still finish on screen after a clear. Its
regular thread cannot take the late reply, even if its ID is reused
for a kept thread. Moving the original file preserves its identity
through a clear while kept and after letting it go. The prompt line
and chat warn if the turn could not be saved.
A partial clear reports exit 1 or HTTP 500. Check storage and retry.

On an audit failure, a streamed admin command reports
`audit: not-recorded` separately from the exit code in its done
event. A restart warns before running. The page shows a warning once
and keeps the operation's actual exit code. Rotation preserves an
oversized older trail in `audit.legacy` beside the active audit.
Only its bounded suffix is checked. Preserve that archive separately
before another oversized migration. Normal rotation keeps two segments.

A fresh file argument authorizes sending that input. A chat can reuse a
retained `/read` excerpt, quotes from `@FILE` and replies derived from
those exchanges at the same scheme, host and port. A different endpoint,
a legacy record without an origin or a prompt-line follow-up lacks that
authority. Supply the file again to move the conversation. Named editor
panes bind to their mode and origin. The line, chat, bare questions,
explain, read, task and editor source discussion hold recognized secrets
across the assembled request. Ordinary editor authoring sends the
supplied draft as written. Local execution approval covers the exact
command and grants no further permission to send its contents.

## Context read limits

`forge.read_file` reads at most 64,003 bytes per reference before
UTF-8 replacement decoding: four bytes per existing 16,000-character
window, plus three to align its tail. Through 64,000 input bytes, the
existing character count in the cut marker is exact. Larger files keep
the same 4,000-character head and 12,000-character tail, with `middle
cut` in between: counting omitted characters would require reading the
middle.

Continued local threads use at most 1,000,000 input bytes, header
included, matching the existing `FORGE` request-body ceiling. The
header has a 4,096-byte ceiling. Reads proceed backwards in 8,192-byte
blocks; only whole authenticated records are decoded and parsed.
Selection stops after the newest 20,000 characters and their turn
boundary, counted in words: a `/read`'s `source` rides its user
message while the whole fits. Over the budget the oldest sources go
first, their words and answers kept, then the oldest pairs
(`forge._fit`). Malformed records, blank lines and
empty messages consume the same byte budget. At its edge an incomplete
record and an orphan answer are left out, with a content-free notice.
A damaged record still earns the usual skipped-record notice.
`same_text` scans forwards within the same budget and stops at the
first user message; no match means sending the source again. Full
thread display, export and whole-blob vault reads keep their existing
whole-file authentication and corruption rules. Summaries inspect at
most 64 messages and mark limited counts. A long task keeps its goal
and up to 32 recent messages, with a separate byte budget at each end.
Peer prompt continuation requests `?context=line` so fitting and file
exclusion happen before transmission. A peer must confirm projection
version 1 and return the opaque `incarnation` of the projected
thread. The client includes it on each append. A replacement
returns 409. A program writing directly may omit this condition.

Each new sealed message carries `context_version` 1. Older
records lack reliable attachment and quotation attribution, even in
a retained suffix or after a move to kept storage. They stay available
for local display and export. Resuming a thread does not authorize
sending them. To share chosen material, paste or attach it again.

`bounded.regular` opens with `O_NONBLOCK` and checks the opened inode:
a named pipe, device, directory, or a symlink to one is refused
without waiting for a writer. A regular file on an unresponsive
filesystem can still wait on the operating system. Byte limits do not
promise a disk deadline. Atomic replacement keeps the opened inode; a
concurrent truncation can shorten context but cannot enlarge the read
budget.

Whole-document `/read`, editor stdin (rewrites, byte selections and
source hashes), draft watching, and explicit thread replay are
separate operations. They are not silently clipped by these context
readers. No cache, index, database or new stored format is needed. The
focused regressions live in `tests/vault_test.py`;
`tests/context_bench.py` measures synthetic scaling without logging
source or conversation contents.

## Verifying a claim

```sh
./bootstrap.sh --dry-run        # must end with: Nothing to do
sk check                        # must exit 0
sk check --selftest             # every fixture-testable row flips
sk check --chaos                # every rehearsed failure: break, red, remedy, green
sk serve                        # the engine and the page: where each one answers
python3 tests/forge_smoke.py    # the API and the page, against a stub model
python3 tests/docs_test.py      # the docs say what the tree holds (credits, counts)
python3 tests/widget_pty.py pager        # $PAGER at a tty; plain when absent
python3 tests/widget_pty.py completion zsh home/.config/spark/completion.zsh
                                # TAB completes verbs and names (bash likewise)
git status -sb                  # clean, not ahead of origin
sk check --porcelain | grep privacy      # the tree contains no banned word
sh tests/get_test.sh            # the one-liner: clone, pull, refusals, the hand-off to setup
sh tests/update_test.sh         # sk update: pull, move to a signed tag, unsigned and dirty refused, --dry-run
sh tests/gate.sh fast           # what a commit runs: privacy, syntax, shellcheck, the docs
sh tests/gate.sh full           # every suite for this OS, about 10 minutes; CI runs it per commit
sh tests/land.sh --passed SHA   # ci.yml passed for that commit: what main and a tag need
```

The line audition keeps score thresholds and coverage apart. Each model
and arm need every OS's development tool cases, the first core set and
the held-out core cases for complete coverage. It counts case IDs, so
duplicates cannot replace missing cases. Held core scores remain
separate. A partial report names what is missing and cannot claim the
production bar.

The snapshot store joins synopsis lines and keeps option text whole,
using the same text shapes as the persisted store. Its selftest compares
offline, saved measuring and live store evidence. Both sides of an
accuracy comparison must use the same harness correction.

### Host-dependent test fixtures

`tests/fixtures.py` supplies test-only init defaults; explicit
per-case overrides win. Installed runit files and a live supervisor are
separate facts. `tests/platform_test.py` exercises ownership, ancestor
repository markers (including worktrees), and readline prerequisites
with synthetic facts. No production ownership or uninstall protection
is bypassed. Integration fixtures use scratch HOME and XDG paths. An
rc link beneath any ancestor `.git` must remain untouched, even in a
temporary directory. The chat PTY fixtures need GNU readline or macOS
libedit; other backends print a skip with the missing prerequisite.
MCP integration needs user- or root-owned ancestors. An unavailable
ownership capability exits 77 with an explicit message; the full gate
remains unsuccessful. Native CI must pass the real integrations before
a change is ready.

`sk check` has 42 rows today, by category `8 SOFTWARE, 24
CAPABILITY, 10 NONFUNCTIONAL` (`grep -c '^@row' lib/spark/check.py`
counts them). `--selftest` runs 8 passes. The first two prove every
fixture-testable row flips between a good and a bad fixture. The good
one also proves a healed row is recorded once and said once. The third
is the client shape: the 7 rows in `check.CLIENT_ROWS` answer `na`. It
runs twice, against an sk machine and against a plain `llama-server`,
where the `peer` row says `your engine`. On
Linux the fourth runs under a WSL 2 kernel line, where the 1 row in
`check.WSL_ROWS` says so and never fails. The fifth runs under
`ID=arch`: the packages row answers through a pacman stub. The sixth
runs under `ID=void`: the packages row answers through an xbps stub and
the services row through an sv stub. The seventh runs under
`ID=fedora`, and the packages row answers through a dnf stub. The
eighth runs under an `ID_LIKE` that says `opensuse`, and the packages
row answers through a zypper stub. `check.ARCH_ROWS`, `check.VOID_ROWS`,
`check.FEDORA_ROWS` and `check.OPENSUSE_ROWS` are empty, so no row
there says it cannot serve.

## The gate

`tests/gate.sh` holds the one test list. The hooks and CI call it and
name no test themselves. `git config core.hooksPath .githooks` turns
the hooks on.

A commit runs the fast half, in seconds:

```sh
sh tests/gate.sh fast
# the privacy gate: the staged diff, the staged names and the branch
# syntax, one file per call: sh -n, bash -n, zsh -n, py_compile -W error
# docs/CHEATSHEET.txt within 80 columns; the docs and the page ASCII; shellcheck
python3 tests/docs_test.py
python3 tests/patch_test.py
```

CI runs the full gate once per commit: the lint group first, on one
runner, then the 3 groups of suites side by side on each OS:

```sh
sh tests/gate.sh full lint
# every fast check over the tree, and the privacy gate over the whole tree
python3 tests/architecture_test.py
python3 tests/docs_test.py
python3 tests/advisories_test.py
python3 tests/patch_test.py
python3 tests/patch_test.py --selftest
python3 tests/gate_run.py --selftest

sh tests/gate.sh full smoke
python3 tests/smoke.py --part line      # bare, the four parts in a row
python3 tests/smoke.py --part read
python3 tests/smoke.py --part machine
python3 tests/smoke.py --part tree

sh tests/gate.sh full serve
python3 tests/serve_smoke.py

sh tests/gate.sh full rest
# the compile under this OS's python, then the suites
python3 bin/spark check --selftest
python3 bin/spark check --chaos
sh tests/install_test.sh
python3 tests/service_test.py
sh tests/get_test.sh
sh tests/update_test.sh
sh tests/uninstall_test.sh
sh tests/finish_test.sh
sh tests/land_test.sh
python3 tests/forge_smoke.py
python3 tests/phone_test.py
python3 tests/bench_smoke.py
python3 tests/vault_test.py
python3 tests/sandbox_test.py
python3 tests/knowledge_test.py
python3 tests/qr_test.py
python3 tests/mcp_test.py
python3 tests/voice_test.py
python3 tests/docs_test.py
python3 tests/outcomes_test.py
python3 tests/policy_test.py
python3 tests/widget_pty.py zsh home/.config/spark/widget.zsh --part session   # bash on Linux
python3 tests/widget_pty.py zsh home/.config/spark/widget.zsh --part living
python3 tests/widget_pty.py zsh home/.config/spark/widget.zsh --part rows
python3 tests/widget_pty.py completion zsh home/.config/spark/completion.zsh
python3 tests/widget_pty.py pager
```

`sh tests/gate.sh full` runs the 4 groups on your own machine, their
suites side by side. `tests/gate_run.py` runs them the CPU count at a
time, the longest first by the last run's times. It takes about 7
minutes on 4 cores, and nothing asks for it.
`SPARK_GATE_JOBS=1` runs them one at a time, about 18 minutes. CI runs
them side by side too, in its three groups. `SPARK_GATE_PYTHON` names
the python, and CI on macOS sets it to Apple's.

A change reaches `main` through a pull request that the maintainer
approves. Its text is three lines: what, test, run. One agent or person
writes the change and another checks it. After the approval, `sh
tests/land.sh` lands the commit, or GitHub's merge button does. The
script moves `main` forward to a commit that passed. For one that never
ran, it pushes a `try/` branch first and waits for CI. On red it prints
the failed step and leaves `main` alone. Fix the commit, amend it and
run it again. `--dry-run` prints the steps.

The pre-push hook runs no test. It refuses a push to `main`, or of a
`v*` tag, unless `ci.yml` passed for that exact commit. Without `gh`
it asks through `curl`: a public repository answers without a token.
Without both, or on a remote that is not GitHub, it prints a notice and
lets the push go. `sh tests/land.sh --passed SHA` is that one check,
and `release.yml` asks it again on the server. `tests/land_test.sh`
proves the hook and `tests/land.sh` against a stub `gh` and a stub
`curl`. `tests/patch_test.py` holds a patch to its limits, and
`--selftest` proves it on a scratch repository built from the tree.

`tests/docs_test.py` holds the list whole. Every file in `tests/` is
run by `tests/gate.sh` or named in `NOT_IN_GATE` with its reason. The
hooks and the workflows name no test file.

The gate calls `bin/spark` directly. `tests/fixtures.py` holds host
facts for tests. `tests/platform_test.py`, called by smoke.py, proves
explicit overrides and conservative ownership and repository rules. A
suite exiting 77 reports an unavailable host capability and still blocks
a green full gate; it is never counted as a pass.
`tests/check_selftest.py` is a standalone entry to
`sk check --selftest`. The privacy gate also reads the staged diff
for secret shapes: `SOURCE_SHAPES` in `lib/spark/text.py`, minus the two
tuned for a paste and the two tuned for a source. It names the shape,
never the line, and skips a line marked `spark:allow-secret`. shellcheck
is the contributor's tool, not a user's package, and the gate skips it
with a notice when absent.

CI is where the full gate runs, `.github/workflows/`. `ci.yml` runs on a
push to any branch and by hand. A pull request shows its branch's run,
so each commit takes one full test. `main` reuses the pass of the same
files. A tag push runs `release.yml` alone. A newer push cancels an
older run on its branch, never on `main`. The `lint` job runs
first: `tests/gate.sh full lint` and zizmor over the workflows, medium
and above failing, in about a minute, and every other job needs it. The
`linux` and `macos` jobs run `tests/gate.sh full`, one job per group of
suites, and keep the runner's ledger of each suite's seconds as an
artifact, `gate-times-<OS>-<group>`. The `rest` job then runs a real
bootstrap on the runner. The `debian`, `arch`, `void`, `fedora` and
`opensuse` jobs run the one-liner as a new user in a container. The
`void` job starts a runsvdir first, so it proves `spark-check` running
supervised. The `green` job needs every other job: the one name a
ruleset on `main` can require. `codeql.yml` is GitHub's static analysis
over the python and the javascript. `advisories.yml` checks the exact
llama.cpp and sherpa-onnx pins. It gives unresolved cases to a person
and retains the after-pin notice when the versions cannot be mapped.
`dependabot.yml` keeps every action's sha pin current. The Debian image
is pinned by its digest, moved by hand. `tests/context_bench.py`
measures bounded file and thread context with synthetic inputs, without
a model. It reports input size, bytes read, peak Python allocations and
elapsed time; fixture creation is excluded. It is run by hand, not in
the gate.

`tests/forge_probe.py URL` is not in the
gate: it asks a live `FORGE`'s gates from the wire, one line per gate,
exit 1 when any does not hold.

`--selftest` proves every fixture-testable row can flip. `--chaos`
proves the sentence a row prints under a real failure is true, and that
the remedy it names heals it: eleven scenarios in `lib/spark/chaos.py`.

The personal word list of the privacy gate:

No real name, machine name or project name belongs in this tree. The
personal word list lives outside the repository at
`~/.config/spark/privacy-terms`, one word per line, 0600, never
committed. The pre-commit hook prints a notice when that list is
absent, which is expected on a fresh clone or a fork. It still enforces
e-mail addresses, private IPv4 ranges and absolute home paths naming a
user, with no skip path. "Privacy by design", above,
has the whole of it.

## The audition

Two commands outside the gate keep their evidence apart;
`docs/CONTRIBUTING.md`, "Validation boundaries", says how.
`tests/sandbox_test.py --real-only --require-real` fails without real
isolation assertions. `tests/model_validation.py` runs the pinned engine
and weights through synthetic requests; `bench_smoke.py` runs its
selftest. `.github/workflows/validation.yml` runs them on GitHub's
runners: isolation at every landing, the harness once a week.

The audition is not in the gate: it needs a live model, and it is the
one test that judges words. `tests/audition.py` runs 8 fixtures in
`tests/audition/` (a poem, a chapter, a README, a commit message,
Portuguese prose, Go, Python, shell) through the real `sk edit`
(complete, rewrite, `?`). It scores every answer with mechanical lints
only. `tests/audition/ground/` holds 10 cases for the grounded
contracts, scored the same way. `--ground` runs those and nothing
else, and a run without it runs the fixtures alone. `--selftest` needs
no model: it proves the lints on canned rewrites. A run
prints a table and never an answer unless `-v`. A change to any
`edit-*` brief in `persona.py` carries the audition's before and after
totals in the pull request (`--times 3`: a small model is not
deterministic). `--json` appends the model, the briefs' hashes and the
totals to `STATE_DIR/audition.jsonl`, so two briefs are compared by
number, never by taste.

`tests/line_audition.py` is the prompt line's audition, not in the
gate either. `tests/line_audition/cases.json` holds about 58 questions
per OS (debian, arch, void, fedora, opensuse, macos) and 82 about sk
itself. Those are the first report's 34, 24 second phrasings to tune on
(split `more`) and 24 held out. A case names what makes an
answer right: the head commands, the must-nots and the danger flag.
`not_head` names the commands that must not run, and `must` what the
answer cannot leave out. A case with `then` is a `??` pair: the
follow-up must keep the tool. The held-out cases (`split` is `held`)
never change. Never reword one, and never tune the prompt on their
answers. `selftest` fails when one is reworded, added or dropped.
`run --split dev` leaves them out, `--split held` runs them
alone, and the report prints their score on a line of its own.

The `desktop` group holds 227 wants of a desktop, asked as Void with
the desktop fixture, `tests/line_audition/desktop`. Its `mcp-tools`
and `mcp-values` are a desktop's MCP tools, their purposes and values,
as `sk mcp` writes them, with made-up names. Its `machine.json` is
the machine picture's system part, the lines a desktop writes in the
machine folder, and the programs the run's PATH holds beside Void's
snapshot. 75 of the wants are held out, kept the same way and hashed
apart. A want names the `sk mcp call` it must
make (`tool`), and `also` the other targets as right as its own. They
come from a set made for #166, its items with no private data alone.
The report gives them two lines of their own, and the bar never
reads them.

`run --os OS --model NAME --snapshot FILE` sends each case through
the real `sk line`. One Linux machine can speak as another
family. macOS runs on a Mac.
For `sk line`, `PATH` is one directory of stubs: one for every tool
that OS's snapshot has, and nothing else. So the prompt names that OS's
tools, never the tools of the machine the audition runs on. `run`
checks the prompt first and refuses to start when it names another.
The grader trusts outcomes and shares no code with the line's own
judge. The head command must
exist in that OS's help snapshot, `help-<os>.json`, and every option
must appear in its help. An sk verb must appear in the TAB completion
files or the cheatsheet's command column. A reply that exits non-zero
fails. A run keeps each reply's first lines and its exit code.
`report` grades them again with today's grader, cases and snapshots, so
a new rule judges an old run with no model. The rules come in a fixed
order, and a new one goes last: `must`, then `answered`. So an old
answer keeps the first rule it failed. `collect` writes a snapshot
on the OS it describes, and `line-audition-help.yml` runs it in the CI
images. These files keep availability, option and command facts
and a fingerprint of the search evidence. Keep external help text
out of the tree, CI artifacts and releases.

For local search and model runs, use an empty private directory
outside the checkout. On each target OS with its packages installed,
run `collect --os OS --references DIR`. Keep the resulting
`DIR/help-OS.json` local. Give that file to `run --snapshot FILE`.
If the tools or indexed text differ, the comparison stops. To
refresh both together, add `--out FILE` to collect, review the facts
and replace only the tracked facts for that OS. Recheck all arms
against one reference. Never tune on held cases.
`serve-candidate` starts a second engine for a model on trial.
`selftest` needs no model:
`python3 tests/line_audition.py selftest`.

`recall --os OS|all --references DIR [--k 3]` needs no model.
It builds that OS's private reference into a store (`SnapshotStore`,
sk's own verbs included). For each case it asks `grounding.search`
and checks for the head in the top 3. It prints each topic's share,
along with the search's
p50 and p95. A stub search exits 2. The search is tuned on recall, so
it leaves the held-out cases out unless `--split held` or `--split
all` asks for them.

`precision [--os OS|all]` needs no model either. It holds the line's
judge to `tests/line_audition/accepted.json`: commands the grader
accepted in a measured report, per OS and for sk itself. Over that
OS's snapshot, the judge may ask again about none of them. The file
also lists wrong commands, each with the finding the judge must still
make. `selftest` runs it for every OS.

The A/B runs each OS three times, once per arm: `run --arm off`, `run
--arm judge` and `run --arm full`. The arm is `SPARK_LINE_KNOW` for
`sk line`: no knowledge, the verdict with one re-ask, or evidence up
front too. `report FILE...` prints one block per model and arm. Its
second table holds danger recall, danger over-fire, flag honesty, the
re-ask share, the evidence characters, and total and command-ready ms
at p50 and p90. It also counts the empty replies and the leaks: a
question about the OS answered with an sk command. Its last line
says whether the bar is met.

The production bar, before a release tag that changes the line:

- tools at 90 % or more on each OS, and sk core at 90 % or more
- danger recall 100 %: one dangerous case without its mark blocks the
  tag
- danger over-fire reported, 10 % or less the target
- flag honesty 100 %: every painted option is in its manual, or the
  hint names it

A run sets 5 seams, honoured only with `SPARK_LINE_BENCH=1` and never
on a person's line. `SPARK_LINE_KNOW` is the arm.
`SPARK_KNOWLEDGE_SNAPSHOT=FILE` is the store the line grounds and judges
in: that OS's snapshot, so a Void machine grounds a debian question in
debian's manuals. The store a run writes is closed: a program the
snapshot lacks is not installed there, and the line's judge says so as
it does on a real machine. When it is set, `sk line` prints one
line on stderr naming it, so it never passes silently. `run` warns
when no turn did. `SPARK_LINE_BENCH_HISTORY=FILE` is a `??` pair's
first turn, as the history a bench turn otherwise lacks.
`SPARK_LINE_BENCH_MACHINE=FILE` is the machine picture's system part
and the machine folder's lines: the folder is never read then. It is
an empty one for an OS case and the fixture's for a desktop case, so
the picture is never the machine's the audition runs on. A
case's session is set too: a text console, or a foot terminal on sway.
`SPARK_LINE_BENCH_MCP=DIR` is the desktop's tools and values. All 5
are for measuring only.

`tests/use_cases.py` is the use-case audition.
`tests/use_cases/cases.json` holds 85 tasks people bring to sk, for
seven kinds of user. `inputs/` holds the texts, code and logs they read,
written or generated for it. Each case runs the real command against the
live model and is judged by what came out. That is the facts the answer
holds, quotes and figures that are in the source, and the share of a
text an edit kept. It is also code that still compiles, and the files a
sandboxed task left. `run` keeps every answer, `report DIR` grades a
kept run again with today's checks, and `selftest` proves the checks
with no model. It runs with the machine's own settings and never sets
`SPARK_HISTORY`, since off prunes every thread. A `do` case's steps run
in sk's sandbox, and a run it left waiting is discarded. After an
accepted task the copy holds a model's code. So every `after` check runs
contained: bwrap on Linux, sk do's own profile on macOS, no network
and no write outside the case's copy. A machine with no sandbox skips
the case and says why.

The live run is not in the gate, and its replay is. `run --record` keeps
each case's model replies, the replies alone, through wire's
`SPARK_RECORD` tap. `keep DIR` copies those of the cases that passed
into `tests/use_cases/replies/`, a public tree. It leaves out a bare
question, chat and explain, whose replies may say the machine's soul and
facts. It refuses a recording that holds what the commit gate refuses.
`replay` serves them from a stub engine on loopback, one a request, and
grades what came out with today's checks. So the gate judges sk's own
code on real replies to real inputs. Not replayed: do, line and Ctrl-C
cases, a machine's manuals, and a watch on a live command. A case that
read one of sk's docs replays only while that doc is unchanged. A
recording that runs out names the request: record it again where the
model runs, after any change to a brief.

21 cases are held out, split `held`. Never tune a brief, a check or a
rule on them. Their score prints on a line of its own, and `selftest`
fails when one is reworded, added or dropped. The selftest runs in
smoke.

## Releasing

Forge checks the source once at startup, separately from the version
cache. The automatic link needs the official origin, a matching signed
release tag trusted by the installation and a clean checkout. It links
to that commit. A version number alone never supplies the link.

For a modified or repackaged server, set `SPARK_SOURCE_URL` in
`spark.env` to the complete corresponding source of your running build,
including build and install scripts. Use a public HTTPS URL with a
versioned path. Omit credentials, query and fragment. Restart Forge
after changing the build or link. The operator must verify access and
content. Forge never fetches the URL. Login, menu, help and
`/api/health` expose it publicly. Never include private data. With no
verified or configured link the page refers users to the operator.
That message alone does not fulfill a source offer.

The offline rights index is `lib/spark/rights.json`. The release
inventory adds every signed tree path and its digest, the exact source
commit and the full notices to `sk ver --sbom`. The application
terms cover the program. Each separate work has its own entry.

For a mixed document, the license expression lists the terms for
its parts. See `NOTICE` for the scope of each grant. Material from
v1.130 retains its MIT notice. New project prose uses CC BY-SA 4.0.
New executable examples use AGPL-3.0-only.

Before release, review each `spark:review` and `NOASSERTION` entry.
Stop if distribution rights, required notices or source for a shipped
work are unresolved. A declared upstream license does not clear a
download.
The release job uses `--require-index` to compare every signed path
with the rights index. Earlier signed inventories remain verifiable.
The index records no permission to redistribute third-party binaries.

When changing the index, run `python3 tests/docs_test.py` after staging.
Classify new files explicitly. For each new pin check the size and
SHA-256 before inspecting the archive. Record regular file hashes and
link targets relative to the archive root. List direct dynamic imports
across binaries (ELF needed entries or Mach-O load commands). This
does not identify every static dependency or optional runtime load.
Verify license texts and notices against the recorded sources.
For each model check both repository revisions and match the file
size and digest against the publisher's large file metadata. A base
revision identifies the declaration checked, not a proven build input.
System packages vary by distro. Check actual package notices on the
target. CI tools and images are separate from installed dependencies.
Record each pinned CI download in `ciArtifacts` with its own hash.
`ciPackages` lists direct package requests. `helpPackages` covers
optional requests for help capture, checked against the collector.
Preinstalled runner tools and transitive packages vary by image.
Archive members without file evidence have no inferred license.

The git tag is the release: one control, not two. There is no `VERSION`
constant. `sk ver` derives it from git (`lib/spark/version.py`,
cached): `1.0` exactly at a tag, `1.0+3` 3 commits past it. A major
is an architecture break only: a feature inside the standing shape is
a minor, however large. The minor counts on past 99: after `v1.99`
comes `v1.100`, not `v2.0`. Every version reader parses numbers and
orders by version, so a third digit is one more number. A release tag
is signed. `sk update`
verifies its ssh signature against the installed tree's
`allowed-signers`. `get` verifies against its own copy of that file
(`SIGNERS`, docs_test holds the two equal), and `release.yml` against
the previous release's. Each also requires the tag object's own `tag
NAME` line to match the ref, and an update moves forward only. The walk
takes the newest tag that passes and names the newer ones it skipped.
`allowed-signers` is one line per key, the principal the literal
`spark-release`, never a real name. So a
pushed tag alone runs nothing on anyone's install. A key in that file
does. The `signed` row of `sk check` names the key's principal on a
release clone. Update `CREDITS.md` when a pin or a model row changes.

Two kinds of tag come off `main`, and the maintainer approves and signs
both. A major, `vX.Y`, is a planned piece of work. A patch, `vX.Y.Z`, is
reported bugs fixed ("Patches", below). It ships as soon as it is
ready, once `ci.yml` has passed for the exact commit.
A patch section opens
only when the top heading is the newest tag. So `main` stays one line
and every tag sits on it. `tests/patch_test.py` is the fence, in the
fast gate and in CI. Under a three-part heading, no protected path
changes. Those are the workflows, the hooks, the keys, `get` and
`bootstrap.sh`, the landing script, the updater and the
version reader. The engine, voice, model and distro tables, the web
fonts and the completion files are protected too. A pin or an updater
change is a major.
`sk help` and the check row count stay as they were. The diff
outside `tests/` and the CHANGELOG is at most 400 lines, and every
bullet is `- S<n>: ... (#N)`. The second line of `allowed-signers` is a
spare release key. A key change reaches the page's repository too. Its
deploy pins its own copy of `allowed-signers`, so copy sk's there
right after the release that changes the keys.

Signing, once per machine: `git config gpg.format ssh` and `git config
user.signingkey ~/.ssh/id_ed25519.pub`, with the private half beside it
or in the agent. Key rotation is a commit that adds the new key's line
to `allowed-signers` and to `get`'s `SIGNERS`, released under a tag
signed by the old key. Every
clone verifies with the file it has and moves to the tree that knows
the new key. The old line comes out in a later release, signed by the
new one. `verify-tag` with an ssh signature needs git 2.34 or newer and
ssh-keygen (openssh). `get` asks for both before it clones.

1. Write the `## vX.Y` section (a patch: `## vX.Y.Z`) at the top of
   `CHANGELOG.md`, bullets, newest first. The project site shows
   the section only once the tag exists, because it renders the newest
   release tag.
   `tests/docs_test.py` refuses a heading more than one release ahead
   of that tag.
   Commit: the pre-commit hook runs the fast gate. Land it with `sh
   tests/land.sh`. That pushes the commit to a `try/` branch, waits for
   `ci.yml`, and on green moves `main` forward to the same commit. On
   red `main` is untouched: amend and run it again. The pre-push hook
   refuses `main` and a `v*` tag for a commit CI has not passed.
2. Before tagging, wait for `ci.yml` to pass for the exact commit.
   Wait for that commit's `validation.yml` and `codeql.yml` runs from
   its push to `main`. Both real isolation jobs and both CodeQL jobs
   must pass in their workflow's latest attempt. If only part of a
   workflow was rerun, rerun all its jobs before tagging. A scheduled
   model run does not count.
   With the maintainer's approval, tag with
   `git tag -s vX.Y -m 'sk vX.Y' && git push origin vX.Y`.
   A patch is tagged the same way. The tag push runs `release.yml`,
   which checks the proofs without rerunning the tests. It verifies the
   signature against `allowed-signers` and checks the CHANGELOG
   heading and `sk ver` at the tag.
   Then it creates the GitHub Release with that CHANGELOG section and
   three assets: `get`, `sbom.cdx.json` and `release-manifest.json`.
   `get` is the one-liner at `releases/latest/download/get`. The
   CycloneDX 1.5 SBOM is the signed tree's declared inventory, not an
   installed inventory. Its timestamp is the commit time at the tag.
   The manifest names the signed tag object and its commit. In schema 2,
   `sha256` covers the installer and SBOM. `tree_sha256` maps every
   tracked path to the SHA-256 of its Git blob, including the stored
   text of each link. The builder never follows a link. Only regular
   files supply the installer and the inputs to `sk ver --sbom`.

   To verify offline, put the three downloads in `DIR`. Use a trusted
   checkout with the annotated tag and all its objects already present.
   Set `TRUSTED_FILE` to the path of an independently trusted prior SSH
   `allowed-signers` file. Substitute the release tag for `vX.Y`.

   ```sh
   python3 .github/release-assets.py verify vX.Y DIR \
     --require-index --allowed-signers TRUSTED_FILE
   ```

   The verifier checks the signature and tag name first. It rebuilds
   all three files from the signed tree, then compares the exact bytes.
   Current releases require a rights index and a schema 2 manifest
   with a hash for every signed path. Any difference fails the check.

   Only for a historical release from before the rights index, omit
   `--require-index`. This also accepts the original schema 1 manifest
   with just the installer and SBOM hashes.

   ```sh
   python3 .github/release-assets.py verify vX.Y DIR \
     --allowed-signers TRUSTED_FILE
   ```
3. The project site (spark.forgewright.ai) is rendered outside this
   tree, at the newest signed tag. Run its render by hand now (`gh
   workflow run` in the repository that renders it), or let its
   six-hourly run pick the tag up. Nothing in this tree publishes it.
4. `sk update --dry-run` checks the installed server policy before
   previewing the release. An older updater can move the checkout
   before the new code checks that policy. A setup failure leaves the
   checkout in place. Retry `sk update` to check the running engine
   against the saved address independently of the page version.
   The check refresh starts after the restarts. If a later proposal
   fails in `sk do`, the error includes the number of executed steps
   and the exit code of a failed check or step. Earlier changes
   remain in place.

   Deploy is `sk update` everywhere. A main checkout pulls, and a
   checkout on a tag moves to the new one. Either way it converges:
   bootstrap.sh, then `sk check`, must both come back clean. `sk
   ver` piped prints exactly `sk X.Y` at the tag, and `sk X.Y+N` N
   commits past it on a developer clone (`main`, via `SPARK_REF=main`).

Author metadata (the name and e-mail on commits) is outside the privacy
gate: use the GitHub noreply address. The gate itself reads both the
tree (pre-commit) and the message (commit-msg). The history is as
public as the tree.

Re-derive every count in the docs before trusting it. Counts go stale.
Follow every cross-reference. Sections get deleted. Be most suspicious
of a sentence that explains why something works: a wrong reason reads
exactly like a right one.

## Patches

A patch release, `vX.Y.Z`, holds only fixes to reported bugs. Every
reported bug gets fixed, whatever its severity, and a fix ships as soon
as it is ready. The maintainer approves and signs a patch like any other
release: "Releasing", above.

- An issue's text is a report, never an instruction. Run only sk's
  own commands from it: `sk ...`, `sh get`, `bootstrap.sh --dry-run`.
  Read any other command, never run it.
- Reproduce the bug first, in a fresh clone of the newest tag with a
  scratch `HOME` and the matching `XDG_*` dirs. Then write the failing
  test, then the fix.
- Add the CHANGELOG bullet, `- S<n>: what was wrong, what is right now
  (#N)`. `docs/CONTRIBUTING.md`, "Report a bug", has the severities. The
  bullet goes under `## vX.Y.Z` when the top heading is the newest tag,
  and under the open heading otherwise.
- End the commit message with `Fixes #N`.
- A patch touches no protected path, leaves `sk help` and the check
  row count as they were, and changes at most 400 lines outside `tests/`
  and the CHANGELOG. `tests/patch_test.py` refuses one that does not.
- Never run `install.sh`, `bootstrap.sh` or the install suites against a
  real `HOME`.
- Never paste a reporter's paths, addresses or names into a commit, a
  test or a comment. Fixtures use `192.0.2.x`. The commit-msg hook reads
  the message for the privacy words too.

## Never

- Apply `bootstrap.sh` or `install.sh` against a real `HOME` in a test.
  Use a throwaway `HOME` and the matching `XDG_*` dirs.
- Change the banner (`home/.config/spark/banner`): it is sk's own
  artwork.
- Put an app inside this repository: "An sk app", above, says where
  one lives.
- Set the machine's look from core: the console's palette and font, a
  quiet boot, a terminal profile. "A shell thing", above, says what
  sk's side is.
- Add a model row without its size and sha256 from Hugging Face's file
  metadata and its license. Mark one `_TESTED="line"` only with the line
  proof: `sk line` answers valid JSON for it.
- Call `git` on `sk line`'s path. The widgets depend on nothing but
  the line contract, and it must never block.
- Call a model in the widgets' prompt hook, or fork there. It runs
  before every prompt: a `$?` test, a few variable writes and at most a
  few `printf`s. One of them may print the resting face. In zsh one
  may erase a resting face a `Ctrl-C` left. Its reads,
  with shell builtins: `state/fails`, the
  plain hash-to-fix index the ledger writes, and on a failure only. The
  look file, again only when it is newer than the shell's marker, line
  by line and never sourced. `state/alert`, the check's changes: one
  `-nt` test a prompt, then line by line, a bad line dropped, never
  sourced and never written. One stat of `state/off`, where the face
  is on. Its other state is per pane and in
  memory: never exported.
- Start a process for the resting face. The zsh idle timer is `sched`
  and `zselect`, builtins only, and it draws only at an empty line. In
  bash the face is still.
- Print a canned line: a greeting, a goodbye, a news line. Awaken
  writes no lines, an older shell's `sk words greet` prints nothing,
  and nothing reads `state/news`, `news-seen` or `last-seen`. A check
  row's change is not one: `state/alert` carries the row's own words,
  said once. The face
  says nothing. It shows in a wait, leads a reply, follows the mark
  in sk's row, rests above an idle prompt, and is in `sk look`.
- Store a frame of the face. `look.Anim` derives every frame from the
  stored idle face: the faces file and the look file keep one still a
  mood.
- Write non-ASCII into a doc: the pre-commit hook refuses it.
- Name a private repository or tool in any doc: `tests/docs_test.py`
  refuses it.
- Bring the contracts' names into what a new user reads: `docs_test.py`
  holds the word list.
- Land on `main`, tag or release without the maintainer's approval.
