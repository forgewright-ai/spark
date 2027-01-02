# Installing sk

Start with the signed installer on a computer you already use. It does
not reinstall the OS or erase a disk. Section 2 has the steps. Section
1 is optional OS provisioning for a bare machine; its disk choices can
erase existing data. The rest is for later.

## Before you start

- Supported: Debian/Ubuntu, Arch, Void (glibc, not musl), Fedora and
  openSUSE Tumbleweed Linux, macOS, or Windows with WSL 2 and Ubuntu.
  Atomic Linux variants such as Fedora Silverblue and openSUSE Aeon
  are not supported. Use x86-64 or ARM64 for the supplied engine.
- Use zsh or bash 4 or newer for the prompt line. macOS's system bash
  is 3.2, so use zsh there. Have `git`, `curl`, Python 3.9 or newer
  and `ssh-keygen`, and `sudo` unless the machine is a client of
  another machine's model. Setup asks for `sudo` only when a step
  needs root, and names the step.
  Section 2 checks these before installation.
- A CPU can run a model without a GPU. Listed model files range from
  1.3 to 17.4 GB and need a 3 to 21 GB model memory budget. The
  budget defaults to 60 percent of RAM plus GPU memory; it is not a
  whole-computer RAM minimum. For example, the 1.3 GB file needs a
  3 GB model budget. Section 4 lists the choices.
- Leave more free disk space than the model file for the engine and
  setup. sk downloads its code and engine from GitHub and model
  weights from Hugging Face. Setup time depends on your connection,
  disk and CPU; it is not a fixed ten minutes.

sk runs a model here by default, with no telemetry. If you
configure a model server elsewhere, it receives the text you send;
README.md says what each command sends, under What leaves this
machine. Setup starts the model engine, the page and a health check.
The page is local only unless you configure HTTPS for other devices.
Conversations are kept
locally for 30 days by default.
`SPARK_HISTORY=off` stops regular recording.
Section 5 covers sharing. Section 8, the threat model, covers access
and storage.

## Install on an existing computer

Use the signed-release installer in a terminal on the supported
computer you already use:

```sh
curl -fsSL https://github.com/forgewright-ai/sk/releases/latest/download/get | sh
```

It checks the prerequisites and asks before setup changes anything.
Section 2 has prerequisite fixes, a way to read the script first, and
the first check.

## 1. A machine from zero

Optional: only follow this section if you intend to install an OS on a
bare machine. Writing an installer USB stick or choosing a target disk
can erase data. On a computer you already use, skip to section 2.

Debian:

1. Get the Debian 13 network installer from debian.org: `amd64` for a
   PC, `arm64` for an ARM board. Write it to a USB stick and boot it.
2. Leave the root password empty. That puts your user in the `sudo`
   group. Keep the SSH server and the standard system utilities.
3. Log in and run:

   ```sh
   sudo apt-get update && sudo apt-get install -y git curl python3 openssh-client
   ```

Arch:

1. Get the ISO from archlinux.org, write it to a USB stick and boot it.
2. Run `archinstall` and choose:
   - the minimal profile
   - a user marked superuser, for `sudo`
   - `systemd-boot` or GRUB
   - `git curl python openssh` as additional packages
   - copy the ISO's network configuration, to keep the Wi-Fi you
     joined with `iwctl`
   - one HTTPS mirror as a custom server, such as
     `https://geo.mirror.pkgbuild.com/$repo/os/$arch`
3. Reboot, log in and run `sudo pacman -Syu` once.

A plain HTTP mirror can fail with `invalid or corrupted database (PGP
signature)` when the router inspects traffic. Use HTTPS.

Void:

1. Get the live ISO from voidlinux.org: glibc, `x86_64`. sk does not
   run on the musl flavour. Write it to a USB stick and boot it.
2. Log in as `root`, password `voidlinux`, and run `void-installer`.
   Choose a user in the `wheel` group, GRUB and a network.
3. Reboot, log in and run:

   ```sh
   sudo xbps-install -Su
   sudo xbps-install -Sy git curl python3
   ```

Fedora:

1. Get the Fedora Everything network installer from fedoraproject.org,
   `x86_64`. It is the only image with a minimal system. Write it to a
   USB stick and boot it.
2. On a machine with Wi-Fi only, use the graphical installer. The text
   installer cannot join a WPA network.
3. Leave Installation Source on the closest mirror: the image holds no
   packages. `Failed to download metadata` means the network is not up
   yet.
4. In Software Selection choose `Fedora Custom Operating System`. The
   text installer calls it `Minimal Install`.
5. In Installation Destination pick the disk, then Automatic and Done.
   Then choose Reclaim space, Delete all and Reclaim.
6. Make your user an administrator, for `sudo`.
7. Reboot, log in and run:

   ```sh
   sudo dnf install -y git openssh-clients python3 curl
   ```

Warning: a minimal Fedora installed over Wi-Fi boots with no Wi-Fi. It
lacks the drivers, in `kernel-modules`, and `NetworkManager-wifi` and
`wpa_supplicant`. Add them in Software Selection if you can. Otherwise
plug in a cable for the first boot, then run:

```sh
sudo dnf install -y NetworkManager-wifi wpa_supplicant kernel-modules
sudo reboot
```

A wired machine needs none of this.

openSUSE:

1. Get the openSUSE Tumbleweed network installer from
   get.opensuse.org. Write it to a USB stick and boot it.
2. Choose a minimal or server system role, and a user who can use
   `sudo`.
3. Reboot, log in and run:

   ```sh
   sudo zypper install -y git openssh-clients python3 curl
   ```

These openSUSE steps were not run on a real machine.

macOS: run `xcode-select --install`. It brings `git`, `curl` and
`python3`.

Windows: in PowerShell, run `wsl --install -d Ubuntu-24.04` and reboot
when asked. Open Ubuntu and run Debian's step 3.

## 2. Install sk

1. Check what sk needs: `git`, `curl`, `python3` 3.9 or newer,
   `ssh-keygen`, and `sudo` unless the machine is a client of another
   machine's model.

   ```sh
   for c in sudo git curl python3 ssh-keygen; do
       command -v "$c" >/dev/null || echo "missing: $c"
   done
   python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' \
       || echo "python3 is older than 3.9"
   ```

   No output means you are ready. Otherwise install what is missing:

   - Debian 13 / Ubuntu 24.04 or newer: `sudo apt-get install -y git
     curl python3 openssh-client`. With no `sudo` at all, run `su -c
     'apt-get install -y sudo && usermod -aG sudo YOURNAME'`, then log
     in again.
   - Arch Linux: `sudo pacman -S --needed git curl python openssh`. If
     a package is not found, run `sudo pacman -Syu` first.
   - Void Linux: `sudo xbps-install -Sy git curl python3`. If xbps
     refuses, run `sudo xbps-install -Su` first.
   - Fedora: `sudo dnf install -y git openssh-clients python3 curl`.
   - openSUSE Tumbleweed:
     `sudo zypper install -y git openssh-clients python3 curl`.
   - macOS: `xcode-select --install`.

   Your login shell must be zsh, or bash 4 or newer. macOS's bash is
   3.2, so use zsh there.

