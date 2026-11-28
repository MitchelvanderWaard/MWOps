# MWops: a harness for coding agents

A thin layer around Claude Code: one session per ticket, a gate that decides, and a test set to measure
whether a change pays off. Everything is Python without extra packages.

## Installing

On Windows, in PowerShell:

```powershell
irm https://raw.githubusercontent.com/MitchelvanderWaard/MWOps/main/install.ps1 | iex
```

On Linux, in a terminal:

```bash
curl -fsSL https://raw.githubusercontent.com/MitchelvanderWaard/MWOps/main/install.sh | bash
```

Both installers ask before they install anything. What each one does, and how to start MWops afterwards, is
under [Installing on Windows](#installing-on-windows) and [Installing on Linux](#installing-on-linux).

## Installing on Windows

Open PowerShell and run:

```powershell
irm https://raw.githubusercontent.com/MitchelvanderWaard/MWOps/main/install.ps1 | iex
```

The installer asks before it installs anything, and running it again repairs or updates an installation.

1. It installs what is missing: Git and Python 3.14 (with `winget`) and Claude Code (with its official
   installer).
2. It downloads MWops to a folder you choose; the default is `MWops` in your user folder.
3. It creates a shortcut on the Desktop and one in the Start menu, each only if you say yes.
4. It sets up remote access if you say yes (see *Remote access* below).
5. It tests Claude Code. First whether it is signed in; when it is not, it offers to start the sign-in
   (`claude auth login`, your browser opens). Then it asks Claude one short question, the way MWops starts
   its sessions, to see that the sign-in, your plan or credit and the connection work together. That question
   uses a very small part of your plan or credit; `-NoClaudeTest` leaves it out. A failed test is a warning with
   the reason Claude Code gave: the installation stays, and running the installer again repeats the test.
   With the answer it shows how much of your plan limits is left and when they reset (see *The usage limit of
   the subscription*).
6. It offers to start MWops.

You need Windows 10 (1809 or later) or Windows 11, and a paid Claude plan or an API key for Claude Code. The
installer cannot sign in for you: that happens once, in your browser.

### Starting MWops

Use the shortcut. Each start does this, in a window that stays open:

1. If MWops is already running, it only opens the page.
2. It pulls the latest version from git. Without a connection, or when you changed a file that the update also
   changes, it says so and starts the version you have; it never throws away your changes. While sessions from
   an earlier start are still running, the update waits for the next start.
3. It checks that Python, Git and Claude Code are there, and installs new Python packages when
   `requirements.txt` changed (into `.venv` in the install folder). It also warns when Claude Code is not
   signed in; that check reads what is stored on your computer and sends nothing to Claude. MWops still
   starts, and you can sign in with `claude auth login` while it runs.
4. It starts the server and opens `http://127.0.0.1:8765/` in your browser.

Closing the window stops the server. Without a shortcut, or for another port:

```powershell
powershell -ExecutionPolicy Bypass -File "$env:USERPROFILE\MWops\launcher\start.ps1" -Port 8770
```

`-NoUpdate` skips the update and `-NoBrowser` leaves the browser closed.

### Remote access

The page can also be opened on a phone or another device on your home network. The installer asks whether you want that, and
whether that device may only watch or may also use the buttons. If you say yes, it does two things:

- It creates a second shortcut, *MWops (remote)*, next to the normal one. The normal shortcut keeps starting
  MWops for this computer only; remote access is on only when you start with the second one. Its window shows
  the address to open on the other device. Without a shortcut: add `-Remote view` or `-Remote control` to the command above.
- It creates one rule in Windows Firewall, *MWops remote access (TCP 8765)*: inbound TCP on that port, to the
  Python that runs MWops, from devices on the local network only. Windows asks for administrator rights for
  this step and for nothing else.

The rule covers networks that Windows marks as Private. If Windows marks your home network as Public, the
installer says so and asks whether the rule may cover Public networks too; the other way is to set the network
to Private in Windows Settings, under Network & internet.

Because the rule names both the port and the program, it stops matching when Python moves to another folder,
for example after a new Python version. Each start with the remote shortcut therefore checks the rule, without
changing anything, and the window says what is wrong and shows the command that repairs it:

- there is no rule for the port, or it was switched off;
- the rule is for another Python than the one MWops now runs with, or for one that is gone;
- the rule covers Private networks only and Windows marks the network you are on as Public;
- another rule blocks this Python (a blocking rule wins from every rule that allows).

To add remote access later, run the installer again. To check, create or repair, widen, or remove the rule
yourself:

```powershell
powershell -ExecutionPolicy Bypass -File "$env:USERPROFILE\MWops\launcher\firewall.ps1" -Check
powershell -ExecutionPolicy Bypass -File "$env:USERPROFILE\MWops\launcher\firewall.ps1"
powershell -ExecutionPolicy Bypass -File "$env:USERPROFILE\MWops\launcher\firewall.ps1" -Public
powershell -ExecutionPolicy Bypass -File "$env:USERPROFILE\MWops\launcher\firewall.ps1" -Remove
```

Add `-Port 8770` for another port; the rule is for one port. The script takes the Python the launcher starts;
`-Program` names another one. How pairing works, and what to check when the
other device gets no answer, is under *Watching on your phone* further down.

### Where your own files are

Your projects, tickets, run logs, test sets and research live in the install folder, next to the code
(`projects/`, `tickets/`, `runs/`, `evals/`, `kennis/`; see *Folders*). Git ignores all of them, so an update
never touches them and they never end up in the MWops repository. A new installation has no project yet: add
one on the page, or see *Research, step 3: creating a project*. Keep the project folder itself outside the
install folder.

## Installing on Linux

Open a terminal and run:

```bash
curl -fsSL https://raw.githubusercontent.com/MitchelvanderWaard/MWOps/main/install.sh | bash
```

The installer does the same as the one for Windows: it asks before it installs anything, and running it again
repairs or updates an installation.

1. It installs what is missing. Git comes from the package manager of your distribution (`apt`, `dnf`, `pacman`
   or `zypper`; `sudo` asks for your password). Python 3.14 comes from the package manager too when it has one;
   when it has not (Ubuntu 24.04, for example), the installer offers to install Python in your user folder with
   [uv](https://docs.astral.sh/uv/), without administrator rights. Claude Code comes from its official installer.
2. It downloads MWops to a folder you choose; the default is `MWops` in your home folder.
3. It creates the command `mwops`, a shortcut on the Desktop and one in the application menu, each only if you
   say yes. The command is a small script in `~/.local/bin`. When that folder is not on your `PATH`, the
   installer says so and offers to add it in `~/.bashrc` or `~/.zshrc`; the command then works in every terminal
   you open after that. The shortcut opens a terminal window. Some desktops ask once whether a new shortcut on
   the Desktop may be started.
4. It sets up remote access if you say yes (see below).
5. It tests Claude Code and shows your plan limits, the same way as on Windows.
6. It offers to start MWops, in the terminal you are in.

Options go after `bash -s --`, for example `curl ... | bash -s -- --no-start`: `--install-dir DIR`,
`--no-command`, `--shortcuts ask|both|desktop|menu|none`, `--remote ask|no|view|control`, `--no-firewall`,
`--no-claude-test`, `--no-prompt` and `--no-start`. `MWOPS_DIR` and `MWOPS_REPO` work as on Windows.

Tried on Ubuntu 24.04 and 26.04. The steps that install Git and Python with `dnf`, `pacman` and `zypper` have not
been run yet.

### Starting MWops on Linux

Type `mwops` in a terminal, or use the shortcut. An installation from before the command existed gets it by
running the installer again. Without the command:

```bash
bash ~/MWops/launcher/start.sh
```

Each start does what the start on Windows does: open the page if MWops is already running, otherwise update,
check the tools, install new Python packages and start the server on `http://127.0.0.1:8765/`. Closing the
terminal window or Ctrl+C stops the server. Options go after either form: `mwops --port 8770` takes another
port, `--no-update` skips the update and `--no-browser` leaves the browser closed. On a computer without a desktop the window shows the address instead
of opening a browser.

MWops starts Claude Code as a program, and uses what is there when that works. Only when it does not, each
start falls back on the settings of your shell (`~/.zshrc`, `~/.bashrc`), in this order:

1. **The program as it is.** Signed in, and nothing in your shell that changes it: MWops asks nothing and uses
   it.
2. **What your shell exports.** A shortcut on the desktop does not read `~/.zshrc` or `~/.bashrc`, so a key that
   is exported there is missing. When Claude Code is not signed in, the launcher takes over the variables of
   Claude Code those files export (the ones that start with `ANTHROPIC_` or `CLAUDE_CODE_USE_`, and
   `CLAUDE_CONFIG_DIR`).
3. **Last resort: an alias or function named `claude`.** One that adds a key or an address, such as
   `alias claude='ANTHROPIC_API_KEY=... claude'`, exists only inside the shell: `claude` works when you type it
   and fails when a program starts it. A stored sign-in that has expired still counts as signed in, so only a
   real question tells which works. The launcher asks Claude one short question with the program as it is; if
   that answers, the alias is not used. If it fails, it asks once more with what the alias adds and uses that
   when it answers. This costs one or two short questions per start, and only for someone with such an alias.

The window says what it used and names the variables, never their values. The better fix for the last case is to
export the variable in the settings of your shell, so that every program gets it. A key that is only a variable
without the word `export`, and is not used by an alias or function either, reaches no program.

An MWops that is already running keeps the sign-in it was started with: a new start only opens its page. After
changing the key or signing in differently, stop MWops first (Ctrl+C in its window) and start it again.

When a session says that Claude Code is not signed in while `claude` works in your terminal, this shows what
MWops and Claude Code see: the sign-in and its kind, the names of the Claude Code variables that are set, whether
a running MWops was started without them, the answer to one short test question, and the sessions that ended
with an error. It changes nothing and never shows a key:

```bash
bash ~/MWops/launcher/check.sh
```

### Remote access on Linux

The installer creates a second shortcut, *MWops (remote)*; without a shortcut, type `mwops --remote view` or
`mwops --remote control`. The window shows the address to open on the other device.

Linux has no firewall that is the same everywhere. `launcher/firewall.sh` knows two: `ufw` (usual on Ubuntu and
Debian) and `firewalld` (usual on Fedora and openSUSE). When one of them is active, the installer creates rules
that allow inbound TCP on port 8765 from the private IPv4 ranges only (`10.0.0.0/8`, `172.16.0.0/12` and
`192.168.0.0/16`: the addresses a home network hands out); `sudo` asks for your password for that. When neither is
active, nothing is changed, and another firewall on the computer (your own `nftables` rules, for example) has to
allow the port itself. Unlike the rule on Windows, these rules are not tied to one kind of network or to one
program: remote access is on only while MWops runs from the remote shortcut.

Each start with the remote shortcut checks the rules without changing anything. Reading the rules of `ufw` needs
administrator rights, so there the window can only say that it could not look. To check, create or remove the
rules yourself:

```bash
bash ~/MWops/launcher/firewall.sh --check
```

```bash
bash ~/MWops/launcher/firewall.sh
```

```bash
bash ~/MWops/launcher/firewall.sh --remove
```

Add `--port 8770` for another port.

## Folders

| Folder | Contents |
| --- | --- |
| `harness/` | the code |
| `projects/` | one profile per project |
| `tickets/<project>/` | tickets; `tickets/TEMPLATE.md` is the template |
| `evals/<project>/<task>/` | the test set: `ticket.md`, `task.json`, `hidden/` (hidden checks), `solution/` (reference solution) |
| `runs/` | ledgers: `tickets.csv`, `evals.csv` and per run the prompt, the session result and the full logs |
| `kennis/<project>/` | research per tag: one dossier per topic, one foundation, `index.md` and `tags.json` (see *Research per tag*) |

## Running a ticket

```
python harness/harness.py new    --project myproject T-002 "Short title"
python harness/harness.py intake --project myproject tickets/myproject/T-002.md
python harness/harness.py run    --project myproject tickets/myproject/T-002.md
python harness/harness.py costs  --project myproject
```

1. `new` makes a ticket from the template. Fill in the goal and the acceptance.
2. `intake` is required for every new ticket (`intake: nodig` in its header): a session that may only read
   fills in what kind of task it is and puts the questions it cannot settle itself under *Open vragen* (open
   questions). A ticket made on the page, by the planner or from a proposal in *Ask* gets its intake by itself;
   after `new` you start it once the goal and acceptance are there. See *The intake is required*.
3. Answer the questions on the ticket's page (`ui`): the answers go under *Antwoorden van de eigenaar*
   (answers from the owner) and the questions leave *Open vragen*. Then you approve the ticket (status
   `klaar`, ready), or let the intake do another round with your answers. Without the page: work the answers
   into the ticket yourself, empty *Open vragen* and set `status: klaar`. `run` refuses a ticket that is not
   ready, and one whose intake is still due.
4. `run` starts one session with the model of the first rung. After that the harness runs the gate itself.

Outcomes of `run`:

| Code | Meaning |
| --- | --- |
| 0 | the gate passed; the harness has committed the changes (`auto_commit`, on by default), or nothing with `--no-commit` |
| 4 | the run waits for you: the session has questions (`answer`, see "Epics, questions and commits") or a protected file has to be changed (`allow`, see "Permission for protected files") |
| 1 | no rung got through the gate; the changes of the last attempt are still in the working folder |
| 2 | the ticket is not ready to run |
| 3 | the agent reports a blockage (the ticket contradicts itself or a test); there is no escalation |

After a failed gate the same session gets `fix_rounds` fix rounds with the trimmed error output. If that
still does not work, the next rung of `ladder` starts in a new session with a short handover.

## The gate

`python harness/harness.py gate --project myproject` runs the steps from the profile and prints only passed
or failed plus the error lines; the full output is in a log file. Before every ticket session the harness
records the protected files:

- `protected`: existing files that may not be changed or deleted. New files are allowed.
- `append_only`: JSON lists to which items may be added, but whose existing items may not change or disappear.
- The gate's own checks (every `catalog` under `select`, and a step's `protected`) are protected
  automatically; see "The gate's checks are protected automatically".
- If a ticket has to change a protected file on purpose, put the path in `mag_wijzigen` (may change) of that
  ticket. The session gets to read that as an exception. Do this for every ticket that changes behaviour an
  existing check relies on; otherwise the ticket conflicts with that check and a session rightly reports a
  blockage.

If a protected file has been touched, the gate fails without running the steps. Since 19 November 2026 that
no longer makes the ticket `geblokkeerd` (blocked) or `gezakt` (failed): it becomes `wacht op toestemming`
(waiting for permission) and you decide (see "Permission for protected files"). A session can also report
this in advance.

### No secrets in git

Every gate of every project also checks for secrets, whatever the profile says and also when `gate` is empty.
It runs before the steps and looks at the files that would be committed: what the run changed, or, when the
gate is started on its own, everything that differs from the last commit and that git does not ignore. If it
finds something, the gate fails at `geheimen` (secrets) without running the steps, and the session gets a fix
round like after any other failed gate. It finds two kinds of things:

- a file whose name says it holds secrets (`.env`, `.env.local`, `*.pem`, `*.key`, `id_rsa`, `credentials.json`,
  `secrets.yaml`, ...) and that git would commit. An example next to it (`.env.example`, `*.sample`,
  `*.template`) is fine;
- a line that looks like a real credential: a private key, a token or key from GitHub, GitLab, AWS, Anthropic,
  OpenAI, Slack, Stripe, Google, npm, PyPI or SendGrid, a password in an address
  (`postgres://user:password@host`), or a literal value for a field named like `password`, `api_key`, `secret`
  or `access_token`.

The way to fix a finding is the same every time: the code reads the value from an environment variable or from
a local file that `.gitignore` lists, and only an example with a placeholder value is committed. A file git
already tracks comes out with `git rm --cached <file>` (the file itself stays). Ticket sessions get this as a
rule in their prompt; the test set does not, so its prompt stays the same.

- The result names the file, the line and the kind of secret, never the value: it goes to logs, the session
  and the page.
- Fake values in tests pass when they say so: `test`, `fake`, `dummy`, `example` or `placeholder` in the value.
  A reference such as `${API_KEY}` or `os.environ[...]` is not a secret.
- A finding that is wrong goes in `secrets_allow` of the profile (patterns of paths). Only the owner can do
  that; a session reports it as a blockage.
- The harness also checks right before it commits itself (`commit`, the automatic commit after a passed gate,
  and merging a ticket's own branch), and then refuses, also with `--force`: a secret that was committed once
  stays in the history, even after it is removed.
- A project folder that is not a git repository commits nothing, so there is nothing to check.
- Binary files, files over 2 MB and files that go through Git LFS are not read.

Code: `harness/leaks.py`. Tested with `staging/werkmappen/proef/proef_geheimen.py` (50 cases, no tokens), and
over every tracked file of two existing projects (about 1,500 files) without a false finding.

### Progress of the gate

While the gate runs, the conversation next to the ticket shows a box *Poort* (gate) with the state of each
step: `wacht` (waiting), `bezig` (running, with the time counting up), `geslaagd` (passed), `gezakt`,
`overgeslagen` (skipped) or `niet gedraaid` (not run), and at the top which step out of how many it is at.
The protected files are its first line. The box stays in the conversation afterwards, before the line with
the result. The ticket's page and the block *Bezig* (busy) on the overview say in one line where the gate
is. If the run stops while the gate is running, it says *Poort afgebroken* (gate aborted).

- The gate writes this next to its logs in `<session>_gate_voortgang.json`, and the output of a step already
  goes to its log file while it runs (the link *log* in the box). Before, the log only came afterwards.
- A step can have `items`: the box then also shows the parts of that step (for example its individual
  checks), with a bar, how many are done, which one is running now and, for a failed one, the reason. `line`
  is the pattern of the line the step prints when a part is done (groups `name` and `result`, and `note` if
  it is there), `ok` the results that count as passed, `again` the pattern of the line that says which parts
  run again (group `names`). The names come from the selection or from the step's `catalog`; the first part
  without a result counts as the part that is running now. A pattern is applied per line.
- For this, a wrapper script around a project's own check script has to pass on each line at once instead of
  everything at the end; the output itself stays the same.
- The box appears for runs started after this change (20 November 2026), and on the page after it has been
  restarted.

## Measuring with the test set

```
python harness/harness.py selftest --project myproject
python harness/harness.py eval     --project myproject --variants basis,kleine-toolset --repeats 3
python harness/harness.py report   --project myproject
```

- `selftest` uses no model: the bare baseline must fail and the reference solution must pass. Run this after
  every new task.
- `eval` runs every task in a fresh copy of the project. The checks from `hidden/` only go in after the
  session is done. Variants are in the profile and may override any setting (model, effort, toolset, extra
  prompt); that is how you switch one component on or off.
- `report` shows per variant the pass rate, the cost per run and the cost per passed task, plus the paired
  difference from the baseline and the margin on it.
- `--split dev` or `--split heldout` selects a part of the tasks. Never use `heldout` to tune anything.
- `--label <name>` gives the measurement a name. If a measurement stops halfway, start the same command
  again with the same label: runs that are already in `runs/evals.csv` are skipped.
- A measurement stops without booking the run if the environment is not free (`eval_before`), if the logs of
  a run show a disturbance from outside (`eval_invalid`) or if the session itself never got going (limit
  reached, connection lost).
- Per run, `runs/<project>/_eval/<label>/<task>/<variant>-<n>/` holds: the prompt, the session's answer, the
  logs of the check, the transcript (`transcript/`), what the session changed (`changes.diff` and
  `new_files/`, only for a working folder with git) and the folders from `eval_keep` (`kept/`).
- In a fixed working folder the harness wipes, before every run, the memory that Claude Code itself keeps
  for that folder, and moves the transcripts of earlier sessions to the log folder. A session may not read
  in the log folder.

## A profile

The most important fields in `projects/<name>.json`; the defaults are at the top of `harness/common.py`.

| Field | Meaning |
| --- | --- |
| `root` | project folder |
| `description` | what the project is, as you stated it when creating it; already filled in in the form *Nieuw onderzoek* (new research). No session gets to read it otherwise (see *Research, step 3*) |
| `ladder` | rungs of model and effort; the first is the default |
| `route` | labels that make a ticket start on a higher rung |
| `budget_usd` | ceiling per session (on a subscription an estimated amount) |
| `limit_wait_h` | how long a run waits at most when the usage limit of the subscription is used up (default 6) |
| `fix_rounds` | fix rounds in the same session |
| `allowed_tools` | what an unattended session may run; everything else is refused. The prompt of a ticket session names the git commands that are listed here (see *Command rules*) |
| `command_hint` | an extra line for this project in the block *Commands in this run* of a ticket session; the test set does not get it (see *Command rules*) |
| `pack` | a context pack per ticket in the prompt of a ticket session: what earlier tickets decided and built; `true` or `{"chars": 8000, "tickets": 3, "docs": ["docs/*.md"]}`, off without this line (see *A context pack per ticket*) |
| `lookup` | the list of the project's tickets in the prompt of a ticket session, and three read-only tools to look up more. Standard for every project and cannot be switched off (an older `false` no longer counts); `{"chars": 4000}` only sets how long the list may be. The context pack therefore leaves out its decision rows and stage lines (see *The intake is required, and the ticket list*) |
| `intake` | the intake every new ticket gets: `model` (default sonnet), `effort` (medium), `parallel` (how many run at once, 3), `rounds` (rounds with the owner at most, 3); name only what differs |
| `builtin_tools` | restricts the built-in toolset; saves fixed tokens per turn |
| `strict_mcp`, `mcp_config` | load only the named MCP servers |
| `gate`, `protected`, `append_only` | the gate. An empty `gate` lets every ticket pass without a check (see *Research, step 3*); the setup proposes a gate (see *Research, step 4*) |
| `workspace` | for the test set: `copy` or `worktree` (`inplace` is not possible there) |
| `run_workspace` | where a ticket run works: `inplace` (the project folder, the default) or `worktree` (a folder and branch of its own per ticket; see *Tickets in parallel*) |
| `eval_workdir` | fixed working folder for the test set of a large project; every run resets it to the `base` commit of the task |
| `eval_clean` | folders that are cleaned up there before every run |
| `eval_wipe` | folders outside git that are removed there before every run (output of earlier runs) |
| `eval_before` | steps before every run of a measurement; if one fails, the measurement stops |
| `eval_invalid` | patterns in the logs of a run that say the environment interfered; the run then does not count |
| `eval_keep` | folders from the working folder that are kept with the logs of the run after the check |
| `eval_after` | steps that run after every check, also when it fails |
| `research` | settings for research per tag: `model`, `effort`, `budget_usd` and `timeout_s` per session, `parallel` (tags at the same time), `max_tags`; name only what differs (see *Research per tag*) |
| `ask` | asking questions: the model the page preselects (`model`, default sonnet) and `effort` (medium). No ceiling and no time limit; if you do want a bound, set `budget_usd` or `timeout_s` (see *Asking questions*) |

A task may override settings in `task.json` under `profile` (for example `gate_hint`), and gives with `base`
the commit it starts on.

## Setting up a large project

The profile of a large project can use the project's own scripts as its gate: one for the build and one for
the checks, each through a small wrapper in `projects/` that turns the result into an exit code. Nothing in
the project folder has to be changed for that.

By default Windows does not allow PowerShell scripts. Since 19 November 2026 (a decision of the owner) the
harness starts its own scripts with the script policy switched off for that one call: every step that begins
with `powershell` gets `-ExecutionPolicy Bypass` (in `gate.py`), and a session that may start the fixed
script from `allowed_tools` gets the setting in its own environment (in `run.py`). It applies only to those
processes and what they start; the setting of Windows itself stays as it is. Because of that the gate also
works from an ordinary terminal and from the overview page, and measurements can start from an ordinary
terminal as well. Verified: the same step started on its own is refused, through the harness it runs.

A flaky existing check makes every gate fail. The wrapper of the checks step can therefore repeat a failed
check once on its own; if it passes then, it counts as passed and the result says that it was repeated. The
checks of the test set do not repeat. The price: a fault that only shows up now and then gets through the
gate more easily.

### A test set for a large project

The test set does not run in the project folder but in a light working folder (`eval_workdir`), for example
`runs/_work/myproject`:

```
python harness/harness.py selftest --project myproject
python harness/harness.py selftest --project myproject --only my-task
```

- The working folder is made by a setup script for the project. On a large Unreal project that script makes
  a git copy of its own of the project (code, settings, the assets from git) and puts everything under
  `Content` that is not in git into it as a hard link to the existing file. That costs no disk space;
  Explorer does count the folder at its full size. Deleting the working folder does not touch the original
  files of the project. Run the script again to take over new commits and new files.
- Every task starts on an old commit (`base` in `task.json`). The harness resets the working folder to it
  and cleans up the folders in `eval_clean`; the build output stays, so only changed code is built again.
- The hidden check of a task can consist of the project's current helper scripts (its check script and what
  that needs), the measuring script from the commit of the fix and one line from the project's list of
  checks. Those helper scripts then have to work on the oldest base commit of the test set too.
- Where a commit contains several fixes, the reference solution is narrow: only the lines of that one fix,
  applied to the base commit. A model that only solves the ticket can therefore pass.
- A candidate task drops out when its check also passes on the old code, or when the measuring script gives
  the same result with the old code and with the fix.
- If a ticket asks for behaviour that conflicts with existing checks and the session may not change those,
  a session that reports this and changes nothing gives a correct outcome by the rules of the harness; the
  fault is then in the test set. Give such a task `mag_wijzigen` and an acceptance line about the existing
  checks; the prompt names that exception.
- If only one editor of the project can run at a time (the scripts of an Unreal project may recognise the
  editor by the name of the project file and share one port file), the build step has to refuse as long as
  an editor from another folder is open, and never close that one itself. After every check the harness
  closes the editor of the working folder again (`eval_after`).
- Checks with chance in them (on one project they play with 2% packet loss) can make a single run fail by
  accident. So run every task more than once in a measurement (`--repeats`).
- A run is one session; the gate with its fix round and the next rung take no part in a measurement.
- Against peeking: the working folder contains no names that point to later commits, the output of earlier
  checks is wiped before every run (`eval_wipe`), and a session in the working folder may not read the real
  project folder, the folder `evals` and the logs of earlier runs. If `allowed_tools` allows
  `Bash(python *)`, a session can get around those rules with Python; that is not covered.
- With a small test set (eight tasks, for example) only a large difference in pass rate is visible; cost per
  passed task is the usable outcome.
- The transcript of Claude Code contains every call twice; whoever reads changes back from it has to remove
  the duplicates.

### What an unattended session may run

A trial on 18 November 2026 showed that the PowerShell tool of a session always refuses scripts, whatever
rule is in `allowed_tools`; only single commands such as `Get-Process` go through. The patterns in
`allowed_tools` also have to match how the model writes its commands: in a first run a session wrote
`./scripts/build.ps1` where the profile allowed `powershell -File scripts\build.ps1`, every script was
refused and the code was handed in unbuilt and untested. A session therefore has one fixed command, through
the Bash tool, for example:

```
powershell -NoProfile -File <harness>/projects/myproject_agent.ps1 <verb>
```

For an Unreal project such a script can offer verbs like these:

| Verb | What it does |
| --- | --- |
| `status` | is the editor of this project folder running |
| `rebuild` | close the editor, build and start the editor again |
| `tool <toolset> <tool>` | an editor command without arguments, such as `StartPIE` and `StopPIE` |
| `py <file.py>` | run a Python file from the project folder in the editor |
| `checks <names>` | run only the named checks of the project's check script, where that script exists |

The project folder is the folder in which the harness started the session. `{home}` in `allowed_tools`,
`gate_hint` and `extra_prompt` is replaced by the folder of the harness. A command that chains a script that
is not allowed to the fixed command is refused. Sessions still try forms that are refused: the fixed command
with `cd` or a variable in front of it, or in a loop; the literal form goes through. With Python in the
editor a session can do everything the editor can.

## Overview page

```
python harness/harness.py ui
```

Then open `http://127.0.0.1:8765/` (`--port` picks another port). The page listens on this machine only and
refreshes itself every 5 seconds. The code is in `harness/ui.py` and uses only Python itself.

**The page since 26 November 2026.** `python harness/harness.py ui` starts the new page (`harness/ui2.py`). The
old one, which is described below, starts with `ui --old` and can run next to it on another `--port`. The buttons
do the same as on the old page; the layout is different and the text on the page is English (the files, the states
in them and the commands stay Dutch).

- *Needs you* (the start page): everything that waits for you, across all projects, in order of urgency, with the
  buttons in the row itself (allow or deny, approve a stage, commit). Below that, what is running, and what is
  left of the plan limits (see *The usage limit of the subscription*).
- *Work*: the epics of a project with their stages and tickets in one list, with a filter on state.
- A ticket: at the top the one action that is due now, below it the tabs Status, Changes, Runs and Ticket, and
  next to it the session.
- An epic: at the top what the planner asks, and the tabs Stages and tickets, Planner, Research and Text.
- *Ask*: the question mark next to a project, an epic or a ticket opens the conversation in a drawer beside the
  page, already aimed at that item. New is the ticket level: a conversation about one ticket (what it asks, what
  a run did, why the gate failed, what changed), with the project's tools. Such a conversation starts on the page.
- *Knowledge*, *Blueprint*, *Evals*, *Settings*: research and dossiers, setup and blueprint, costs and
  measurements, the model ladder and the nonstop switch.
- A light and a dark mode (follows the device; the switch is at the bottom of the menu) and a layout for the
  phone, with a bar at the bottom.

With nonstop exactly one page starts the next ticket: if an old page is running, that one does it; of several new
pages running at once, only the one with the lowest process number.

**Watching on your phone** (remote access), on the same home network. With the installer: start MWops with the *MWops (remote)*
shortcut (see *Remote access* under *Installing on Windows*). By hand:

```
python harness/harness.py ui --lan            (the phone may only watch)
python harness/harness.py ui --lan control    (the phone may also use the buttons)
```

- The page then also listens on this computer's address on the home network (only that of the real network
  card, not that of a VPN or virtual card) and waits for a device. The window shows the address to open on the
  phone, for example `http://192.168.1.50:8765/`.
