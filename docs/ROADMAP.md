# Roadmap

## Engineering improvement roadmap

The assessment baseline is `6f268ed003b6f80b0d98a70b4afc0b797eb6f8ca`.
The work is approved. Individual changes have landed. The status below
distinguishes those changes from the checks that close each arc. A
green check for a different commit, or a skipped check on this
commit, is not proof.

### A0. Restore the browser

The startup repair (F1) landed in `01b5955` (#177). Chromium drove
the real browser against a local stub, not a live model. Keep the
present page and its startup gate.
Done when every shipped script parses and the page starts in a real
browser, logs in, streams a reply and withholds an unapproved action.
The startup gate must fail on a deliberately broken fixture.

### A1. Set the trust boundaries

MCP trust (F6) landed in `f8a610a` (#183), credential origin binding
(F2) in `4a24d71` (#182), and stop-first model removal (F4) in
`add2a92` (#181). Remote HTTPS and admin-only host stats (F3
and F10) landed in `af4e906` (#193). Destination accounting (F11)
landed in `d795de6` (#198). It groups recorded model request bytes by
normalized destination and keeps the host report admin-only. An
observed HTTP response does not prove the whole body was read.
Activity records use fixed completion and failure labels.

Bind a model credential to its destination and kind. Keep model
removal in its own directory and protect both selected models. Keep
cleartext administration local; give authenticated remote access a
deliberate secure path. Separate server trust, tool approval and
secret entry.
Decide which activity a named user may see. Count sends by their
actual destination.

Done when the client and browser show the same authority and refusals.
A peer change must not send an old key. Test what changed and what did
not. The browser checks depend on A0.

### A2. Require release evidence

Release checks landed in `86ac394` (#180), the signed default
installer (F5) in `bb96af2` (#179), and independent asset
verification (F13) in `3965c68` (#187). Runtime advisory triage
landed in `8349055` (#186). The Linux isolation job now refreshes
its package index before installing build dependencies (`d36fd4a`,
#195). The widget test waits for actual hook startup (`1e09a0a`,
#197). Workflow checks do not establish a published release or a
fresh user walkthrough.

Default setup requires a verified tag; deliberate developer setup
stays separate. Define the checks required for a change and bind the
shipped assets to the reviewed source.

Done when an unverified install leaves no runnable new tree, an
independent check verifies the release artifacts, and the required
isolation and user journeys pass on the release commit. Keep the
existing signatures, hashes, and software inventory.

### A3. Bound work and recover cleanly

Explicit model selection (F8) landed in `808d168` with its isolated
fixture in `21ce31a` (#184). The help cache now retries incomplete
reads (`1c60545`, #185). Durable settings writes (F8) landed in
`41720a0` (#194); tests use temporary data and do not prove recovery
after power loss. Response bounds (F7) landed in `e0a0d6b` (#196),
after the remote transport changes. They bound the upstream body
after headers, not DNS, connection setup, headers or a blocked
write to the reader. Native fixtures passed; live-engine interruption
checks remain open.

Use the destination rules from A1. Bound reply size and time; recover
a held slot on disconnect, timeout or error.
Serialize configuration writes and report when a saved change did
not apply. Do not silently load a different explicitly chosen model.

Done when the next request can complete after a failed one, a failed
apply can be recovered, and native checks cover restart, interruption
and storage failure on the supported paths.

### A4. Prove model and user journeys

The model harness now requires an explicit verdict (`0123151`,
#176), and the stable replay gate landed in `2652066` (#178).
Matched live-model runs and a fresh user walkthrough are pending
(F9). Baseline measurement can start independently. Before
expanding claims, compare real held-out tasks for the same engine,
model, platform and inputs. Record incorrect actions, grounding,
clarification, recovery, latency and memory. Distinguish replay from
live behavior and report missing, stale or skipped cases.

Done when matched runs and a fresh install-to-first-use walkthrough
cover each claim, with unsupported or untested cases named. Use the
tested trust and execution paths from A0 through A3.

### A5. Simplify the boundaries the evidence identifies

The destination accounting change (F11) is tracked under A1.
This change adds a narrow gate (F12) for direct imports and tests
the private Forge adapters with fixtures. Transitive dependencies
and measured regressions remain open. Pursue small removals and
separations after the contract tests and measurements are in place.
Keep the shell grammar, established configuration formats and light
runtime.

Done when focused checks prevent wrong-way dependencies, the user
journeys still work, and measurements show no regression. Do not
reorganize unrelated code.

A0 starts first. Independent boundary and installer fixes can run
beside it. The runtime work follows its trust contracts; do not
promote new environment or model claims without the native evidence.
Each arc records its exact commit, checks, remaining gaps and
recovery path here. Merges and release tags require owner approval.

The desktop task adapter's broader validation remains open. Measure task
completion, incorrect actions, recovery and latency through the
configured model connection. Decision models remain candidates until
tested on the same held-out tasks.

Prompt-line accuracy still needs matched runs across the supported OSes
and the held-out cases. Fixture fixes and higher retrieval scores alone
do not establish better answers.

What comes after v1.117, in rough order. Nothing here is a promise.
`docs/CHANGELOG.md` says what shipped.

No new verb until items 1 and 2 are done.

1. A faster first line from `spark read`. Put the reading pass in the
   answer's stream. Send the text early, while the reader types.
2. Grounding scores for every model `auto` may pick. Score the
   30B-A3B on a machine it fits. Find a fix for answers that keep
   lines the source does not hold.
3. After a reboot, wait up to 30 seconds for the promised address
   before the server starts. Today it can bind to the Wi-Fi instead.
4. Let use decide. Read `spark stats` each week, and drop verbs
   nobody runs. Then two small hints: an alias you keep typing, and a
   tool you have but do not use.
5. A first new user installs spark from `README.md` alone and says
   what broke.
6. Failure tests on a real machine: the engine killed mid-reply, a
   full disk, no GPU, the server lost mid-answer.
7. `spark do` knows more "bad option" messages, such as procps's
   `improper ... field descriptor`. The man page lines then come back.
8. `spark do ??` goes on with the last task, as `??` does at the
   prompt.
9. The voice answers in the language it heard. `spark stats` shows
   the wait before the first sound.
10. Ollama as a tested address for `spark client URL`. Today only
    llama.cpp's `llama-server` is tested.