2. Run:

   ```sh
   curl -fsSL https://github.com/forgewright-ai/sk/releases/latest/download/get | sh
   ```

   In a script, with no question asked:

   ```sh
   curl -fsSL https://github.com/forgewright-ai/sk/releases/latest/download/get | sh -s -- --yes
   ```

   To read the script first:

   ```sh
   curl -fsSLO https://github.com/forgewright-ai/sk/releases/latest/download/get
   sh get
   ```

   Developer-only alternative: the following clone follows `main`,
   without signed-release verification. Use the signed installer above
   for a normal installation.

   ```sh
   git clone https://github.com/forgewright-ai/sk.git ~/.spark
   ~/.spark/bin/spark setup
   ```

3. When it finishes, open a new terminal, then:

   ```sh
   sk check
   ```

   `sk check` lists what needs you. A healthy check prints the
   totals line alone. It exits 0 when nothing fails.
   Use `sk check --all` to see every row.

`get` checks the tools above, clones sk to `~/.spark`, moves to the
newest signed release and runs `sk setup`. It never runs `sudo`.
For a fresh release install, Git requests file contents only for the
selected version. Reading older files later may need a connection.
A mirror without Git filtering can send full history. Existing clones
keep their history.

Setup shows the program's terms, and the owner, size and license of the
model before it downloads anything. A model can be wrong. Read a command
before you run it. `sk ver --credits` shows the terms again.

At a terminal, setup has these screens:

1. The language: English, Portuguese (Brazil) or Spanish.
2. What to install. The arrows move, the space bar changes a row and
   Enter installs. Choose the model, the shell keys, reading aloud for
   low vision, the machine's name and your name. `q` leaves, and nothing
   changes. The first model shown is your own server or this machine's
   shared model when one answers, else the one `auto` picks here.
   Reading aloud starts off, and its row needs a sound player.
3. The steps, each with its progress. On Linux, a package or a system
   service may need `sudo`: it asks once, before the first step. Each
   download is checked by sha256. Setup adds a line to your rc file and
   starts the services. On Void it writes one root service. Then it asks
   the model a test question and checks the machine.
4. What is left for you, what to type first, and the licenses.

Everything setup did is in `~/.local/state/spark/setup.log`.

In a pipe or a script, setup asks nothing and prints one row a step.
These options work there and at a terminal, after `sh -s --` too:

- `--yes` takes the defaults. It never waits for a password in a script.
- `--lang en|pt|es` names the language of the screens.
- `--model NAME` names the model, or `none`.
- `--with` and `--without` take `keys` and `read-aloud`.
- `--name` and `--user` name the machine and you.
- `--quiet` says only what goes wrong.
- `--plain` prints plain lines at a terminal, with no drawn screens.
- `--no-demo` leaves out the test question and the last screen.

If something fails, setup shows the end of its log and exits 1. A wrong
option exits 2, and Ctrl+C exits 130.

A terminal narrower than 56 columns, or one that cannot draw, gets plain
questions in four steps. The screens and a script's rows never print
your account's token. Use `sk user token --new` to sign in from
another device.

You can run `sk setup` again at any time. `sk setup -h` lists its
options.

If a download is interrupted or fails its sha256 check, run the signed
installer command again. It retries the download and checks the full
file before keeping it; it does not resume a partial file. Check free
disk space if it fails again. You do not need to wipe the installation.

The rc line goes at the end of `~/.bashrc` or `~/.zshrc`. It loads the
prompt line and `TAB` completion. If setup prints a `todo rc` row, run
`chsh -s /bin/zsh`, then `sk setup` again. A bare zsh needs `autoload
-Uz compinit && compinit` in `~/.zshrc` for completion.

The rc line is always added. Setup asks only about the keys. It lists
the keys sk can add to your shell and what each one replaces there.
Answer `n` and sk binds none of them. `? words`, `TAB` completion
and the row above your prompt work the same.

`spark` and `fsk` are the same command as `sk`: `spark ver` is `sk ver`.
Setup and `sk update` link both. Where another program already has a
name, such as skim's `sk`, it stays and setup says so.

A shell that is not interactive does not load the rc line. In a script,
a cron job or `ssh HOST 'sk ...'`, call `~/.local/bin/spark` in full.

## 3. Use it

Every command has `-h`. `docs/CHEATSHEET.txt` lists every command on
one page. `README.md` has things to try in your first hour.

The prompt line:

- Type `? words` or `words?` and press `Enter`. A command lands in your
  line, with a hint above it. Press `Enter` again to run it.
- A command that deletes is marked `!`.
- Commands keep their spaces. A command too long for one line is
  refused.
  In Zsh, you can edit it while its hint is still on the way.
- A paste waits for its closing marker, even across a pause. Nothing
  runs until your own Enter. `Ctrl-C` cancels it.
- After a missing command, `Esc s` offers its install line once.
  Discarding it leaves your next question independent.
- `?? words` follows up on the last answer. When it reads that command,
  a quoted `|` or `;` stays part of its argument.
- `sk off` turns the prompt line off. `sk on` turns it back on.
- `cmd 2>&1 | explain` says what went wrong, and the fix. With nothing
  piped in, `sk explain words` answers the words, as `sk words`
  does.
- `sk <words>` answers in the terminal. `sk @FILE words` asks
  about a file.

The keys sk adds to your shell, each with a name:

| name | key | what it does |
|---|---|---|
| `ask` | `Esc s` | asks about the current line; after a failure, press it on an empty line for the reason, then again for the fix |
| `recall` | `Esc r` | finds a past command from your words; press it again for the next match |
| `height` | `Esc k` | moves sk's row for a two-line prompt; `sk height N` sets it from 1 to 5 |
| `listen` | `Esc v` | listens, with the voice on |
| `stop` | `Esc x` | stops the speaking, with the voice on |

After `Esc`, your shell waits up to 1 second for the next key. `Enter`,
`Ctrl-U`, `Ctrl-L` and paste stay as they are.

- `sk keys` lists each key and what it replaced in your shell.
- `sk keys ask Esc a` moves a key. `Alt-a` is the same key, and
  `Ctrl-g` works too.
- `sk keys ask none` leaves that key to your shell.
- `sk keys reset` brings back the keys in the table.
- `sk keys off` binds none of the 5 keys. Your shell keeps its own
  keys there, and its own wait after `Esc`.
- With the keys off, the rest works as before: `? words`, `TAB`
  completion and the row above your prompt. The rc line stays.
- `sk keys on` binds them again.
- With the keys off, a key you move is kept for when they are on.
- `SPARK_OFF=1` in the environment starts one shell without the prompt
  line.

A change shows in the next shell you open. Your choice of keys is kept
in `~/.config/spark/keys.env`, and `KEYS=off` there turns them off.

For help with another device, name it in your question. If a detail
matters, the model may ask for it.

`sk chat` talks with the model. It goes on with your newest thread.
`Esc` on an empty line, `/q` or `Ctrl-D` ends it. `Ctrl-C` cancels a
reply. If a reply times out after words arrive, history keeps those
words as an incomplete answer. The next message continues that thread.
The commands:

| command | what it does |
|---|---|
| `/help` | lists the commands |
| `/new` | starts a fresh thread |
| `/resume [N]` | an older thread: bare lists the newest 5 |
| `/clear` | clears the screen |
| `/keep` | keeps this thread past `SPARK_HISTORY`. `/keep off` undoes it |
| `/last` | the last turn and its speed |
| `/model` | which model answers |
| `/reveal [N\|auto\|off]` | how fast replies appear |
| `/copy [N]` | a reply to the clipboard |
| `/save [FILE]` | the thread as a text file |
| `/read @FILE [question]` | an answer that quotes the file |
| `/do [--sandbox] GOAL` | a task, as `sk do` runs it |
| `/aloud` | reads the replies aloud, or stops |
| `/again` | the last reply again |
| `/q` | ends the chat |

`sk do <words>` does a task, one command at a time. At each step,
`Enter` runs it, `e` edits it, `s` skips it, `q` quits and `r` shows a
long step again. A step that
can destroy data runs only when you type `yes`. A run is 8 steps at
most. If a check failed or the task is incomplete, look at what ran
before trying again. A file may already exist.

`sk do --sandbox <words>` runs the steps in a copy of this
directory, with no network. At the end it shows the changes, and you
type `yes` to apply them. `sk do --review` lists the runs that wait.
Section 6 says what a step can still read.

If applying fails, the copy stays. A failure while preparing the files
applies nothing. A later failure can leave some changes applied.
Fix the cause, then use `sk do --review ID` to review what remains.
If one write is blocked, give the path of a different pending change,
for example `sk do --review ID notes.txt`. Check the whole group
shown before typing `yes`. Other changes wait. Deletions, file type
changes, links and Git metadata need a full review.

A retry can finish a directory deletion when the remaining files match
the record. A conflict or missing evidence can require manual recovery.
Keep the copy until then. `sk do --discard ID` removes it.

These work on a text on stdin:

- `sk ask < plan.md`: up to 3 questions the text does not answer.
- `sk read <words> < page.txt`: an answer where every line quotes
  the text. Check that the quotes support the answer.
- `sk drill < notes.md`: practice questions from the text.
- `tail -f app.log | sk watch "a 500 appears"`: one line when a line
  matches.
- `sk edit`: for editors. `README.md` lists the apps that use it.

MCP servers. An MCP server is a program that offers tools to an AI,
such as the sound or the windows of a desktop. sk starts only the
servers on its list, one line each in `~/.config/spark/mcp.env`:

```sh
sk mcp add notes /opt/notes/bin/notes-mcp
sk mcp                              # the servers and their tools
sk mcp call notes add_note text=milk
```

- `sk mcp NAME` shows one server's tools and their arguments.
- `sk mcp call NAME TOOL KEY=VALUE` runs one tool. A value is typed
  as the tool takes it: a number, `yes` or `no`, or text. A password is
  prompted for only as a tool argument, never typed on the line or
  requested through a server's follow-up form.
  Invalid text or a value outside the tool's limits is refused before
  the tool runs.
- Adding a server lets sk start it to discover its tools. It does
  not approve a tool call. Every tool asks for a typed `yes` unless
  its server is trusted and the tool says it destroys nothing.
  Review the program and arguments before running `sk mcp trust
  NAME on`; `off` takes that approval back without removing the server.
  After a change to the program or its arguments, or if an older pin
  did not cover how it starts, review and trust it again. A new tool
  or one that now claims to destroy less also asks for a typed `yes`.
- The prompt line, `sk do` and `/do` in a chat know the tools
  `sk mcp` listed last. The prompt line knows every one, and from a
  trusted server the values each takes, read from the server's own
  list. A tool step is an `sk mcp call` line: you read it before
  `Enter`, as any other step. Inside `--sandbox` a tool step does not
  run, because a tool acts outside the copy. When a server's program
  changes, `sk check` lists it again within five minutes.
