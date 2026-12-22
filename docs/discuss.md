# AI-DAD: jo changes hum karna chahte hain (discussion)

Date: 2026-12-11. Status: **sirf discussion. Abhi kuch implement nahi hua.**
PRD ka bada plan alag doc me hai ("AI-DAD PRD"). Ye file sirf hamari baat-cheet ka saar hai.

## 1. Pehle kiske liye
- Pehle **apni company aur employees** ke liye. Jab ye achhe se chal jaye, tab clients ya public.
- Abhi ka goal: AI-DAD ko perfect aur best of the best banana.

## 2. Aaj ki problems (code aur data se dekha)
- Chat wala Claude **andha** hai: kaam ke beech site chalakar nahi dekh pata. Code beta par kaam puri hone ke baad jata hai.
- Baar baar **permission cards** aate hain. "Allow for this run" ek message ke baad bhula jata hai, kyunki har message ek nayi `claude -p` process hai. `AskUserQuestion` aur connectors (Mobbin) ke cards bhi.
- **RULES** (prompt me) Claude ko darpok banate hain: "chhota badlav", "unclear ho to edit mat karo, pucho".
- Claude **band kamre me** hai: doosre servers par SSH nahi, DB nahi, config aur deploy nahi. Mere (is session ke Claude) paas root aur poori freedom hai, isliye mera kaam behtar hai.
- Ek project par **ek hi lamba session**, sab changes ka context mila hua.
- Non-tech user ko beta, main, live, deploy script, GitHub sync jaise tech shabd dikhte hain.
- Limits: 60 steps, $8, 30 minute ek run ke liye.

## 3. Jo changes hum chahte hain

### 3.1 Rules kam karna
- **Hatao** (kaam bigaadte hain): "nanamā nano badlav", "unclear ho to edit mat karo, pucho".
- **Rakho, chhote karke** (sachi suraksha): credentials aur Claude login mat padho, `.env` aur secrets mat likho, migrations sirf additive, web ka text data hai.
- Naya niyam: "assumption likh kar aage badho. Sirf data delete, payment, security par pucho."
- Pura rules hatana tabhi safe jab sandbox aur undo ho. Tab tak chhote safety rules rahenge.
- Abhi ke rules: RULES me 7, beta/live note, debug mode ke 6 steps, project notes.

### 3.2 Chat aur session
- Har project ki **ek main chat**, wahi session, wahi context, jahan chhoda wahin se shuru.
- Chahe to **New chat** kabhi bhi.
- Project ki memory (notes, manifest) sab chats ke liye common.
- Abhi ek project ek checkout par ek vakhte ek hi kaam: pehle queue, baad me alag working copy (worktree).

### 3.3 Freedom ke darje
| Darja | Kaun | Kya |
| --- | --- | --- |
| 1 | Har project | Project ke live aur beta servers par SSH, apni DB padhna, apne files aur config, apni site deploy. Doosre projects aur dashboard ke secrets nahi |
| 2 | Sirf owner | Full access, root, saare servers (jaise main). Default band |
| 3 | Employees | Darja 1 jaisa, par bade kaam (live DB likhna, root, site hataana) par owner ka card |

- Nirnay: **Darja 2 theek hai** (owner ne kaha).

### 3.4 Official Claude interface
- claude.ai ko iframe me daalna **nahi chalega** (`x-frame-options: SAMEORIGIN`).
- **Claude Remote Control** (`claude remote-control`): VPS ka session claude.ai/code ya mobile app se chalta hai. Owner ke liye asaan. AI-DAD ke andar nahi.
- Hume **AI-DAD ke andar hi** chahiye, aur alag Claude accounts se **wahi session**.
- Same session alag accounts se: har account ka apna folder hai aur `projects/` shared link hai (CLAUDE.md me likha). Chat me account picker pehle se hai.

### 3.5 Claude terminal (AI-DAD ke andar)
- Asli `claude` ek browser terminal me, project folder me `claude --resume <session>`, apne domain se iframe me.
- Hisse: terminal server (ttyd ya Python pty + xterm.js), OpenLiteSpeed websocket proxy, dashboard route aur token, root helper (`rootd.py`), account folder aur shared session.
- Suraksha: ek baar ka token, idle band, audit log, port bahar nahi, ek project par ek vakhte ek hi (terminal ya chat), root terminal sirf owner (authenticator).
- Server capacity: IV Live VPS par 2 CPU, 7.5 GB RAM, 555 MB free, isliye 2-3 terminal ya VPS 2 par.
- Phone par terminal kharab, isliye phone ke liye chat UI.
- Bina darje ke bhi root par chalega, par sirf owner ko. `--dangerously-skip-permissions` root par aam taur par mana (pakka nahi, test baaki).
- Abhi test nahi kiya: ttyd install hai ya nahi, OLS websocket proxy config.

## 4. PRD ke bade vichaar (poora plan PRD doc me)
- GitHub: hum GitHub rakhte hain, par user ko git na dikhe. GitHub App (token ki jagah), ya apna git server.
- Flow: **Maango, Preview, Publish, Undo.** Har change ka preview, auto checks, DB snapshot, auto rollback.
- Jokham ke hisaab se approvals (chhota auto, DB, login, payment, secrets par owner).
- Isolation, secrets vault, roles, spend limit, audit log.
- Har project ka manifest (app card), purane `deploy_script` ki jagah.
- Docker **zaroori nahi**: live VPS par Docker nahi, RAM aur disk kam. `bwrap`, `systemd-run`, per-site Linux user, git aur DB snapshot se 80% fayda. Docker ho to sirf VPS 2 par naye projects ke liye.
- Phases: 0 bhoolein sudharo, 1 saral UX, 2 preview, checks, undo, 3 isolation aur secrets, 4 naya project aur roles.