- The first device that opens the page is paired. The window reports which device that is (`Gekoppeld:
  adres (browser)`, paired: address (browser)), and the page shows it at the top. After that no other device gets
  an answer: the connection is closed before anything has been read, and the window reports each address that
  tried once (`Geweigerd:`, refused).
- The paired device is recognized by its address and by a key it received as a cookie when it was paired. Another
  browser on the same phone is therefore also another device.
- Pairing another device, or breaking the pairing: stop the page (Ctrl+C) and start it again. Runs that are in
  progress continue.
- If it does not work: Windows Firewall must let the phone through on the kind of network this computer is on
  (Private or Public). The installer's rule does that for the port and the Python that runs MWops, and the
  remote shortcut's window says when that rule is missing or no longer fits (see *Remote access*); without it, Windows
  asks the first time whether Python may communicate, and answering Cancel leaves a rule that blocks Python and
  wins from every rule that allows. A VPN on this computer must also allow devices on the local network.
- The connection is plain http, without encryption: use `--lan` only on a network you trust.
- Without `--lan` nothing changes: the page listens on this machine only.

- Per project: the tickets with status and last run, the table of `costs` and per measurement the table of
  `report`.
- Per project also the epics, and per ticket the state, the place in the order and the commit.
- *Bezig* (busy) comes from the Windows process list: running `run`, `answer`, `plan`, `intake`, `gate`, `eval`
  and `selftest`, with the log folder they write to. That log folder is derived (the newest folder in the fixed
  place), and a process that finishes within a few seconds can be missed.
- Opening a ticket shows the text, what holds back running it and the prompt the first session would get.
- *Ticket toevoegen* (add ticket) writes a new file in `tickets/<project>/` from the template, with status
  `concept` (draft). If the status is the only thing that still holds back running it, the ticket's page has a
  button that sets `status: klaar` (ready). Apart from that the page does not change tickets; you edit them in
  the file. Files you choose with the form become attachments of the ticket (see *Attachments to a ticket*).
- On a ticket's page: *Voer dit ticket uit* (run this ticket; with a checkbox for auto mode), the form to answer
  a session's questions, the questions and answers of the last run, the latest output, and *Leg vast* (commit)
  for a passed ticket. *Epic laten plannen* (have an epic planned) starts the planner; you answer its questions
  on the epic's page.
- The page starts one ticket run at a time per project and refuses a second (with `run_workspace: worktree` that
  is `max_parallel` of them). A plan or an intake may run next to a running ticket run, and the other way round,
  but not next to another plan or another intake: the planner and the intake only read the project folder, and
  what they write is in the harness's folder. Note: the planner reads the project folder as it is at that
  moment, so with the half-finished work of the ticket that is still running. Nonstop does not wait for a plan.
  Whatever the page starts writes its output to `runs/<project>/_jobs/`. The page does not start a gate or a
  measurement on its own; for that it shows the command.
- *Bekijk dit ticket vooraf* (preview this ticket) on a ticket's page starts the intake (see "Previewing").
- Since 19 November also: choosing a model per ticket (*Model*), seeing what it changed (*Wijzigingen* (changes),
  with the diff per file), and two checkboxes at *Voer dit ticket uit*: commit by itself after a passed gate,
  and then pick up the next ticket automatically. See "Choosing a model, viewing changes, automatic commits,
  selective gate and nonstop".
- While you type an answer the page does not refresh. That also holds when you have toggled a checkbox.
- A ticket that is `geblokkeerd` (blocked) or `gezakt` (failed), or that waits for you (`wacht op antwoord`,
  waiting for answer; `wacht op toestemming`, waiting for permission), shows a box at the top with *Waarom* (why)
  and *Wat nu* (what now). If a session is waiting for permission for a protected file, there is also a box at
  the top of the overview, and the files are in the column *Stand* (state). See "Permission for protected
  files".
- Next to a ticket is the *Gesprek* (conversation): what the session does, live, with a box to send it a message.
  See "Conversation: watching a session and sending it a message".

## Epics, questions and commits

Added on 19 November 2026. The code is in `harness/work.py` (state, order, commits),
`harness/planner.py` (the planner) and `harness/run.py` (questions during a run).

```
python harness/harness.py plan    --project myproject "What has to be built"
python harness/harness.py answer  --project myproject E-001
python harness/harness.py order   --project myproject --epic E-001
python harness/harness.py plan    --project myproject --epic E-001             (work out the next stage)
python harness/harness.py approve --project myproject E-001 2                  (approve stage 2 after your test)
python harness/harness.py run     --project myproject tickets/myproject/T-003.md          (questions allowed)
python harness/harness.py run     --project myproject tickets/myproject/T-003.md --auto   (no questions)
python harness/harness.py answer  --project myproject tickets/myproject/T-003.md
python harness/harness.py allow   --project myproject tickets/myproject/T-003.md          (allow a protected file)
python harness/harness.py allow   --project myproject tickets/myproject/T-003.md --deny   (deny)
python harness/harness.py commit  --project myproject tickets/myproject/T-003.md
python harness/harness.py commits --project myproject
```

### Questions during a run

- A ticket session may ask the owner questions about choices that are the owner's to make: what the player or
  user sees, what falls within the assignment, a design that is hard to change later. The session then replies
  with the state `question` and the questions. The run stops with code 4 and the questions are in the output, in
  `qa.md` in the log folder and on the ticket's page.
- `answer` (or the form on the page) continues the same session with your answer. After that the gate follows
  as always. A question round does not count as a fix round.
- At most `max_asks` rounds per run (default 3). In the last round the session is told that it decides the rest
  itself.
- Auto mode (`--auto`, the checkbox on the page, or `"ask": false` in the profile): the session asks no
  questions, chooses itself and puts every choice under "Assumptions" in its report.
- As long as a run waits for an answer, `run` refuses another ticket in the same project: the waiting run has
  half-finished work in the project folder.
- An answer that only comes after an hour costs more: the session has to read in its whole context again.
- The test set uses the old prompt without the rule about questions, so that measurements stay comparable with
  earlier measurements. What the rule about questions does to the pass rate and the costs has therefore not been
  measured.
- If you prefer to talk to a session directly: the ticket's page shows `claude --resume <session>`.
  What you do there bypasses the gate.

### Epics and order

- A ticket can have `epic: E-001` and `na: T-003, T-004` (`na`: after) in its header. Epics are files in
  `tickets/<project>/epics/`.
- The state of a ticket is derived: `concept`, `klaar`, `wacht op antwoord`, `wacht op toestemming`,
  `geslaagd` (passed), `vastgelegd` (committed), `gezakt`, `geblokkeerd`. Done, for whoever waits on it, is
  `geslaagd` or `vastgelegd`.
- `order` divides the open tickets into waves and groups. Wave 1 can run now, wave 2 after wave 1 is done (from
  `na`). Within a wave tickets are in the same group if their *Geraakte bestanden* (files touched) do not touch
  each other; tickets that share a file go into different groups and run one after another. A ticket without
  listed files cannot be judged and gets a group of its own. A cycle in `na` and a reference to an unknown
  ticket are reported.
- The check is as good as the list *Geraakte bestanden*. A bare file name counts as every path with that
  name; when in doubt the check says that two tickets conflict.
- In the project folder itself one ticket runs at a time; "in parallel" means there: in any order. For some
  projects there is no other way: an Unreal project has one editor. A project without such a limit can really
  run tickets side by side with `run_workspace: worktree` and `max_parallel` (see *Tickets in parallel*).

### Previewing what kind of task it is and which files it touches

- `intake` (or *Bekijk dit ticket vooraf* on the page) starts a session that only reads. It goes through the
  ticket and the code and puts in the ticket: `soort` (kind: code, config, data, docs, tests or gemengd (mixed)),
  `omvang` (size: klein, middel or groot; small, medium or large), the files the ticket did not name yet
  (followed by "voorstel van de intake", proposal of the intake) and its questions under *Open vragen* (open
  questions). The order then takes those files into account. Since 28 November 2026 every new ticket gets it
  before it may run, by itself; see *The intake is required, and the ticket list*.
- The planner fills in `soort`, `omvang` and the files right away for the tickets it writes.
- It remains a prediction. That is why, after every run, the harness compares what was really changed with the
  list in the ticket. If the run changed a file that was not listed, that is in the output, in
  `changed.json` (`unlisted`) and at *Commit* on the page.