- `sk mcp read NAME` lists a server's resources, and `sk mcp read
  NAME URI --watch` shows one again each time it changes.
- `sk mcp rm NAME` takes a server off the list.
- `sk steps <words> < tools.json` turns your words into tool calls,
  from an MCP tools list on stdin. One list can combine providers.
  It takes up to 256 tools it can plan. A larger list asks you to
  send fewer. The caller receives the proposed calls as JSON.
  Each call must fit its tool's constraints. A constraint sk cannot
  check is refused. A malformed reply comes back as a JSON refusal.
  If any proposed call fails these checks, no calls remain in the plan.
  The model is asked to plan every requested change, or explain what is
  missing without proposing the other changes. An ambiguous target gets
  a question. The caller still checks current targets before running.
  The model also sees up to 160 characters of each tool's description.
- `sk steps --preflight < tools.json` checks that catalog before
  you ask anything. It reports input bytes, plannable and dropped
  tools, and the projected brief's character count as JSON. Exit 0
  means the catalog fits; exit 2 means it cannot be used as supplied.
  It does not contact a model or start a provider. When you ask for a
  plan, the local engine checks that the request and a 400-token reply
  fit. Other servers may only check the size when answering.

For `sk edit`, `--at N` and `--sel A B` use UTF-8 byte boundaries.
An offset inside a character is refused. With `--thread`, each question
with a selection sends that part again, even when the file is unchanged.

A server runs with no shell, in your home, with a short list of
environment variables. It talks to sk over its stdin and stdout
alone. The server is a program of its own, and it may use the network
itself. On the prompt line, a trusted tool's purpose comes from its
description's first words. In `sk steps`, up to 160 characters
explain each tool. Each call is a record in the audit trail,
its names and a digest of its arguments: `sk serve --audit`.

`sk soul edit` changes who sk is, in 4000 characters at most.
`sk soul reset` goes back to the default. `sk memory add <words>`
remembers a fact, up to 40. The soul and the facts go with every
question.

`sk history` lists past threads. `sk clear --history` forgets
regular threads, turn files, chat prompt recall and check history.
It leaves kept threads, saved files and memory alone. Turning history
off stops automatic continuation and CLI chat selection. Kept API
and editor threads still take new turns by ID. If clearing fails,
check storage and retry. A partial clear can leave messages behind.
See Retention in docs/REFERENCE.md.

`sk user claim` moves older chats into your account. You can
view and export earlier threads. Records without source attribution
stay out of model requests, even on the original machine. Attach
the file again or paste the text you want to share.

`sk awaken` gives this machine a personality and a look. Nothing
changes until you run it. It asks for a temperament: plain, warm,
playful or terse. The model writes a personality and picks a face.
Where a player is, it offers a voice: keep it, hear another or have
none. `Ctrl-C` leaves the machine as it was.

You can give all three answers without a terminal. For example,

```sh
sk awaken --answer temperament=warm --answer pace=auto --answer voice=off
```

The pace is `auto`, `off` or 5 to 200 characters a second. Choose
`voice=on` to download a voice without playing a sample.

After awaken, sk has a face and uses a few colours. The face waits
while a reply is on its way, and what moves beside it says what sk
is doing. It opens each reply and ends pleased, puzzled or alarmed. At
your prompt it shows on the line sk writes, and it rests above an
empty prompt. `Enter` erases the resting face.

In zsh the resting face blinks, falls asleep after 5 minutes without a
key and wakes on the next key. In bash it stays still. It shows only
where your prompt starts with a blank line and the height matches the
prompt's lines: press `Esc k`, or run `sk height N`. In bash,
`Ctrl-C` at a prompt can leave one face in the scrollback. In zsh the
next prompt erases it.

`sk look on|off|auto` turns the face and the colours on or off.
`auto` draws only at a terminal, and colour only without `NO_COLOR`.
A pipe never sees it. Your own colours win: export `SPARK_ACCENT_SGR`,
`SPARK_MUTED_SGR`, `SPARK_WARN_SGR`, `SPARK_OK_SGR` or
`SPARK_TROUBLE_SGR`, as SGR codes such as `1;94`.

The voice. `sk voice` reads aloud and listens, on this machine.
`SPARK_VOICE` has 3 modes:

- `off`: silent. The default.
- `clear`: a plain voice for low vision. It reads commands with their
  symbols, the hints, the steps of `sk do` and the chat's replies.
- `on`: this machine's own voice, plain, with no effect. `sk awaken`
  picks it, or `sk voice on` when there is none yet. It reads the
  chat's replies.

`Esc v` listens. A pause ends it, and your words land in the line.
Nothing runs until you press `Enter`. `Esc x` stops the speaking. After
`sk voice on` or `clear`, open a new shell for the keys. A spoken
yes never confirms a step.

While a screen reader runs, clear mode stays silent. `sk voice
clear --anyway` speaks beside it.

The voice engine downloads only when you turn the voice on. sk shows
the licenses first. The terms of the converted model files are
unverified, so check them before you redistribute one. The sizes:

| part | what | size |
|---|---|---|
| the runtime | sherpa-onnx v1.13.8 | 28 MB on Linux, 44 MB on macOS |
| the mouth | Kokoro-82M v1.0 | 350 MB |
| the ears | Whisper base | 208 MB |
| the end of a question | Silero VAD | under 1 MB |

That is 586 MB on Linux and 602 MB on macOS, in
`~/.local/share/spark/voice`. `sk voice off --remove` deletes it.
`CREDITS.md` names each licence.

macOS asks once for the microphone: allow it. On Linux, a headset on
the second card needs `SPARK_VOICE_DEVICE=plughw:1,0` in `spark.env`.
`aplay -l` lists the cards. A recording is deleted once it is read.

More to try, after the first hour in `README.md`. Some need an app from
its Apps section. `Alt-s` is Option-s on a Mac.

1. Run a command with a typo, such as `git pushh`. Press `Esc s` on the
   empty line for the reason, and again for the fix.
2. `?? how do I change the model`: follow up on the last answer.
3. In micro with spark-micro, open an empty file, press `Alt-s` and
   type `a short poem about this machine`.
4. Press `Alt-s`, then `?` alone: a review opens beside your text.
5. Select a stanza, press `Alt-s` and type `make it rhyme`. `Ctrl-Z`
   undoes it.
6. `sk edit --watch poem.md` in a second terminal comments on each
   save.
7. `man ls | sk read how do I sort by size`: an answer that quotes
   the page.
8. `sk drill --name sk < ~/.spark/docs/CHEATSHEET.txt`: practise
   the commands.
9. `journalctl -f | sk watch anything that fails`, on Linux: one
    line when a line matches.
10. `sk awaken`: a personality, and a face that waits, answers and
    rests above your prompt. `sk look off` turns them off.
11. `sk memory add "short answers"`, then `sk chat`. In the chat,
    `/read @notes.txt what is due` answers from the file.
12. Read section 5 before using `sk user invite NAME`. Phones need
    HTTPS. Keep the admin login on the computer.
    `sk serve https` only reports certificate status.

## 4. Models

`models.env` lists 11 models with their base terms. `sk model`
shows them with their size, the memory they need, and whether they fit
here.

Four common choices for the prompt line

| name | file | RAM | for |
|---|---|---|---|
| `gemma4-26b-a4b` | 15.9 GB | 19 GB | a machine with 32 GB |
| `gemma4-e4b` | 5.0 GB | 8 GB | the standard, with a GPU or without |
| `qwen3-4b` | 2.3 GB | 5 GB | a budget of 5 to 7 GB |
| `qwen3-5-2b` | 1.3 GB | 3 GB | a small machine |

The others are `qwen3-5-4b`, `qwen3-8b`, `granite-4-2-8b`,
`qwen3-14b`, `qwen3-30b-a3b`, `gemma4-e2b` and `qwen3-coder-30b-a3b`.
The base models are under Apache-2.0. Three quantized files have
unverified terms, `qwen3-4b`, `qwen3-14b` and `qwen3-30b-a3b`.
The file warning does not change which models `auto` can pick.
Check the file terms before you redistribute a model.

`auto` takes the first eligible tested model that fits the budget,
60 percent of RAM plus GPU memory. It skips a file over the speed
cap: 3 GB on `cpu`,
6 GB on `vulkan`, 20 GB on `metal`. A model with 4B or fewer working
parameters, such as `gemma4-26b-a4b`, is not held to the cap.

- `sk model NAME` downloads a model, checks it and serves it.
- `sk model auto` goes back to the rule above.
- `sk model budget N` sets the budget, 10 to 95 percent.
- `sk model --chat NAME` adds a second, larger model for chat. The
  prompt line keeps the small one.
- `sk model add URL --license "NAME URL"` adds your own. A file not
  on huggingface.co also needs `--sha256 HEX`.
- `sk model verify` checks installed models against catalog hashes.
  Unlisted files are unverified. Only select one with `SPARK_MODEL`
  if you trust its source. Managed startup refuses a damaged match.
- `sk model rm NAME` deletes a file not in use.

A model under a licence that is not open asks before it downloads.

`sk bench` measures the speed. `sk bench tune` tries settings,
and `sk bench tune apply` keeps the fastest. `sk stats` shows
what real turns measured.

The prompt line checks each command against the manuals on this
machine. `SPARK_KNOWLEDGE=off` in `spark.env` turns that off.

When the model gives no answer at the prompt, sk asks once more by
itself. `sk stats` counts the questions that still got none. The
`answers` row of `sk check` warns when 2 or more questions got none
in 7 days, and they are 2 % of your questions or more. A larger model
answers more often: `sk model list` shows them.

## 5. Other machines and your phone

By default, open `http://127.0.0.1:8081` on this machine. For another
machine or phone, configure HTTPS below. This changes how the page
listens, not the model engine's address or port.

- `sk serve on` starts the engine and the page's server. They come
  back after a restart. `sk serve off` stops them.
- `sk serve` shows what runs and where.
- `sk serve boot on` makes this an always-on, headless box: both
  stay up from boot, with nobody logged in.

Fedora and openSUSE turn a firewall on, firewalld, and sk does not
change it. Other machines reach this one only after you open the port:

```sh
sudo firewall-cmd --permanent --add-port=8081/tcp
sudo firewall-cmd --reload
```

With HTTPS, the page serves at one address. With cable and Wi-Fi both
connected, it uses your default route. `sk serve` prints the address.

Another machine of yours:

1. Here: `sk user add NAME`. The token is shown once.
2. There: `sk client URL`, with the URL from `sk serve --login`
   here. Then `sk user login NAME` with that token.
3. `sk client` there says whether this machine answers.

A client runs no model of its own. `sk client off` gives it one
again.

Your own llama-server:

1. `sk client http://127.0.0.1:8080` uses a `llama-server` you
   already run, at that address. On a new install, `sk setup --engine
   URL` does the same.
2. When the server asks for a key, put the key in a file. Then run
   `sk client URL --key-file FILE`. This binds the key to that
   server. Repeat it when upgrading an older remote setup or choosing
   another server. For an sk page, use `sk user login NAME` for
   the selected peer instead. If the token already unlocks a local
   store, `sk user login NAME --peer` explicitly binds it to the
   peer shown. Your local sealed history stays.
3. `sk client` says whether the server answers.

sk uses the one model the server has loaded. A server that loads
more than one model is not supported. sk downloads no model for it,
and never starts or stops it. Your threads and memory are kept on this
machine, encrypted. Each request carries the conversation, with your
soul and remembered facts, to your server. `sk client off` goes back
to a model sk runs here. Stop your server first when it holds port
8080, or set
`SPARK_PORT`. A stock `llama-server` started with no `--port` listens
on 9931 since its build b11960, and `sk setup` looks there too.
Ollama is not supported yet.

`sk setup --engine URL` needs the server to answer. It refuses the
address of an sk machine: `sk client URL` is the command for that
one. sk cannot tell a bare `llama-server` on another sk machine
from your own, so it treats both the same way.

### Invite a phone

Use a model running on this computer at a numeric loopback address.
Only use a model you trust to process messages here. A previous login
uses the regular model settings and can send conversations to another
server. If the network or model no longer qualifies, family access
pauses. Existing logins keep their settings.

1. Approve your home Wi-Fi as shown under Changing home Wi-Fi below.
   This needs Linux with NetworkManager, a protected network and a
   working .local name on the certificate. Join the same network on
   the phone. Keep the same name and port for later visits. A page on
   loopback works only on the computer. There is no relay to a phone
   in another country.
2. On the computer, run `sk user invite NAME` or choose **Create
   invitation** in the admin's settings. Pick a separate name for each
   person. Leave the invitation open. It lasts ten minutes.
3. Scan the code. With sk's own certificate, check the guide
   address first. Enter nothing there. Follow the certificate steps
   below. With a certificate the phone already trusts, the code can
   open the secure page directly. In both cases, check the sign-in
   address against the computer. Stop at any security warning.
4. In a regular browser tab, choose **Join with an invitation**. Approve
   only if both screens show the same numbers. Give the phone a name.
   Remember it only on a personal device. Anyone who can open that
   browser may see the chats. Temporary access ends within 12 hours
   or when the page server restarts.
5. Choose **Open chat** and try the suggestion. Keep the address in
   this browser. The computer must be awake, with the page and model
   running. A successful login alone does not check the model.

**Keep a way back in.** In settings, choose **Save recovery card**.
Print it, or photograph it with another phone. Keep it private.
Confirming a new card replaces the old one. After a lost phone, the
owner opens an invitation. On the new phone, follow its setup, then
point the camera at the card's code and choose **Join with an
invitation**. Stop at any security warning. You can also type the
card. Once you are in, save a new card. A new invitation for the same
person also needs the card or approval from their signed-in browser. A
personal login from an earlier version still works. Use it on the
secure page and choose **Remember this phone** under settings. A
browser can lose site data. Switching browsers, addresses or ports can
also require recovery. Save a card or check another login before
signing out.

In the admin's settings, enter the person's name and choose **Manage
phones** to rename or disconnect one phone. This preserves chats.
Removing a user deletes their data. If no way back remains, choose a
separate new name to start again. The owner cannot reopen old chats
with an invitation. The usual retention rules still apply.

Keep the admin login on the computer. `sk serve --login` prints the
address and, at a terminal, the admin token. Keep it private.
The admin token opens the whole machine. An ordinary
user's token opens only that user's chat and store. The admin token
can run commands here; with passwordless `sudo`, it can run as root.
Only the admin can read machine-wide activity, including the recorded
byte counts for acknowledged model requests.

### Changing home Wi-Fi

On Linux with NetworkManager and protected Wi-Fi, you can opt into
a list of approved networks. Check local name resolution on the phones
first. For a new setup, run these commands on the serving computer.
Replace HOST.local with this computer's working local name.

```sh
sk serve https --wifi pause
sk serve https own --name HOST.local
sk serve https --wifi add
```

For your own certificate pair, replace the middle command with
`sk serve https CERT KEY --name HOST.local`. Keep the private key
on the computer.

Only run `add` on a trusted Wi-Fi. Repeat it on the computer at the
second home. `sk serve https --wifi` checks the current choice.
`pause` clears the list and restricts the page to this computer.
Unknown profiles also keep the page local. The page follows changes
to the outgoing private IPv4 address. It cannot control the phone's
resolver. Check for an unreachable IPv6 address or Wi-Fi isolation if
the name does not work. Keep existing fixed addresses and certificates
unless you have verified a new name and a way back into each account.
Other setups retain their current address policy.

### Keep the computer awake

On a systemd computer, open **Always on** in the admin's secure page
settings. Review the service and power settings. Choose on or off, then
run `sk serve boot --confirm` on that computer within five minutes.
The page never asks for a system password. Check the result in settings.
A saved request alone says nothing about whether a service started.

Use power and ventilation. The battery can run down even with the lid
closed. Shut down before putting the computer in a bag. Turning this
off leaves shared startup settings in place. Check `sk serve boot`
for any remaining restrictions. Older settings without ownership
records need manual review.

### HTTPS for the page

Plain HTTP is for this machine only. If another device used an older
HTTP address, configure one of the two choices below, then give it the
new HTTPS link. Restart the old page so it no longer serves HTTP.
Rotate tokens used over the old network connection. For local-only use,
clear an explicit LAN `SPARK_FORGE_HOST`, restart the page and use the
loopback address. An explicit non-loopback HTTP bind is refused.
Clients may discover an old network HTTP Forge, but send it no
conversations, actions or tokens, even when not logged in.
After switching to trusted HTTPS, log in again at the new origin.
The raw model engine's key policy is separate.

1. A pair you were given, from your office, certbot, step or `tailscale
   cert`: `sk serve https CERT KEY`. When the certificate carries a
   name, add `--name HOST`, and the links say it. A browser that trusts
   the issuer needs nothing. A renewed pair is read within a minute,
   with no restart.
