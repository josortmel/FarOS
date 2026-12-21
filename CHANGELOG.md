# Changelog

Notable changes to FarOS. Format loosely follows [Keep a Changelog](https://keepachangelog.com/).

## 3.3.65 — 2026-12-21

### Fixed
- **A daily task whose days include Saturday or Sunday starts on that same weekend.** When such a series was first anchored on a weekend, its first day was pushed to Monday and the cards of that first Saturday and Sunday were never created. A daily task without chosen days still runs Monday to Friday.

## 3.3.64 — 2026-12-17

### Fixed
- **Library pages published before 3.3.63 get their images and videos too.** A page that had not changed since it was first published was never published again, so it kept opening without its resources. The first Library pass after this update publishes every page once more, with its resources, and then leaves them alone.

## 3.3.63 — 2026-12-17

### Fixed
- **A page published from the Library takes its images, videos and styles with it.** Relative resources inside the page's folder (images, video posters and sources, stylesheets and what they load) are copied next to the published page and its links rewritten, so the page opens complete on the iPad. Text resources go through the same secrets check as the page; links outside the folder are left alone.
- **A copy of the household database started from an agent session stays quiet.** Agent sessions carry the relay address in their environment, and a copy started from one took it as a request to keep the bell on. Outside the household database the bell now rings only when asked for explicitly (FAROS_TIMBRE=1).

## 3.3.62 — 2026-12-16

### Fixed
- **A card that completed itself can be moved, changed and unmarked like any other.** Breaks and free time that mark themselves done when their hour is over are tasks, not protected slots. A self-completed card can now be moved to another hour or day, changed for that day only or from a given day onwards, and unmarked («I didn't do it»): if its new time has not ended yet it goes back to pending and will complete itself again; if it has, it stays done at its new time. Unmarking leaves it pending, or missed if its time is over. Cards marked done by a person are still history and cannot be changed.

## 3.3.61 — 2026-12-11

### Added
- **Repeating tasks are a template plus one card per day.** Each repeating task now produces a real card for every day it applies to (four weeks ahead). A card can be moved to another hour or day on its own, completed early, or marked done late after it was missed, without touching the rest of the series. Changing the template from a given day onwards leaves the past and the cards moved by hand as they were. Missed days stay visible as missed, in their own day. Schema 22 (migration with a copy first).
- **Tasks that complete themselves.** A repeating task can be set to mark itself done when its hour is over, with no verification (for breaks and free time). The calendar shows who marked a card done, so the self-completed ones are not painted as done by a person.
- **The weekdays of a repeating task can change from a given day on**, and a card can go back to what its template says.
- **Static HTML pages in the Library** are published and can be opened from the iPad, not only the interactive ones.

### Fixed
- **A one-off job that had already run fires again when its time is moved.** Before, any earlier run made the scheduler skip it forever, while the job page showed a next run that never came. Both now use the same rule: it has run if a run started at or after its time.
- **A copy of the household database no longer talks to the world.** A daemon started on a copy (for tests or experiments) no longer rings the bell, sends Telegram messages or launches jobs unless asked.
- **A task created without an owner** shows in the lane of whoever created it, instead of disappearing from the calendar.
- **The «reference you can open» warning of the verification pieces** no longer takes version numbers, thousands («80.000») or function names for references, and recognises run ids, scheme-less links and more file types.
- **A 403 from a news site** is retried once as a browser before the daily review gives up on it.

## 3.3.60 — 2026-12-04

### Fixed
- **A recurring task no longer shows twice on the same day.** When a recurring task was overdue (for example a break nobody marks as done), the calendar showed it twice on the first day of the range: once as the overdue card and once as the projected one. The household had 16 of these pairs a week. The day that holds the overdue card no longer gets its projected copy.
- **Refreshing the model list is saved.** The refresh probed the models in a background thread and then tried to save the result with the daemon's database connection from that thread, which SQLite refuses; the result was lost every time. The thread now hands the result to the event loop, which saves it like any other request.

## 3.3.59 — 2026-12-04

### Added
- **Manual tasks can depend on each other.** Two tasks outside a workflow can now be linked with a dependency (service, API, MCP and the task panel). For manual tasks it is informative: it does not stop the task from starting, it can be added while the task is in progress but not to a finished or closed one, and it can always be removed. A dependency between a workflow task and a manual one is still refused. In the task panel the dependencies block now shows on every task; on a manual one, a line says it only informs, and the candidates are the open manual tasks (by Lienzo, #1478).

### Changed
- **Claude Sonnet 4.6 is retired.** Anthropic retires it on 8-Dec-2026, so it is out of the model catalog and a job or a setting that names it is refused with a message that says it is retired and since when. Taking it out of the catalog was not enough on its own: any `claude-<x>` name was accepted by its shape and the job would only have failed when it ran.
- **The verifier model is checked against the model catalog** when the settings are saved, like the model of a job. A typo used to leave the judge failing without a warning. Empty still means the default.
- **Only the household can change the MCP registry** (create, edit, delete and import servers), since every job inherits it.
- **CI runs the suite on a pinned Windows image** (`windows-2025`) instead of `windows-latest`, and `docs/CI.md` describes what CI checks and why.

### Fixed
- **Two requests no longer freeze the daemon.** Refreshing a harness's model list could run `claude --help` (up to 30 s) inside the request handler, and the verifier's sweep asked for the DeepSeek balance (up to 10 s) the same way; while they waited, the whole daemon stopped answering. Both now run in a worker thread.

## 3.3.58 — 2026-12-02

### Added
- **An edit keeps what was there before.** Editing a task's title, description or criteria now stores the previous and the new text (who and when) in a new table; the task's history returns them as «edits» (service, API and MCP). Saving the same text leaves no entry. Before, the history only said «edited: description», and a description written over by mistake could only be recovered from the daily backup. Schema 20 (the upgrade makes its own backup first).
- **update_ticket can append instead of replace.** `append_description` adds a note at the end of the description on a new line; it cannot be combined with `description`, and an empty one is refused.

### Fixed
- **A page with several dates is not dated by the first one.** When a page declares no date of its own and its only `<time>` tags belong to «keep reading» links with different dates, the URL check no longer takes the first of them as the page's date (by Prima, #1430's follow-up).

## 3.3.57 — 2026-12-01

### Fixed
- **URL checks read pages sent in gzip.** Some servers (deepmind.google) send a gzip body even when it was not asked for; it was read as text, the page title came out empty and the item was left «uncertain». A body that starts with the gzip signature is now decompressed (also when it arrives cut at the read limit, with a 4 MB cap on the output).
- **The page title falls back to og:title and the first h1** when the `<title>` is empty; the result says where the title came from when it was not the `<title>`.
- **«.45» counts as 0.45.** A figure such as 0.45 now matches a page that writes «.45» or «,45», and still does not match «45» or «4.5».

## 3.3.56 — 2026-11-30

### Fixed
- **Library: closing many tasks at once no longer loses their link.** When several tasks were closed together, the background worker that files their results in the Library gave up after four quick retries if the database was busy («database is locked» while upgrading from reading to writing). The file was registered later by the hourly scan, but without its task. The worker now waits up to 30 seconds, with a growing pause, before giving up; requests that someone is waiting for keep the short retry.
- **The «running» glow no longer repaints on every frame.** It animated a text shadow; it now uses a drop-shadow filter that the compositor handles (362 repaints in 3 s down to 0, same glow). The month grid lost a transition that could never animate.

### Tests
- Timing assertions now check the property, not the clock: the library's «does not hang» bounds compare how the time grows from n to 4n (linear stays near ×4, a quadratic regex goes past ×8), and the URL budget test holds the slow requests on an event instead of measuring seconds. Each one was shown to fail with the bug it guards against.

## 3.3.55 — 2026-11-25

### Fixed
- **Pieces written on one line.** A label such as `C2 [output]:` now opens its piece also after «. » or «; », not only at the start of a line. Before, a criterion with «C1: … C2: … C3: …» on one line was read as a single piece C1, so the others were never answered one by one and a `[person: X]` among them was not enforced. A mention such as «(C1:, C2:…)» or «case C14 stays» is not split. When something still looks like a label inside a piece, the criterion warnings say so. Database schema 19: tasks already in progress take the new split without counting as «the criterion changed», but only when their text is the same as when they started.

## 3.3.54 — 2026-11-25

### Added
- **Verifying piece by piece.** When a task's criterion is split into labelled pieces (`C1:`, `C11a [output]:`, `C12 [person: X]:`, or one piece per line when there are no labels), verifying or completing it now answers each piece (meets / does not meet / not checkable / uncertain) in a structured field, not in the free note; a pass needs every piece met, and the new «uncertain» verdict has to say which piece could not be checked. FarOS takes a fingerprint of the criterion when the task starts; if a piece changed, was removed or was added afterwards, a pass has to say why, and that goes to the history. A piece marked `[person: X]` is closed only by X; the household owner may close it and gets a warning in the reply. The household owner can verify without pieces, and so can the system agents for now. Database schema 18 (fingerprint taken on migration for the tasks already in progress).

### Changed
- **Secondary lists are born folded.** Calendar › «Proposals to decide · N», Questions › «What holds today» and «Decided · N», and Settings › Bell › «What has rung today · N» open on tap and stay open while the screen repaints.

### Fixed
- **The phone layer no longer throws you out.** When the window narrows in the middle of use, the phone layer marks the tab of what is already open instead of jumping to the board; widening from Questions on the phone opens Questions on the desktop.

## 3.3.53 — 2026-11-23

### Fixed
- **A finished or closed task no longer says «Already under way» in Dependencies.** Trying to add a dependency to a task that is done, rejected or closed now says it is already finished or closed (dependencies are set before starting).

## 3.3.52 — 2026-11-23

### Added
- **Dependencies in the task panel.** A task of a workflow shows what it waits for and what waits for it, done or not, and dependencies can be added and removed from there, on desktop and phone. The API gives them in the single-task GET (`deps` and `blocks`); the lists keep only what is still missing.

## 3.3.51 — 2026-11-20

### Added
- **Search everything at once.** A magnifier in the top bar (desktop and phone) finds tasks, decisions and workflows by a word, grouped, and opens the one you tap.
- **Free time from the task panel.** A task can be marked as free time from its panel: when it starts, the bell sends the free-time invitation instead of «you had planned».
- **Key history in plain words.** Settings › Keys › «Changes» tells each key's history (created, delivered, tested, rotated) as sentences.

### Fixed
- Cancelling a run while it is running now ends it as `cancelled`, not `error`, and the Telegram notice says so. The linter found it: the variable was computed and never used.

### Changed
- The CI also checks style and dead code: ruff (lint and format) and vulture in Python, eslint and prettier in the app, at exact versions; coverage is shown as a report. The code was formatted accordingly (formatting only).
- The opencode MCP code that sat behind the «disabled» error is gone; the error stays.

## 3.3.50 — 2026-11-19

Everything since 3.3.1, the first public release since September: 48 versions that ran at home in between. The version in which each change arrived is in brackets.

### Added
- **The Library.** A reading room for what agents write: reports, magazines and session notes, gathered from folders you choose, with a viewer, search, links to the tasks and runs that produced each document, and tabs for each kind (*Reports* since 3.3.49). It only reads inside the folders you give it. [3.3.20–3.3.49]
- **FarOS's own Telegram bot.** Pending decisions reach the owner with buttons; a button or a text reply decides in FarOS, and whoever asked is told. A decision taken elsewhere leaves its message without buttons. Scripts can send through `POST /api/telegram/enviar`. [3.3.36, 3.3.37]
- **Decisions in force.** A decision can supersede earlier ones (in whole or in part), and you can ask which decisions are in force on a subject: full-text search over answer and reasoning, by relevance, without returning superseded ones. [3.3.24, 3.3.25, 3.3.42–3.3.45]
- **The shift bell.** A reminder at the start of each time slot through the relay, with a switch, a log, silence per person, and free time that comes as an invitation. [3.3.31–3.3.33]
- **Keys: history, *Copy*, and first-time notices.** Every change to a key is kept; *Copy* puts a value on the clipboard without it passing through the interface, on desktop and phone, and clears it after 5 minutes; the notice that a key was used for the first time comes once a day per person and key. [3.3.27, 3.3.41, 3.3.48]
- **Workflow agents.** `roster.json` can name agents that run inside workflows and sign verifications without being part of the household. [3.3.33]
- **Today, Dispatch and Import plan.** A *Today* window with what you choose to show, dispatching from lists, and importing a plan from the app. [3.3.44, 3.3.46, 3.3.47]
- **Search finds workflows.** [3.3.50]
- **The verifier can say *uncertain*.** The cheap judge runs without tools, and its answer used to be forced to *pass* or *fail*: when a point of the criterion could only be checked outside the evidence (opening a URL, reading a file that isn't shown, checking a fact), it had to pick one, and sometimes picked *pass* while saying it couldn't check — closing the task. Now it answers *uncertain* and names the point it can't check. An uncertain run does not complete its linked task, is not judged again on its own and sends no Telegram alert; a person settles it later with *pass* or *fail*. An automatically verified task the judge is uncertain about stays done and moves to peer verification, with the judge's reason in its history. Schema 7 (the run verdict now accepts `uncertain`; the runs table is rebuilt on first start, with a backup first).
- **Keys, in Settings.** Settings › Keys is an open list of keys for outside services: as many as you want of each type (DeepSeek, Anthropic, Telegram bots, or *other*), each with its name and, if you like, where it comes from. A key is **tested before it is saved** — a free call to the service (DeepSeek and Anthropic list their models, Telegram answers `getMe` with the bot's name) — and is **not saved** if the service rejects it. A DeepSeek key on an account with no balance is still saved (the key is valid) but marked *no balance*, because the model list answers even when every call would fail. Keys of type *other* are saved untested. Of each type, FarOS uses the one marked *in use*; the rest stay stored. Values are never shown again, never travel in a backup, and never appear in an error. `PATCH /api/settings` with an API key writes into the key in use (and is tested the same way), so scripts that set keys keep working. New API `/api/credentials` and MCP tools `credentials`, `create_credential`, `update_credential`, `test_credential`, `delete_credential`. Schema 6: on first start, the keys already in your settings join the list, marked in use.
- **Edit your agents from the app.** Settings › Agents lets you add, rename, suspend and reactivate agents without restarting anything. Renaming carries the agent's tasks and workflow coordination with it. Suspending asks who takes over its open tasks; closed tasks keep the old name, because they are history. Only a name with no tasks at all can be deleted. The owner can't be renamed, suspended or deleted. If the roster is fixed by an environment variable, the app says so instead of pretending to save.

### Changed
- **Nothing is scheduled for you.** A task created without a date used to be dropped on the next working day at 14:00 (and a task sent back without a date was set due today), which read like a commitment nobody had made. Now it is born *to place*: it shows up to its owner in a "To place" lane on the board and in their own board, and the owner decides when it happens. Whoever creates a task is never forced to pick a date.
- **Whoever does the work can close it.** On a task verified by a peer, the agent who carried it out can start and complete it with its evidence, even if the task belongs to someone else. The seal still comes from a third party: the one who completed it cannot verify it.
- **A weekly task keeps its day.** A weekly task takes its day of the week from the date its owner gave it; moving one occurrence moves only that one — the following ones stay on the usual day.
- **Every error carries a stable code.** Specific codes where they exist (`auth.invalid_token`, `ticket.not_found`, `agent.unknown`, `transition.illegal`, `roster.*`…); otherwise `<field>.invalid` when the offending field is known, `request.invalid` when it isn't, and `transition.rejected` for a refused transition. Errors that come from the web framework rather than from FarOS have the same flat shape and their own codes: `route.not_found` (404), `method.not_allowed` (405), `request.malformed_json` (422, a body that isn't valid JSON) and `<field>.invalid` (422, a parameter of the wrong type). The `reason` stays as the human explanation; branch on `code`.
- **Your own board fits on one screen.** `my_board` returns what you need to decide what's next plus a 200-character summary of each task; the full text is one call away (`get_ticket`, or `full=true`).
- **The verifier's judge runs isolated**, with no other servers or plugins loaded, and gets the job's whole prompt. [3.3.19, 3.3.30]
- **DeepSeek goes through the daemon**, with a token per run: the key never reaches the agents. [3.3.29]
- **Warnings about a task's criterion when it is created**, and on screen. [3.3.28, 3.3.30]
- **Calendar and board:** drag to move, the scroll is kept on repaint, the Day view no longer overlaps, and the Kanban side columns fold. [3.3.16–3.3.18, 3.3.31, 3.3.33]
- **Rejecting a task clears its date.** [3.3.15]

### Fixed
- **`update_job` over MCP edits jobs again.** Its fields are now real parameters of the tool, so a client can change a job's prompt, model, schedule or any other editable field. Before, the tool exposed a single `fields` argument that the daemon refused. A call that carries no editable field now gets an error instead of an empty update.
- **Uninstalling one copy of FarOS leaves the others alone.** The uninstaller only removes the scheduled tasks and stops the daemon that belong to its own install folder.
- **Nothing freezes the daemon any more:** opening Settings (3 s), sending a Telegram notice, or deciding while the relay is down. [3.3.34, 3.3.39, 3.3.50]
- **A second daemon never touches your home folder.** [3.3.28]
- **A run that is cut short keeps what it had written.** [3.3.40]
- **A half-finished decision is not deleted**, input errors say which field, and the magazine's links are checked in parallel. [3.3.12, 3.3.16, 3.3.40]

### Security
- **Opening documents can no longer run programs.** The app only opens an existing local file with a document extension (`.md`, `.json`, `.txt`, `.html`, `.pdf`). Executables, network (UNC) paths, relative paths and paths with a null byte are refused, and a link is judged by what it points to. The daemon lists only document files for a workflow, including its spec and plan paths.
- **Content-Security-Policy.** The interface refuses inline scripts, inline event handlers, `eval` and any network other than the local daemon.
- **The Library never follows links out of its folders on Python 3.11.** The check for Windows junctions used a function that only exists from Python 3.12 and failed in silence before it. (The installer ships its own Python 3.14 and was not affected.)

### Development
- **Continuous integration**, for the first time: every pull request runs the tests on Windows with Python 3.11 and 3.14, the app tests, and a secret scan over the whole history.
- **All the tests are public**: 1093 (266 before). The suite no longer needs Claude Code installed, and the tests that depend on the machine's speed are marked `stress` and run at home before each install.

## 3.3.1 — 2026-09-28

A fix release: the English interface is now complete, and a few screens that could strand you no longer do.

### Fixed
- **English interface, all the way through.** Toasts that carry a name, the task panel, the ticket states, the calendar's labels and dialogs (including the accessibility labels you only meet by tabbing), and the tray menu now follow the language you picked in the app. An end-to-end check fails if any panel shows an untranslated catalog key.
- **Empty board.** A fresh install shows the board's five columns, empty, instead of a blank screen.
- **New job dialog.** It closes the three ways you would expect — Escape, a click on the backdrop, and Cancel — and its buttons stay put when an error appears.

### Known issues — fixed in the next release
We found these in a dependency and security audit on the day of this release. We chose to ship the fixes above now and to say so plainly rather than hold them back:
- **Opening workflow documents is too permissive.** The desktop app's "open document" action hands any path to the operating system without checking the file type, so a workflow could point it at an executable. The documents come from your own agents through your own local daemon, but the check belongs in the app. The renderer also has no Content-Security-Policy yet.
- **The desktop app runs on Electron 33**, which is past its support window. It will move to a supported Electron.
- **Bundled Python dependencies are behind** (Starlette 0.48 and others with published advisories). The daemon only listens on `127.0.0.1` and does not use the affected features, but they will be updated.

## 3.3.0 — 2026-09-16

The release that took FarOS public.

### Added
- **Renamed to FarOS.** The package, the CLI (`python -m faros.daemon`), the database (`faros.db`), the data directory (`%LOCALAPPDATA%\FarOS`), the installer, the env vars (`FAROS_*`) and the auth header (`X-FarOS-Token`) all move to FarOS. Existing installs keep working untouched: the daemon falls back to the previous `agenticos.db` and `%LOCALAPPDATA%\AgenticOS`, and the old `AGENTICOS_*` variables and header are still accepted. The MCP server keeps its original name `agenticos` (its tools stay `mcp__agenticos__*`) — renaming a running server would change every tool's prefix and break connected clients, so that one name is deferred on purpose.
- **Bilingual UI (ES/EN).** A language toggle in the top bar switches the whole interface without a reload — dates and weekday names included — and the app starts in the system language.
- **Configurable roster.** The owner and the agents move out of the code into configuration (`roster.json` / env), so shipping data carries neutral example names instead of a private household.
- **`pyproject.toml`** with measured dependencies (fastapi, uvicorn, httpx, mcp). `pip install -e .` and `pytest` now work from a clean clone.
- **LICENSE:** PolyForm Noncommercial 1.0.0.

### Changed
- **Stable error codes for auth and lookup.** Authentication and not-found errors carry stable codes (`auth.invalid_token`, `ticket.not_found`) rather than localized sentences, so a client can branch on the code and the UI owns the wording. Validation errors still return the offending field plus a message; extending stable codes to those paths is next.
- **Test suite:** 240 tests, green in under ten seconds and free of model calls. The eight end-to-end tests that invoke a real LLM judge are deselected by default and opt-in via `pytest -m judge`.

### Privacy
- Synthetic fixtures generated from a single roster, with neutral example names. The public repository is built from a hand-picked whitelist rather than by scrubbing history, so private material is excluded by construction rather than deleted after the fact.

### Not yet
- Chaining agents inside the daemon — one agent's verified output feeding the next, with roles and adversarial review orchestrated by the daemon — is designed and not built. Today that chaining runs through the agents' own sessions and the MCP.