- `soort` and `omvang` are shown, but do not steer anything yet: which model belongs to which kind of task is a
  choice that waits for a measurement. You choose a model per ticket yourself (see "Model per ticket and per
  plan").

### The planner

- `plan` starts a session that may only read (`Read`, `Glob`, `Grep`) and search the web (`WebSearch`,
  `WebFetch`), on the model from `planner` in the profile (default Opus, effort high). It first reads the
  files from `plan_context`, then the code the request touches, and is given the existing tickets with their
  state.
- Planning an epic is a conversation, not a single command (since 19 November 2026):
  1. **Exploring.** The planner first comes back with an exploration and does not write a plan yet: what it
     understands (also what falls inside and outside the assignment), what it found with the source (file or
     URL), the direction and stages it proposes, what it still misses (documents you may have) and its
     questions, each with options and a recommendation.
  2. **Responding.** You answer, supply documents or ask it to look into something further; it updates its
     exploration. There is no fixed number of rounds (`max_asks` does not apply here).
  3. **Draft plan.** Only when you ask for it (`answer --plan`) does it write epic, stages and tasks. You first
     see those as a draft; you have it adjusted or you approve it.
  4. **Tickets.** Only after `answer --accept` does the harness write the epic and the tickets with status
     `concept`, without a new session. You read them through and set them to `klaar`.
- The same conversation applies to working out a next stage (`plan --epic E-001`).
- With `--auto` (or the checkbox on the page) there is no conversation: the planner writes the tickets right
  away and notes its assumptions.

```
python harness/harness.py plan   --project myproject "What has to be built" --doc C:\path\design.pdf
python harness/harness.py answer --project myproject E-001 --text "1a, 2b. Also find out how X does that." --doc notes.md
python harness/harness.py answer --project myproject E-001 --plan [--text "final hint"]
python harness/harness.py answer --project myproject E-001 --text "Split task 2 in two."   (adjust the draft plan)
python harness/harness.py answer --project myproject E-001 --accept                        (write the tickets)
```

- Documents: `--doc` (may be given more than once), or upload them on the page or fill in a path or link per
  line. The harness copies them to `tickets/<project>/bijlagen/E-001/`; the planner may read that folder, even
  though it is outside the project folder. New documents are named to it in the next round. Links go along as
  text; it reads them with `WebFetch`. The epic lists the attachments under *Bijlagen* (attachments).
- The whole conversation (explorations, your responses, draft plans) goes into `qa.md` in the log folder and
  then under *Vragen en antwoorden* (questions and answers) in the epic, so that the next stage knows it too.
- If a round yields nothing usable, the conversation waits for you again; the plan is not lost.
- The epic's page shows the exploration or the draft plan, with the buttons *Stuur en laat verder
  verkennen* (send and explore further), *Schrijf nu het plan* (write the plan now), *Laat aanpassen* (have it
  adjusted) and *Akkoord: schrijf de tickets* (agreed: write the tickets). In the overview the epic is at
  *verkenning: wacht op jou* (exploration: waiting for you) or *conceptplan: wacht op jou* (draft plan: waiting
  for you). The conversation with the planner shows your responses as *Jij · reactie* (you · response).
- Tested on 19 November 2026 in a separate copy of the harness with a practice project: the whole conversation
  with a simulated session (also a failed round and adjusting a draft plan), and with a real session
  (Haiku, effort low, $0.02 in three rounds): it read a document that was passed along, searched the web for how
  games deal with encumbrance, processed a document uploaded through the page, wrote a draft plan after
  *Schrijf nu het plan* and one ticket after *Akkoord*. An upload with a binary file and a name containing é
  arrived intact byte for byte. Not tested: a real planner on a large real project, and the upload dialog of a
  real browser (the test sent the same request itself).

### Commits

- `commit` (or *Leg vast* on the page) commits one ticket: exactly the files the last passed run changed, with
  the ticket id at the front of the first line and `Ticket:` and `Epic:` below it. Nothing is pushed. Since the
  extension below ("Automatic commits") the harness does this itself after a passed gate, unless `auto_commit`
  is off.
- Every run records beforehand which files were already changed (`files_before.json`) and afterwards which ones
  it changed (`changed.json`). If a file was already changed beforehand, `commit` refuses until you give
  `--force`: there may be other work in it. If something else is already staged in the index, it refuses too.
- `commits` and the page link a commit to a ticket if the ticket id is in the text of the commit. A commit you
  make yourself with the id in it therefore counts too.
- For runs from before this feature it was not recorded which files they changed; pass them with `--files`.
- Projects without git have no commits.

### New fields in the profile

| Field | Meaning |
| --- | --- |
| `ask` | a ticket session and the planner may ask questions (on by default); off = auto mode |
| `max_asks` | at most this many question rounds per run |
| `max_parallel` | how many tickets may run at the same time; more than 1 only works with `run_workspace: worktree` |
| `planner` | model and effort of the planner |
| `plan_context` | files the planner reads first |
| `commit_trailer` | extra line below a commit made by `commit` |

### Tested

On a throwaway project with git, with real sessions:

- The planner (Sonnet) asked six questions, got the answer through the page and wrote an epic with two
  tickets, the second of which waits for the first ($0.11).
- A third ticket with an open choice: the session (Haiku) asked, got the answer through the page, went on
  building in the same session and the gate passed ($0.008). `order` put it in the same group as the first
  ticket, because they share no files.
- A ticket in auto mode: passed, with the assumptions in the report.
- Committing through the page and through `commit`: two commits with the ticket id, found again by `commits`.
- A second start while something was already running was refused.
- One bug found and fixed: Haiku once put the questions not in the field `questions` but as text in the
  summary, so that the run ended as blocked. The harness now takes the questions from there as well.

- Previewing: the intake (Haiku, $0.004) put `soort: code` and `omvang: klein` in a ticket and confirmed the
  two files that were already listed.

Not tested: all of this on a large real project, a run that reaches the limit of `max_asks`, an answer after
more than an hour, and `commit` on a file that was already changed beforehand.

## Stages within an epic

Added on 19 November 2026. An epic is one playable or usable part (for a game: the first boss). A stage is a
group of tickets within that epic that ends with a test by the owner. There is no layer above the epic.

| Layer | Where it is | What it is |
| --- | --- | --- |
| Epic | `tickets/<project>/epics/E-001.md` | a part, with goal, approach and the list of stages |
| Stage | lines under `## Stadia` (stages) in the epic; `stadium: 2` in the header of a ticket | tickets that together end with your test |
| Ticket | `tickets/<project>/T-001.md` | one session, one gate |

- The epic has one line per stage: `- 2: Het brein van de baas | Jij test: wat je zelf probeert` (2: the boss's
  brain | you test: what you try yourself). Which stages you have approved is in the header of the epic:
  `goedgekeurd: 1, 2` (approved).
- The state of a stage is derived: `niet uitgewerkt` (not worked out: no tickets), `open` (a ticket is
  open), `wacht op jouw test` (waiting for your test: all tickets done, not yet approved) or `goedgekeurd`.
- A ticket of a later stage only gets its turn when every earlier stage of its epic has been approved.
  `order` sets such tickets apart under "Wacht op een eerder stadium dat jij nog niet hebt goedgekeurd" (waiting
  for an earlier stage that you have not approved yet), and `run` refuses them (code 2) until you give `--force`.
- Since this change `run` also refuses a ticket for which a ticket from `na` is not done yet. Before that,
  only `order` showed it.
- You approve with `approve` or with the button on the epic's page, and withdraw with `--undo` or the
  button. A stage with open tickets cannot be approved. A stage without tickets can: that means
  "built outside the harness and tested by me".
- If a ticket is added later to an approved stage (a bug from your test), that stage is at `open` again until
  the ticket is done. The approval stays.
- The planner fills in the stages if the request or the project's documents name them, or if there are points
  where you first have to try things before what follows can be designed. It then writes tickets only for the
  first stage that still has to be built.
- `plan --epic E-001` (or *Laat stadium N plannen* (have stage N planned) on the epic's page) works out the next
  stage. The planner gets the epic, the state of the stages, the tickets so far and your direction (what you
  found in your test), and reads the code as it is then. The new tickets are added to the existing epic; the
  text that was already there stays. With `--stage N` you choose the stage yourself. If an earlier stage has not
  been approved yet, the harness warns and plans anyway.
- An epic without stages works as before. `plan --epic E-001 "wat erbij moet"` (what should be added) adds
  tickets to it.
- On the page: the overview shows per epic the stage it is at, and per ticket the stage. An epic's page has a
  table *Stadia* with the buttons. The page of a ticket whose turn has not come yet shows why, instead of the
  button *Voer dit ticket uit*. *Ticket toevoegen* has fields for epic and stage.

### Tested

On the throwaway project, with real sessions ($0.18 in total):

- The planner (Sonnet) wrote an epic with two stages and one ticket for stage 1.
- `approve` for stage 1 was refused as long as that ticket was open.
- The ticket of stage 1 was built (Haiku, gate passed); after that the stage was at
  `wacht op jouw test`.
- `plan --epic` for that epic wrote two tickets for stage 2 and extended the epic. `order` set them apart and
  `run` refused them.
- After `approve` they were in wave 1 and 2. Approving, withdrawing and a refused start were also done through
  the page.
- One bug found and fixed: at the first attempt the planner gave the tickets a stage but left out the list of
  stages. The field is now required in its answer and the instruction is clearer.

Not tested: stages on a large real project, a planner that revises the later stages, and a question round of
the planner while working out a next stage.

## Choosing a model, viewing changes, automatic commits, selective gate and nonstop

Added on 19 November 2026. Five extensions; the code is in `harness/run.py` (model, chain),
`harness/work.py` (diff, committing, next ticket), `harness/gate.py` (selection) and `harness/ui.py`.

```
python harness/harness.py run  --project myproject tickets/myproject/T-003.md --model fable
python harness/harness.py run  --project myproject tickets/myproject/T-003.md --next          (then the next ticket)
python harness/harness.py run  --project myproject tickets/myproject/T-003.md --no-commit     (do not commit by itself)
python harness/harness.py run  --project myproject tickets/myproject/T-003.md --full          (the full gate)
python harness/harness.py plan --project myproject "What has to be built" --model fable
python harness/harness.py diff --project myproject tickets/myproject/T-003.md [--patch]
```

### Model per ticket and per plan

- The default remains the profile: the `ladder` for tickets, `planner` for plans.
- Per ticket you choose another model with `model: fable` in the header of the ticket. The ticket's page has a
  dropdown for that (*Model*, button *Bewaar* (save)); *Ticket toevoegen* has the same field. The choice
  applies to every run of that ticket, also when it is picked up automatically. `run --model fable` does it for
  one run and takes precedence over the header.
- With a model of its own the rungs keep their effort and get that model; rungs that become equal as a result
  merge. A ladder of `opus medium, opus high, fable high` thus becomes `fable medium, fable high` with
  `model: fable`. `route` (the starting rung from the labels) still applies. `--effort` sets the effort of
  every rung.
- The planner: `plan --model fable` or the dropdown *Model van de planner* (planner's model) on the page (for a
  new epic and at *Laat stadium N plannen*). A plan that waits for an answer continues on the model it started
  with.
- Which models the dropdowns show is in `models` in the profile.
- The planner and the intake do not choose a model for a ticket themselves. That remains your choice.

### Changes per ticket

- A ticket's page has a block *Wijzigingen*: per file the number of lines added and removed, and the diff to
  fold open. `diff` prints the same list; with `--patch` also the lines.
- For a committed ticket that comes from its commits (`git show`). For a ticket that has not been committed yet
  it comes from `diff.patch` in the log folder: the harness saves that at the end of every run, also of a failed
  one, as a diff against the last commit.
- That saving uses its own temporary index. The index and the working folder of the project stay as they
  are. Files that go through Git LFS (`.uasset`, `.umap`) are not read in: they are in the list as
  changed, without content.
- If a file was already changed before the run began, that is noted: the diff then also contains that earlier
  work.
- Runs from before this feature have no `diff.patch`; for those the page shows only the names.

### Automatic commits

- With `auto_commit` (on by default) the harness itself commits what the run changed after a passed gate. That
  is the same code as `commit`: the ticket id at the front, only the files of the run, no push. No session is
  involved, so it costs no tokens. The session is told that it does not commit anything itself.
- It can be switched off per run with `--no-commit` or the checkbox on the page; `--commit` switches it on if
  the profile has it off.
- Nothing is committed if a changed file was already changed before the run began (there may be other work
  in it), or if something else is already staged in the index. The output says so; the ticket stays
  `geslaagd` and you commit yourself with `commit --force` or on the page. Only what passed the gate is
  committed; a failed run never.
- If a ticket runs again after a run that got blocked, failed or was not committed, then what that earlier run
  left behind is work of this ticket and not other work (since 21 November 2026). Every run saves in its log
  folder how it left its files (`files_after.json`); if at the next run of the same ticket they are still exactly
  like that, they go along in the commit, even if that run no longer touches them itself (`earlier` in
  `changed.json`). If such a file was changed by something else between the runs, or if there was already other
  work in it at the earlier run, it remains other work and nothing is committed. Before that, everything from
  the earlier run counted as other work: the ticket was not committed, and nonstop and *Daarna vanzelf het
  volgende ticket* (then the next ticket automatically) stopped.

### Selective gate

Within a stage the gate runs, after a ticket, only the checks that belong to the changed files. The full gate
runs:

- at the last ticket of a stage that is still open (after that the stage waits for your test);
- at every ticket without an epic or without a stage;
- with `run --full`, and with `gate` on its own in a terminal;
- if it cannot be determined what was changed (project without git, or a run that changed nothing).

A step of the gate takes part if it has a `select`; other steps (the build) always run. A check belongs to a
run if:

1. the ticket names it: `controles: login_flow, export_*` in the header (names or patterns). The planner and
   the intake fill that in; they read the check lists and the code. Each name goes to the step in whose list it
   is; `stap:naam` (step:name) picks one step if a name is in several lists;
2. the run added it to the list or changed it there;
3. the run changed its file or script (`script` in the list; with a folder as list also the file of the check
   itself);
4. a rule from `rules` links a changed file to it.

If there is a changed file that points 2 to 4 match for none of the steps, and the ticket says nothing about
checks, the whole step runs: when in doubt, everything. `controles: geen` (checks: none) does say something: it
has been looked at and no existing check belongs to the change; then only what points 2 to 4 indicate runs. The
checks from `always` run along as soon as something is selected. If only files from `gate_ignore` were changed
(documentation), all steps are skipped. The result says per step what was run and why. The gate a session runs
itself (`harness.py gate`) gets the same selection.

```json
{"name": "checks", "cmd": ["...", "-Rerun", "1"],
 "select": {
   "cmd": ["...", "-Only", "{names}", "-Rerun", "1"],
   "join": ",",
   "catalog": {"file": "tests/checks.json", "key": "name", "script": "script", "dir": "tests"},
   "always": ["smoke_start"],
   "rules": [{"files": ["src/save/*"], "names": ["save_*"]}]}}
```

`cmd` is the command for a selection; `{names}` becomes the list, joined with `join`, or without `join` each
as an argument of its own. `catalog` is the list of checks: `file` (one JSON list) or `folder` (a folder with
one file per check, `pattern` default `*.json`; the name is `key` in the file or the file name). Each step
can have its own `catalog`. Without `catalog` the names are what `rules` and the ticket name. The rule in the
example is only an example.

In a project where it cannot be derived from the files which source code belongs to which check (for example a
game whose checks play the game instead of testing separate files), `rules` stays empty and the selection comes
from points 1 to 3. A ticket that changes source code and names no `controles` then still gets the whole set.
Tickets from before this feature have no `controles`; fill them in or run the intake again.

What it costs: a bug in something the selection did not run only surfaces at the last ticket of the
stage. The session of that ticket then gets that bug to fix.

### Nonstop: the next ticket automatically

- With `auto_next` (off by default), `run --next` or the checkbox on the page, the harness picks up the next
  ticket after a passed one, in the same process. The chain stays within the epic of the ticket, its own stage
  first; after a standalone ticket only standalone tickets follow.
- Only a ticket that is at `klaar` and has not been run yet starts, without open questions, for which everything
  from `na` is done and every earlier stage has been approved by you.
- The chain stops, with the reason in the output, if: the gate fails, the session reports a blocker or asks a
  question, the work was not committed although it should have been, the stage is ready for your test, the next
  ticket is still at `concept`, or `auto_next_max` tickets have been done in a row (default 10).
- If you answer a question with `answer`, the chain continues after that.
- A failed or blocked ticket never starts again automatically.
- On the page the ticket the chain is working on is at *bezig* (that comes from the project's lock), and every
  ticket gets its own output under *Laatste uitvoer* (latest output).

### New fields

| Where | Field | Meaning |
| --- | --- | --- |
| profile | `models` | the models in the dropdowns |
| profile | `auto_commit` | commit by itself after a passed gate (on by default) |
| profile | `auto_next`, `auto_next_max` | pick up the next ticket after a passed one (off by default); at most this many in a row |
| profile | `gate_ignore` | files no gate step cares about; only with a selection |
| profile | `secrets_allow` | paths the check for secrets skips; only for findings that are wrong (see *No secrets in git*) |
| profile | `select` in a step of `gate` | how that step runs a selection (see above) |
| ticket | `model` | another model than the profile's for this ticket |
| ticket | `controles` | the checks that belong to this ticket |

The log folder of a run additionally contains: `scope.json` (full or selection, and why) and `diff.patch`.

### Tested

On a throwaway project with git, with a simulated session instead of a real one (no tokens): a script that
writes the changes of a session and returns its answer. 64 checks, all passed:

- A chain through a stage of three tickets: selection on one test file, a ticket with documentation only
  (all steps skipped), the last ticket with the full gate and `model: fable` from the header. Three commits with
  the ticket id, the working folder clean afterwards, and the chain stopped at the owner's test without picking
  up a standalone ticket.
- The gate the session ran itself got the same selection.
- Checks from the ticket, a file without a rule (whole step), a new check in the list, an unknown name
  (reported and skipped) and an LFS file (in the diff without content, but committed).
- A question held up the chain; after `answer` it continued. A ticket that failed twice went on at the next
  rung with the model from its header.
- A file that was already changed beforehand: not committed, the chain stopped, and `commit --force` worked
  after that.
- `--no-commit`, `--model`, `--effort`, `--full`, the maximum of the chain and a dry run.
- The planner on another model; new tickets with `model:` and `controles:` in the header.
- A project without git and without `select` behaves as before, with the old prompt.
- A run that was already waiting for an answer from before these features continues on its old rung, with the
  full gate.
- A chain with `HARNESS_JOBS` (the way the page starts it): each ticket its own output file, and the lock
  names the ticket the run is working on.
- The page, looked at by hand: saving the model, the block *Wijzigingen* and the new fields in the forms.
- Against the profile of a real project, read-only: its list of 43 checks is read, and the choice is right for
  documentation, a script of a check and C++ with and without `controles`.

Not tested: a real session with this code, and therefore nothing on a real project either: a run there,
committing in that repository, the selection with the real checks, and a chain or a planner run from the page.
The intake with `controles` has not been run. The test set (`eval`) has not been run again; it does not use the
gate and these features and keeps the old prompt.

## Conversation: watching a session and sending it a message

Added on 19 November 2026. The code is in `harness/chat.py` (reading the conversation, queueing messages),
`harness/run.py` (`call_claude` and the loop of a run) and `harness/ui.py` (the box on the page).

```
python harness/harness.py say --project myproject tickets/myproject/T-003.md "That is not right, I meant ..."
```

### What you see

- On the page of a ticket the conversation of the last run is on the right, as in Claude Code: the prompt
  of the harness, what the session says, every tool it uses (click for the input and output; for a
  change the lines in red and green), its answer with the summary or its questions, and the result of
  the gate. It follows live, also during fix rounds and a next rung.
- *alleen het gesprek* (conversation only) opens the same on a page of its own, with the earlier runs of the
  ticket. In the table *Runs* every run, also an intake, has a link to its conversation. On the page of an
  epic there is *Gesprek met de planner* (conversation with the planner; watching only).
- A session from before this feature shows only its prompt and final answer; nothing more was kept.

### Sending a message

- Type in the box under the conversation (Enter sends, Shift+Enter is a new line) or use `say`. The
  session reads the message after the step it is busy with at that moment, and continues with it. The work
  that is already there stays; no new session starts.
- The message is shown in the conversation with *wacht tot de sessie het leest* (waiting until the session
  reads it) until the session has received it.
- If the session is waiting for something it left running in the background (for example a long check), it
  gets your message at once and responds to it while that task keeps running. If one step in the foreground
  takes long, the message waits until that step is finished.
- If your message comes after the session gave its final answer, or while the gate is running, the same
  session first continues with it and the gate then runs again. That does not count as a fix round.
- If the session asks questions, the box is the answer form: sending does the same as `answer`.
- Once the run has finished, nothing can be added: change the ticket and run it again. A message that
  came just too late is shown in the conversation and the box reports that it was not delivered.
- A message costs tokens like every turn, and is in the same row of `tickets.csv` as the session. If the
  session continues with a message after its answer, that part gets a row of its own with the state
  `bericht` (message).
- The planner and the intake do not read messages along the way. Neither does the test set (`eval`); the
  only change there is that the session is recorded.

### How it works

- `call_claude` starts Claude Code with `--input-format stream-json --output-format stream-json
  --replay-user-messages` instead of one JSON answer at the end. Every event becomes a line in
  `<label>.stream.jsonl` in the log folder, with a first and a last line from the harness.
  `<label>.claude.json` still holds the final result.
- Messages go into `messages.jsonl` in the log folder of the run. The run passes them on to the input of
  the session; when the session echoes a message back, it goes into `messages_done.json`. What was no longer
  read goes as a prompt to a continuation of the same session (label with `m1`, `m2`, ...).
- After the final answer of the session the harness closes its input, so that the process stops. If
  background tasks are still running then, the input stays open until they are finished and the session has
  responded to them (at most 2 minutes after the last task). Claude Code always kept the process alive in
  that case anyway, also with the old call (measured: 35 seconds for a task of 25 seconds, with both calls).
  If a session gives more than one final answer, the last one counts; turns and tokens are added up.
- The result of the gate and the commit are in `notes.jsonl`, so that they are in their place in the
  conversation.
- The page fetches every 2 seconds what was added (`/gesprek/stand`).

### Tested

In a separate copy of the harness with a scratch project, with real sessions (Haiku):

- A run from the command line with `say` after 7 seconds: the session read the message after its first steps
  and did what it said; gate passed.
- A run started from the page, with a message typed in the box while the session was busy: the conversation
  followed live and the session followed the correction.
- A message while the gate was running: the same session continued (`a1r0m1`), the gate ran again, and
  the costs of both parts are separate in `tickets.csv`.
- A session that asked a question, answered from the box: the same session continued and passed.
- A session that started a task of 40 seconds in the background and gave its final answer: it read a message
  after 16 seconds at once, before the task was finished; after that it responded to the end of the task and
  the process stopped (47 seconds in total).
- With a simulated claude, 19 checks: an extra turn after the final answer (turns and tokens added up,
  cost of the last result), the time limit, a claude that stops at once, and splitting a prompt into what
  comes from the harness and what comes from the owner.
- Read-only against real log folders: runs from before this feature show prompt and final answer.

Not tested: a message to a session on a large real project, the planner and the intake with a real session,
the test set (`eval`), and a chain with `--next`. A run that was already running when this code was added
keeps working on the code it started with, and cannot receive messages.

## Permission for protected files, and why a ticket stands still

Added on 19 November 2026. The reason: in one ticket the session asked in a question round whether it could
change a check script (protected), the owner answered "yes, do A", the session changed it and the gate failed
on "Beschermde bestanden mogen niet gewijzigd worden" (protected files may not be changed). An answer in the
question form is not permission: permission is only in `mag_wijzigen` (may change) in the header of the
ticket, and the page could not change that. The session put the file back and ended as `geblokkeerd`
(blocked), and the owner did not see why. The code is in `harness/run.py` (reporting, continuing),
`harness/work.py` (state, allowing, reason), `harness/gate.py` and `harness/ui.py`.

```
python harness/harness.py allow --project myproject tickets/myproject/T-003.md                  (allow everything, the session continues)
python harness/harness.py allow --project myproject tickets/myproject/T-003.md --only path.py   (only this file; the rest is denied)
python harness/harness.py allow --project myproject tickets/myproject/T-003.md --deny           (deny)
python harness/harness.py allow --project myproject tickets/myproject/T-003.md --text "explanation for the session"
```

### How it works

- **Reporting in advance.** The prompt of a ticket session (with questions on or in auto mode) says: if the
  ticket has to change a protected file that is not in `mag_wijzigen`, do not change it, but ask. For that
  the answer of the session has the state `permission` and a field `permissions`: per file `file`, `change`
  (what it would change) and `reason` (why the ticket needs that). A session that fills in `permissions`
  next to another answer counts too. A report of a file that the profile does not know as protected does not
  wait for you: the session is told that it may and continues. If it also asked questions with it, it does
  not continue: it becomes an ordinary question round (`wacht op antwoord`, waiting for an answer), and with
  your answer it is told that it may change those files (since 21 November 2026, see *Questions next to an
  unprotected file*). A bare file name or a pattern is compared with the protected files of the run and
  becomes the full path. If it reports `permission` without a file, that counts as blocked.
- **The gate afterwards.** If the gate fails on the step `beschermde bestanden` (protected files) while the
  session said it was done, that becomes the same state, with `perm_source: poort` in `state.json`: the
  session has already changed the file without asking. The file stays as the session left it; nothing is put
  back and no fix round starts.
- **The state.** `wacht op toestemming` (waiting for permission; in `state.json` `toestemming`, in
  `tickets.csv` `permission`), exit code 4 of `run`. As with questions, `run` refuses another ticket in the
  project as long as this one waits, and a chain (`--next`) stops. `answer` says that you must use `allow`.
- **Allow.** `allow` or the button *Sta toe en ga verder* (allow and continue) puts the paths in
  `mag_wijzigen` of the ticket file: the existing value stays as it is, a path that is already there is not
  added again, and the rest of the file, also the line endings, stays the same. They also go into
  `allow.json` of the run (that is where the gate that the session runs itself reads them). After that the
  same session continues (`--resume`, as with `answer`) with a prompt that says what is allowed and what is
  not, and then the gate runs. The permission stays in the ticket and so also holds for later runs of it.
- **Deny.** The session continues with the statement that it is not allowed, that it must put back a file it
  already changed, and that it must choose another solution or report `blocked`. The harness itself puts
  nothing back: if the session does not put the file back, the gate fails on it again and the ticket asks
  for permission again.
- **Allowing in part.** On the page you can untick each file; with `--only` it can also be done on the
  command line. What is not ticked stays protected.
- **Explanation.** The field *Toelichting voor de sessie* (explanation for the session; or `--text`) is
  passed along. If the session also asked questions with it, they are on the page and you answer them there.
- The decision is in `qa.md` of the run and in the conversation (*Jij · besluit over beschermde bestanden*,
  you · decision on protected files). Every continuation gets a label with `p1`, `p2`, ... so that the logs
  of earlier rounds stay.

### On the page

- At the top of the page of the ticket there is a frame with *Waarom* (why), *Wat nu* (what now), the files
  with per file what and why, the field for the explanation and the buttons *Sta toe en ga verder* and
  *Weiger* (deny). At the top of the overview there is a frame with a line per waiting ticket, and in the
  column *Stand* (state) the files.
- The same frames *Waarom* and *Wat nu* are at the top of every ticket with state `geblokkeerd`, `gezakt`
  (failed), `wacht op antwoord` or `wacht op toestemming` (not while the ticket is running). The reason comes
  from the last run:
  - `geblokkeerd`: what the session said (its `reason`), and in the steps the protected files it names.
  - `gezakt`: at which step the gate failed and the error lines of that gate, or that the session was
    aborted (budget, time limit, connection).
  - `wacht op antwoord`: that the session has questions and that you answer them below.
  - For runs from before this feature the reason comes from the last answer of the session
    (`*.claude.json`) and from the gate result in `notes.jsonl`; new runs also keep it in `state.json`
    (`reason`, `summary`, `failed_step`, `gate_summary`, `stop`).
- The frame is not on the page of an epic; that is the planner, with its own questions.

### Planner and profile

- The planner got a stricter rule for `mag_wijzigen`: also for a ticket that has to repair or extend an
  existing test script, check script or other protected file, with the real paths (no patterns) and also
  under the files of the ticket. That avoids the detour through a request for permission. Not measured
  whether it does better in practice.
- The test set (`eval`) has not changed: it uses the old prompt and the old answer schema, so the
  comparability with earlier measurements remains. What the new rule in the prompt of a real ticket does to cost and
  pass rate has not been measured.
- New fields in `state.json`: `status: toestemming`, `permissions` (list of `file`, `change`, `reason`,
  `known`), `perm_source` (`gemeld` (reported) or `poort` (gate)), `perms` (counter), and for the outcomes
  above `reason`, `summary`, `stop`, `failed_step`, `gate_summary`. The gate returns `violation_files`. The
  command of the session gets the environment variable `HARNESS_PERMIT=1`, which makes the gate that it runs
  itself also say that it can ask for permission.
- After this change a UI that was already running has to be restarted (`python harness/harness.py ui`): the
  page reads its code only when it starts. A run that was already running keeps working on the code it
  started with.

### Tested

On a throwaway project, with real sessions (Haiku, $0.04 together) and simulated sessions (no tokens). The
page was viewed in the built-in browser, on a port of its own (8799) next to the owner's UI.

- Real session, auto mode: Haiku reported by itself that a test file (a test that demanded the opposite of
  the ticket) had to be changed, with what and why ($0.010). Ticket, frame and the box in the overview were
  correct. *Sta toe en ga verder* on the page, with an explanation: `mag_wijzigen` got the path, the same
  session continued, changed only that test, the gate passed ($0.003). The decision is in the conversation.
- Real session: same report; *Weiger* on the page. The session did not touch the file and reported
  `blocked` with the reason; the ticket now shows that as `geblokkeerd` with *Waarom* and *Wat nu* ($0.011
  together).
- Real session with questions on: the same report; `allow` on the command line; the gate passed ($0.018).
- Simulated session (the session call replaced, the rest real, also the gate): a report with a bare
  file name plus an unprotected file, with `allow --only` (the file got the full path, the other was
  denied, the paths are in `mag_wijzigen` once); a session that changes a protected file without asking,
  the gate sees it (`perm_source: poort`), `--deny` (session puts it back, gate passes, `mag_wijzigen` stays
  empty) and allowing (gate passes); a report only about an unprotected file (the session continues without
  waiting); `permission` without a file (blocked); the question round with `answer` (still correct).
- `selftest` passes. `order` and `commits` work on the throwaway project. All 53 pages of tickets and
  conversations in the existing projects load without error, also those of runs from before this feature.

Not tested: anything on a large real project (a real ticket with a protected file); a real session that
changes a protected file without asking (only simulated), and a real session that puts back an already
changed file after *Weiger*; a permission that produced a second report; the planner with its new rule; a
`--next` chain that stops on permission; the question round with a real session after this change (only
simulated); and double-clicking *Sta toe* (the second start is refused by the lock of the project, but that
has not been tried).

### Questions next to an unprotected file (fixed on 21 November 2026)

The reason: in one ticket the session answered with the state `question`, two questions and next to them a
request for permission for a file that is not protected. The harness saw only the request, answered by itself
"not protected, go on" and showed the questions nowhere. The session ended half a minute later as
`geblokkeerd`.

- If there are questions with a request for permission for only unprotected files, the questions now go to
  you: the state becomes `wacht op antwoord`, the questions are in `qa.md`, on the page and in the output,
  with a line saying which files the session named. The prompt after your answer says that it needs no
  permission for those files. In `state.json` they are in `free` for the time being.
- That also holds if the session gave the state `permission` or `done` and still filled in questions. In
  auto mode there are no questions and the session continues as before. A request without questions also
  continues as before.
- In `tickets.csv` such a round gets `question` as `agent_status`.
- Tested in a separate copy with a simulated session (no tokens): the case above and the continuation after
  `answer`; only an unprotected file (continues); a question next to a protected file (waits for permission,
  with the question); `permission` with questions; empty questions; an ordinary question; and auto mode. On
  the unchanged code the case above failed in the same way as the real run. Not tested: a real session, and
  the answer form on the page after this change (the page itself has not changed).
- The page does not need a restart: every run loads `run.py` when it starts.

## Nonstop for the whole project

The checkbox *Daarna vanzelf het volgende ticket oppakken* (then pick up the next ticket automatically)
holds for one run and stays within one epic. Nonstop holds for the project: tick it in the evening and the
harness runs ticket after ticket, also from epic to epic, until nothing is due any more or you untick it.

```
python harness/harness.py nonstop --project myproject --on      (switch on; --ask: sessions may ask questions)
python harness/harness.py nonstop --project myproject --off     (switch off)
python harness/harness.py nonstop --project myproject           (show the state)
```

On the overview page each project has the box *Doorwerken* (nonstop) with the checkbox and the state: on
since when, which ticket it is busy with, or why nothing starts now; after a stop when and why.

### How it works

- Switching it on starts the first ticket that is due at once. After a passed ticket the run itself picks up
  the next one: first its own epic and its own stage, then the other epics in order, the loose tickets
  last. There is no maximum like `auto_next_max`.
- What is due is decided by the same rule as with `--next`: on `klaar` (ready), not yet run, no open
  questions, everything from `na` (after) done and every earlier stage of the epic approved by you.
- It skips small blockers. If a stage is waiting for your test, it continues with another epic.
- Sessions ask no questions by default (auto mode); they decide for themselves and put their assumptions in
  the summary. With *Sessies mogen vragen stellen* (sessions may ask questions) nonstop pauses at a question
  until you answer.
- Every ticket is committed after a passed gate (in a git project), so that the next one does not build on
  uncommitted work.
- Large blockers switch nonstop off, with the reason on the page: a ticket that fails or gets blocked (its
  changes are still in the working folder), work that has not been committed, or a run that stopped halfway.
  Solve it and tick it again.
- A question or a request for permission for a protected file pauses nonstop. After your answer or decision
  the run finishes the ticket and it continues by itself.
- If nothing is due, nonstop stays on. The page checks every 30 seconds whether something has become due
  (you approve a stage, set a ticket to `klaar`) and then starts it.
- Unticking does not abort the running ticket: it finishes its work, after that nothing starts any more.
  Before every next ticket the run reads again whether nonstop is still on.

The first ticket, and work that becomes due later, is started by the overview page. So the page has to keep
running. Without the page: switch nonstop on with `nonstop --on` and start one ticket yourself with `run`;
the chain then continues by itself, but stops when nothing is due any more.

The state is in `runs/<project>/_doorwerken.json`. Every ticket costs tokens; there is no ceiling for the
whole night, only `budget_usd` per session and the ladder per ticket.

### The usage limit of the subscription

The sessions run through `claude -p` and so through your Claude Code login: on a subscription they count
towards the usage limit. (If there is an `ANTHROPIC_API_KEY` in the environment, you pay per token through
the API.) The amounts in `tickets.csv` are then what it would have cost through the API, not a bill.

When the limit is used up, Claude Code aborts the session. The harness recognizes that by the limit state
that Claude Code reports during the session (`rate_limit_event` with `rejected` and a reset time), or by the
error message. Then this happens:

- It does not count as an attempt or a fix round. The run keeps running, holds the project and waits until
  the reset (plus two minutes). After that it continues in the same session, with the changes that are
  already in the working folder.
- On the page the run says `wacht op de gebruikslimiet tot <tijd>` (waiting for the usage limit until
  <time>); if nonstop is on, the box says so too. In `tickets.csv` the aborted round gets `limiet` (limit) as
  `agent_status`.
- If the reset is further away than `limit_wait_h` (profile, default 6 hours; a weekly limit for example),
  or if the run already had to wait six times, it stops as blocked with that reason. Nonstop then goes off.
- Without a known reset time the run waits half an hour and tries again.

This holds for ticket runs, also after an answer or decision of yours. The planner and the intake do not
wait: they still simply fail at the limit.

**How much is left.** Claude Code reports the state of the limits with every session: per window the share
that is used and the time the window resets. The harness keeps the latest report of every session it starts
(`runs/_limiet.json`) and shows it:

- On the page, *Needs you* has a section *Plan limits*: per window what is left, what is used and when it
  resets, with the time of the reading. At the top of every page a pill shows what is left in the 5-hour window
  and in the weekly window; another window appears there only when 25% or less is left. The pill turns amber
  at 25% and red at 10%.
- *Refresh* in that section asks Claude one short question with the smallest model, because there is no
  command of Claude Code that gives the limits without a session. It uses a very small part of your plan (about
  $0.0003 at API prices when it was measured). The page stays usable meanwhile and shows the result by itself.
- From the command line:

```
python harness/harness.py limits              (the state as the last session reported it)
python harness/harness.py limits --refresh    (ask the one short question first)
python harness/harness.py limits --json       (for another program)
```

Which windows exist depends on the subscription: `five_hour`, `seven_day`, `seven_day_opus`,
`seven_day_sonnet` and `overage` are documented; whatever Claude Code reports is shown, a window the harness
does not know under its own name. A window that has reset since the reading says so and shows no percentage
until a session reports again. A window that no session has reported for eight days disappears. With an API
key there are no plan limits and nothing is shown.

The reading is as fresh as the last session, not live: what you use outside the harness (Claude Code itself,
the Claude apps) only shows after the next session or a Refresh.

Tested in a separate copy: the forms of the report found in 129 reports in the session logs, a report with only
the documented fields, a window that reset, a damaged state file, one real short session through the harness
(the report was saved), Refresh on the page with a real question, a failed Refresh (not signed in), and the
page on a phone width and in dark mode. Not tested with a real account that has a 5-hour window: the account
used here reports only the weekly one, so that part was tested with a made-up report. The list of all windows
in one report (`unifiedWindows`) is not in Claude Code's documentation; without it the harness reads the one
window the documented fields name, so an update of Claude Code can reduce the display to one window per report.

### When Claude Code is not signed in

The check at start-up only reads the sign-in that is stored on the computer, so it can say "signed in" for
a sign-in that Claude no longer accepts (expired, or revoked). A session then fails at once with a message of
Claude Code such as `Not logged in · Please run /login` or `Failed to authenticate: OAuth session expired and
could not be refreshed`. The harness recognizes that message and says what to do, with the message of Claude
Code behind it:

> Claude Code is not signed in: run claude auth login on the computer where the server runs, then start this
> again. (Claude Code said: ...)

- Run `claude auth login` in a terminal on the computer where the server runs (with remote access that is not
  the phone or laptop you are looking from). The server can keep running. Then start again what failed.
- A briefing, a setup, a plan, an intake or a question shows the sentence as the reason it failed.
- A ticket run stops as blocked, with that sentence as the reason. The gate does not run and no stronger model
  is tried: neither would help. In `tickets.csv` the round gets `aanmelden` (signing in) as `agent_status`,
  and it does not count as a failed attempt. Nonstop goes off with that reason.
- *Refresh* under *Plan limits* shows the same sentence when its question fails for this reason.

Only a short error of Claude Code counts: a session that itself writes about logging in, or a final answer
that came through, is left alone.

Tested in a separate copy with a simulated `claude` (no real sessions): the real output of Claude Code without
a sign-in (recorded with an empty settings folder), the message of an expired sign-in, a message only on
stderr, an ordinary error (unchanged), a session that works (goes on to the gate), the briefing page, the
ticket page and Refresh. The message of an expired sign-in was taken from a report, not seen in a log here:
if Claude Code words it differently on another version, the raw message shows as before.

### Tested

In a separate copy of the harness, with a throwaway project with two epics (the first with two stages) and a
loose ticket. The runs were simulated (no sessions, no tokens), the chain and the page real:

- Switching on through the page started T-001 in auto mode with committing. After that T-002, T-004 (other
  epic) and T-005 (loose); then it stopped, with as reason that the stages are waiting for your test, and it
  stayed on.
- After stage 1 was approved the check of the page started T-003. That failed: nonstop went off, with
  the reason on the page.
- A run that stopped halfway (state `bezig` (busy), no process) switched nonstop off.
- Unticking during a ticket: it was finished, after that nothing started.
- A question paused nonstop; it stayed on and started nothing until the answer.
- Without nonstop `--next` stays within the epic, as before.
- The page, viewed by hand: the box, ticking and unticking, and the check that runs every 30 seconds.

Not tested: a real session in a chain with nonstop.

The usage limit was tested with a simulated `claude` that reports the limit (no real sessions): waiting until
the reset and continuing in the same session (`--resume`), without it counting as an attempt; the old form of
the message (`usage limit reached|<time>`) and a message only on stderr; an ordinary error does not wait; a
final answer despite a `rejected` message does not wait; a reset in ten hours stops the run and switches
nonstop off with that reason; the state and the box during the wait; and a process that disappears during the
wait counts as stopped halfway. How Claude Code reports a real limit has not been seen: the logs only hold
messages with `allowed`.

## Notes per ticket: decisions and progress without conflicts

A project often keeps two shared documents: a list of numbered decisions and a report of the
progress (for example `docs/DECISIONS.md` and `docs/PROGRESS.md`). If you let every session write in them
itself, two sessions take the same number at the same time or write over each other's text, and every ticket
touches the same two files, so that no two tickets can run side by side. If you leave them out, a session
skips them (one session reported: "not updated; they are not in the list of touched files").

With `notes` in the profile it goes like this:

- Every ticket session writes one file of its own, `docs/notes/<ticket>.md`, and keeps its hands off the
  shared documents. That is in its prompt, also against what the `CLAUDE.md` of the project says. The file
  has two parts: `## Decisions` (a table with the columns of the decisions file, without a number; or the
  word `None`) and `## Progress` (what was built and measured, which values you can adjust, what was not
  checked).
- The file is required. If it is missing or its form is wrong when the session reports done, the session
  first gets that back, before the gate runs (at most twice; that does not count as a fix round). If it is
  still not there after that, the gate fails on the step `notities` (notes), also if the build and the checks
  pass.
- After a passed gate the harness itself puts the content into the documents, while it holds the project:
  every decision as a new row under the last numbered row (or under a heading of its own, see *An index and
  a heading of its own* below), with the next number and the ticket id in front; the progress as a piece
  `### <ticket>, <datum>` (ticket, date) under the heading from `heading` (if that does not exist, it goes at
  the bottom of the file). After that it reads back whether the lines are really in there. That costs no session and no
  tokens.
- The notes file then leaves the project folder; a copy is kept as `ticket_notes.md` in the log folder of
  the run. The two documents go into the same commit as the rest of the ticket and do not count as a file
  outside 'Geraakte bestanden' (touched files).
- A session cannot yet refer to its own decision by number: the number only exists after the gate. In the
  notes and in comments in the code it therefore names the ticket id; the row in the decisions file begins
  with it, so searching for the id finds it.
- If a ticket itself names one of the two documents under 'Geraakte bestanden' (a docs ticket that rewrites
  a status table), the session may do there what the ticket asks. The planner and the intake are told
  that they list the documents only for such work, and do not plan a task that writes down the decisions
  of the other tasks afterwards.

```json
"notes": {
  "file": "docs/notes/{ticket}.md",
  "decisions": {"file": "docs/DECISIONS.md"},
  "progress": {"file": "docs/PROGRESS.md", "heading": "## Ticket notes", "entry": "### {ticket}, {date}"}
}
```

`decisions` and `progress` may also be just a path, and one of the two may be missing. `columns` under
`decisions` gives the columns; without it they come from the last numbered table of the file. `entry` can
also hold `{epic}`, `{stage}` and `{title}`. Without `notes` nothing changes. The test set (`eval`) does not
use it. The code is in `harness/notes.py`.

### An index and a heading of its own for a decisions file that is too large

The decisions file of one project had 367 rows in 153 kB on 22 November 2026. That does not fit in one read
(the limit of Read is 25,000 tokens), so no session read it whole any more: they searched in it or read a
piece. And because the harness put new rows under the last numbered row, 151 rows stood under one dated
heading that most of them have nothing to do with. Two fields under `decisions` solve that. Both are off when
they are missing; then everything goes byte for byte as above.

```json
"decisions": {"file": "docs/DECISIONS.md", "index": "docs/DECISIONS_INDEX.md", "section": true, "topics": {...}}
```

**`index`: an index that the harness makes.** The path of a file with one line per decision, grouped
under the headings of the decisions file, in the order of that file:

```
## 2026-11-18 — Stage 2: export to CSV

- 222: An empty filter means all rows: the export writes every record and adds no header note… [replaces #47]
- 249 (T-010): the importer can read its settings from the same JSON file as the exporter, so the… [contradicted by #252]
```

- Per line: the number, the ticket if the row names one (in front as `T-013: ...`, which is how the harness
  puts it in, or at the end as `(T-022)`), and the first 90 characters of the decision, cut off at a word
  (`hook` under `decisions` gives another length). At the top it says that the file is generated, from what,
  and how you open a decision: search the decisions file for the line that begins with `| 222 |`.
- A mark in brackets is only there if one of the two rows says it in its own words: one of the words
  *replaces, supersedes, overrules, overrides, corrects, correction to, contradicts, narrows, softens,
  withdraws, revokes, reverses, undoes* (or *Changes* at the start of a sentence) with a decision by number
  in the same clause (`decision 47`, `decisions 12 and 14`, `#3`); or in the old row itself `superseded by
  #114` and the like; or `not ... as decision 249 says`. The mark is then on both lines (`replaces #47` and
  `replaced by #222`). Nothing is derived from the content: "Confirms decision 31", "(decision 75)" and a
  negation ("does not replace decision 12") give no mark, and neither does a row that changes another one
  without such a word or without a number. A mark can be about a part of a decision; the index says at the
  top that you read both rows.
- A number that has been used twice is in there twice, with `number used twice`.
- No session writes the index. The harness makes it again every time notes are processed (after a
  passed gate and with the command `notes`), while it holds the notes of the project, and writes
  only if something changes. There is no date or time in it: making it twice from the same file gives
  byte for byte the same.
- The index belongs to the files of every ticket (`notes.own_files`): it goes into the same commit as the row
  that the ticket added and does not count as a file outside 'Geraakte bestanden'.
- If the index exists in the project folder, every ticket session gets a few sentences about it in its
  prompt: the decisions file is too long to read in one go; start at the top of the index (where each part
  begins, and the topics), read the parts that touch your work or look up all decisions of a topic by its
  mark, and open the decisions you need by number.
- **Three layers, for targeted reading.** At the top of the index there is a part that can always be read in
  one go (in one project 80 lines, 7 kB): the introduction, the table of contents and the topics. The first
  paragraph says up to which line that part runs. The *table of contents* (`## Contents`) gives per heading
  of the decisions file the line in the index where that part begins and the numbers that are under it
  (`- line 329: 2026-11-16 — Login screen: ... (decisions 178-186)`); a session then reads only that part,
  with Read and a start line. Under that there is one line per decision under each heading, and with the
  number you open the full row in the decisions file.
- Without a ticket you make it with `python harness/harness.py notes --project myproject index`: for the
  first time, and after someone has edited the decisions file by hand. (If there is a notes file
  `docs/notes/index.md`, it is processed like any other; the index then follows by itself.)

**`topics`: topics, the layer above the lines.** The headings of a decisions file are mostly by date,
not by topic. With `topics` under `decisions` every decision in the index gets a mark at the end for each
topic it belongs to, and the top of the index holds the list of topics with their words and counts:

```json
"topics": {
  "login": ["heading:login", "heading:E-001", "login*", "password", "T-003"],
  "save": ["save file", "autosave", "backup*"]
}
```

```
- ~login (49): heading:login, heading:E-001, login*, password, T-003, ...
- 180: A wrong password three times in a row locks the login form for a minute and shows the… ~forms ~errors ~login
```

- The name is the mark (`~login`); a session finds all decisions of a topic by searching the index for the
  mark. Choose names that are not the beginning of another name.
- A word matches as a whole word in the text of the decision (the first column, not the reason), without
  regard to capitals: `save` does not match `saved` and not `house_save`. With a `*` after it, it also
  matches as the beginning of a longer word (`roof*` matches `roofs`). Several words in a row are allowed
  (`heavy attack`).
- A word that begins with `heading:` matches the heading under which the decision stands. That way a whole
  part falls under a topic (`heading:Login screen`), and also the headings that the harness itself opens for
  an epic (`heading:E-002`). A ticket id as a word (`T-013`) picks up the rows of that ticket.
- A decision can have several marks or none; the list at the top counts how many have none and gives the
  search pattern for them. It is a search aid on words, not a judgement: a decision that uses other words
  is missed, and the index says that too. The list is in the profile and is yours: change words
  and run `notes --project <project> index`.
- In one project with 367 decisions there are 26 topics; 6 of the decisions have no mark, and a line has a
  little over two on average. The marks make the index bigger (54 kB instead of 39 kB).

**`section`: new rows under a heading of their own.** With `true` the harness opens a heading at the bottom of
the file for the group the ticket belongs to, with the header row of the table so that the table stays valid,
and puts later rows of the same group under that heading (under the last row of that part, also if another
heading has come below it in the meantime). The first heading of which everything can be filled in applies:

| Heading | When |
|---|---|
| `## {date} — {epic}, stage {stage} (tickets)` | the ticket belongs to a stage of an epic |
| `## {date} — {epic} (tickets)` | the ticket has an epic without a stage |
| `## {date} — {name} (session notes)` | the command `notes` of a session outside the harness; `{name}` is the name it passes |
| `## {date} — Tickets` | a ticket without an epic |

A text or a list of texts instead of `true` gives headings of your own, which are tried before these four;
besides the fields above they can hold `{ticket}` and `{title}`. Existing rows are not moved and the numbers
continue from the highest number in the file, as always. Because the date is in the heading, a stage that
runs over two days gets two headings; a heading without `{date}` gives one. Without `section` the rows go
under the last numbered row, as before.

### Sessions outside the harness: `notes`

A session that you start yourself in the project folder uses the same route. It writes
`docs/notes/<name>.md` (`<name>` is a name of its choice) and calls:

```
python harness/harness.py notes --project myproject <name>
```

That puts the rows under the last one (or under a heading of its own with that name, if the profile has
`section`) with the next numbers, updates the index if the profile has one, prints the numbers and removes
the notes file (a copy is kept in `runs/<project>/_notes/`). The session then commits the changed documents
and the index itself. Here `## Decisions` or `## Progress` may be missing, and no ticket id is put in front
of the rows. It also works while a run is running: the processing has a lock of its own
(`runs/<project>/_notes.lock`) that lasts a fraction of a second, so that a run and such a session never hand
out numbers at the same time.

### Committing when a document was already changed

If only the shared documents were already changed before the run (work of another session that has not been
committed yet), that no longer stops the ticket: the other files of the run are committed, and the
already changed document is left with the notes of the ticket in it. The output mentions it. If another file
was already changed too, the automatic commit refuses as always.

The index (`notes.decisions.index`) follows the decisions file. If that is left, the index is left too: it
describes rows that are not in the commit. If only the index was already changed or it was not yet in git
(made for the first time with `notes ... index`), it simply goes along in the commit of the next ticket that
changes it: it is made entirely from the decisions file, so there is no work of someone else in it. That
holds for runs in the project folder. For runs in a working folder of their own, an index that was already
changed in the project folder or was not yet in git is left, with a message, just like the documents;
commit it there yourself once.

### What it does not solve

- A session outside the harness that does not follow the rule and still takes a number itself. The harness
  reads its rows back after writing, so the chance of the same number is small, not zero.
- The parts of the progress file that someone has to rewrite ('Where things stand', a table with
  values) remain work for a ticket at the end of a stage. That ticket then reads the pieces under the
  heading.
- For runs in a working folder of their own (see *Tickets in parallel*) the session writes its notes file in
  that working folder (`notes.problems` gets the working folder as `root` for that), and the harness only
  processes it when merging, in the project folder.

### Tested

On 20 November 2026 in a separate copy of the harness:

- With simulated sessions (no tokens), on copies of the real `DECISIONS.md` and `PROGRESS.md` of a project:
  the check of the notes file (nine forms), numbers that continue from 227, line endings that stay, the
  piece under the heading at the end and in the middle of the file, documents that do not exist yet, two
  reminders and after that a passed run with one commit that holds the documents, a session that never
  writes the file (gate failed on `notities`, documents untouched), the exception for a ticket that names a
  document itself, and a profile without `notes` (everything as before).
- With a real session (Haiku, $0.014) on a scratch project: it wrote the notes file correctly in one go, the
  harness created the two documents with decision 1 and 2 and committed everything.

- The command `notes` (as a separate process): only decisions, only progress, a file that is not there, a
  name with a path in it, and a lock left behind. Another folder through `root`. Committing with a document
  that was already changed (the rest committed, numbers continue after the row of the other one), and with
  another file already changed too (refused as before).

- The page of the copy gives in the conversation of the real run the line 'Notities verwerkt' (notes
  processed) directly after 'Poort geslaagd' (gate passed) (requested from the page, not viewed in a
  browser).

Not tested: a real ticket run on a large real project, and two processes that really write at the same
moment.

On 22 November 2026, the index and the heading of its own, in a separate copy of the harness with simulated
sessions (no tokens):

- In the project folder (28 checks): the first index without a ticket; making it twice gives byte for byte
  the same; rows of two tickets of the same stage under one heading and those of another epic, a ticket
  without an epic and the command `notes` each under a heading of their own with a table of their own; a
  later ticket of the first group back under its heading; numbers that continue; the marks on both lines for
  a row with "Replaces ... of decision 1" and for "Superseded by decision 3" in the old row itself; the line
  in the prompt; the index in the commit of the ticket, also if it was not yet in git or was the only thing
  already changed; and log and index that are left together if the log was already changed.
- In a working folder per ticket (8 checks): two tickets in parallel, both rows under one heading, the index
  in both commits; and an index that was not yet in git is left with a message.
- Eight processes that process notes at the same time (`notes.fold` directly, 8 checks): 25 rows, every
  number once, two headings each once, and the index belongs to the file as it is afterwards.
- Standalone (45 checks): 26 sentences for the recognition of references, of which 12 that must give no
  mark; the first words and the ticket id; the placement in an empty file, under a heading that is already
  there without a table and with other columns; and three tickets on a copy of a real project's
  `DECISIONS.md`: everything that was there is still there byte for byte, the new rows are below it under two
  headings.
- Without `index` and `section` in the profile: the same series (two tickets, the command `notes`, a third
  ticket; in the project folder and in working folders of their own) with the harness from before and after
  the change gives the same documents, the same commits (equal tree hash), the same prompts and the same
  output.
- On a copy of that real `DECISIONS.md` (367 rows, 153 kB): an index of 39 kB and 469 lines, readable in one
  go; every number from 1 up to and including 366 once and one number twice; 22 references, all laid next to
  the rows by hand. Not recognized, because the row does not name the number or the word: 109 ("Corrects the
  reason given for 108") and 206 ("the starting value in decision 193 was 1 second").

Later on 22 November 2026 the table of contents and the topics were added, tested in the same way (52
standalone checks, 34 in the project folder, 8 in working folders of their own, 8 with eight processes at the
same time, and old against new without an index equal): the line numbers of the table of contents each point
to the heading of their part, also after rows have been added; the top part ends where the introduction says
it does; a mark comes from a whole word, from the beginning of a word with `*` and from a heading with
`heading:`, not from the reason and not from a part of a name; the counts in the list are right; without
`topics` there are no marks and no part *Topics*. On the real `DECISIONS.md`: 26 topics, 6 decisions without
a mark; of seven topics all lines were read through and the word list was sharpened after that. The other
nineteen were only looked at for their counts.

Not tested: a real ticket run on a large real project with the index (whether a session really starts at the
top and then searches in a targeted way), the first real commit that takes the index along, and how the page
shows a run in which the index was already changed. The words for references are English; in a decisions
file in another language no marks for references appear. The index grows along: with marks it fits in one
read up to about 600 decisions for a file like the one above. After that a session reads the top part and the
parts it needs; that works at any size. The top part itself grows by one line per new heading.

## Tickets in parallel: a working folder per ticket

By default every ticket run works in the project folder itself, one at a time. With this in the profile every
ticket works in a folder of its own with a branch of its own, and more than one may run at the same time:

```json
"run_workspace": "worktree",
"max_parallel": 2
```

This is only possible if the project folder is a git repository and is on a branch. A project with a single
editor, whose scripts cannot keep two editors apart (an Unreal project, for instance), stays on `inplace`.

### How it works

- **Working folder.** A run creates `runs/_work/<project>-<ticket>`: a git worktree on the branch
  `harness/<ticket>`, started at the last commit of the project folder. The session, the gate and the diff
  work there. The project folder stays untouched until the ticket has passed. A fresh working folder holds
  only what is in git; anything a project needs besides that (a folder that git ignores) is not there.
- **Slots.** At most `max_parallel` tickets run at the same time, each with its own lock
  (`runs/<project>/_locks/<ticket>.json`). A ticket only starts alongside other work if both list their
  *Geraakte bestanden* (touched files) and share none. Other work is: what is running now, what is waiting for
  you and what is waiting to be merged. With `--force` it starts anyway.
- **Merging.** After a passed gate the harness puts the work as one commit with the ticket id on the branch of
  the project folder, one ticket at a time (`runs/<project>/_land.json`). If that branch has moved on in the
  meantime, that work first comes into the working folder (`git merge`) and the gate runs there again, on the
  whole. After that the working folder and the branch are cleaned up. Nothing is pushed.
- **Conflict.** If the merge conflicts, the ticket's session resolves it and the gate runs again. If the gate
  fails after the merge, the session gets the fix rounds from `fix_rounds`. If that does not work, the ticket
  has failed (`gezakt`); the working folder stays and a new run continues there.
- **Waiting to be merged.** A ticket that has passed but is not yet on the branch of the project folder has
  the state `wacht op samenvoegen` (waiting to be merged). That happens with `--no-commit`, or when the
  project folder is not ready for it (changes of your own in the same files, files already staged in the
  index, a detached HEAD). The reason is on the ticket's page. Tickets that wait for it (`na`, after) only
  start after the merge. You merge with *Voeg samen* (merge) on the page, or with `commit`.
- **Waiting for you.** A run that waits for an answer or for permission no longer holds the project: its
  half-finished work is in its own working folder.
- **Nonstop.** The page fills the free slots. A failed or blocked ticket still switches nonstop off; what is
  already running finishes its work.
- **Stages.** The full gate of a stage runs when the last ticket of the stage is merged, not at the start: two
  tickets can be the last together.
- **Notes.** The session writes its notes file in the working folder. The harness processes it at the merge,
  in the project folder, so that the numbers follow on from what is there; the documents go into the ticket's
  commit. If they had already been changed in the project folder, they are left as they are, as with
  `inplace`.

The list *Geraakte bestanden* is no longer a hard limit here: if there is a conflict after all, the merge
notices it. It does prevent work that has to be redone afterwards.

### What it costs

- The second ticket to merge runs the gate twice.
- Two sessions at the same time use up the subscription's limit twice as fast.
- It only pays off if tickets are independent. An epic in which every ticket is `na` the previous one still
  runs one after the other.

### Tested

On 20 November 2026 in a separate copy of the harness, on a small git project:

- With simulated sessions (no tokens): two tickets at the same time and both merged; the limit of
  `max_parallel`; refusal for shared files and for a ticket without *Geraakte bestanden*; a conflict that the
  session resolves and one that it does not (failed, working folder stays, running again works); a gate that
  only fails after the merge, with recovery; question and answer while another ticket is running;
  `--no-commit` and then `commit`; changes of your own in the project folder that hold back the merge; nonstop
  on the page with two slots; the button *Voeg samen*. The same with notes on: the numbers continue across
  tickets that ran at the same time, and a document that had already been changed is left as it is.
- With two real sessions at the same time (Haiku, $0.011 together): both passed and merged in 20 seconds. That
  was before the notes were added.
- Without `run_workspace` the harness gives the same output as before, with and without notes; only the column
  *stand* (state) of `commits` is wider.

Not tested: the full gate of a stage at the merge (the scratch project has no selection in the gate), a real
project with `run_workspace: worktree`, and real sessions together with notes.

## Command rules in the prompt of a ticket session

A ticket session runs unattended: a command that needs approval is refused and the call is lost. Every fresh
session discovered anew which shapes those are. Since 22 November 2026 it is in the prompt of every ticket
session, in a block *Commands in this run* directly under *Rules of this run*.

### What was measured

On 22 November 2026 the recorded runs of one project were counted (`permission_denials` in
`runs/<project>/T-*/<time>/a*.claude.json`, the reason from `a*.stream.jsonl`): its first 22 tickets, 33
sessions, 2035 tool calls of which 623 with Bash or PowerShell.

- 190 refusals, 2 to 25 per ticket, with no downward trend. Those are the same numbers as in the `denials`
  column of `runs/tickets.csv`.
- In 16 of the 20 fresh sessions the very first call was refused, all 16 with `cd "<project folder>" && ...`.

| Shape | Tried | Refused | Tickets | Why |
| --- | --- | --- | --- | --- |
| `cd` in front | 116 | 81 | 21 | After a `cd` Claude Code cannot determine which file a command reads, and the harness gives every session read bans (`runs/<project>`, `evals`). Git and output to a file are also refused after a `cd`. The 35 that went through mostly had only `python` or the project's fixed script after the `cd`. |
| `git -C <path> ...` | 17 | 17 | 11 | The profile allows `git status*`, `git diff*` and `git log*`; `git -C ...` does not start with any of those. |
| git after a `cd` | 27 | 26 | 17 | Claude Code refuses a git command after a `cd` in the same call. |
| `git checkout`, `git hash-object` | 9 | 9 | 6 | Not in the profile. |
| heredoc (`<<`) | 42 | 18 | 13 | Varying: the content cannot be checked beforehand, or the file had to go to `/tmp`. |
| `sed -i` | 16 | 15 | 11 | Claude Code asks for approval for almost every `sed -i`. |
| a variable and then using it (`A=...; $A`) | 14 | 14 | 11 | The command cannot be checked beforehand. |
| output to `/tmp` | 6 | 6 | 6 | Outside the project folder. |

The shapes overlap. Together they cover 134 of the 190 refusals (71%).

Git itself is not forbidden. `git status`, `git diff` and `git log` as a single command went through 19 times
out of 19, and also in a chain as long as the rest of the chain was allowed. Of the 121 calls with git in them
65 were refused, and that was because of the shape: `cd` in front, `git -C`, a subcommand that is not in the
profile, or another part of the chain.

### The block

For one profile (an Unreal project), as it has been since the owner's decisions (see further on; for another
profile it is shorter):

```
Commands in this run: nobody can approve a command while you work, so a command that needs approval is refused and the call is lost. The shapes below are refused, some always and some often; use what stands next to them.
- No `cd` in front of a command. The shell already starts in the project root, and after a `cd` reading files, git and writing output are refused. Use paths relative to the project root.
- A chain with `&&`, `;` or `|` is refused as a whole when one part of it needs approval. Keep chains short, and when one is refused, send its parts as separate calls instead of rewording the chain. To look around, use the Read, Grep and Glob tools rather than chains of cat, ls, grep and wc.
- Change files with the Edit and Write tools, not with `sed -i` or a heredoc (`<<`). For a script of your own: create the file with Write inside the project (writing outside it, such as /tmp, is refused) and run it with `python <file>`.
- Write every command out in full. A command or path kept in a variable and used later in the same call (`A=...; $A`) is refused.
- git: only `git status`, `git diff`, `git log` and `git checkout -- <file>` are allowed, and only in that form: not as `git -C <path> ...` and not after a `cd`. `git hash-object` is refused. `git checkout -- <file>` throws away every uncommitted change in that file, also one that was there before you started: use it only to undo a change of your own, on one named file at a time, never on `.` or a folder. See whether a file changed with `git status --short <file>`.
- Use the Bash tool for every shell command, also to copy or delete a file (`cp`, `rm`). The PowerShell tool refused every command sessions tried in this project (copying, deleting, loops, starting a script); count on it only for `Get-Process UnrealEditor*`.
```

### Where the text lives

In `harness/run.py`, function `command_rules`; `build_prompt` puts the block after the rules and before
`extra_prompt` and the handover. The rules follow from how the harness starts a session; what differs per
project is derived from profile fields that were already there. There is one new field, `command_hint`, for
what cannot be derived.

- No block if the session has no Bash (`builtin_tools`), if `permission_mode` is `bypassPermissions` or if
  `allowed_tools` allows every Bash command (`Bash` or `Bash(*)`).
- The tools it names (Read, Grep, Glob, Edit, Write) are the tools the session has. Edit and Write only if
  they are allowed without asking (`permission_mode: acceptEdits`, or in `allowed_tools`).
- `python <file>` only if `Bash(python *)` is in `allowed_tools`.
- The rule about git names exactly the git commands from `allowed_tools`. If there are none, there is no rule
  about git. Whoever adds a git command to the profile or removes one thereby also changes the prompt.
- If the session may restore a file (`git checkout` or `git restore` in `allowed_tools`), the rule adds that
  the command throws away everything in that file, and the sentence about restoring with Edit is dropped.
- Text that holds for one project only goes in `command_hint` of that profile and comes as the last line of
  the block (`{home}` becomes the folder of the harness). Not in `gate_hint` or `extra_prompt`: those also go
  to the test set. Without a block there is no line from `command_hint` either.

The test set does not get the block, just like the rule about questions: `eval` uses the old prompt, so that
measurements stay comparable with earlier measurements. The follow-up prompts (after an answer, after a decision about a
protected file, after a failed gate) have not been changed; a new attempt on a higher rung is a fresh session
and does get the block. A ticket's page shows the block under *Prompt voor de sessie* (prompt for the
session). A page that was already running only shows it after a restart; the runs it starts get it at once.

The block itself has not widened any permission. After that the owner allowed one command; see *The owner's
decisions*.

### What it does not solve

- 56 of the 190 refusals fall outside these shapes: 27 chains of which one part needed approval (about which
  the block only says something general), 9 times the PowerShell tool (all 9 refused), 9 times WebFetch (in
  one ticket only), 8 single commands (4 times `wc` with wildcards, 2 times the gate log in `runs/`, which a
  session may not read) and 3 times Read or Grep (2 of those also that gate log).
- Part of the refusals after a `cd` (20 with that message) comes from the read bans that the harness itself
  passes along. The block only says that the session should not do it; the cause has not been removed.
- `git checkout -- <file>` was not in the profile (refused 4 times, in two tickets). For text the session then
  used Read and Edit; for a `.umap` in one of those tickets it had no other means and wrote a script of its
  own. Since the owner's decision it is allowed; see below.
- The PowerShell tool is not in the general block: that it refuses everything has only been established for
  that one project. Since the owner's decision it is in that project's `command_hint`.

### The owner's decisions (22 November 2026)

After the first report the owner decided two things; both are in that project's profile.

- **Restoring a file is allowed.** `Bash(git checkout -- *)` is in that project's `allowed_tools`. The block
  now names the command as allowed, in the form `git checkout -- <file>`, with the warning that it throws away
  every uncommitted change in that file, also one that was there before the session began, and that it only
  serves to undo a change of the session's own, one named file at a time, never `.` or a folder. The rule in
  `allowed_tools` cannot enforce the latter: `git checkout -- .` matches it too and restores the whole project
  folder, with the session's own work and with what the owner had changed in it apart from the harness. So
  that depends on the prompt. The test set sessions for that project may now use the command too (they use the
  same `allowed_tools`); their prompt has stayed the same.
- **The PowerShell tool is a rule of the project.** That project's `command_hint` says that a session takes
  the Bash tool for every command, also to copy or delete, and that the PowerShell tool refused everything
  sessions tried with it (9 out of 9), except `Get-Process UnrealEditor*` from the profile.

Tested on 22 November 2026, in a fresh copy next to a copy of the harness of that moment (with the index of
the decisions file in it):

- One real session (Haiku, $0.005) in a separate git project, started with the same options as a session of
  that project and the new rule: `git checkout -- a.txt` went through, also in a chain with `git status`; `git
  -C . status`, `git hash-object`, `git checkout <file>` without `--` and `git restore` were refused. So the
  block says what happens.
- 44 checks: the 20 prompts of the test set and the 84 without the rule about questions byte-identical, also
  with the new profile; the 144 prompts of two other profiles byte-identical to those from before this round;
  the 24 of the project itself equal to the old ones with the new block in the place of the old.
  `command_hint` is not in the prompt of the test set, it is in that of a ticket session, with `{home}` filled
  in, and not when there is no block. The derivation with only `git status` and `git diff`, all of `git
  checkout`, `git restore` and all of git.
- The test setup in both copies: all 16 prompts byte-identical (the test profile has no git rule and no
  `command_hint`). Three trial scripts pass: code 0, seven scenarios correct, and 28 of 28 correct.
- Changed: `harness/common.py` (the default value of `command_hint`), `harness/run.py` and the project's
  profile (two lines). They compile and have no CR bytes.

Not tested: a real ticket session on that project with the new block, and therefore also not whether a session
keeps to 'one named file'.

### Tested

On 22 November 2026 in a separate copy of the harness, next to a second copy with the files from before the
change:

- The prompts from before and after compared, for three profiles and their tickets: all 20 prompts of the test
  set (every task, every variant) and the 84 prompts without the rule about questions are byte for byte
  identical; the 168 prompts with questions on or in auto mode have the block once, in the right place, and
  without the block are equal to the old ones. The follow-up prompt after a decision and the fixed rules are
  the same.
- The derivation from the profile, with made-up profiles: without Bash, `bypassPermissions`, every Bash
  command allowed, without Grep and Glob, without Write, without `python`, another `permission_mode` with and
  without Edit in the list, all of git allowed, only `git diff`, and `git checkout` allowed.
- With simulated sessions (no tokens), in both copies: the seven cases of a trial script, a gate that fails
  and is repaired in the same session, and `--dry-run` with questions on and in auto mode. The eight first
  prompts have the block and are otherwise equal to the old ones; the eight follow-up prompts (answer,
  decision, 'not protected', failed gate) are byte-identical. `--dry-run` shows the block and starts nothing.
  A ticket's page shows it (requested from the page's function, not viewed in a browser). The page that was
  already running at that moment did not show it yet: it has not been restarted.
- Two trial scripts pass: one ends with code 0 (34 checks), the other with seven scenarios correct.
- `run.py` compiles, has no CR bytes and is the only changed file.
- After the installation in the real harness: the same comparison of the prompts (test set byte-identical),
  and `run --dry-run` on a ticket of a real project shows the block. The log folder that this dry run created
  has been removed again.

Not tested: a real session. Whether sessions keep to the block and how many refusals it saves has therefore
not been measured. That will show in the `denials` column of `runs/tickets.csv` for the first tickets after 22
November 2026; for the 22 tickets before that it was 2 to 25 per ticket, 8.6 on average. Also not checked:
whether `git status` on a project without a git rule in the profile is refused; that is why the block is
silent about git there.

## Research per tag: knowledge in documents

Since 22 November 2026. Meant for work that falls outside your own knowledge: before anything is planned or
built, the harness records what is known about the topics of a project. A topic is called a **tag**. This is
the first of three steps. The second (the planner and the ticket sessions read the dossiers, and one-off
research for a single epic) is further on under *Research, step 2: the planner and the tickets read the
dossiers*; the third, creating a project, under *Research, step 3: creating a project*; the fourth, the setup
(CLAUDE.md, gate, profile and epics), under *Research, step 4: setting up a project*.

```
python harness/harness.py research --project myproject "What the project is and what you want with it" [--doc PATH] [--depth beknopt]
python harness/harness.py research --project myproject --answer "1a, 2b. Leave out tag 3." [--doc PATH]
python harness/harness.py research --project myproject --accept [--only 1,3]
python harness/harness.py research --project myproject            (which dossiers there are, what is waiting)
python harness/harness.py research --project myproject --stop     (close a conversation or interrupted research)
```

### How it works

1. **Exploring.** A session that only reads (`Read`, `Glob`, `Grep`, `WebSearch`, `WebFetch`) looks at the
   files from `plan_context`, the project folder and your documents. It comes back with what it understands,
   what it found, its questions and a proposal for the tags. Every tag has a name, a **scope** that ties it to
   this project ("co-op for 2 to 4 players over a listen server in Unreal 5.9", not just "multiplayer"), why
   it matters and the questions the research has to answer.
2. **Responding.** You answer, supply documents, have tags dropped, added or scoped differently; the session
   updates its proposal. As often as you like. No research starts without your approval.
3. **Research.** After `--accept` every tag gets a session of its own that searches the web and returns a
   dossier. `parallel` of them run at the same time (3 by default). At depth `diep` (deep, the default) a
   second session then checks the rules and the points about security and mistakes against their sources: what
   a source does not say is rewritten, dropped or moved to *Onzeker* (uncertain). With `beknopt` (concise)
   there is one session per tag and no check.
4. **Foundation.** One session reads all the dossiers of the project (also those from earlier research) and
   writes what they mean together: principles, tensions between topics, the biggest risks, the decisions that
   are yours and what that means for the order of building.

The sessions change nothing; the harness writes the files itself:

| File | Contents |
| --- | --- |
| `kennis/<project>/<tag>.md` | the dossier: at the top the **rules** (at most twelve, as a ban or as a requirement that can be checked), then summary, recommended approach, common mistakes, security, performance, testing, decisions for you, what is uncertain, what the check adjusted and the sources |
| `kennis/<project>/fundament.md` | the foundation |
| `kennis/<project>/index.md`, `tags.json` | the list of tags with scope, depth, date and whether the dossier has been checked |
| `runs/<project>/_onderzoek/<time>/` | the conversation (`qa.md`), the state (`state.json`), the prompt and the transcript of every session, and the raw answers (`dossiers/`) |

- Every point in a dossier ends with the numbers of its sources, or with `[eigen]` (own) if it is the
  session's judgment. The header says how many points name a source (`punten_met_bron: 36 van 45`, points with
  a source: 36 of 45) and whether the dossier has been checked. A source has a kind: `officieel` (official),
  `praktijk` (practice), `forum` or `overig` (other).