2. A pair of this machine's own, for home: `sk serve https own`.
   sk mints a root for this machine's names and a certificate under
   it, and renews the certificate itself. Each phone installs the root
   once. The invitation opens a guide. A root affects what the phone
   trusts. Use a file delivered directly by the owner, or compare the
   entire SHA-256 fingerprint in the file details with the computer
   before installing. Stop if you cannot verify it. Never bypass a
   certificate warning.
   - Android: in Settings, search for Encryption and credentials,
     then Install a certificate and CA certificate. Choose the verified
     file. Settings and restrictions vary by device.
   - iPhone: use Safari. Install the verified profile in Settings within
     eight minutes. In General, About, Certificate Trust Settings, turn
     on full trust only for this root. Return to the same Safari tab.
3. `sk serve https` only shows certificate status and who must trust
   it; it does not turn on HTTPS. Follow step 1 or 2 to configure it.
   `sk serve https off` returns to local-only HTTP. Clear an explicit
   LAN host first.

Do not expose the local HTTP port through a network proxy. The socket
peer, not a forwarded header, is what the page sees.

Another sk that does not trust the issuer pins the certificate:
`sk client https://HOST:8081 --pin FINGERPRINT`, with the
fingerprint `sk serve --login` prints there. `--ca FILE` trusts the
issuer instead, for that one host. On macOS, Python reads no root from
the keychain, so an office root needs `--ca FILE` even when Safari
trusts it. On Fedora and openSUSE, open 8082 too in own mode: the root
is served there.

Another OS user on this Linux machine: run `sk serve share on` and
`sudo gpasswd -a NAME spark`. That user logs in again and runs the
install line. They share one engine and keep their own soul and memory.

To stop sharing, run `sk serve share off` as the owner. It removes
the published files and rotates the managed key. A running engine
restarts and must reject the old key and accept the new one. A stopped
engine stays stopped. If the saved address, process and configured
port disagree, restore the original settings and check the owner
before retrying. Repeat the command after an interruption. An
external key needs revocation at its source and an engine restart.
Editing `SITE_SHARE` or removing the published file alone leaves copies
usable. To revoke membership, run `sudo gpasswd -d NAME spark`, end
that user's sessions and rotate the key before sharing again.

Check the engine and page addresses with `sk serve`. A raw HTTP
engine on a LAN exposes prompts, replies and bearer credentials to
anyone able to observe the connection. Use a trusted private path or
the HTTPS page. Turning off group sharing leaves bind settings alone.

A program, a script or a CI job gets its own user and token. The API
has the OpenAI shape. Use your server's trusted HTTPS address:

```sh
curl -sN https://studio.example:8081/v1/chat/completions \
  -H "Authorization: Bearer $YOUR_SPARK_USER_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"messages":[{"role":"user","content":"hello"}],"stream":true}'
```

Users:

- `sk user list` lists them.
- `sk user remove NAME` deletes a user and their data.
- `sk user token --new` gives you a new token. Other logins end.
- `sk serve --login --new` gives the admin a new token.
- `sk serve --audit` lists what the admin did.

Each user's threads and memory are encrypted. Keep a working login
or a recovery card. Rotating the personal token ends other logins,
remembered phone access and recovery cards. This machine's own login
keeps its key next to its store. Encrypt the disk to protect it.

## 6. Per-OS notes

macOS:

- macOS asks once whether `python3` may find devices on the local
  network. Allow it, or the page answers only this machine.
- Services: `launchctl print gui/$UID/spark.serve`, and `.forge` and
  `.check` likewise. `launchctl kickstart -k gui/$UID/spark.serve`
  restarts one.
- `sk serve boot on` moves the services to `/Library/LaunchDaemons`
  and keeps the machine awake with `pmset`. Restart and stop then need
  `sudo launchctl`, and sk prints the line.
- `sk do --sandbox` uses Apple's `sandbox-exec`. A step has no
  network, cannot write outside the copy and cannot read your home. It
  can still read the rest of the system, such as `/Applications` and
  `/etc`. Read the changes before you type `yes`.

Linux:

- By default, sk counts the CPU cores it can use and checks the
  CPU quota. `SPARK_THREADS` sets the worker count by hand.
- Setup chooses Vulkan for a GPU with dedicated memory or an Intel
  render device. On Intel graphics with shared memory, the server
  checks for a usable Vulkan device at startup. If it finds none,
  it runs on the CPU. With an NVIDIA card, its driver and
  `nvidia-smi`, a first setup or `sk model auto` reads the card's
  memory. The model then fits on the card, and sk uses the CPU when
  the card does not answer. With two cards, the larger one counts.
  `sk check gpu` reports what it can verify.
  `SITE_AI_BUILD=cpu` or `vulkan` selects a build by hand. Use
  `SPARK_NGL=0` to keep all model layers on the CPU. When the layer
  count ties, `sk bench tune apply` keeps automatic detection
  or your existing setting.
- With no engine pinned for your CPU, sk uses a `llama-server` on
  your `PATH`. Or set `SPARK_ENGINE_DIR` to your own build.
- Shared memory counts once. Some machines reserve graphics memory
  in the BIOS. Others share RAM as needed.
- On a Vulkan build you join the `render` group. Log out of every
  session and in again.
- `sk do --sandbox` needs bubblewrap. With 0.11 or newer, as in
  Debian 13, Arch and an updated Debian 12, the project is an overlay.
  With 0.8 to 0.10, as in Ubuntu 24.04 and an older Debian 12, it is
  copied into the run and bound over itself. On Ubuntu, AppArmor may
  keep a plain user from a new namespace, and `sk check sandbox`
  names the switch. A step has no network, and the homes and `/tmp` are
  hidden. The rest of the system stays readable. A seccomp filter
  refuses the syscalls no build needs, ptrace, mount and a new
  namespace among them. So a step that sandboxes itself, such as a
  browser's own sandbox, fails inside.
- Services: `systemctl --user status spark-serve spark-forge
  spark-check.timer` and `journalctl --user -u spark-serve -n 50`.
- `sk serve boot on` runs the services without a login, turns off
  sleep and ignores the lid. `off` restores only the sleep and lid
  changes sk recorded and can still identify.

Arch:

- Packages come through `pacman -S --needed`. If a package is not
  found, run `sudo pacman -Syu` first. Never run `pacman -Sy` alone.

Void:

- Only the glibc flavour runs sk.
- Services are runit's. sk writes `/etc/sv/runsvdir-USER` once, with
  `sudo`, so they run from boot. `sv status ~/.config/spark/sv/*` shows
  them. Logs are in `~/.local/state/spark/log/NAME/current`.
- `sk serve boot on` changes nothing on Void: the services already
  run from boot.
- Void has no `hostname` command. With `SITE_SET_HOSTNAME=yes`, sk
  writes `/etc/hostname`.

Fedora:

- Packages come through `dnf install -y`. `sudo dnf upgrade` upgrades
  the system.
- CI proves the install line in a Fedora container. On one real
  machine, a minimal Fedora 44 with SELinux enforcing ran the install
  line, the engine on its GPU and the services.
- Fedora Silverblue, Kinoite and the other atomic systems are not
  supported in this version.
- Rocky Linux and AlmaLinux are treated as Fedora. They are not
  proven, and their older system library may not run the engine.