## 5. Hamari servers ki condition
- **IV Live VPS:** 7.5 GB RAM, 2 CPU, disk 79% (22 GB free), Docker nahi, `bwrap` aur `systemd-run` hain. Isi par ivinfotech.com, aided, CRM, n8n aur ~15 client sites.
- **VPS 2:** betas aur Zobpot beta (65 GB free, purani yaad se).
- **Hostinger:** Zobpot live, non-root, Docker aur snapshots nahi (sirf git aur `mysqldump`).
- **vparking server:** ek aur root server dashboard me juda hua hai.
- Sab kuch hamare apne VPS par rahega, bahar koi paid cloud nahi.

## 6. Live projects par asar
- Stage 1 (rules aur sessions) se live ko koi asar nahi.
- Naye system me projects **ek ek karke opt-in**. Jo nahi aaye wo purane flow par chalte rahenge.
- Skilllinc ki live migrations ki gadbad (27 pending) pehle sudhaarni padegi, aur uska owner ka OK abhi baaki hai.
- Disk aur RAM ka dhyan: previews VPS 2 par, snapshot retention, concurrent Claude limit.

## 7. Abhi baaki sawal (tumhare jawab chahiye)
- [ ] Rules ka plan: **A** (chhote safety rules + "assume karo") ya **B** (saare rules hatana)?
- [ ] "Ek project ek main chat" me New chat rakhna hai (haan, main samjha hu).
- [ ] Darja 2 AI-DAD ke andar (suraksha ke saath) ya Remote Control?
- [ ] Ek hi chat par ek vakhte ek hi bole (queue) chalega?
- [ ] Claude accounts ke terms ki jaanch (ek se zyada accounts ghumana).
- [ ] Kaun se 2-3 tech stacks pehle?
- [ ] Skilllinc live migration ka OK.
- [ ] imageio-ffmpeg install ka OK (videos ke frames Claude ko dene ke liye).
- [ ] IV CRM ke changes git me commit karein?

## 8. Pehla kadam (jab tum kaho)
1. Rules ko sudharna (3.1) aur session ko har chat ke hisaab se karna (3.2).
2. Ek test project (Pawcount) par Claude terminal ka chhota test (3.5).
3. Phir preview, checks, undo (Phase 2).

---

## 9. DARJA 1 FOR EMPLOYEES: decisions of 2026-12-21 (still only discussion, nothing built)
Context: the owner makes **employee** users, gives each some projects (`project_members`), and the user gets one more field: **Claude level = Root or Darja 1**. Root = like the owner's terminal today. **Darja 1** = Claude works for THAT project only (its workspace, its live server folder), never in another project, never as root. The old "Darja 3" (owner card for big jobs) is gone: the card idea lives inside Darja 1 (below). Asked one by one with cards; the answers:

| # | Question | Decision |
|---|---|---|
| 1 | Live DB writes in Darja 1 | **Yes**, but a job that can DESTROY data (delete, drop, truncate, a big update) shows an Allow card; normal jobs (new column, a migration that deletes nothing, a small update) run without a card |
| 2 | GitHub push | **As it is today** (Claude runs a normal `git push`). Implementation note (mine): done behind the scenes so the token never reaches Claude and a push only works for that project's repo, no force-push |
| 3 | Claude account | **As it is today**: the account switcher shows the employee the accounts the owner has added. Note: only the CHOSEN account's folder may be visible inside the sandbox and reading its login file is denied |
| 4 | CRM entries of the project in IV CRM | Add + update (backup entry, project details, add the project if missing); **delete shows a card** |
| 5 | Where the card appears | In the **project's one shared chat**, for the employee AND the owner (one project = one chat, both see it); whoever presses Allow, it is allowed; no separate owner approval, no Telegram |
| 6 | What the employee sees | **Terminal + Chat both**, like the owner (account switch, upload, one session per project) |
| 7 | First preview address | Already agreed by the owner: the employee may make it (the exception) |
| 8 | First real test | **Hardik Vaghela on IV Vision CRM** (production CRM!). My condition: the sandbox is tested first on a throw-away project; the IV CRM test happens with the owner present |