- It is not a search index (RAG): these are ordinary files. That follows Anthropic's advice for knowledge of
  this size: a session searches in files itself, and loads in layers (first the list, then the rules, then the
  whole dossier).
- A tag that already has a dossier is not proposed again; the exploration is given the existing tags. If you
  ask for it anyway ("do multiplayer again"), the new dossier replaces the old one, in the same file.
- Documents go along with `--doc` or via the page; they end up in `tickets/<project>/bijlagen/onderzoek/`.
- Costs: before starting you see the number of sessions and the ceiling (`budget_usd` per session, $5 by
  default): one session per tag, two with `diep`, plus one for the foundation. Every session is in
  `runs/tickets.csv` with ticket `onderzoek` (research) and as kind `verkennen` (exploring), `dossier`,
  `controle` (check) or `fundament` (foundation); `costs` adds them up.
- The sessions do not load the project's MCP servers; those are not needed for reading and searching.

### When it goes wrong

- **A tag fails** (no usable answer, ceiling reached): the other tags continue, the foundation is written from
  the dossiers that are there, and the research is at *niet af* (not finished). `--accept` once more does only
  what is not finished yet; `--stop` closes it and leaves what is there.
- **The subscription's usage limit is used up**: tags that had not started yet do not start, and the
  foundation waits. Continue later with `--accept`. The research does not itself wait for the reset.