- The firewall is on: see section 5.

openSUSE:

- Tumbleweed and Leap are one family. Packages come through `zypper
  install -y`. On Tumbleweed, `sudo zypper dup` upgrades the system.
- CI proves the install line in a Tumbleweed container. On one real
  machine, a minimal Tumbleweed ran the install line, the engine on its
  GPU and the services.
- MicroOS, Aeon and the other atomic systems are not supported in this
  version.
- The firewall is on: see section 5.

Windows, as Ubuntu 24.04 on WSL 2:

- The engine is the CPU build.
- If the `services` row reads `na`, put `[boot] systemd=true` in
  `/etc/wsl.conf`. Run `wsl --shutdown` in PowerShell, reopen Ubuntu,
  then run `sk update`.
- WSL 2 stops with its last window, so it cannot serve your network.
  `sk serve boot on` refuses.

## 7. Keep it

Update:

```sh
sk update
```

It moves to the newest signed release, sets it up, runs `sk check`
and ends with what is new since your version, ten changes at most.
`sk update --dry-run` shows the same list and changes nothing. In a
pipe each step and each change is one plain line. On the page,
`update` under machine runs it. The page restarts at the end, so log
in again.

A release is signed. `sk update` moves only forward, to a release
signed by a key this install already trusts. It skips a tag that fails,
and says why. A first install checks against the key inside `get`. A
clone on `main`, or one made with `SPARK_REF`, is not checked.

Uninstall:

```sh
sk uninstall
```

It shows the plan and asks you to type `yes`. Everything sk made
goes. Your soul, your memory and the users' stores stay, and `--purge`
takes them too. `--dry-run` shows the plan only. At a terminal it asks
whether to remove the packages it installed. sk prints how to undo
what it cannot remove, such as a hostname it set.

The settings. `~/.config/spark/site.env` holds the machine's choices.
`~/.config/spark/spark.env` holds the runtime settings. Non-empty
environment values win over `spark.env`, then `site.env`, then defaults.
Within each file, the first non-empty value of a key wins.
Empty values, including `""`, leave the next source in use.

These files are data, never shell code. Write `KEY=value`, with no
space before `=`. Keys start with an uppercase letter or underscore;
digits may follow. Blank lines and whole-line `#` comments are skipped.
One pair of surrounding double quotes is removed. Other quotes,
backslashes, spaces and inline `#` stay literal. A leading `~` or `~/`
then expands to your home. Unix and Windows line endings both work.
A bad line refuses the file, even when another value would win.

Older Python readers kept the last non-empty duplicate; now both
readers keep the first. Keep one line per key to avoid ambiguity.
Keys starting with a digit are now refused by both readers.

Each has a command:

| key | what | default |
|---|---|---|
| `SITE_NAME` | this machine's name | short hostname |
| `SITE_USER` | your name | your login |
| `SITE_SET_HOSTNAME` | `yes`: the hostname follows `SITE_NAME` | `no` |
| `SITE_AI_MODEL` | `auto`, `none` or a name: `sk model NAME` | `auto` |
| `SITE_EMBER_MODEL` | the chat model: `sk model --chat NAME` | `none` |
| `SITE_AI_BUDGET` | percent of memory for models: `sk model budget N` | `60` |
| `SITE_AI_BUILD` | `auto`, `cpu` or `vulkan` (Linux) | `auto` |
| `SITE_CARD_MIB` | memory of the graphics card in MiB: setup or `sk model auto` reads it | unset |
| `SITE_PEER_AI_URL` | another machine's URL: `sk client URL` | unset |
| `SITE_PEER_SSH` | an ssh target `sk check` should reach | unset |
| `SITE_HEADLESS` | `yes`: up from boot: `sk serve boot on` | `no` |
| `SITE_SHARE` | `yes`: one engine for every user: `sk serve share on` | `no` |

`~/.config/spark/spark.env` holds the rest. `spark.env.example` lists
every key. The common ones:

| key | what | default |
|---|---|---|
| `SPARK_HISTORY` | days threads and check changes are kept, or `off` | `30` |
| `SPARK_MEMORY` | send the facts: `sk memory on\|off` | `on` |
| `SPARK_REVEAL` | how fast replies appear: `sk reveal N\|auto\|off` | `off` |
| `SPARK_LOOK` | the look: `sk look on\|off\|auto` | `off`, `auto` after awaken |
| `SPARK_HEIGHT` | the row sk writes in: `sk height N` | `1` |
| `SPARK_VOICE` | `off`, `clear` or `on`: `sk voice` | `off` |
| `SPARK_VOICE_RATE` | the voice's speed, 50 to 300: `sk voice rate N` | `100` |
| `SPARK_VOICE_DEVICE` | the sound card on Linux, such as `plughw:1,0` | ALSA's default |
| `SPARK_KNOWLEDGE` | `off`: the prompt line skips the manuals | `on` |

`~/.config/spark/mcp.env` is the list of MCP servers, written by `sk
mcp add`, `rm` and `trust`:

| key | what | default |
|---|---|---|
| `MCP_SERVER_<NAME>` | a server: its program's absolute path, then its words | none |
| `MCP_SERVER_<NAME>_TRUST` | `yes` with a current launch pin: believe what its tools say of themselves; `no`: opt out | not trusted |

Root. sk uses `sudo` for the package manager, the hostname, the
`render` group, Void's one service, `sk serve boot on` and `sk
serve share on`.
`~/.spark/bootstrap.sh --dry-run` lists what it would do, without
`sudo`.

Keep passwordless `sudo` off a machine that serves your network. The
admin token can run any command here. With passwordless `sudo`, that
means root.

The check. `sk check` has 42 rows and exits 0 when no row fails.
Bare, it shows only the rows that need you, each with its fix. `sk
check --all` shows every row. `sk check --report` prints a block for
a bug report, with no names or paths.
The engine check reads sk's own engine on its configured port.
Another running model server does not supply those settings.

When a row turns worse, your next prompt says so on the line sk
writes, with the fix: `! serve: nothing answers at 127.0.0.1:8080 --
sk serve on`. When it heals, the prompt says that too: `* serve: ok
again, after 21 min`. Each is said once in each shell, and `sk off`
keeps both quiet. The engine and the page are red for a moment after an
update or a restart, while the model loads. The prompt says so only when
they are still red 3 minutes later. `sk check --history` lists the
changes, newest first, and `sk check --history NAME` those of one
row. They are kept `SPARK_HISTORY` days.

When something stops working:

GitHub bug reports are public. Use `sk check --report`, then review
what you share. Use made-up names and paths in your steps, and do not
post private prompts, tokens or login QR screenshots. README.md says
the same under Bugs.

1. `sk check` names the row and the fix.
2. `sk` says which model answers now. `sk status` is the full
   report, with what the last check found.
3. After the address changes: `sk serve off; sk serve on`.
4. `SPARK_DEBUG=1 sk ...` writes `~/.local/state/spark/debug.log`.
5. The page's server logs each request in
   `~/.local/state/spark/forge.log`. A command run from the page is
   logged by its sha256 and its length, never its text.
6. `the ledger does not open`: log in with your own token, `sk user
   login NAME`.
7. sk's line sits on your prompt: press `Esc k`, or run `sk
   height 2`. The resting face waits until the height matches your
   prompt's lines. A prompt with no blank line above it shows none.
8. `1 record in thread ID could not be read -- skipped`: part of that
   thread is damaged on disk. The rest of it reads, and new turns land.

### Check a release offline

Save `get`, `sbom.cdx.json` and `release-manifest.json` in one
directory. Use a trusted sk checkout that already has the signed tag
and its full tree. Use an `allowed-signers` file you already trust
from a prior release. Replace the tag, directory and file below.

```sh
python3 .github/release-assets.py verify vX.Y DIR \
  --require-index --allowed-signers TRUSTED_FILE