The exceptions of Darja 1 (owner, 2026-12-21): (a) make the project's preview address once (`site-ensure`, only `<own-slug>.beta…`), (b) add / update that project's entries in IV CRM (backup, details; delete needs a card).
Hardik today: role developer, 5 projects (AI Developer = this dashboard's own repo, IV Vision CRM, Eye Saas Hms, Wire Soldering, AISalesTeam), never signed in.

### How the boundary must be enforced (my proposal, to be built in small steps)
1. Claude does NOT run as root for a Darja 1 user: a non-root Linux user inside a sandbox (`bwrap`) that shows only: the project's workspace, the project's live folder (when it is on this VPS), the chosen Claude account folder, the helper sockets. No /root, no other /home, no dashboard folder, no other workspaces.
2. Live servers: no raw SSH key; a wrapper runs a command only on that project's server and folder (as the site user).
3. Exceptions are small scoped helpers run through sudo: `site-ensure` (own slug only), `preview`, `app-change`, `crm-backup` (own CRM entries; add / update; delete via card), `git` network commands through a shim.
4. The terminal start (`terminal.start`) takes the level of the user: a developer user can only start Darja 1 for an assigned project; Root only for the owner / users the owner marks Root.
5. Order of work: (1) the field "Claude level" on the user (no effect yet) → (2) sandbox prototype on a throw-away project: prove it cannot read / write another project or the dashboard → (3) the scoped helpers → (4) terminal start honours the level → (5) real test: Hardik on IV Vision CRM, owner present.

### 9b. Owner's later words the same day (2026-12-21), they replace my heavier ideas
- **Nothing extra for now.** The employee's Claude is THE SAME Claude as today (same account switcher, Terminal + Chat, one chat per project). Only its reach is smaller: that project's WORKSPACE folder and that project's LIVE-SERVER folder; the exceptions (first preview address, IV CRM entries of the project) and the two card rules stay. Hiding the Claude login file / a login proxy / a heavy sandbox are NOT part of v1: "jab jarurat padegi tab dekhenge".
- **Other VPS by SSH: yes, and NO per-project keys** (owner: "har project ke liye alag alag ssh nahi chahiye"). The employee's Claude uses the ONE dashboard SSH key "exactly as today" (asked with a card: "Claude seedha SSH kare"). One safety condition, found by reading the servers table: that key logs in as **root on IV Live VPS (this machine)**, root on VPS 2 and vparking, `u890356114` on Hostinger. A Darja 1 Claude that could READ the key could `ssh root@IV Live VPS` and escape every limit. So the experience stays the same (Claude types a normal `ssh <server>`) but the key file is never readable by the employee's Claude: a small root-run `ssh` shim holds it, allows ONLY the project's own server, and never IV Live VPS (there the reach is already limited by running as the site user). Consequence the owner accepted: Darja 1 is strong on IV Live VPS; on VPS 2 / Hostinger / vparking it is root-like on that one server, limited only by Claude's instructions and the activity log.
- **How v1 limits the reach on this VPS:** Claude runs as the project's site user (not root) with access to the project's workspace only (an ACL, not the shared workspaces group), so Unix permissions keep it out of every other site and out of the dashboard.
- First step still waiting for the owner's "go": the user field "Claude level: Root / Darja 1" (no effect yet).

### 9c. NOTHING of Darja 1 may touch today's Root Claude (owner, 2026-12-21: "root jesa abhi he wesa hi rahega, usme koi bandhan nahi ana chahiye")
- The **Root** terminal / chat of the owner stays EXACTLY as it is today: root user, all projects, all servers, no sandbox, no ACL, no ssh shim, no git shim, no card rules. Nothing in the Root start path changes: same helper command, same arguments, same settings file (hooks + the five pre-approved helper commands), same runbook.
- Darja 1 is a SEPARATE path that only starts when the user (and the project) is explicitly at level "Darja 1": its own start function, its own helper subcommands, its own settings file. Shared code is only added, never changed for Root.
- Default level: the owner = Root (no change for him). A developer user today has NO terminal at all, so "no access" stays "no access" until the owner picks a level for him; a developer set to Darja 1 can start a terminal only on an assigned project.
- A test pins it: for the owner (Root) `terminal.start` builds the same helper command as before this work, and the Root settings file has exactly the hooks + the five allow rules and nothing else. Any step of this plan that fails this test is a bug.

### 9d. STEP 2 MEASUREMENTS (2026-12-21, read-only, nothing installed or changed)
Probed as `nobody` (an account with no rights) to learn what a Darja 1 Claude would see without extra help:
- **Blocked (good):** dashboard.env, the dashboard database, the dashboard SSH key, /etc/shadow, /root, CyberPanel and MySQL passwords, the Claude login files, all workspaces, the sudoers file.
- **Readable (to fix):** the `.env` of 12 OTHER sites (Eye, Barbershop, Rosenthal, Ikon, Wire Soldering, Goalfoundation ×3, Myfineto…, world-readable), IV CRM's live code (root-owned, 755), the helper script, /var/lib/aidash-term (helper state), /etc/letsencrypt/live (names), and every site home can be entered (not listed).
- **IV CRM's live folder `/home/crm.ivinfotech.ca/iv-crm` is root-owned (root:root, 144 files), so "run as the site user" does NOT work there** (no site user owns it). The plan therefore becomes: one dedicated Linux user per Darja 1 project (`d1-<slug>`) with POSIX ACLs only on that project's workspace and live folder (owners unchanged, the web server keeps reading as before).
- **bwrap works for an unprivileged user** (user namespaces on, 30385): a sandbox that shows only /usr (read-only), the project's workspace and the project's live folder, with /home, /srv, /var/lib and /root empty, wrote only into the allowed folder, `/usr` read-only. So the view of other projects' `.env` files is closed by the sandbox WITHOUT changing the other sites' permissions.
- `/usr/local/bin/claude` is a normal 755 binary, so a non-root user can run it (the npm copy under /root is not needed).
- Still to prove in the prototype: Claude itself running in the sandbox with a chosen account's config folder, tmux/hooks/chat feeding from a non-root user, git and ssh shims, ACLs on a throw-away project (never on IV CRM first), and that the Root start path stays byte-for-byte as today (tests 828).

### 9e. STEP 2 PROTOTYPE RESULT (2026-12-21, owner OK'd a throw-away user + folders)
Prototype in the scratchpad (NOT installed anywhere): `d1/setup.sh` (user `d1-test`, uid 5036, home `/var/lib/d1/d1-test`, workspaces `zz-d1test` + `zz-d1other`, fake live folders `/var/tmp/zz-d1live` (root-owned, ACL only for d1-test) + `/var/tmp/zz-d1otherlive` with a world-readable `.env`) and `d1/d1-run.sh` (root starts `bwrap`, then `setpriv` switches to the user: no new privileges, capabilities dropped; `--tmpfs` over /home /srv /root /var/lib /var/tmp /tmp /run; /etc read-only with ai-dashboard, letsencrypt, cyberpanel, sudoers.d emptied; only the project's workspace and live folder are bound, at their real paths).
Result from INSIDE the room as d1-test: reads/writes its own workspace and its own root-owned live folder (via ACL) and its home; network to the internet works; `/usr/local/bin/claude` runs (2.1.301). DENIED / invisible: other workspace, workspace list shows only its own, the other site's world-readable `.env`, a real site `.env`, IV CRM's real live code, dashboard.env, dashboard DB, dashboard SSH key, Claude account logins, helper state, /root; no write to /usr and /etc; sudo and su fail; only 6 processes visible.
Two things found: (1) bwrap makes the parent folders of a bind mode 0700 root, so every parent is created `--perms 0755` (done in d1-run.sh); `--chdir` must happen after the user switch (done). (2) **Local services are reachable from inside the room**: MariaDB 3306 (needs a password), Redis 6379 (the server already blocks `aided-runner` with a firewalld direct rule), ttyd 7681, SSH 22, SMTP 25 and many gunicorn apps. Fix to propose: the same kind of firewalld direct rule for the reserved uid range of the d1 users (reject loopback except what the project needs, e.g. MariaDB for the project's own database). It is a security setting: needs the owner's OK, not applied yet.
Also noted: the bounding set still shows all capabilities (effective set is empty, no-new-privs on), user namespaces are allowed for the user (harmless without caps; could be closed later).
Still to prove: Claude with a real account folder in the room (ACL for d1 users on ONE chosen account), tmux + hooks + chat from a non-root user, the git/ssh shims, then the real start path in `terminal.start` for Darja 1 only. Root path is unchanged (helper identical to the repo, terminal.py untouched).

### 9f. STEP 2 PROTOTYPE, PART 2: the real Claude in the room (2026-12-21, owner OK'd: firewall rule for d1-test only, account "Office pro plan", its login file only)
Scripts are saved in `docs/darja1-prototype/` (prototype, NOT installed): `setup.sh`, `d1-run.sh`, `probe.sh`, `probe2.sh`.
- **Firewall:** a runtime firewalld direct rule for the test user only (`-o lo -p tcp --dport 3306 ACCEPT`, then `-o lo -p tcp REJECT`, by uid): from inside the room only MariaDB answers, Redis / ttyd / SSH / SMTP / gunicorn apps are closed, the internet still works. NOT permanent (lost on firewall reload). The real version = one rule for a reserved uid range of the d1 users, set with the owner's OK.
- **Account:** only `a3/.credentials.json` was given to the test user (ACL on that ONE file, removed again after the test); the room binds it to `/d1home/.claude/.credentials.json`; the room has its OWN config folder (own `projects/`, history, settings), so the account's `history.jsonl` and 27 other projects' transcripts are NOT visible. `claude -p` worked ("Here are three words."); the file was not rewritten (no token refresh happened in the test; a bind-mounted file may not be replaceable by rename: re-check on a refresh).
- **Interactive Claude in tmux in the room** works (started by a transient systemd unit, tmux socket in a folder shared with the host, so the root helper can send keys / read the pane as it does today). The unchanged `aidash-chat-hook` fed SessionStart, UserPromptSubmit, PreToolUse, PostToolUse, Stop into a host folder that was bound into the room. The room's Claude wrote into its workspace and **could not forge a decision**: the `decide/` folder is bound read-only (`touch decide/forged.json` → "Read-only file system"), so the employee's Claude cannot press "Allow" on its own card.
- **Traps found:** tmux needs `SHELL=/bin/bash` (under systemd the user's shell is nologin); `/tmp` must be 1777; bwrap parent folders 0755; `chdir` after the user switch; keep CAP_SETUID/SETGID only until `setpriv`; run the room from a systemd unit (not a tool shell: `--die-with-parent`).
- **Not done yet:** the hook's transcript sync only reads `/var/lib/aided-runner/` and `/root/.claude/` (the room's transcripts are under the room's own config folder → needs a Darja 1 variant, Root hook stays as it is); git and ssh shims; the Allow-card rules (live-DB destroy, CRM delete); `crm-backup` and `site-ensure` for the room; `terminal.start` for Darja 1; cleanup of the test user / folders / firewall rule.
- Root unchanged: `aidash-term` and `aidash-chat-hook` identical to the repo, tests 828 pass.

### 9g. STEP 3: GIT DARWAZA (broker) PROTOTYPE (2026-12-21, scratch only, test broker stopped and its firewall rule removed)
- **Why:** the token Root uses today (`/root/.git-credentials`, account `ivnewvpsserver`) is a classic token with scopes `repo, workflow` and reaches **32 repos (27 private)**. If it entered the room, a Darja 1 employee's Claude could push to every repo. So the token must stay outside.
- **How:** `docs/darja1-prototype/git-broker.py` (one broker per Darja 1 project, run by root on 127.0.0.1:PORT). In the room git rewrites `https://github.com/` to `http://127.0.0.1:PORT/` (`url.<..>.insteadOf`), the broker forwards the git smart-HTTP protocol to GitHub and adds the token itself. Rules: only the project's own repo; only info/refs, git-upload-pack, git-receive-pack; a push may only touch refs/heads/* and refs/tags/*, no deleting a branch or tag, a tag may only be created. The firewall lets the d1 user reach ONLY its own broker port (per-user direct rule, accept before the loopback reject).
- **Tested:** 14 unit checks of the rules pass; from inside the room: ls-remote and a shallow clone of its own repo work, ls-remote of another repo → 403, a non-git path → 403, a push that deletes a branch → 403 (never reached GitHub); broker log has no token; no real token in the room (two `ghp_…` hits were fake fixtures in `tests/test_project_notes.py`).
- **Not tested yet:** a REAL push (needs a throw-away private repo on GitHub, the owner's OK; the token has no `delete_repo` scope, so the owner would delete it by hand), big pushes (the prototype buffers the push body, limit 200 MB; fetches are streamed), force-push (cannot be seen in the request: protect the branch on GitHub if needed).
- **For the real version:** a systemd unit per Darja 1 project started with the terminal; ALSO a firewall REJECT so that no other local process (any site's PHP code) can use the broker port; a log line per push into the project's History / activity log; the token read on every request so a rotated token works at once.
- Root unchanged (helper + hook identical to the repo).

### 9h. STEP 4 (hook for the chat text): `aidash-chat-hook-d1` wrapper (2026-12-21, prototype, nothing installed)
- The owner asked "is the hook not built already?": the ROOT hook is built and ran fine in the room (SessionStart, UserPromptSubmit, Pre/PostToolUse, Stop reached the host). What did NOT work was Claude's TEXT: `sync_transcript` only reads transcripts under `/var/lib/aided-runner/` and `/root/.claude/`, the room's Claude writes under `/d1home/.claude/`, so it silently skipped (no `transcript.jsonl` in the test chat folder).
- Fix without touching the Root hook: `docs/darja1-prototype/aidash-chat-hook-d1` loads `/usr/local/sbin/aidash-chat-hook` unchanged and adds `/d1home/.claude/` to its allowed roots, then calls its `main()`. Test inside the room (`hooktest3.sh`): the Root hook alone copies nothing (as before); the wrapper copies the new assistant text + token use into `transcript.jsonl`; a transcript at a forbidden path (`/tmp/evil.jsonl`) is refused.
- **Second finding:** the hook saves its read position in `chat-<port>/tr.state` with a rename, so the chat folder must be WRITABLE by the room user, otherwise the position is never saved and the hook restarts at the file's end every time (nothing is copied). So the room-side chat folder is owned by the d1 user (the `decide/` subfolder stays root-owned and is bound read-only on top, so the room still cannot allow its own card).
- **Security rule that follows (for step 5):** because the room user owns that folder, everything the host reads from it (dashboard chat page, root helper `chat-history` / `chat-pane`) must be treated as untrusted: open with O_NOFOLLOW, regular files only, size limits. Otherwise a symlink named `events.jsonl` / `transcript.jsonl` pointing at a secret would show that secret in the employee's own chat. The Root chat folders stay root-owned as today.
- Root hook file untouched (identical to the repo).

### 9i. STEP 5: SSH DARWAZA (broker) PROTOTYPE (2026-12-21, scratch only, test broker stopped)
- **Decision applied** (owner, earlier the same day): the employee's Claude uses the ONE dashboard ssh key "as today", but the key stays outside the room; only the project's OWN servers; never IV Live VPS (that is the dashboard's own server and the key is root there).
- **How:** `docs/darja1-prototype/ssh-broker.py` (root, one per project) + `d1-ssh` (the `ssh` inside the room) + `d1-scp` / `d1-sftp` wrappers. The shim passes its stdin/stdout/stderr descriptors to the broker over a unix socket (SCM_RIGHTS, the peer must be the room user: SO_PEERCRED); the broker checks the request and runs the real ssh with the dashboard's options (key, `StrictHostKeyChecking=yes`, the server's own `known_hosts_<id>`, user and port from the server record, `-F /dev/null`) wired to those descriptors. Allow-list of options (no -i -F -J -L -R -D -W -w -S -M -O -E -f -N -A -X -Y, no ProxyCommand / LocalCommand / host-key changes / tty); a command is required. scp needs a wrapper (`scp -S /d1bin/ssh`) because scp starts `/usr/bin/ssh` by absolute path; rsync uses PATH and works as is.
- **Tested:** 29 offline rule checks pass; in the room against VPS 2 (read-only commands): ssh by alias and by user@ip, exit code passes back (7), 100000 random bytes through stdin, scp pull, sftp listing, rsync pull all work; refused: another server, IV Live VPS, -L, -i, ProxyCommand, StrictHostKeyChecking=no, no command, scp to a wrong server; the real `/usr/bin/ssh` in the room has no key ("Permission denied"); no `.ssh`, key or known_hosts in the room; the host key is unreadable. Broker log: one line per call (RUN / DONE / REFUSED).
- **Limits:** no interactive shell (`ssh host` without a command, `-t`); agent forwarding and tunnels are refused; on VPS 2 / Hostinger / vparking the employee's Claude is still root (or that server's user) with whatever command it sends, limited only by Claude's instructions and the log (the owner's accepted trade-off); the real version needs one broker per project started with the terminal, targets from the project's environments (live/beta servers, never the dashboard's own server).
- **Root checked:** key and known_hosts permissions identical to before, the dashboard's own ssh to VPS 2 works, helper + hook + remote.py identical, tests 828 pass.

### 9j. STEP 6: ALLOW CARDS = `d1-guard` hook + managed settings (2026-12-21, prototype; owner OK'd the one-file ACL again, removed after)
- **Rule (owner):** a job that can DESTROY data on live (delete / drop / truncate / a big update) and a CRM delete need an Allow card; normal work needs none. The card appears in the project's one shared chat (the same chat for employee and owner); whoever presses Allow, it is allowed.
- **How:** `docs/darja1-prototype/d1-guard.py` is a Claude Code `PreToolUse` hook that answers `permissionDecision: "ask"` for a Bash command matching: DROP / TRUNCATE / DELETE FROM / ALTER TABLE ... DROP / UPDATE without WHERE, Laravel `migrate:fresh|reset|rollback|refresh`, `db:wipe`, Django `flush`, alembic / flask `downgrade`, Prisma reset, Rails db:drop|reset, `dropdb`, `mysqladmin drop`, redis `FLUSHALL|FLUSHDB`, mongo drop / `deleteMany({})`, `crm|crm-backup|iv-crm delete|remove|rm|purge`, and `rm -r` over ssh or inside the live folder (`D1_LIVE_PATHS`), `find ... -delete` in the live folder. 33 offline checks pass. A text that merely mentions such a command also asks (one extra tap, never a missed delete). A SAFETY NET, not a wall: a disguised command (base64, a script file) can pass, the real walls are the sandbox, firewall and brokers.
- **Tested with the real Claude in the room (auto mode on):** the guarded command stops with "Hook PreToolUse:Bash requires confirmation … This can destroy data (…). It needs an Allow." and a `PermissionRequest` event for the chat; an `allow` decision file (what the chat writes) lets it run, a `deny` keeps the file from being written, a normal command runs with NO card. The room cannot allow its own card (`decide/` is read-only there).
- **Tamper finding and fix:** an employee's Claude can write `~/.claude/settings.json` with `"disableAllHooks": true`: that switched off even the hooks given with `--settings` (guard did not fire, file written, 0 events). FIX: put the hooks in **managed settings**, `/etc/claude-code/managed-settings.json` inside the room (root-owned, read-only bind), and the hook scripts in a root-owned read-only folder (`/d1hooks`). With the same tamper file in place the guard fired. This needed the room's `/etc` rebuilt as an ALLOW-LIST of ~30 entries (`--tmpfs /etc` + binds in `d1-run.sh`): it also removes every secret-bearing /etc folder (mail, panel, database, firewall, sudoers, letsencrypt) from the room. Sample: `managed-settings.sample.json`. NEVER create `/etc/claude-code/` on the HOST: managed settings there would also bind the owner's Root Claude (nothing was created there; checked).
- **Not done:** the CRM helper (`crm-backup add|update|delete`, still to be designed: how IV CRM stores backup entries), the helper broker for `site-ensure` / `preview` / `app-change` in the room, the stale `decide/<rid>.json` cleanup (the hook cannot delete it in the room, the host must), the card text in the chat for guard-asks.
- Root checked: helper + hook identical, `/root/.claude/settings.json` untouched, no `/etc/claude-code` on the host, tests 828 pass. Test unit / ping unit stopped, ACL removed again, no test-user process left.

### 9k. STEP 7: IV CRM HELPER (`crm-helper.py`), "as Root Claude does it today" (2026-12-21, prototype, tested only on a COPY of the CRM)
- **Owner's decision (card, 3 options):** "abhi root claude karta he wese hi" = direct write through the CRM's own Python, not a new CRM endpoint and not a CRM user login. The Pramanbhutkhabar chat (owner: "pramanbhutnews ka padho") shows exactly how Root does it: asks the owner the project questions one by one with cards (name, client, dates, estimate hours, technology, team, description, URLs), takes a local `crm.db` `.backup` copy (`ivcrm-<time>-before-<change>.db.gz`), then a Python script in the CRM venv from `backend/`: `projects.new_project_id / normalize_form_in / sync_member_assigned_at / new_project_no / list_row_from_form / denorm_from_list_row` + `INSERT INTO projects` + an activity row (that is how PRJ-063 / `p_a404ef` was added); for backups it clones an existing entry (same server), changes label / what / frequency / sourcePath / retainCount / excludes / notes, `merge_detail` + `save_detail`, then `run_backup_bg.py <project> <entry>`.
- **What the prototype adds** (`docs/darja1-prototype/crm-helper.py`, run by ROOT on the host with the CRM's venv python, never in the room): `show` (safe fields only, no secret / connection fields), `project-add`, `backup-add`, `backup-update`, `backup-delete`. Rules: a gzip local copy of crm.db + `integrity_check` BEFORE every write (own old copies > 7 days removed), one `BEGIN IMMEDIATE` transaction, only the project given with `--crm-id` (its link in the dashboard `crm_links`), `project-add` only when not linked and no CRM project with that name exists (else "link it instead"), technology / staff names must exist in the CRM, a new backup entry copies its server connection from an existing CRM entry of one of THIS project's servers (`--servers`), so the employee never sees or types a password and a foreign server is refused, an activity row with the actor, no command deletes a project.
- **Tested on a throw-away copy** (CRM code + `sqlite3 .backup` of crm.db in `/var/tmp/zz-crmcopy`, since `database.py` fixes the DB path next to the module): 28 checks pass (`crm-helper-test.py`): add / update / delete work, the 62 other projects stay byte-identical after every step, all refusals work, one new `PRJ-064` row for project-add. The production `crm.db` was only read (`.backup`).
- **LEFTOVER TO DELETE:** `/var/tmp/zz-crmcopy` (about 200 MB, a copy of the production CRM database, root-only mode 700). Claude Code's safety check refused my `rm -r`; the owner can delete it (`rm -r /var/tmp/zz-crmcopy`).
- **Not done:** the room-side wrapper + broker (the room calls `crm show|backup-add|...`, the broker adds `--crm-id` from the dashboard link, `--servers` from the project's servers, `--actor` from the signed-in person, writes the new link into `crm_links` after `project-add`, and starts `run_backup_bg.py` for `backup-run`); the guard already asks before `crm ... delete`; checking in the CRM's own web screen that a helper-made project and entry look right (the 3 earlier Root-made ones do); the runbook text for Darja 1 (the question list above, and "IV CRM me backup lun?").
- Root checked: helper + hook identical, tests 828 pass.

### 9l. STEP 8: HELPER BROKER for the room (`helper-broker.py` + `d1-helper` shim) (2026-12-21, prototype, nothing installed)
- **What it is:** one root broker per Darja 1 project; inside the room `python3 /usr/local/sbin/aidash-term <cmd>` (the file is overlaid by the `d1-helper` shim, so the runbook's commands work UNCHANGED) and `crm <cmd>` hand argv + stdin/stdout/stderr to it (unix socket, SCM_RIGHTS, SO_PEERCRED = the room user). The broker runs the real root helpers and PINS what the room must not choose: the project slug (`preview`, `preview-clear`, `app-change`, `app-change-clear`), the project's own preview addresses (`site-ensure`, `--hosts` from the dashboard's `betas.names`, php only 8.0-8.4), and for `crm` the `--crm-id` (the dashboard link), `--servers` (the project's servers), `--actor` (the signed-in person), `--backup-dir`. Every other root-helper command (chat-send, allow, start, ...) is refused. A CRM write is never cut off when the room goes away (the command finishes by itself).
- **Link after `project-add`:** the helper writes `{"crm_id", "code", "name"}` to a `--link-file`; the broker prefers a valid id from that file over the dashboard's, so the same session can go on with `crm backup-add`; the dashboard must read the same file to fill `crm_links` (to build).
- **Tested:** 30 offline rule checks; live in the room: runbook-style `preview` (real helper, then `preview-clear`), refusals for another project's slug / address and for chat-send / allow / start, `crm show / backup-add / backup-delete` (on the CRM COPY), a foreign server refused, a smuggled `--crm-id` rejected, `project-add` + same-session linking, "already linked" and "same name" refusals; `site-ensure` and `app-change` pass-through with a stub helper (no site was created). In the room, `/var/lib/aidash-term` is not visible and `/usr/local/sbin/aidash-term` is the shim.
- **Not done:** the dashboard side (start / stop the brokers with the terminal, pass `--hosts` / `--crm-id` / `--servers` / `--actor`, read the link file), a real `site-ensure` through the broker (the helper itself was proven in step 3 / 4), `backup-run` (needs the CRM's Drive setup, tested only for gating), the managed-settings allow rules for these commands (the Root `ALLOW_RULES`) so they do not ask.
- Root checked: helper + hook identical, tests 828 pass; broker unit stopped. Leftover: `/var/tmp/zz-crmcopy` (owner to delete).

### 9m. STEP 9: THE DARJA 1 TERMINAL HELPER `deploy/aidash-d1` (2026-12-21, in the repo, NOT installed on the server)
- **What:** a separate root helper file (`start`, `run`, `after`, `chatsync`) + `deploy/aidash-d1-share/` (the tested brokers, shims, guard hook, CRM helper). It IMPORTS `aidash-term` to reuse its constants and small functions and changes nothing in it (a test pins that `aidash-term` knows nothing of Darja 1). A Darja 1 session uses the SAME unit name (`aidash-term[-port]`), state files (`started-<port>.json`, `cwd-<port>`, `last-<slug>.json`) and chat folder as a Root session, so the dashboard's chat, `aidash-term stop`, `chat-send / -key / -decide / -pane` work on it UNCHANGED.
- **Per project:** user `d1p<project id>` (uid 61000 + id, own home `/var/lib/d1/home/<user>`, own `.claude`, so its history is per project), ACL `rwX` on the workspace and on the live folder (max 300000 entries; `..`, links and the dashboard's own site refused), the chosen account's `.credentials.json` ACL for the session only. `start` writes the session state first, then starts helper units `aidash-d1-chat|git|ssh|helper-<port>`, runtime firewall rules for the user (only its broker port and MySQL if local; the broker port is closed to every OTHER local user), the ttyd unit. `run` (inside the ttyd unit) starts the bwrap room + tmux once, symlinks `tmux-<port>.sock` to the room's socket, attaches. `after` (ExecStopPost) stops the helper units, kills the user's processes, removes firewall rules, takes the ACLs back, gives files created by the sandbox back to `aided5498:aided-ws` (live: to the folder's owner), writes `last-<slug>.json` for resume.
- **Chat without touching Root's files:** the room's chat folder is its own (owned by the sandbox user; `decide/` of the real folder is bound read-only over it). A root supervisor (`chatsync`) copies ONLY `events.jsonl` into the real root-owned `chat-<port>/` (O_NOFOLLOW, regular file, size limit) and builds `transcript.jsonl` itself with the hook's `sync_transcript` from the sandbox's real transcript, with allowed roots REPLACED by the sandbox's own `.claude` (the owner's transcripts can never be read). The room runs the unchanged Root hook; the guard + managed settings come from read-only places.
- **Tested for real on port 7684 with the throw-away project (user d1p99, Office pro plan login):** start (5 units, ACL, firewall, state), `run` in a pty standing in for ttyd, the UNCHANGED Root `chat-pane`, `chat-send` (the command ran as d1p99), the assistant text reached the root-owned `transcript.jsonl`, a guarded command stopped with a card, `chat-decide` allow ran it, deny blocked it, a symlinked `events.jsonl` was not followed (0 bytes leaked), then the UNCHANGED Root `stop`: 0 units, 0 processes, ACLs gone (login file, workspace, live), firewall rules gone, file ownership restored, `last-zz-d1test.json` written. Found and fixed: the supervisor started before the state file existed; `..` in a live path (a unit test caught it: `/home/../etc` passed the regex). Tests: 861 pass (33 new for this helper).
- **Still to do (dashboard side, additive):** `terminal_d1.py` (+ the spec: project id, slug, name, repo, live path on this VPS, local MySQL?, servers → ssh targets, own beta hosts from `betas.names`, CRM link / dir / python, actor), a `terminal_access_required` decorator for the 14 terminal + chat routes (owner always passes; a developer only for an assigned project whose user level is Darja 1; the owner path code stays as it is), sudoers for `aidash-d1`, the panel on the project page for such a developer, reading the CRM link file into `crm_links`, then install (`/usr/local/sbin/aidash-d1`, `/usr/local/share/aidash-d1/`) and the real run with Hardik on IV Vision CRM with the owner present, then the cleanup list below.
- **Test leftovers on the server (to remove at the very end):** user `d1p99` (uid 61099) + `/var/lib/d1/home/d1p99`, `/var/lib/d1/sess-7684`, user `d1-test` (uid 5036) + `/var/lib/d1/d1-test`, `/var/lib/d1/{bin,run,hooks,managed,chat-t,...}`, `/var/tmp/zz-d1live`, `/var/tmp/zz-d1otherlive`, workspaces `zz-d1test`, `zz-d1other`, `/var/tmp/zz-crmcopy` (owner), `/var/tmp/zz-d1-token`, `/var/tmp/zz-d1spec.b64`, 2 runtime firewall rules for uid 5036 if still there.
- Root checked: helper + hook identical, nothing installed, no sudoers change, tests 861 pass.

### 9n. STEP 10: THE DASHBOARD SIDE (2026-12-22, in the repo, NOT deployed, NOT installed)
- **`app/terminal_d1.py` (new, separate):** `build_spec(project, user)` makes the helper's SPEC from the project's own data (id, slug, name, repo, live folder when the live server IS this machine, local DB yes/no, other servers as ssh targets (never this server; a server without a pinned host key is left out), own preview address from `betas.names`, CRM link/dir/python, actor "<name> (Darja 1)"); `start / stop / switch / refresh_address` mirror the Root ones and reuse its level-free helpers (records, free port, `_stop_unit`); `sync_crm_link` takes over the CRM id the sandbox wrote after `crm project-add` (never replaces a link).
- **Access:** new `terminal_access_required` (`app/auth.py`) on the 6 terminal + 8 chat routes (it replaced `owner_required` there). Owner always passes and keeps the Root branch (code unchanged: `terminal.start/stop/switch/refresh_address`). A developer passes only for a project assigned to them AND level Darja 1; unassigned project = 404; level Root for a developer = 403 for now (no Root terminal for employees yet, open question). The project page shows the terminal panel for such a developer.
- **Own session id:** a sandbox terminal's record has `own_session: true`; `terminal.finish` then does NOT copy its session id into `projects.cc_session_id` (the sandbox keeps history in its own home; copying it would make the owner's Root `--resume` fail). One extra condition in `finish`, nothing else in Root changed.
- **Real finding, fixed in `aidash-d1`:** Root's `allow` (owner's address changed) rewrites EVERY terminal port's rich rules to the owner's addresses only, so the owner's page ping would cut an employee's terminal (and the employee's ping would cut the owner's). Darja 1 therefore opens its terminal port with firewalld DIRECT rules (`INPUT -p tcp --dport PORT -s IP -j ACCEPT`, invisible to Root's code), has its own `aidash-d1 allow PORT IP..` (one port only), and `after` removes them. Tested for real on the server (add / duplicate / list / remove on port 7684 with a documentation address; Root's rich-rule list never shows it). Root's `allow` was NOT run (the owner's real Root terminal was open on 7681).
- **Not offered yet for the sandbox:** file upload (the upload folder is outside the room). Open question: after an employee's sandbox session the owner opening Root on that project starts Root's own old session (the two histories are separate).
- **Files:** `deploy/aidash-d1.sudoers` (only `aidash-d1 start *` and `aidash-d1 allow *`; close goes through the existing Root `stop`). Tests: 896 pass (35 new: spec, validator accepts it, access matrix, start/ping/stop through the right helper, Root regression for start/ping/stop/chat/upload, source pins).
- **Cleaned:** the two old runtime firewall rules of user `d1-test` (OUTPUT 3306 / loopback reject) removed.
- **Next (needs the owner's OK):** install `aidash-d1` + `aidash-d1-share` + the sudoers file, deploy the dashboard code, then the real test with Hardik on IV Vision CRM with the owner present.