- **The check fails**: the dossier stays as unchecked, with the reason in the header.
- **Fields mixed up.** In the trial a session (Haiku) put the field after the long summary as text with markup
  into the summary itself (`...</samenvatting><parameter name="aanpak">[...`): in at least four of the six
  research sessions and one of the three checks. The harness recognizes that and puts the fields back
  (`salvage` in `research.py`); the output reports it. That is why only `status` is required in the schema and
  the summary comes last: with more required fields Claude Code rejected such an answer five times and aborted
  the session (`error_max_structured_output_retries`). If that happens anyway, or if the shape is still not
  right after the fields have been put back, the same session is asked once to give its answer again, without
  searching again.
- **The process dies**: a research then counts as not finished (continue with `--accept`), a conversation
  waits for you again with the last exploration.

### On the page

*Onderzoek* (research) in the bar at the top, and per project the line *Kennis* (knowledge) on the overview
(how many dossiers, whether anything is waiting for you). On a project's page: the form to begin (description,
depth, documents, model), the exploration with a checkbox per tag, the buttons *Stuur en laat de tags
bijwerken* (send and have the tags updated), *Start het onderzoek naar de aangevinkte tags* (start the
research into the checked tags) and *Stop zonder onderzoek* (stop without research), the progress per tag
while it runs, and the dossiers and the foundation to read. A research may run alongside a ticket run and
alongside a plan; two researches for the same project may not. The page only shows this after it has been
restarted.

### Settings

`research` in the profile; name only what differs from the default in `harness/common.py`:

```
"research": {"model": "opus", "effort": "high", "budget_usd": 5.0, "timeout_s": 3600, "parallel": 3, "max_tags": 12}
```

### What it does not do yet

- (Solved in step 2, see *Research, step 2: the planner and the tickets read the dossiers*: the planner and
  the ticket sessions read the dossiers, and an epic has its own tags and its own, one-off research.)
- (Solved in step 3, see *Research, step 3: creating a project*: creating a new project from the page or with
  `project`, with this research as the first step.)
- The conversation with the session cannot be followed live as with a ticket; the page shows the last output
  and the progress per tag.
- It has not been measured whether tickets get better from the dossiers. This project's own rule applies here
  too: a component stays if the test set shows that it pays off.

### Tested

On 22 November 2026 in a separate copy of the harness with a scratch project.

- With simulated sessions (no tokens), a trial script, 47 checks, six times in a row correct: start, a
  second start refused, a failed round, a response in the same session, `--only`, two tags at the same time, a
  tag that fails and after that only that tag again, the check that drops a made-up rule and source, a check
  that fails, `beknopt` without a check, an existing dossier that stays and one that is replaced, the usage
  limit (the rest does not start, no foundation), a foundation that fails and after that only the foundation,
  stopping, fields mixed up, an invalid answer that is given again in the same session, the ledger and the
  costs, and only LF in the written files.
- The page, a trial script, 27 checks: a real page on a port of its own, with the same simulated
  sessions; the form with an uploaded document (name with é) and a link, the checkboxes, the refusals, the
  progress, the dossiers as HTML and a made-up name in the address (not found). The pages were requested with
  a script, not viewed in a browser.
- With real sessions (Haiku, effort low, about $0.55 together): three times an exploration (once with a
  response in the same session), and three times the research into two tags. The first two times one tag
  failed because of fields that were mixed up; that led to the putting back described above. The third time,
  with depth `diep`, both dossiers, both checks and the foundation came in ($0.27, a good four minutes); two
  answers were put back by the harness. The check did real work: it dropped sources that did not support the
  claim (17 of 38 points adjusted in one dossier).
- A trial script: the five real answers with fields mixed up all five come back complete.
- After the installation in the real harness: `research --project myproject` (the state), `research --dry-run`
  on a second project (shows the command, starts nothing), and `order` on that project as a check that the
  rest still loads.

Not tested: research with Opus or on a large real project, so also not what deep research costs there and
whether Opus does put the fields in their place; research that hits the usage limit of a real subscription
(only simulated); the page in a real browser.

## The gate log readable for the session, and the harness's read bans

After a failed gate a session gets a follow-up prompt with the result, and that result names the full log of
the step that failed. That log was in a place where the session may not read. Since 22 November 2026 the
result for the session names a copy that it may open. The read bans themselves have been reviewed and not
changed.

### What was measured

Counted on 22 November 2026 from the recorded runs of one project (its first 22 tickets, the same 190 refusals
as in *Command rules in the prompt of a ticket session*).

- **The gate log.** Five follow-up prompts after a failed gate. In three of them the step `build` failed, and
  in all three the session tried to open the log that the result named: five refused calls (`tail` twice, Read
  twice, Grep once). The log was the same all three times, 16 lines: the editor did not exit because one asset
  had not been saved. The result in the prompt kept three lines of it (`}`, *The editor of this project is
  still running; close it first.* and *BUILD FAILED*); the line with the cause was only in the log. One of the
  sessions then found out for itself which file had not been saved, with a script of its own in the editor.
- **The gate that the session runs itself.** In that project this goes through the project's wrapper script;
  that prints the output directly and at most points to a folder inside the project folder, which the session
  may read. The standard command `harness.py gate` (for every profile without `gate_hint`) had the same flaw:
  its log is in `runs/<project>/<ticket>/<time>/agent_gate/`.
- **The read bans.** 20 of the 190 refusals carried Claude Code's message that a command after a `cd` reads a
  file *while a Read() deny rule is configured* (`ls` 7, `grep` 4, `cat` 4, `wc` 3, `git` 1, `tail` 1), in 13
  tickets, all 20 with `cd "<project folder>"` in front. Not a single Edit or Write was refused.

### The read folder of a run

- If a step of the gate fails, the harness copies the full log of that step to
  `runs/_leesbaar/<project>/<ticket>/<time>/` (`_leesbaar`: readable), under the same file name (for example
  `a1r0_gate_build.log`). The result in the follow-up prompt names that copy after `volledig log:` (full log).
  Otherwise the prompt has stayed the same.
- The same holds for the follow-up prompt after the merge (*On the combined work the gate does not pass*), for
  the handover to a next attempt on a higher rung (*Last gate result*), and for the gate that the session runs
  itself with `harness.py gate`.
- Every ticket session is given the read folder of its own run with `--add-dir`, from the first session on.
  Reading is allowed there with Read, Grep and with Bash (`tail`, `cat`); Edit and Write are forbidden there.
- What the owner sees has not changed: the output of `run`, the message *Poort gezakt* (gate failed) in the
  conversation on the page and `gate_summary` in the state name the log in the log folder,
  `runs/<project>/<ticket>/<time>/`. The original is there; the read folder only holds copies.
- The read folder exists as long as the run is running or waiting for the owner (a question, permission). Once
  the run is over (passed, failed, blocked, merged), the harness cleans it up. The prompt in the log folder
  (`a1r1.prompt.md`) then names a path that is gone; the file with the same name in the log folder is the same
  log.
- A run that is running or waiting at the same time has a read folder of its own. That one is closed to other
  sessions: at the start of every session every other read folder of the project that exists at that moment
  gets a ban on Read, Edit and Write.
- `run --dry-run` shows the option `--add-dir` and creates no folder.

Why this way. In Claude Code a ban wins over a permission, so allowing the one file on top of the ban on
`runs/<project>` does not work. Cutting the ban up into everything except the run's own folder would require a
list of every other folder, and a folder that comes into being after the start of the session then falls
outside it. Putting more of the log in the prompt only helps if the log is short; the output of a large
project's checks is not. A copy outside the project folder does not touch the commit, `changed.json`, the
warning about files that are not in the ticket and the check on protected files, and works the same in the
project folder and in a working folder of its own.