```

The command checks the tag signature and compares all three downloads
with the files it rebuilds. It never runs the downloaded installer.
Current releases require a rights index and a schema 2 manifest with
a SHA-256 hash for every path in the signed tree.

Only for a historical release from before the rights index, omit
`--require-index`. This also accepts schema 1, which covers the
installer and software inventory.

```sh
python3 .github/release-assets.py verify vX.Y DIR \
  --allowed-signers TRUSTED_FILE
```

### Server upgrades

Run `sk serve` to see the engine address. If an update asks about
engine access, type `local` for this machine only. Other machines will
lose access. Type `keep` to keep the exact address shown. Press Enter
to cancel. If sk cannot verify the address, it cannot offer `keep`.

For unattended updates, save `SPARK_SERVE_HOST=127.0.0.1` in
`~/.config/spark/spark.env` for local use or set it to the exact
address you intend other machines to reach. Without a decision,
an upgrade from an implicit network address stops before setup.
An older updater may already have installed the new release. Existing
services may still run at the old address. Run `sk update` again
to finish setup. Check `sk serve` and test the intended clients.

An update restarts running servers without enabling them at login.
Stopped servers stay stopped. If a scheduled server is inactive
during the first migration, start or disable it before retrying.
Use `sk check services` to inspect its state.
Raw HTTP carries keys in plaintext. Prefer the authenticated HTTPS
page for other machines. Group sharing and starting at boot grant
no network access by themselves.

An older installation with inactive servers keeps them off. A new
`sk setup --no-serve` saves that choice even with `--yes` and
`--no-demo`. To start both deliberately, run `sk serve on`.
The check timer can run with both servers off. Sign in to the user
manager before updating installed services. A linked service can
run even when it is not enabled at login. After a failure, inspect
`sk check` and the user manager before retrying. Setup refuses
unrecognized unit files. It saves a displaced ordinary tool beside
it as `.before-spark`. Uninstall restores a verified, unchanged backup.
If its receipt is missing, the backup stays there for manual recovery.
Inspect any local changes, unit aliases and drop-ins before retrying.
On runit, uninstall checks the rendered scripts and leaves unrelated
files in place. A failed manager query is not proof that a server
stopped. Check both its running state and its startup settings.
If a switch to client mode was interrupted, sign in to the user
manager and retry the switch or uninstall. Even with client settings
saved, an old timer can remain active. Uninstall must stop and disable
it before restoring a previous command. Check runtime as well as
persistent systemd links. If a unit link is missing, inspect the
remaining links and run `install.sh` from the verified checkout.
On macOS, keep the original plists in place until launchd confirms
the jobs are gone. Check both login agents and system daemons.
If setup loses the login session, sign in and repeat the stop.
A system daemon can run without a login and may need administrator
access to stop.

For rollback, first stop the servers with `sk serve off`, verify
they are stopped and keep the explicit loopback setting. Check out
the previously verified signed release and run its `bootstrap.sh`.
Check the user units again, particularly on Debian with SSH where
the old release can skip systemd. Restore intentional serving only
after checking the address and authentication. Keep user data and
the settings backup private.

## 8. What an attacker can and cannot do

The page and model engine bind loopback by default. Sharing the page
over the network requires HTTPS. Keep the engine local when sharing
the page.

- With a token copied from an older plain HTTP setup, someone can still
  sign in until you rotate it. Rotate with `sk user token --new`,
  or `sk serve --login --new` for the admin.
- HTTPS protects the trip to the server, not a token copied from a
  device or a login QR. Verify the certificate before signing in.
- Guessing a token is slow: 10 wrong tokens in a minute lock that
  address out for a minute.
- The admin token can run any command on this machine. With
  passwordless `sudo`, that is root.
- With the disk, an attacker reads this machine's own store, because
  its key sits beside it. Each named user's store stays encrypted.
  Encrypt the disk.
- With a stolen phone that was logged in, they hold that user's chat.
  `sk user token --new` ends it.
- At the prompt and in `sk do`, a command runs only after your
  `Enter`. A command that can destroy data needs `yes` typed.
- An app that drives `sk do --porcelain` can approve steps for you.
  So can `sk do --accept`.
- Trust an app or ACP client that approves native steps with your
  files, environment and network access. The command checks refuse
  some transfers, including `scp FILE host:`. They cannot enforce
  isolation. Registered MCP programs also run with local authority.
  Use the sandbox for untrusted delegated work and review the diff.
- `sk do --sandbox` runs steps in a copy with no network. A step can
  still read most of the system: see section 6.
- The engine starts with a named environment and `--offline`: a
  `LLAMA_ARG_*` variable in a shell cannot point it at another host,
  and `sk check` warns when it holds a connection out.
- `sk read`, `sk do`, `recall` (`Esc r`), `sk edit ?
  --source`, prompt lines, `explain` and chat replace recognized
  secrets with `[held]` for the model. Recognition is fallible.
  Approving a command runs the exact command you chose locally.
  To send a file to a new model address, explicitly supply it again.
- No log keeps the text of a command run from the page.
- A reply's terminal escapes, such as a clipboard write, never reach
  your screen.
- A first install checks against the key inside `get`. Updates check
  against the key already installed. A clone on `main` is not checked.
- The microphone opens only on `Esc v` or `sk voice listen`.

The page links to the exact source of a verified release. For a
modified build, set `SPARK_SOURCE_URL` in `spark.env` to a public
HTTPS link to the full source of that build. Restart the page.
Everyone can see this link. Never put personal data or keys in it.

`sk ver --sbom` lists what sk depends on. `sk ver --credits`
names what sk uses, with the notice. The release includes source
file hashes and license notices. `NOASSERTION` means the terms need
review. A model and its quantized copy can have different terms.

`sk stats --sends` shows
acknowledged model request body bytes from recorded turns, by
destination and day. Other network traffic is not counted.

The weekly `advisories` check on GitHub reads the engine and voice
versions in the repository. A match with a published advisory fails
the run. So does an advisory that needs review if it came out after
the pinned commit. The summary lists both groups separately.
The check opens no issues and leaves the versions in place.

## How it fits together

- The engine, llama-server on port 8080, runs the model.
- The page's server, on port 8081, keeps the soul, the memory and the
  threads. It serves the page, the API and other machines.
- `sk` at your prompt talks to both.
- `sk check` runs every 5 minutes.