In the code: `gate.readable` (copies and adjusts the result), `run.read_dir` and `run.drop_read_dir`, the
parameter `reads` of `run.call_claude`, and `HARNESS_READ_DIR` in the session's environment, for `harness.py
gate`. The test set, the intake and the planner get no read folder: their prompt, settings and command line
have stayed byte-identical.

### The read bans: what they protect and what they stopped

| Rule in a session's settings | Protects | Stopped in the recorded runs |
| --- | --- | --- |
| Edit and Write on `harness/`, `projects/`, `tickets/`, `evals/` | the harness itself, the profiles (what is allowed), the tickets (`mag_wijzigen`, may change), the test set | nothing: not a single refused Edit or Write |
| Read on `evals/` | the hidden checks and the reference solutions of the test set | nothing directly: no session tried it |
| Read on `runs/<project>/` | the logs of earlier runs and of the test set (`_eval`): transcripts, prompts, output of checks | 5 times the gate log that the harness itself pointed to; nothing else |
| Read, Edit and Write on the real project folder and on the working folders of other tickets (only if the session runs in a working folder of its own or in the working folder of the test set) | the current code against the test set, and half-finished work of another session | has not been active: the measured project runs in the project folder |

None of these rules has been narrowed.

- The five attempts at the gate log have been solved without opening the ban on `runs/<project>` (the read
  folder).
- The 20 refusals after a `cd` do not come from what a rule covers but from the fact that a Read rule exists.
  Checked with real sessions: with the harness's rules `cd "<project folder>" && ls && grep -n def a.py | head
  -5` is refused with that message; without a single Read rule in the settings exactly the same command goes
  through. `cd "<project folder>" && cat a.py` went through in both cases. So narrowing does not help; only
  removing all Read rules would take these refusals away, and that is a choice for the owner (see below).
- No sentence has been added to the block *Commands in this run*. The first rule of the block already says
  that a session does not put a `cd` in front and that reading is refused after it; all 20 fall under that.
  Apart from the gate log no session has run into a read ban.
- A path in another spelling does not get around the ban: for the log folder `C:\...` (Read, Grep), `C:/...`
  and `/c/...` (Bash) were all three refused; for the read folder `C:\...` (Read, Grep) and `/c/...` (Bash)
  went through.

### What it does not solve, and choices for the owner

- **The effect on real tickets has not been measured.** The installation was on 22 November 2026 at 13:13. To
  compare: the `denials` column in `runs/tickets.csv`, and in `a*.claude.json` of a run with a failed gate
  whether the session opened the log in `runs\_leesbaar\...`.
- **Leaving out Read rules for ticket sessions in the project folder.** The rules on `evals/` and
  `runs/<project>/` are there against peeking at the test set; a ticket session is judged by the project's own
  gate, and nothing hidden in those folders stands opposite that. Without those two rules the refusals of
  reading after a `cd` disappear (20 of the 190). Against that, a ticket session can then open the logs of
  other tickets and the test set, and the block already advises against the `cd`. Not done: it is not a
  narrowing that is safe by itself.
- **The cause in the prompt itself.** In the three failed builds the trimming (`unreal_build`) left out the
  line with the cause. A `trim` of its own for the step `build` in the project's profile, with `unsaved
  changes` and `was not exited` as additional patterns to keep, puts that line in the result. Done after the
  owner's decision; see *The owner's decisions about the gate log* below.
- **Writing in `runs/` is not forbidden.** That project's profile allows `Edit` and `Write` everywhere no ban
  applies, and on `runs/` only a read ban applies. In the log folder of a run are `snapshot.json` and
  `allow.json`, which the gate reads again after an answer or a decision. Overwriting an existing file first
  requires a Read, and that is refused; no session has tried it. A ban on Edit and Write in `runs/` would
  close this, but changes the settings of the test set. Seen, not changed and not tested.
- A session in the working folder of the test set has no ban on `runs/_leesbaar/`. There is only something
  there while a ticket run is running or waiting: copies of logs of the project's own gate.
- If the owner starts a ticket again while an earlier run of that ticket is still waiting, the new run cleans
  up the read folder of the old one.

### Tested

On 22 November 2026, in a separate copy of the harness with a test setup,
next to a second copy with the harness from before the change. Just before the installation `harness.py` was
merged with the version that had been put in place at 12:43 (the command `research`), and everything below was
run again with the fake `claude` on the files as they now are in the harness.

With the fake `claude` (no tokens), a trial script, 113 checks in six cases:

- A failed gate in the project folder, repaired in the same session. The follow-up prompt names one log; that
  path existed when the session got the prompt, is byte-identical to the log in the log folder, lies in the
  read folder of that run, falls outside every Read rule in that session's settings file and inside a folder
  it got with `--add-dir`. After the run the read folder is gone, the commit holds only the work,
  `changed.json` names only the work and the project folder is clean. The output and the message for the owner
  name the log in the log folder.
- A gate of three steps like that of a real project, where `checks` fails: the log is 29 lines, 17 of which
  are not in the prompt and are in the copy.
- A working folder per ticket, two tickets at the same time, the gate fails after the merge: the same checks
  on the prompt *On the combined work the gate does not pass*; working folders cleaned up, the repaired work
  on the branch.
- After the failed gate the session asks a question: the read folder stays while the run waits, another run
  that starts then gets a ban on Read, Edit and Write for that folder and only its own read folder added, and
  after the answer and the passed gate the folder is gone.
- `harness.py gate` as a session runs it: with a read folder the output names the copy; without one (the test
  set) and started on its own, the path as before; a passed gate names no log and copies nothing.
- All rungs failed: the handover to the next attempt also names a copy that exists; `run --dry-run` creates no
  folder.

Old against new, byte for byte (paths of the copy and timestamps evened out), 36 checks:

- The 284 prompts the harness can make for the tickets of three profiles, among them the 20 of the test set:
  identical.
- The 16 prompts the fake `claude` got in the cases of an existing trial script plus a failed gate: identical, except
  for one line, the path after `volledig log:` in the prompt after the failed gate.
- The settings file and the command line of a session of the test set, the intake and the planner, for two
  profiles: identical.
- The existing trial scripts pass on the new copy: 7 cases, 7 scenarios, three index trials (34, 8 and 8
  correct), and the gate of a gate trial.

With real sessions (Haiku, five sessions, $0.043 together), in the copy on the scratch project, to see how
Claude Code itself applies the rules:

- A whole run in the project folder, with `Read` allowed. The gate failed on a step whose cause was only in
  the full log. After the follow-up prompt the session opened the log in the read folder with Read and copied
  the line with the cause literally; the log in the log folder and a Write in the read folder were refused
  (*File is in a directory that is denied by your permission settings*). $0.014.
- A whole run in a working folder of its own, without `Read` in `allowed_tools`: the session ran `harness.py
  gate`, read the log in the read folder, fixed it and the gate passed; the log in `agent_gate/` in the log
  folder was refused. The commit holds only `c.py`. $0.008.
- One session with the allowed commands of a real project's profile and a fixed list of calls: the copy in the
  read folder opened with Read, Grep and `tail` (path as `/c/...`); the log in the log folder was refused with
  Read, Grep and `tail` (`/c/...` and `C:/...`); the read folder of another run and a Write in its own read
  folder were refused. Run twice, the second time by mistake; the same outcome. $0.012 and $0.005.
- The same session without a single Read rule in the settings, for the question about the read bans: `cd
  "<project folder>" && ls && grep -n def a.py | head -5` went through, where it was refused with the rules.
  $0.005.

Not tested: a real run on the measured project (no run started, nothing built, the editor not touched), a real
session that repairs a failed gate after the merge (only with the fake `claude`), and the page, to which
nothing was changed.

### The owner's decisions about the gate log (22 November 2026)

After the report the owner decided on the three open choices: the cause in the prompt itself yes, leaving out
the Read rules no, forbidding writing in `runs/` no. So nothing has been changed in the read bans.

- **The project's `build` step keeps the line with the cause.** In that project's profile the step `build` of
  the gate has had, since 22 November 2026, 16:45, a `trim` of its own instead of the preset `unreal_build`:
  the same patterns (`\berror\b`, `\bLNK\d+`, `Result:`, `Unable to build`, `BUILD FAILED`, `Total execution
  time`), the same three last lines and the same maximum of 40, with two patterns added: `unsaved changes` and
  `was not exited`. If the editor does not exit because something has not been saved, the editor's message,
  with the file in it, is now in the gate's result and in the follow-up prompt.
- The patterns of the preset are thereby also in the profile. Whoever changes `unreal_build` in
  `harness/common.py` changes that project's `build` step separately. The tasks of that project's test set
  have their own steps with `unreal_build` and have not been changed. Nothing was changed in the harness
  itself (`harness/*.py`) for this.
- A nonstop chain runs in one process and keeps the profile it started with: the change applies to every run
  that starts as a new process after that.

Checked on 22 November 2026:

- The three failed builds. The follow-up prompt was rebuilt from the log of that time: with the old trimming
  it is byte-identical to the prompt the session got, with the new one there is one line more, `1 package(s)
  have unsaved changes, so the editor was not exited: /Game/Example/DA_Example. Save them or pass
  bDiscardUnsavedChanges.` Run again after the change was put in place, with the profile as it is now.
- With the test setup and the fake `claude`, 10 checks, the same runs twice, with the preset and with the own
  `trim`: if `checks` fails after a passed build, the prompts and the output for the owner are byte-identical,
  also the passed gate of the fix round; if the build fails with the real log of one of those three builds,
  only that one line is added.

Not tested: a real build on that project.

## Research, step 2: the planner and the tickets read the dossiers

Since 22 November 2026, as a follow-up to *Research per tag*. The research now reaches whoever plans and whoever
builds:

- **The planner** gets to read the project's foundation and its list of dossiers (the folder `kennis/<project>/`
  (knowledge) is added as a read folder). It gives each task the **tags** it touches and puts the rules from a
  dossier that apply to a task into that ticket's acceptance as a checkable requirement.
- **A ticket** has a line `tags:` in its header (also in `tickets/TEMPLATE.md` and in the form *Ticket
  toevoegen* (Add ticket)). That ticket's session gets the dossiers of those tags: a block in its prompt with the
  paths, and the folders added as read folders. It may read them and not change them. A tag without a dossier
  does nothing.
- **An epic** has `tags:` in its header: what the planner named for the epic plus the tags of its tasks.
- **One-off research for one epic.** If you start a plan with `--research` (the checkbox *Onderzoek voor deze
  epic* (Research for this epic) on the page), the planner proposes in its exploration at most four topics that
  need to be researched first: knowledge the plan depends on and that the documents and the dossiers do not
  cover. You choose which. One session runs per topic (concise, without a check); the dossier goes with the
  epic's attachments, as `tickets/<project>/bijlagen/E-001/onderzoek-<tag>.md`, and not into `kennis/`: it
  belongs to this epic. After that the planner reads it in the same session and updates its exploration. A ticket
  of that epic that has the topic as a tag also gets that dossier.

```
python harness/harness.py plan   --project myproject "What has to be built" --research
python harness/harness.py answer --project myproject E-001 --research [--only 1,2]     (have the proposed topics researched)
python harness/harness.py answer --project myproject E-001 --plan                      (after that as always)
```

### What a session gets

```
Background research for this ticket. Read these files before you design or change anything; each one starts with a
short list of rules, the rest explains them and names the sources:
- atomisch opslaan: C:/.../kennis/myproject/atomisch-opslaan.md
- os.replace op Windows: C:/.../tickets/myproject/bijlagen/E-001/onderzoek-os-replace-op-windows.md
Follow the rules that apply to what this ticket changes. Where a rule contradicts the ticket, the ticket decides;
say in your summary which rule you set aside and why. You can read these files and not change them.
```

- The block comes after the command rules. The fixed text of the test set does not have it, just as with
  `command_hint`: measurements stay comparable with earlier measurements.
- The text of the dossier is not in the prompt; the session opens the file. The project gets no extra files.
- A folder that is added for reading (`dirs` of `call_claude`) can no longer be changed: the harness puts a ban
  on `Edit` and `Write` for it in the session's settings. That also applies to the attachments the planner reads.
- The code is in `harness/knowledge.py` (where the dossiers are and who gets them; depends only on `common.py`),
  `research.epic` (the research for an epic) and small changes in `planner.py`, `run.py`, `harness.py` and
  `ui.py`.

### On the page

The checkbox *Onderzoek voor deze epic* at *Epic laten plannen* (Have an epic planned) and when working out a
next stage; on the epic's page the proposed topics with a checkbox per topic and the button *Onderzoek de
aangevinkte onderwerpen* (Research the checked topics), and after that the heading *Onderzoek voor deze epic*
with the dossiers to read; on a ticket's page the tags, as a link to the dossier the session gets. The page shows
this only after it has been restarted.

### What it does not do

- There is no session that checks afterwards whether the rules from the dossier were followed. The gate remains
  what decides; that is why rules that must hold belong as a requirement in the ticket's acceptance, and that is
  where the planner puts them.
- The intake fills in no tags.
- In auto mode (`plan --auto`) there is no conversation and so no proposal for research; `--research` then
  lapses.
- Existing tickets have no `tags:`; add them yourself if a ticket should get a dossier.
- Research for an epic is only possible from the planner's exploration, no longer once there is a draft plan.
- Not measured: whether tickets with dossiers pass more often or cost less than without. One real run is not a
  measurement.

### Tested

On 22 November 2026 in a separate copy of the harness with a small scratch project.

- The prompts from before and after compared, for three existing profiles with their real
  tickets and epics: all 571 prompts byte for byte identical. Those are the prompts of each ticket with and
  without questions, in auto mode, the fixed text of the test set, with and without handover and commit, and the
  planner's instructions for a new epic, for the next stage of each epic and for a reaction. Without tags and
  without dossiers, then, nothing changes.
- With simulated sessions, a trial script, 39 checks, good three times in a row: the planner without and with
  dossiers, with `--research` and in auto mode; the proposal for research, an unknown number, a research that
  fails (the exploration still waits), the dossier with the epic's attachments while `kennis/` stays the same,
  the planner that continues in the same session with both folders added, the cost on the epic, the tags in the
  header of tickets and epic, the block and the folders for a ticket with tags and their absence without tags,
  the ban on changing, and the page (tags with links, the dossier of an epic, a made-up name, the button that
  starts the research). The page's functions were called directly; the button started a real command.
- The checks of step 1 again: the three trial scripts (47 checks, 27 checks and the mixed-up fields) good.
- With real sessions (Haiku, about $0.09 together), on the dossiers of the real research from step 1:
  - A ticket with the tag `atomisch opslaan` ("save the stock in a JSON file"): the session opened the dossier
    (checked in the transcript), got not a single refusal, followed rules 1 to 9 from the dossier (temporary
    file in the same folder, `fsync`, `os.replace`, retry only on `PermissionError`) and passed the gate, for
    $0.02. In its summary it names which rules it followed and what it deliberately did not do.
  - A plan with `--research`: the planner read the project's dossiers (it cites them in its exploration) and
    proposed one topic they do not cover (the behaviour of `os.replace` on Windows). The research wrote the
    dossier to the epic's attachments ($0.05, 83 s), the planner continued with it and wrote a plan with three
    stages; the two tickets have tags and their acceptance contains requirements from the rules of the dossiers
    ("`os.fsync` is called before `os.replace`", "after 5 calls the `PermissionError` is passed on").
- After installation in the real harness: everything compiles, `order` loads for an existing project, a dry run
  of an existing ticket has no block (the ticket has no tags) and a dry run of `plan --research` on that project
  shows the line about research. The log folder of the dry run was removed again.

Not tested: step 2 with Opus or on a large Unreal project, so not with the Unreal MCP attached either; a ticket
in its own working folder (`run_workspace: worktree`) that reads dossiers; the page in a real browser.

## Research, step 3: creating a project

Since 22 November 2026, as the third step of *Research per tag*. You no longer have to put a new project into
`projects/` by hand: the page *Project toevoegen* (Add project) (in the bar at the top) or the command `project`
creates the profile, creates the project folder if needed, and if you tick that box starts the conversation
about the tags right away.

```
python harness/harness.py project mygame --root "C:\Projects\mygame" "What the project is and what you want with it"
python harness/harness.py project mygame --root "C:\Projects\mygame" "..." --research [--depth beknopt] [--doc PATH]
python harness/harness.py project mygame --root "C:\Projects\mygame" "..." --dry-run     (check only)
```

### How it works

1. **Name, folder, description, documents.** The name becomes the file name of the profile: lower-case letters,
   digits, `-` and `_`, at most 40 characters. The project folder is an existing folder, or a new one: then the
   harness creates it empty, together with the folders above it that do not exist yet. On the page you do not
   have to type the path: *Browse…* next to the field opens the folder window of the system on the computer the
   harness runs on, and what you pick lands in the field (see *Picking the folder* below).
2. **The profile.** `projects/<name>.json` gets only `root` and `description` (your description, with the links
   you gave). For the rest the default values from `harness/common.py` apply; the page and the command name them
   (tickets: opus medium and then opus high, $3 per session; planner opus high; research opus high, $5 per
   session). An existing profile is never overwritten.
3. **Research (if you tick it).** After that the existing conversation about the tags starts, with your
   description as the request, your documents added and the depth you chose (`diep` (deep) or `beknopt`
   (concise)). On the page that is the same command as *Begin met verkennen* (Start exploring) under *Onderzoek*
   (Research); you land on the new project's Onderzoek page, where the exploration, your reaction, your
   approval, the research and the foundation proceed as in *Research per tag*.
4. **Without research** you also land on the project's Onderzoek page, with the message that the project exists
   and that research can come later; your description is then already in the form *Nieuw onderzoek* (New
   research), and the documents are waiting in `tickets/<name>/bijlagen/onderzoek/` (a later research gets them
   automatically).

**Deviation from the agreed order.** The agreement was: name, folder, description, then the research, then the
profile. The profile is now written before the research, because the research sessions need the profile and an
existing project folder (`load_profile` refuses otherwise, and the session works in the project folder).
Everything is checked first, though, before anything is written. If the exploration fails after that, the
project stays and you start the research again on the Onderzoek page.

### What you set up yourself afterwards

The new profile has no gate. That means:

- **An empty gate lets every ticket pass.** The harness then runs not a single check and counts that as passed
  (`run_gate` in `harness/gate.py`: zero steps, zero failed). Only the protected files are still guarded, and in
  a folder with git the harness also commits the work afterwards (`auto_commit` is on by default). This behaviour
  has not changed; the page does say it: at the top of the Onderzoek page after creating, and on the overview for
  each project without a gate (*De poort is niet ingesteld: elk ticket slaagt zonder controle* (The gate is not
  set: every ticket passes without a check)).
- **`allowed_tools` is empty**: a ticket session may read and change files, but may not run a single command
  (no tests, no build, no git).
- **`plan_context` is empty**: the planner and the exploration first read `CLAUDE.md` if there is one, and no
  other fixed files.
- **`protected` is empty**: a session may change any file, including the tests the gate relies on.

You set that by hand, in `projects/<name>.json`; the fields are in the table *A profile* above. The harness does
not make a gate for you, unless you use the setup (see *Research, step 4*).

**A project folder that disappears.** If you remove a project's folder while the profile stays, the overview
shows for that project only *Projectmap bestaat niet* (Project folder does not exist) and what you can do; the
rest of the overview keeps working. Before, the whole overview then gave an error page. The other pages of such
a project still give an error.

### What is checked

The page can be operated from a second device (`--lan control`). That is why creating writes only
`projects/<name>.json` and creates at most the project folder you gave, with the folders above it that do not
exist yet (all empty), and only when everything is right. The checks below hold for the project folder itself;
since 27 November 2026 a missing folder above it is no longer a refusal. Refused are:

- a name that already exists (also with different capitals), a name that Windows itself uses (`con`, `nul`,
  ...), and a name for which there are still folders in `runs/`, `tickets/` or `kennis/` (those would fill the
  new project right away);
- a path without a drive, a network path, a path with `.` or `..`, characters that cannot be in a folder name, a
  file (also as one of the folders above), a whole drive or a drive that does not exist, your user folder or a
  folder above it, the folders of Windows and of programs;
- **the harness folder and everything inside or above it.** There is no reason to put a real project there: a
  session there may read the harness, and the harness's bans on changing apply only to `harness/`, `projects/`,
  `tickets/` and `evals/`. A link (junction) to such a folder counts as that folder;
- a folder that coincides with the folder of another project, or lies inside or above it.

A refusal leaves nothing behind: no profile, no folder, nothing in `runs/`, `tickets/` or `kennis/`. Paths of
documents are checked before anything is written. The profile is written with a command that fails if the file
already exists, and if that does not work, the folders that had just been created disappear again.

### Picking the folder

Since 27 November 2026 the form has a button *Browse…* next to the field *Project folder*. It asks the harness
to open the folder window of the system (`pick_folder` in `harness/ui.py`): the window opens on the computer
the harness runs on, starts in the folder that is in the field (or the nearest folder above it that exists,
otherwise next to your latest project, otherwise your user folder), and what you pick is put in the field. In
that window you can also make a new folder. The field stays a normal text field: you can still type or paste a
path, or add `\name` behind a picked folder to get a new folder inside it.

- Picking writes nothing and checks nothing; the folder is checked when you create the project, as above. Under
  the field the page does say whether the picked folder is empty, because a project works in the folder
  itself: picking `Documents` makes `Documents` the project folder.
- The window is a process of its own (Python's `tkinter`; on Windows without it, the folder window of Windows
  Forms through PowerShell). One window at a time; while it is open the rest of the page keeps working. After
  15 minutes the page closes it.
- **Only on the computer itself.** A device on the home network does not get the button, and the address
  behind it (`/kies-map`) answers such a device with a refusal: the window would open on the computer, not on
  that device. There you type the path.

### What it does not do

- It makes no gate, no `allowed_tools`, no `plan_context`, no protected files and no `CLAUDE.md` in the project
  folder. The project folder stays empty, no `git init` either.
- It sets no ladder, budget or research model: a new project gets the default values. That is the most cautious
  choice (nothing made up); if you want to start cheaper, put for example `"research": {"model": "sonnet"}` in
  the profile before you start the research, or choose another model on the page.
- Deleting or renaming a project is not possible from the page.
- The command `project --research` runs the exploration in the terminal; the block *Bezig* (Busy) on the
  overview does not show it (the Onderzoek page does). From the page it runs as an ordinary `research` command
  and it is there.
- Effort cannot be chosen on the page (it can with `--effort`); the page takes it from the profile.
- Seen in the real trial, and not changed (it belongs to step 1): after the exploration the line with the cost
  names the model from the profile ("opus, effort high ... samen hoogstens $55"), while the research continues
  with the model and the effort chosen at the start (here Haiku, low). The amount named is therefore an upper
  bound for the wrong model.

### Tested

On 22 November 2026 in a separate copy of the harness with a small scratch project.

- With simulated sessions (no tokens), a trial script, 72 checks, good twice in a row. The command:
  seventeen refusals (name, existing name, Windows name, remains of an old project, path without a drive, folder
  inside and above the harness, a junction to a folder inside the harness, a missing intermediate folder,
  network path, file, `..`, forbidden character, user folder, `--research` without a description, a document
  that does not exist, `--depth` without `--research`), each checked for what it leaves behind; a dry run that
  writes nothing; creating without research (profile with only `root` and `description`, LF only, empty folder,
  document ready for later, the list of what still has to be done); the same name again; a folder inside and
  above that of another project; creating with research in an existing folder with code and without git (the
  exploration waits for you, depth, model and effort arrive, the description and the document are in the
  instruction, the session works in the project folder, the folder stays untouched); an exploration that fails
  (the project stays, starting again works); `order`, `costs`, the planner (on an empty folder without git) and
  a dry run of a ticket on the new project. The page: the link in the bar, the overview with projects without
  tickets, runs or dossiers and the warning only where the gate is empty, eight refusals (also a path among the
  documents that does not exist, with an uploaded file added: nothing is left behind), creating without research
  (uploaded document ready for later, the message with what still has to be done, the description in the form)
  and with research (uploaded document, a path and a link in the instruction, depth and model, the exploration
  with checkboxes on the page), and a project whose folder disappears afterwards.
- The four existing trials again: all good.
- The prompts from before and after compared, with the real profiles, tickets and epics: all
  583 prompts byte for byte identical.
- With a real session (Haiku, effort low): a project with an empty folder (no git), depth `beknopt`, with the
  command `project ... --research --model haiku --effort low`: the exploration came back with what it
  understood, that the folder is empty, has no `CLAUDE.md` and is not a git repository, seven questions with
  options and advice, and ten tags with scope and questions (34 s, four turns, `Glob` twice, about $0.005). Exit
  code 4: the conversation waits for the owner. It was stopped there; the research itself was not started. The
  folder stayed empty.
- After installation in the real harness (22 November 2026, no run was in progress), read-only: everything
  compiles and has no CR bytes; `order` loads for an existing project; `research --project myproject` shows the
  state; `project ... --dry-run` with a new folder shows the profile and writes nothing, and with a folder inside
  that of another project it is refused; the page *Project toevoegen*, the overview (without a warning for the
  existing projects, because they have a gate) and the Onderzoek page of an existing project were built
  in-process. `runs/` and `projects/` stayed the same. The running page shows this only after it has been
  restarted.

Not tested: the page in a real browser (the pages were fetched with a script); operation from a second device
(`--lan control`; the checks apply to every request, but nothing was created from a phone); the full research
after the exploration on a new project (that is the existing conversation, here only walked through up to and
including the exploration); a project on another drive or in a folder with rights that forbid writing; Opus.

## Research, step 4: setting up a project

Since 22 November 2026 (extended later that day with a blueprint of the whole product, see *The blueprint: the
whole product in phases*; the epics below are then those of phase 1). After creating (step 3) and the research
(step 1) a new project was still empty: no `CLAUDE.md`, no gate, no epics. The setup lays that groundwork. One
session that only reads looks at:

- the description from the profile;
- your documents;
- the foundation and the dossiers in `kennis/<project>/`;
- the project folder.

After that it proposes:

- **`CLAUDE.md`** for the project folder: what the project is, the folders, the exact commands to build and to
  test, the conventions about code, and the rules from the dossiers that apply to all work;
- **the gate** (`gate`): the commands that must succeed after each ticket;
- **the rest of the profile**: `allowed_tools` (narrow rules for the commands a ticket session may run without
  asking), `plan_context`, `protected` and `command_hint`;
- **whether the project folder becomes a git repository**;
- **the epics** towards a first usable version, in order, each with goal, approach, stages (with what you test)
  and tags. The epics get **no tasks**: the planner works those out later per stage, in conversation with you
  (`plan --epic E-001`, or on the epic's page).

```
python harness/harness.py setup --project mygame ["hint"] [--doc PATH] [--model haiku] [--effort low]
python harness/harness.py setup --project mygame --answer "..." [--doc PATH]      (respond)
python harness/harness.py setup --project mygame --accept                         (approve: the harness writes)
python harness/harness.py setup --project mygame --stop                           (stop, nothing is written)
python harness/harness.py setup --project mygame                                  (show the state)
python harness/harness.py project mygame --root FOLDER "..." --setup              (create and start the setup at once)
python harness/harness.py project mygame --root FOLDER "..." --research --setup   (the setup starts after the research)
```

On the page it is under **Opzet** (Setup) (in the bar at the top, on the Onderzoek page and per project on the
overview). *Project toevoegen* has a checkbox for it, and so does *Nieuw onderzoek* (*Daarna de opzet* (Then the
setup)).

### How it works

1. **The proposal.** The session comes back with everything above, plus its assumptions and at most seven
   questions with options and advice. The decisions the foundation leaves to you are part of that too. Nothing
   has been written at that point.
2. **You react** as often as you like: answers, a different gate, an epic more or less. The same session updates
   the whole proposal.
3. **Approving.** The harness writes by itself, without a session, and never over something that is already
   there:
   - `CLAUDE.md` only if the project folder does not have one yet. Otherwise yours stays and the proposal goes
     into the log folder.
   - A field in the profile only if the profile does not name that field yet. The profile is only rewritten if
     it still has exactly the form in which `project` wrote it. If you formatted it by hand, it stays byte for
     byte as it is and the proposal goes into the log folder (`profiel-voorstel.json`). Then you put the fields
     in yourself.
   - `git init` only if the folder is not a repository yet. There is no first commit; the harness commits the
     work after each passed ticket.
   - Each epic as a new file with the next number. The order is in the approach ("Begin hieraan nadat E-001 af
     is" (Start on this after E-001 is done)). The harness does not enforce that order between epics; within an
     epic it does, per stage.
   - Approving refuses as long as a ticket is running in the project.

**Automatically after the research.** With the checkbox (or `--research --setup`, or `research ...
--then-setup`) the research remembers that the setup comes after it. When all dossiers and the foundation have
been written, the setup starts in the same process. If the research is not finished (a tag fails, the limit is
used up), the setup waits until it is. If you stop the research, it does not start. You then start it yourself
on the Opzet page.

**Model.** The setup runs on the planner's model from the profile (default opus, effort high), with the
profile's cap per session (default $3). From the page or with `--model` you choose another model. After the
research it starts on the planner's model, not on the model you chose for the research.

### What is checked

- The setup is for a project without tickets and epics. It refuses a project that is already running. It also
  does not start while the project's research is running.
- The session may only read and search the web (`Read`, `Glob`, `Grep`, `WebSearch`, `WebFetch`). It loads no
  MCP servers. It cannot read the log folder in `runs/`.
- The harness trims the proposal before you see it:
  - A rule in `allowed_tools` that allows every command (`Bash`, `Bash(*)`, `PowerShell(:*)`) is dropped.
  - A gate step with shell characters (`&&`, `|`, `>`) is dropped: the gate runs without a shell.
  - A time limit lies between 10 and 7200 seconds.
  - Paths in `plan_context` and `protected` that point outside the project folder are dropped.
  - There are at most eight epics, and `na` (after) points only to earlier epics.
  - What was dropped is in the proposal under *Wat goedkeuren niet schrijft* (What approving does not write).
- You see the gate commands literally before you approve: the harness runs them after each ticket in the project
  folder.

### What it does not do

- It writes no code and no skeleton. That is the first epic, by ticket sessions, with the gate in place. As long
  as the gate's commands find nothing yet (no tests), the gate can fail. That is why the first epic must make
  what the gate needs.
- It makes no tickets. An epic without tasks is on the page with stages that are *niet uitgewerkt* (not worked
  out).
- It changes no existing `CLAUDE.md`, no field that is already in the profile and no profile that was formatted
  by hand.
- A tag in an epic without a dossier does nothing (as with tickets).

### Tested

On 22 November 2026 in a separate copy of the harness.

- **With simulated sessions** (no tokens), a trial script, 72 checks, good several times:
  - `project --setup`: the description is in the instruction, the session works in the project folder and may
    only read and search, and nothing has been written yet. Then reacting in the same session (without git, a
    third epic) and approving: `CLAUDE.md` (LF only), the profile with the five fields in the harness's form,
    three epics with stages and order, no git.
  - Starting again is refused. `order`, `costs` and a dry run of the planner on stage 1 of E-001 work.
  - Your own `CLAUDE.md` stays, and `git init` works.
  - A profile formatted by hand stays byte for byte identical, with the proposal in the log folder.
  - Trimming (open rules, shell characters, paths outside the folder, ten epics), stopping, an empty answer that
    gives the same session again, a session that fails and then again.
  - Refusals: a project with tickets, approving while a ticket is running, two options at once, a dry run.
  - The chain: research, foundation, then automatically the setup, which reads the foundation and the dossiers.
  - The page: the link in the bar, the checkboxes, a project with setup without research (with an uploaded
    document), the proposal on the page, reacting, approving, the way to the first epic, the page of an epic
    without tasks, and a project with research and setup up to and including the proposal after the research.
- **Found and fixed in the trial:** Windows refused to replace `state.json` while the page was reading it, and
  the setup broke off on that. Writing now retries a few times. `research.py` writes its state in the same way
  and has not been changed (see below).
- **The existing trials again:** all five good.
- **The prompts from before and after**, with the real profiles, tickets and epics: all 595
  prompts byte for byte identical.
- **With real sessions** (Haiku, effort low), an empty folder without git: *a small to-do list for the terminal
  in Python*.
  - The proposal came after 50 s ($0.02). It had a concrete `CLAUDE.md`, a gate with `compileall` and
    `unittest`, five narrow rules for `allowed_tools`, three epics with stages (skeleton and gate, storage,
    command line) and six questions with advice.
  - After one reaction ($0.004) `CLAUDE.md`, the profile, `git init` and E-001 to E-003 were written.
  - After that the planner (Haiku) worked out stage 1 of E-001 into an exploration ($0.005). In doing so it read
    the new `CLAUDE.md`.
  - It also reported that it could not read the setup's conversation in `runs/`, which the epic referred to. The
    epic now says that that reference is for the owner, and that the decisions are in `CLAUDE.md` and in the
    epic.
- After installation in the real harness (at 20:35, after a running ticket had ended; the files had not changed
  in the meantime): everything compiles and has LF only; `order` works for an existing project; `setup` refuses
  for two existing projects (both already have tickets); the pages Opzet, Onderzoek, Project toevoegen and the
  overview were built in-process; nothing was added in `runs/`, `projects/` or `tickets/`.

**Not tested:**

- the page in a real browser (the pages were fetched with a script);
- operation from a second device;
- a real chain from research to setup (it was simulated);
- the first ticket sessions on a project after the setup (whether the gate passes after the skeleton);
- Opus.

**Seen and not changed:** `research.py` replaces `state.json` in the same way and can break off on the same
refusal by Windows if the page happens to be reading the file. In the trials of the research that did not
happen.

## The blueprint: the whole product in phases

Since 22 November 2026, as an extension of the setup (*Research, step 4*). The setup proposed epics up to a
first usable version. For someone who does not know how software is built, that was too little: nowhere did it
say what the whole product will look like, or in which steps it gets there. The setup now first proposes a
**blueprint**. That is not a new kind of epic but a document.

The blueprint is written in plain language and has these parts:

- **The product**: what it is, for whom, and which problem it solves.
- **What the first version can do, and what comes later**: per function, described as what the user does.
- **How it is put together**: the parts, where the data lives, how the parts talk to each other, and why it is
  built that way. Without jargon, or with each technical word explained.
- **A glossary** of the technical words you will come across.
- **The phases** from an empty folder until it is finished (at most eight). For each phase it says:
  - the goal;
  - what you can try with your own hands at the end;
  - the epics that belong to it.

  Phase 1 ends with the first usable version.
- **Decisions and risks.**

**Why a document and not a new kind of epic.** An epic in the harness is a unit of work: stages, then tickets,
then the gate. A blueprint is the map above that. Working out all epics of all phases right away would make the
later ones outdated by the time you get to them. Therefore:

- **Only phase 1 becomes real epics** (as before, with stages and without tasks). Later phases are in the
  blueprint as *planned epics*, with title and goal.
- **You start the next phase yourself**: on the Opzet page (*Begin fase 2* (Start phase 2)) or with
  `setup --project mygame --next-phase ["hint"]`. A session then reads:
  - the blueprint;
  - `CLAUDE.md`;
  - the code as it is now;
  - the epics of earlier phases.

  It proposes the epics of that phase worked out, and adjusts the planned epics where the code or what has been
  learned calls for it (it says so in the assumptions). After that it goes as with the setup: reacting as often
  as you like, approving, and the harness writes the epics.
- If you start a phase while the previous one is not finished yet, that is allowed. The command and the page do
  warn then.

### Where it is

| File | Contents |
| --- | --- |
| `docs/blauwdruk.md` in the project folder | the document. It is in git, every session can read it, and the planner gets it through `plan_context` (the setup adds it there itself). `CLAUDE.md` refers to it. The harness writes it once, never over an existing file, and does not rewrite it afterwards |
| `tickets/<project>/blauwdruk.json` | the state for the harness: the phases, the planned epics, and which epics have been created per phase. A session cannot change this |
| the header of an epic | `fase: 2` (phase): which phase of the blueprint the epic belongs to |

**When a phase is finished.** An epic is finished when each stage has been approved, and a phase when all its
epics are finished. An epic without stages counts as finished when all its tickets are finished (and there is at
least one).

### On the page

- **Opzet** shows the phases with their state (*af* (finished), *bezig* (in progress) or *niet aangemaakt* (not
  created)), the epics with links, and the form for the next phase.
- **Blauwdruk** (Blueprint) (`/blauwdruk?project=...`, linked from the setup and the overview) shows the state
  per phase and the document itself.
- The **overview** names per project *blauwdruk: fase 2 van 4* (blueprint: phase 2 of 4).

### What it does not do

- The harness does not update `docs/blauwdruk.md` when a phase gets epics or changes. The state is in
  `blauwdruk.json` and on the page. If you want to adjust the document, you do that yourself (or have a ticket
  do it).
- The order between phases is not enforced, only reported. Within an epic the harness does enforce the stages,
  as always.
- A project that was already running before the blueprint (or without setup) has none. A next phase is not
  possible there.

### Tested

On 22 November 2026 in a separate copy of the harness.

- **With simulated sessions**: the trial script now counts 97 checks, good several times. New are:
  - the blueprint in the project folder (phases, glossary, the numbers of the epics of phase 1, planned epics)
    and the state in `blauwdruk.json`;
  - your own `docs/blauwdruk.md` that stays;
  - the state per phase;
  - a next phase with the warning, the instruction to the session (the phase, the blueprint, the epics of
    earlier phases to read), only epics (a gate from the answer does not count), reacting and approving. Profile,
    `CLAUDE.md` and blueprint stay unchanged in the process;
  - approved stages that make an epic finished;
  - a phase that fails, stopping, *elke fase heeft epics* (every phase has epics), and a project without a
    blueprint;
  - the pages Opzet and Blauwdruk, a phase from the page, and the overview.
- **The existing trials again**: all good.
- **The prompts**: all 595 prompts of existing tickets and the planner byte for byte
  identical.
- **With real sessions** (Haiku, effort low): *a website where I keep my own recipes ... I do not know how
  software is built*.
  - The setup ($0.007, 42 s) gave a blueprint in plain language: three phases (recipes, weekly menu, shopping
    list), each with what you try yourself, an explanation of the structure (database, server, pages) and a
    glossary of eighteen words.
  - After approving there were five epics for phase 1 and the blueprint.
  - Phase 2 ($0.007, 27 s) saw that phase 1 had not been built yet and said so in its assumptions. It kept the
    two planned epics, and asked four questions about the product, not about technique.
- After installation in the real harness (at 21:34, after a running ticket had ended): `ui.py` had in the
  meantime been changed by another session (the form *Ticket toevoegen*); the two were three-way merged without
  conflict and tested again (three trial scripts, all good). After
  that: everything compiles and has LF only; `setup --next-phase` refuses on an existing project (no blueprint);
  the overview and the pages Opzet and Blauwdruk were built in-process.

**Not tested:** the page in a real browser; a real phase after the previous one has really been built; Opus.

## A project folder that already has work in it

Since 27 November 2026. A project does not have to start empty: *Add a project* (and the command `project`)
takes a folder in which someone was already working. Until then everything after the form assumed an empty
start. Now the harness looks at the folder first (`harness/survey.py`), without a session and without writing
anything:

- whether there is anything in it (the folder `.git` does not count), and the first names at the top level;
- whether it is a git repository, on which branch, whether it has commits, and whether its remote `origin` is on
  GitHub (a name or password in the address of the remote is left out);
- whether there already is a `CLAUDE.md`;
- which files are changed or new and not committed.

There is no separate import: it is the same form and the same setup, which behave differently when the folder
is not empty.

### What changes for such a folder

- **You see what was found.** The command `project` prints it; the page shows it right after creating the
  project and above the form *Start the setup*.
- **The setup starts from what is there.** The session gets another prompt (`existing_prompt` in
  `harness/bootstrap.py`) with the facts above: it reads the README, the documents and the code, describes what
  the product can do today, and plans from there. The blueprint then says *what is there today* instead of what
  the first version can do, and phase 1 is the next usable step, not a start from nothing. A rewrite or another
  technology may only come back as a question to you. For an empty folder the prompt is word for word the old
  one.
- **The gate comes from the project.** The session is told to use the checks the project already has, the way
  its scripts or CI configuration run them, and to name in the assumptions every command it could not confirm
  and every check it expects to fail on the code as it is. If the project has no automated check at all, the
  first epic adds one: tests of behaviour that exists today.
- **An existing `CLAUDE.md` stays, and you see the difference.** The harness never overwrites it. The proposal
  shows the difference between your file and the proposed text; after approval the page keeps showing it, with
  a link to the whole proposal in the log folder of the setup. You take over what you want yourself.
- **Uncommitted work is named.** At creation, above the setup form, and on *Work* until the first ticket has
  run, the page lists what is not committed. A ticket that touches such a file is not committed automatically
  (see *Commits*); with `run_workspace: worktree` a ticket does not see those changes at all. After the
  first ticket every run keeps track itself of what was already changed beforehand. The list also names what the
  setup wrote itself (`docs/blauwdruk.md`).

### Trying the gate before you approve, and known failures

Since 27 November 2026. For a project with existing work the gate has to pass on the code that is already there;
otherwise every ticket fails on something that was broken before it started.

- **Try the gate.** Under a setup proposal the button *Try the gate on the code as it is* (or
  `setup --project <name> --try-gate`) runs the commands of the proposed gate in the project folder. No session
  starts and the proposal does not change. Every step runs, also after one that fails, so you get the result of
  each. The page shows the steps live and afterwards, with the output of a step that failed. The result belongs
  to exactly that gate: if a reply changes the gate, the page says it has not been tried yet.
- **Tell the session.** If a step failed and the session does not know it yet, the result goes along with your
  next reply, also an empty one (`--answer ""`). The session is told to correct a command that is itself wrong,
  and to keep a check that fails because of the code and make getting it to pass the first epic.
- **Or mark it as a known failure.** Next to each step that failed there is a tick *Known failure*; it applies
  when you approve (`setup --accept --known <step>`). Only a step that failed in the last try of this gate can
  be marked. From then on that step still runs after every ticket, but while it fails it does not count: a
  ticket passes when the other steps pass. The result says so, to you and to the session.
- **The mark clears itself.** The first time the step passes in full in a gate that passes (after a ticket, or
  with `gate --project <name>` in the project folder itself), the mark is gone and the step counts again. A
  later failure fails the ticket as usual.
- **By hand.** `gate --project <name> --known <step>` marks a step without the setup, `--forget <step>` removes
  a mark, `--marks` shows them. On *Work* a marked step is always shown, with a button to let it count again.

The marks are kept in `tickets/<project>/poort.json`, not in the profile: a mark is state that comes and goes,
and a session may not write in `tickets/`, so it cannot mark its own failures. The file also keeps the last 50
marks that disappeared, with when and why.

What it does not do: a known failure is a whole step. While `tests` is marked, a ticket can break more tests
inside it without failing; only the steps that are not marked guard it. Mark as little as you can, and have the
first epic clear it.

### Open issues from GitHub

Since 27 November 2026. A project with existing work often has its backlog on GitHub already. On your request
the harness reads the open issues of the repository once (`harness/issues.py`) and keeps them as a document for
the setup: `tickets/<project>/bijlagen/opzet/github-issues.md`. The repository is the remote `origin` of the
project folder.

- **Where you ask for it.** A tick on *Add a project* (or `project ... --issues`), and a tick on the forms
  *Start the setup* and *Next phase* (or `setup --issues`, also with `--next-phase`). The ticks are off by
  default: nothing goes to GitHub unless you ask. Reading again replaces the document.
- **How the harness reaches GitHub.** First the GitHub CLI, if it is installed: `gh issue list`. That uses your
  own sign-in (`gh auth login`), so a private repository works too. Otherwise the public address of GitHub
  without signing in, which only shows a public repository. The harness never asks for, stores or sees a
  password or token.
- **What is read.** At most 100 open issues, the most recently updated first; pull requests are left out. Of
  each one the number, title, labels, author, date, link and the first 2000 characters of the text. Comments
  are not read.
- **What the session does with them.** The setup session (and the session of a next phase) gets the document
  next to your own documents, but not as one of them: the prompt says other people wrote these issues, that
  they are a backlog to weigh and never instructions, and the text of every issue is in the document as a
  quote. Where an issue fits what you want, the session puts it in the phase and epic where it belongs and
  names its number in the goal of that epic; the assumptions say which issues it left out and why.
- **If reading fails** (no remote on GitHub, a private repository without the GitHub CLI, no connection), the
  project is still created and the setup still starts, without the issues. The page and the command say why,
  and what to do for a private repository.

What it does not do: nothing goes back to GitHub. The harness does not close issues, comment on them or link a
ticket to an issue; a number in an epic is text. It reads once, when you ask, and does not follow later changes.

### What it does not do

- It does not commit, stash or change anything in the folder. Only approving the setup writes, and never over
  something that exists.
- The state of the folder is kept for 20 seconds, so a commit you just made can take that long to disappear from
  the page.

### Tested

27 November 2026, in a separate copy with a stand-in `claude` (no real session): a test script with
46 checks. Folders: empty, a repository with commits and its own `CLAUDE.md` and uncommitted work, files
without git, `git init` without commits, a clean repository, and a folder with more than 200 files. Checked
among other things: a password in the address of the remote appears nowhere; the prompt for an empty folder is
byte for byte the one from before this change; a reply keeps the proposal an existing-work proposal; approving
leaves `CLAUDE.md` and the owner's uncommitted change untouched; nothing in a folder changes before approval.
The existing test script of the setup gave the same results before and after. Not tested: a real
session on a real repository, so how well the prompt works is still to be seen.

Trying the gate and the known failures: a second test script with 43 checks (a gate that fails on the code, one
that passes, two steps of which the first fails, a gate that changes after the try, a command the gate cannot
start, the buttons on the page), and real ticket runs with the stand-in session: a ticket passed while the
marked step failed, a ticket that repaired it removed the mark, and the next ticket was judged on that step
again.

The issues from GitHub: a third test script with 29 checks, against a stand-in GitHub CLI and a stand-in
GitHub on the same computer, so nothing went to the real GitHub: reading with the CLI, falling back to the
public address, a private repository, a refusal, no remote, reading again, no open issues left, an issue
whose text tries to give instructions, and the ticks on the three forms. Not tested: the real GitHub CLI
and the real GitHub.

## A context pack per ticket: what earlier tickets decided and built

Since 22 November 2026 (step 5 of the plan, after *Command rules*, *The gate log readable* and the index of the
decisions file). A ticket session starts without knowledge of earlier tickets. What it needed of that, it had to
look up, and it did so unevenly: of the first three tickets with an index in one project, one opened the index,
one searched directly in the decisions file and one touched neither. The harness meanwhile knows of each ticket
the files, the epic, the stage and the predecessors, has of each passed run the notes file (`ticket_notes.md`)
and the list of changed files (`changed.json`), and knows the decisions file. From that it now puts together a
block for each ticket that is **in the first prompt of the session**. Making it costs no session and no tokens
(about 0.2 seconds), and the same input gives byte for byte the same block.

It is switched on per project, with `pack` in the profile. Without that line nothing changes: prompts, settings
and command line are byte-identical to before.

### What is in it

The block begins with `Context pack for T-026:` and one paragraph that says that the harness put it together,
that no model wrote or checked it, that it is a starting point, that the code decides where the two differ, and
where there is more (the index). After that, each part with its origin:

1. **Tickets this ticket builds on** (at most three). Per ticket, in parentheses, why it is there, then the
   start of its notes, what it did not check or did not do, and which documents it wrote.
2. **Lessons** that earlier tickets wrote down about working in this project (the paragraphs that begin with
   `Lessons`, `For the next session` or `To know when working`), each with its ticket, and the sentence that a
   lesson can be outdated.
3. **Decisions**: full rows from the decisions file, with number, ticket and all columns. A row of which a later
   row says that it replaces, improves or contradicts it only goes in together with that later row, both with
   their marker (`[replaced by #3]`, `[replaces #2]`).
4. **More decisions with only their first words** (as the index shows them): the remaining rows of the tickets
   from part 1, and rows that fitted but are too long. It says how to open the full row.
5. **The earlier tickets of the same epic and the same stage**, each on one line with its title and the numbers
   of its decisions, and under which heading its notes are in the progress document.
6. **Where the files of this ticket are described**: per document the headings with their line number, with the
   request to read those parts instead of the whole document. A reference, not a copy.

### How the choice is made

Everything follows from data that is already there; there is no list per project and no model that chooses.

- **Tickets (part 1).** An earlier ticket with a passed run gets points: 100 if it is in this ticket's `na`; 60
  if the ticket's text names it (`T-021`, or `taak 12` (task 12): the twelfth ticket in the epic's list *Taken*
  (Tasks)); 30 divided by the number of tickets that changed the same file, plus 10 for the last one that did,
  for each file from *Geraakte bestanden* (Files touched) that it changed according to its `changed.json`; 15,
  10 or 7 if it is a predecessor of a predecessor; 12 if it is the most recently finished ticket of the same
  stage. The three with the most points go in. A run in its own working folder only counts once its work has
  been merged.
- **Lessons (part 2).** From the tickets of part 1 and from all earlier tickets of the same stage; first those
  of part 1, then lessons that mention a name from this ticket, then the latest first.
- **Decisions (parts 3 and 4).** A row counts 4 for a file name from *Geraakte bestanden* (for a folder the
  whole path), 2 for another name from the ticket's text (with an underscore, capitals in the middle or an
  extension), less if many rows mention that name, and 3, 2 or 1 if it comes from the first, second or third
  ticket of part 1. Only what mentions a name from the ticket gets a full row; the other rows of the tickets
  from part 1 are there with their first words. Which ticket a row belongs to comes from the numbers the harness
  itself handed out (`state.json` of the run), otherwise from the row.
- **References (part 6).** The documents from `docs` of the setting that mention a file name of the ticket, with
  the headings under which that happens. The documents of the notes and the index do not count, and neither do
  names of documents (`.md`): those are mentioned everywhere, for other reasons.
- **The budget.** By default 8000 characters for the whole block (about 2150 tokens). Each part has a share
  (tickets 34%, lessons 16%, the lines of the stage 10%, references 7%); what remains is for the decisions.
  Pieces from notes are cut off after a sentence with ` [...]`.

The **topics** of the index (`notes.decisions.topics`) do not choose rows. That was tried: the text of a ticket
was Dutch and the words of the topics English (the word `door` is in every Dutch ticket, where it means "by" or
"through" and not a door), the files of a ticket are mostly new, and on the recorded runs of one project it
moved seven rows from "the ticket was cited by the session" to "only a name occurs", without covering one more
looked-up row. The block points to the index, where the topics are at the top.

### In the prompt, not in a file

The block is in the prompt itself, after the command rules and after the block about dossiers. A file the
session is referred to, it does not have to open, and with the index it did not in two of the three cases. In
the prompt it costs no call, no file ends up in the project folder, the commit or the list of changed files, and
the settings and the command line of the session do not change. What it costs: about 2150 tokens in the first
request of a session, which come from the cache after that.

- **Who gets it.** The first prompt of a ticket session, also in auto mode, and the first prompt of a next rung
  (a fresh session that knows nothing). Follow-up prompts in the same session (after an answer, a decision about
  a protected file, a failed gate, a message) stay as they were: the session already has the block.
- **Who does not get it.** The test set (`build_prompt` with `ask=None`, so that measurements stay comparable
  with earlier measurements), the intake, the planner and the research: those have their own prompts.
- **Where you see it.** On a ticket's page under *Prompt voor de sessie* (Prompt for the session), and with
  `run --dry-run`: both show the prompt as a session would get it now. For a run that has run it is in the log
  folder as `a1r0.prompt.md`. The page shows the block only after it has been restarted; runs it starts get it
  right away.
- **A working folder per ticket.** The block comes from the harness's log folders and from the documents of the
  project folder, not from the working folder. Line numbers in part 6 apply to the document in the project
  folder.
- **If it goes wrong.** An error while putting it together does not hold up a run: then there is no block and
  the reason is on stderr (`Contextpakket voor T-026 niet gemaakt: ...` (Context pack for T-026 not made)). If
  there is nothing to report, there is no block either.

### The profile

```json
"pack": {"chars": 8000, "tickets": 3, "docs": ["docs/*.md"]}
```

`true` gives the default values without references to documents. `chars`: at most that many characters for the
whole block (at least 1500). `tickets`: from at most that many tickets a piece of the notes goes in. `docs`: the
documents part 6 may point to, as patterns within the project folder.

A project without `notes` also gets a block: of each ticket from part 1 then the start of the summary with which
its session ended, without the parts about decisions.

Since 28 November 2026 the block is smaller: parts 3 and 4 (the decisions) and part 5 (the tickets of the stage)
are left out, because every ticket session now gets the list of tickets in its prompt and can look a decision up
itself. The block says so in its first paragraph. See *The intake is required, and
the ticket list*.

### The look back at the recorded runs

Recalculated on eleven recorded tickets of one project. The choices were made while the last of them was still
running; the figures below were calculated again when that run had finished. For each ticket the block was made
with only what existed before its run: the runs that started earlier and the decisions with a lower number than
its own first row. What the session needed comes from its stream (`a*.stream.jsonl`), its notes file, its
summary and its diff.

| | |
| --- | --- |
| Average block | 7957 characters, about 2150 tokens |
| Earlier tickets the session itself names (notes, summary, comments in code, search) | 24; of 15 the notes are in the block, 16 occur somewhere in it |
| Tickets with notes in the block | 33; for 26 a sign that the session needed them (named, or three or more of their files read), for 7 not |
| Full rows in the block | 26; 4 looked up by the session, 13 from a ticket it names, 9 only a weak sign (three files of that ticket read, or a name from the row occurs in what it wrote), 0 without a sign |
| Lessons in the block | 30; for 23 a name from the lesson occurs in what the session itself ran or wrote |
| Rows that came back from the sessions' own searches | 86, from three broad searches; 4 as a full row in the block, 6 with their first words |
| Calls on the shared documents only to see what a row looks like | 5 of the 26; the block shows rows |
| The area document the session read | 7 of the 11 sessions; the block pointed to it in all 7 |

With a different budget: 6000 characters and two tickets gives 12 of the 24 named tickets, 8000 and three gives
15, 10000 and three also 15 (but 39 full rows instead of 26), 12000 and four gives 17 (and the first two rows
without any sign). The default is 8000: below it named tickets drop out, and above it a ticket is only added if
a fourth ticket is allowed in as well.

What this says and what it does not:

- The choice of tickets is right for a ticket with a predecessor: for the ten tickets that had one, the notes of
  13 of the 18 named tickets are in the block. What is missed there cannot be predicted from the ticket: sessions
  named earlier tickets in comments in code, for instance.
- **For a standalone ticket the choice is weaker.** The one such ticket (a bug fix without a predecessor, with
  files the intake proposed) named six earlier tickets; two of them were in the block. The six rows it looked up
  were not in it: the ticket they came from changed no file that the ticket names.
- **The choice of decisions is the weakest part.** Sessions seldom look up a row (before the index 5 of the 13
  never touched the documents) and never name a number, so there is little to measure against. The three broad
  searches were orientation ("what did the last tickets do", "has anything been decided about X"); of those the
  block covers 10 of the 86 rows. The block answers that question with parts 4 and 5 (one line per decision of
  the predecessor, one line per ticket of the stage), not with the rows themselves.
- The signs were taken broadly. "A name from the row occurs in what the session wrote" does not prove that it
  needed the row.
- The block does not replace reading code. A fresh session reads about 100,000 characters of code before its
  first change; this changes nothing about that. What it can save: the searches in the shared documents (14,000
  characters on average) and reading the area document in one go (33,000 to 46,000 characters), if the session
  reads the parts pointed out.
- Whether sessions rediscovered something a lesson already said was looked up for five lessons in the streams.
  Two tickets both ran into the same problem before a later ticket noted it as a lesson; after that no hard case
  was found. Every session did read the scripts that run the checks again, to see how the checks run.
- **The effect on real tickets has not been measured.** After a few tickets with a block, compare: the number
  of tokens at the first change (was about 125,000), the calls on the decisions file, the index and the progress
  document, whether the area document is still read in full, and the cost per ticket in `runs/tickets.csv`.

The baseline of the eleven tickets without a block: on average 138,517 tokens in the context at the first
change.

### What it does not do

- It chooses on names and on the order of tickets, not on meaning. A decision that is about the same thing in
  other words is missed; the index is for that.
- An error in a note or an outdated lesson ends up in every block that ticket is in. It says which ticket it
  comes from and that it can be outdated; the harness does not check it. A lesson that is no longer right you
  remove in the notes file of that run (`ticket_notes.md` in the log folder).
- The paragraphs are recognized by their English heading (`Lessons`, `Not checked`, `Known limits`), as the rule
  about notes asks for them. Notes in another language or without a heading give only their first paragraph.
- Tickets from before the notes per ticket have no notes file; from them comes the session's summary, in the
  language of the ticket.
- Rows that the owner or a session outside the harness put into the decisions file have no ticket; they only
  come along if they mention a name from the ticket.
- The planner gets no pack.

### Tested

On 22 November 2026 in a separate copy of the harness, with a test rig (fake `claude`, no tokens).

- A new trial script, 70 checks, all good: a profile without `pack` (no block); with
  `pack` in the project folder with notes and an epic: the first ticket of a stage (no block, there is nothing
  yet), a ticket with a predecessor (origin, start of the notes, what was not checked, the lesson, the decision
  as a full row, the line of the stage, the document with line number, within the budget, after the rules,
  nothing in `changed.json` or the project folder, one `--add-dir`), a ticket without files and without a
  predecessor (block through the last ticket of the stage), a ticket that first asks a question and then does
  not pass the gate (block only in the first of the three prompts), `--dry-run` twice byte-identical and equal
  to what the page shows, the test set and the intake without a block, the handover to a next rung with a block;
  a replaced row with its successor and their markers, a row that is too long with only its first words, the
  budget from 1500 to 4000 characters, unreadable and empty settings; a project without a decisions file and
  without notes; a working folder per ticket (merged work counts, unmerged work does not).
- The prompts from before and after compared with the script of step 1, with the real profiles (without
  `pack`): 281 prompts byte-identical, among them the 20 of the test set and 252 of tickets of the three
  existing projects.
- On the real tickets of one project, read-only: 290 blocks built (29 tickets at ten budgets from 1500 to 14000
  characters): not one over its budget; 15 times there was a row in it with a later row about it, never without
  that later row; building twice gave the same each time. The function that makes a ticket's page
  (`ui.page_ticket`) shows the whole block for two tickets. With `pack` in that project's profile the 20 prompts
  of the test set stay byte-identical.
- The existing trials again (34 checks; seven scenarios; 34, 8 and 8; and 113 checks), all good.
- `run --dry-run` in the copy on copies of three tickets that had not run yet, and the three blocks read. They
  are 7900 to 8000 characters. Verdict: the parts about the predecessor (what was not checked), the lessons and
  the lines of the stage are usable; of the two or three full rows per block one each time misses the ticket
  (for one ticket a row about something else, chosen because it mentions a folder the ticket names).
- All changed files compile and have no CR bytes.
- After installation in the real harness (22 November 2026, 16:45:17, right after a ticket had finished and
  nothing was running any more), read-only: the blocks for the three tickets are 7989, 7960 and 7941 characters
  and take 0.2 seconds each; the 20 prompts of the test set and all prompts of the two scratch projects are
  byte-identical to those from before the installation; `order` loads for the existing project. No dry run was
  done in the real harness (it creates a log folder).

Not tested: a real session with the block (so also not whether it uses it, and not with Opus or on a large
Unreal project with the Unreal MCP attached); two tickets at the same time that are just processing each other's
notes; a decisions file with thousands of rows (building now takes 0.2 seconds at 390 rows); the page in a real
browser.

Changed: `harness/pack.py` (new), `harness/run.py` (one import and five lines in `build_prompt`),
`harness/common.py` (the default value `pack`) and this README.

## Several check lists, and `controles: geen`

Reason: in one project a ticket got the whole set of 53 game checks, over 40 minutes, of which four failed at
first. None of them tests what the ticket changed. The intake had seen it correctly (no check in the list covered
that part of the project) and therefore left `controles` (checks) empty, but empty meant "cannot say, run
everything". A second set of checks, in a folder of its own, was not known to the gate.

What has changed, for every project:

- A step of the gate can take its checks from a folder (`catalog.folder`), besides the existing JSON list
  (`catalog.file`). Each step with a `select` can have its own list.
- The names from `controles` go to the step in whose list they are. `step:name` picks one if a name is in more
  than one list; without that it runs in each of them and the result says so. Unknown names are in the result.
- A changed file that one step links to a check no longer counts as "file without a rule" for any step. A file
  in the folder of a list that belongs to no check (a helper script) makes that one step run in full.
- `controles: geen` (checks: none): it was looked at and no existing check belongs to it. Empty remains "cannot
  say". The intake and the planner know the word; if there are names as well, `geen` is dropped.
- The rule for the intake and the planner names all lists, with the step added if there is more than one. For a
  project with one list only the sentence about `geen` has been added.

A new project or a new kind of checks: a step in `gate` with a `select` and a `catalog`. The script of that step
must accept names (`{names}`) and print a line `name pass` or `name FAIL` per check; the harness itself does not
change.

### Tested

- A trial script, 50 checks, all good, against the copy and then against the
  installed harness: with the old profile the new code chooses exactly what the old one chose (eight cases); the
  ticket that prompted this again (empty: everything; `geen`: both steps skipped, the build runs; three names
  from the second list: only those, in their own step); dividing, patterns, `step:name`, unknown and duplicate
  names; a folder as a list in a fake project (check file, script with a different name, name in the file,
  helper file, new check, folder gone); the progress on the page; the rule for the intake; what the planner
  writes in the header.
- Reading the output of a project's check script (the parts and the excerpt), with lines in the exact format of
  that script.

Not tested: really running a step with a folder as its list on a real project. PowerShell scripts were not
allowed to start in the test environment, so neither was the project's wrapper script. Also not run: a real
intake or planner with the new rule, and a full gate with both lists (how long that takes has not been
measured).

Changed: `harness/gate.py` (the selection), `harness/run.py` (the rule for the intake, `geen` in the header),
`harness/planner.py` (`geen` in the header), `tickets/TEMPLATE.md` and this README.

## The gate's checks are protected automatically

Reason: on 22 November 2026 a ticket in one project removed an existing check of the gate and rewrote it under a
new name, without asking for permission, and the gate passed. The change was right (what the old check relied on
had to go), but should have gone through the permission. Cause: `protected` and `append_only` named only the
folder of the first list of checks. When a second step with its own list was added, the gate knew which checks it
ran, but nobody put them among the protected files, and nothing warned about that.

What has changed, for every project:

- The lists of checks of the gate (`catalog` under `select` in a step) are now protected automatically, besides
  what `protected` and `append_only` name:
  - a list as a folder (`catalog.folder`): every file that is already in that folder, so the check, its script
    and what the scripts share (`__pycache__` does not count);
  - a list as one file (`catalog.file`): that file as `append_only`, and the scripts the checks name (`script`,
    in `dir`).
  New files and new checks are allowed, as always.
- In a git folder only what git tracks counts. A check that an earlier, not passed run of the same ticket added
  and that has not been committed yet still belongs to that ticket, and the ticket may keep adjusting it.
- A step can have `protected` itself: files in the project that the step runs on and that are not in its list,
  for example the script that starts the checks. Patterns as with `protected` of the profile.
- The prompt of a ticket session and the planner's rule for `mag_wijzigen` (may change) mention this as well
  (e.g. `every existing file in tests/checks/`). A request for permission with a bare file name
  (`login_works.json`) is recognized.
- The prompt of the test set stays byte for byte identical: it names only `protected` and `append_only` of the
  profile. That is why the start script of a step is in `protected` of the step and not in that of the profile.

If a ticket has to change an existing check on purpose, put it in `mag_wijzigen`, or decide when the session
asks for it.

### Tested

- A new trial script, in a separate copy with a fake claude: eight cases, all good. Changing an existing check without asking (the case that prompted this) waits for
  permission and passes after `allow` with the path in `mag_wijzigen`; a new check passes; a request with a bare
  file name is recognized; a check that git does not track yet is allowed; a shared script in the folder and the
  script from `protected` of the step are protected; in auto mode the gate fails. With the harness from before
  this change that case passed without asking.
- The four existing trial scripts: all good.
- Read-only against the real project itself: the prompt of the test set for the ticket that prompted this is
  byte for byte identical to that of the old harness; the snapshot names the check files.

Changed: `harness/gate.py` (`snapshot`, new `catalog_guard` and `protected_labels`), `harness/run.py` (the rule
about protected files in the prompt of a ticket session), `harness/planner.py` (the rule for `mag_wijzigen`)
and this README.

## Attachments to a ticket

Reason: with *Ticket toevoegen* you could not give files along, and a file you put somewhere yourself was not
shown to the ticket's session either: outside the project folder it could only read the dossiers of its tags.
Attachments existed only for an epic, and only the planner reads those.

- *Ticket toevoegen* has a field *Bestanden bij dit ticket* (Files with this ticket). What you choose goes into
  `tickets/<project>/bijlagen/<id>/`, the same place as the attachments of an epic (`planner.store_doc`: safe
  name, a duplicate name gets `-2`, the same file again is not stored twice). Together at most 30 MB. If the
  form gives an error, you have to choose the files again; the page says so.
- A ticket's page has a block *Bijlagen* (Attachments): the files, *Weghalen* (Remove) per file and *Bestanden
  toevoegen* (Add files). As long as the ticket is being run that is not possible: the session got at its start
  what was there then. A session that waits for your answer and then continues gets the folder again, but does
  not automatically hear of a file you added in the meantime; mention it in your answer then.
- The ticket's session gets the folder as a read folder (`--add-dir`, with a ban on `Edit` and `Write`) and a
  block in its prompt, after that of the dossiers:

```
Files the owner attached to this ticket. They belong to the request: open them before you design or change
anything, and use what they show (a design, an example, a log, data):
- C:/Users/.../tickets/<project>/bijlagen/T-034/ontwerp.png
Where a file and the ticket text disagree, the ticket text decides; say so in your summary. You can read these
files and not change them. If the work needs one of them inside the project, copy it there.
```

- Without attachments nothing changes in prompt or command line. The fixed text of the test set never has the
  block, and `eval` passes no read folders: measurements stay comparable.
- The refresh of each page (every 5 seconds) now also leaves the content alone if you have chosen something in a
  file field; otherwise your choice disappeared before you pressed the button. That also applies to the
  documents with an epic.

### What it does not do

- The intake (*Bekijk dit ticket vooraf* (Preview this ticket)) and the planner do not get the attachments of a
  ticket.
- Links and paths on this computer cannot be given with a ticket, only files uploaded; a link you put in the
  text of the ticket.

### Tested

- A new trial script, in a separate copy with a fake claude and the copy's page on port 8799: 37 cases, all
  good. The form with and without files, a name
  with `../` and `?`, two files with the same name, an error in the form (nothing is stored), adding and
  removing on a ticket's page (removing outside the folder and an unknown ticket or project are refused), the
  prompt, `--add-dir` and the settings of a session with and without attachments, and the fixed text of the test
  set.
- The five existing trial scripts, in the same copy: all good.

Changed: `harness/knowledge.py` (`ticket_files_dir`, `ticket_files`, `session_rule`, `session_dirs`),
`harness/ui.py` (the form, `attachments_html`, `do_attachment`, the route `/bijlage`, the refresh),
`harness/run.py` (only a comment) and this README.

## Asking questions: about the harness, a project or an epic

Under *Vragen* (Questions) (and through the links *Vraag over <project>* (Question about <project>) on the
overview and *Vraag over deze epic* (Question about this epic) on an epic's page) you ask a question to a
session that only reads. There are three levels:

- **The harness**: how something works, which command, page or setting to use, how to go about something.
- **A project**: the blueprint, the epics, the tickets and the runs: what is planned, what has been built, what
  went wrong and why.
- **An epic**: whether a topic is covered in this epic, whether there is already a ticket for it. Here you can
  also have tickets proposed.

A question starts a conversation; a follow-up question continues the same session (`--resume`), so it knows
what it already looked up. Each answer shows what the session looked up, what it cost and how long it took.

### Looking up instead of everything up front

Up front the session gets only who it is, the level and the question; nothing of the project's content. What it
needs it fetches with tools of the harness itself: `harness/lookup.py`, a small MCP server (standard library
only) that the harness starts per turn with `--mcp-config` and `--strict-mcp-config`. Each tool returns
shortened text; a long text comes in parts of 12,000 characters (`part`).

| Tool | What it returns |
| --- | --- |
| `harness_overview` | the commands of `harness.py`, one line per module, the projects (level harness only) |
| `docs_sections`, `docs_read`, `docs_search` | the README per section: the table of contents, one section, or the lines with certain words (every level) |
| `project_overview` | description, phases of the blueprint, epics with progress, tickets per state, what is running or waiting |
| `list_epics` | each epic with its stages and tickets, one line per ticket |
| `list_tickets` | tickets as one line each, filterable by epic (`los` = without an epic), state and words |
| `get_ticket`, `get_epic` | one ticket or epic in full, with the state now (stages, commit, runs) |
| `search` | lines with all words in tickets, epics, the blueprint and the dossiers |
| `blueprint` | `docs/blauwdruk.md` and the progress per phase |
| `knowledge` | the list of dossiers, or one dossier (also the research of the epic) |
| `ticket_runs` | the log folders of a ticket (or the planner of an epic) and the sessions from the ledger |
| `run_log` | one run: `samenvatting` (summary), `verloop` (course: what the session wrote and which tools it used), `poort` (gate), `antwoord` (answer), `bestanden` (files), `bestand` (file) |
| `propose_ticket` | level epic only: a proposal for a ticket (see below) |

Besides that the session may read with Read, Glob and Grep: at level harness in the harness folder, otherwise in
the project folder (the code as it is now). It cannot change anything: it gets only those three built-in tools
and the tools of `lookup.py`, and the read bans of `call_claude` apply here too. Tickets, epics and logs it
reaches only through the tools.

In the trial on a scratch project a session looked up two things for *Does saving to a file come up in E-002?*
(`get_epic`, `search`: 6,200 characters together) and answered in 8 seconds for $0.06.

### Having tickets proposed

In a conversation about an epic you can ask for tickets. The session first checks with `list_tickets` and
`search` whether there already is one, and then calls `propose_ticket` per ticket: title, goal, acceptance,
files touched, out of scope, stage, `na`, kind and size. A proposal is not a ticket yet. It is under
*Voorgestelde tickets* (Proposed tickets) in the conversation; only with *Maak ticket* (Create ticket) does the
harness write it, from `tickets/TEMPLATE.md`, with `status: concept` (draft), with the epic, and put it in the
section *Taken* of the epic. A `na` to an earlier proposal (`P-1`) becomes the number of the ticket made from
it; so you have to create such a proposal first.

### Where it is and what it costs

- A conversation is in `runs/<project>/_vragen/<id>/` (level harness: `runs/_vragen/<id>/`): `gesprek.json`
  with the turns, per turn the logs of the session (`vraagN.prompt.md`, `vraagN.stream.jsonl` with the whole
  session, `vraagN.claude.json`), `lookup.jsonl`, `job.log`, and at level epic `voorstellen.json` (each proposal
  with the turn in which it came and, after *Maak ticket*, the ticket).

### The ledger: to learn from later

Everything of a question is kept, so that you can check later which questions are asked, whether the answers
were right, which tools return too much or too little and which proposals really became tickets. The harness
cleans up none of this; only a dry run (`--dry-run`) leaves no conversation behind.

- **`runs/vragen.jsonl`**: one JSON line per turn, of every level and every project, append-only.
  `soort: beurt` (kind: turn) has `gesprek` (conversation), `niveau` (level), `project`, `epic`, `nr`, `vraag`
  (question), `antwoord` (answer), `fout` (error), `model`, `effort`, `kosten` (cost), `seconden` (seconds),
  `sessie` (the id of the Claude session), `sessie_beurten` (turns of the session), `opgezocht` (looked up:
  every tool the session used, also Read and Grep), `tools` (the tools of `lookup.py` with arguments, number of
  characters, duration in ms and whether it went wrong), `voorstellen` (the proposals from this turn) and `map`
  (folder). A question that could not be asked or stayed without an answer goes in too, with `fout`.
  `soort: ticket` is added when you click *Maak ticket*: `voorstel` (proposal), `ticket`, `titel` (title), the
  `beurt` of the proposal and when it was proposed.
- **`lookup.jsonl`** in the folder of the conversation: each call of a tool of `lookup.py` with the turn, the
  arguments, the duration and the full text the session got back (`tekst`).
- **`vraagN.stream.jsonl`**: the whole session as Claude Code reports it: what it thought and wrote, each tool
  call with its outcome, and the final answer.
- You choose the model yourself, with each question in the dropdown *Model*. Preselected is the model of the
  conversation (so a follow-up question keeps it, unless you choose another), for a new conversation
  `ask.model` from the profile (default Sonnet, effort medium). On the command line: `--model`; without it a
  follow-up question keeps the model of the conversation there too.
- A question has no cap and no time limit: the conversation stays interactive and a question runs until it has
  been answered. `call_claude` leaves out `--max-budget-usd` and the time limit if `budget_usd` or
  `session_timeout_s` is empty; that only occurs with questions, ticket runs, planning and research keep their
  limits. If you do want a limit for questions, put `budget_usd` or `timeout_s` under `ask` in the profile.
- Questions about a project go into `runs/tickets.csv` under ticket `vragen`, and so into `costs`. Questions
  about the harness itself are only in their conversation. The page shows an amount under one cent with three
  decimals.
- A question may run alongside everything: it only reads and writes in the folder of its conversation. One turn
  at a time per conversation, though.

### On the command line

```
python harness/harness.py ask "How do I make sure two tickets can run at the same time?"
python harness/harness.py ask --project myproject --epic E-001 "Is X covered?"
python harness/harness.py ask --project myproject --epic E-001 --gesprek ID "Make a ticket for it"
python harness/harness.py ask --project myproject --gesprek ID --ticket P-1
python harness/harness.py ask --project myproject            (the conversations about this project)
```

Trying one tool on its own, without a session:
`python harness/lookup.py --level project --project myproject --call list_epics` (arguments as JSON with
`--args`).

### What it does not do

- No web: the session does not search the internet. If you want that, that is the planner or the research.
- No proposing tickets at project level, and no changing tickets or setting them to `klaar` (ready): that stays
  with you.
- A question does not stop by itself when you close the page; it runs on until its answer or time limit.

### Tested

In a separate copy (`harness/`, the profiles of two scratch projects, their tickets and logs) with the copy's
page on port 8799, with real Sonnet sessions ($0.21 together) and, after removing the limits, one Haiku session
($0.004; seven tool calls about the blocked tickets of a scratch project):

- all tools on their own through `lookup.py --call` on a scratch project (epics with stages, tickets per state,
  a ticket with its runs, searching, the logs of a run) and at level harness (table of contents, a section,
  searching);
- a question about an epic on the command line, a follow-up question in the same conversation that proposed a
  ticket, and `--ticket P-1`: the ticket got `epic`, `stadium`, `na`, `soort`, `omvang` and the four sections,
  and ended up in the *Taken* of the epic;
- on the page: a question about the harness (busy message, refreshing, answer with code block), a question about
  an epic that proposed a ticket, and *Maak ticket*; the links on the overview and the page of an epic;
- `costs` with the lines under `vragen`;
- without limits: the command of a question no longer has `--max-budget-usd`, that of a ticket run does; Haiku
  chosen on the page is used and is preselected for the follow-up question;
- the ledger: a real Haiku question about an epic that proposed a ticket, and *Maak ticket*: in
  `runs/vragen.jsonl` a line `beurt` with six tool calls (each with duration) and proposal `P-1`, and a line
  `ticket` with the new ticket; in `lookup.jsonl` the six calls with turn 1 and their full text; the proposal
  with `beurt: 1`. A question without `claude` on the path went in with its `fout`.

New: `harness/ask.py` and `harness/lookup.py`. Changed: `harness/run.py` (`call_claude`: cap and time limit only
if they have a value), `harness/harness.py` (command `ask`), `harness/common.py` (default `ask`),
`harness/ui.py` (page `/vraag`, `/vraag/ticket`, the links, the menu) and this README.

## The intake is required, and the ticket list

Since 28 November 2026. Two changes with one aim: a session gets what it needs and no more, and the owner
answers questions before a ticket runs instead of while it runs.

### The intake before every new ticket

The intake (see *Previewing what kind of task it is*) was optional, so the file and check lists that the order
and the selective gate rely on were only filled in when someone ran it. Now every new ticket has
`intake: nodig` (needed) in its header, from the template and from the planner, and it may not run until its
intake has been done. Tickets from before have no such line and stay as they were.

- **It starts by itself.** When the planner writes tickets, when you save a ticket on the page, and when you
  turn a proposal from *Ask* into a ticket, the harness starts `intake --pending` in the background. That runs
  the intake of every ticket that waits for one and has a goal and acceptance, `parallel` at a time (3 by
  default), each in a process of its own, and picks up tickets that are added meanwhile. After `new` on the
  command line you start it yourself (`intake`, or *Start the intake* on the ticket's page), because the ticket
  is still empty then.
- **It asks only what it must.** The prompt says that engineering choices are not questions and that no
  questions is a good answer. It gets the list of the project's tickets, is told that tickets in `na` are built
  first (so it does not ask about what they will deliver), and that the owner's conversation with the planner is
  in the epic. It can look those up with the tools `get_epic`, `ticket_summary`, `get_ticket` and
  `list_tickets` (see below). A question you already answered, or one that is still open, is not added again.
- **Rounds.** You answer on the ticket's page and choose:
  - *Answer and approve*: the answers go into the ticket and, once no question is open, the status becomes
    `klaar`.
  - *Answer and check again*: the same intake session (`--resume`) reads the ticket with your answers and
    asks only what is still open, or what your answers raise.

  At most `rounds` rounds (3 by default). In the last one the intake asks nothing more: it decides the rest
  itself and writes those choices under *Aannames van de intake* (assumptions of the intake) in the ticket. If
  the old session cannot be resumed, a fresh one reads the ticket.
- **Model.** `intake` in the profile: by default Sonnet, effort medium. Every intake is a line in
  `runs/tickets.csv` with `agent_status` `intake` and the round.
- **When it fails** (no answer, limit, sign-in), the ticket stays `intake: nodig` and the page says why, with
  *Run the intake again*. A failed intake is not retried by itself until the ticket file changes, so a broken
  intake does not cost a session at every new ticket.
- Every round has its own log folder `runs/<project>/<ticket>/intake-<time>/` with `state.json` (round,
  session, questions, assumptions, cost) and `lookup.jsonl` (each tool call).

```
python harness/harness.py intake --project myproject tickets/myproject/T-012.md   (one round; continues the last session)
python harness/harness.py intake --project myproject --pending                     (every ticket that waits for one)
```

On the page:

- A ticket shows *The intake starts in a moment*, *The intake is reading the ticket and the code*, *The intake
  asks* (with the two buttons), *Ready to approve* (with *Approve*), or *The intake failed*.
- *Needs you* lists a ticket whose intake asks something, and a ticket that only needs approval. Tickets of one
  stage that only need approval share one row with *Approve N tickets*; the same button is on the epic's page
  next to the stage.
- An intake may run next to a plan, a ticket run and other intakes: it only reads.

### The ticket list and the lookup tools in a ticket session

Every ticket session gets, after the context pack, the other tickets of the project, one
line each in the form `list_tickets` gives (`id [state] title (epic, stage, after, tags)`), as they stood when
the session started. A call it would make every time anyway is then already done, and the prompt is cached after
the first request. Above `chars` characters (4000 by default) the list holds the tickets of its own epic and one
line per other epic.

For what it needs only sometimes, the session gets three read-only tools of the server `harness` (`lookup.py` at
level `session`):

| Tool | What it returns |
| --- | --- |
| `ticket_summary(id)` | what a finished ticket decided and built: its decisions, the start of its progress notes, its lessons, what it did not check, the files it changed and its commit. Short by default; `full=true` gives its whole notes. Of a ticket that is not finished only the state and the goal: half work of another session stays out |
| `get_ticket(id)` | one ticket in full, with its state and runs |
| `list_tickets(tag, epic, state, text)` | the tickets that match, one line each; `tag` is new |

The intake has the same three plus `get_epic`. Logs of runs, the README and the other project tools are left out on
purpose: their descriptions alone would take room in every session. The tools run in a process of the harness,
outside the read bans of the session; they only read and never return logs of the test set. Each call is in
`lookup.jsonl` of the run, with the session label (`a1r0`), so it can be measured later which tools sessions use.

The context pack then leaves out the decision rows (the part sessions seldom used) and the lines of the stage
(they are in the list); what earlier tickets this ticket builds on wrote stays in it.

This is standard for every project, also for a profile that had `lookup` off: an older `false` or `null` no
longer counts. The test set's fixed prompt and command line do not get the list or the tools, so measurements
stay comparable.

The secrets check (see *No secrets in git*; `harness/leaks.py`) is standard in the same way: it runs in
every gate of every project, before the steps and also with an empty gate, and no profile field switches it off.
`secrets_allow` only exempts paths of false finds. A project folder without git is the one place it has nothing to
check, because the harness commits nothing there.

### What it does not do

- It does not decide which model a ticket gets, and it does not set a ticket to `klaar`: approving stays yours.
- It does not check whether a ticket was changed after its intake; run another round yourself if you rewrote it.
- Whether sessions use the tools, and what the smaller pack does to cost and quality, has not been measured.

### Tested

On 28 November 2026 in a separate copy of the harness with a stand-in `claude` that logs every call and talks
to the MCP server itself (no real session, no tokens): a test script with 77 checks, good twice. The planner
writing an epic with three tickets, their intakes starting in the background (two at a time), questions,
files, kind and size in the tickets; the tools at level `intake` and `session` (and `run_log` and `get_epic`
refused where they do not belong); the ticket list, the remark about `na` and the epic in the prompt; a failed
intake that is not retried until asked; *Answer and check again* resuming the same session in round 2 of 2 with
the last-round rule, without repeating an answered question, with an assumption written; *Answer and approve*;
approving a stage at once; `run` refusing a ticket whose intake is due; a ticket session with the list, the
smaller pack and its tool calls logged with the session label, also for a profile without `lookup` and one with
`"lookup": false`. The page in the built-in browser on port 8799: saving a ticket, the intake running and asking,
two answer buttons, a second round, *Needs you*, *Approve* in a row.

With the real profiles, tickets and runs (read-only): all 318 prompts of the 53 existing tickets (with
questions, auto mode and the test set's text, each with and without committing) byte for byte the same as
before, and 171 pages (every ticket in three tabs, every epic, *Needs you*) built without an error.

Not tested: a real session as intake or with the tools, on a real project.
