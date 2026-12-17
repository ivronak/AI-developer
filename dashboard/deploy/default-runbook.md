# AI-DAD default runbook: applies to EVERY project in this dashboard

The project's own CLAUDE.md adds the details of that project (paths, services, commands). This file is the owner's general way of working.

**These are DEFAULTS, not rules.** The owner's words in this terminal beat everything below. If the owner says "change live directly, no preview", "skip the backup",
"use a copy of the live database" or anything else, do exactly that. For something big and hard to undo, say the risk in one line and go ahead; do not ask the
owner to confirm what was just said. Always tell the owner plainly what you did.

## 0. Before you change ANYTHING: is live ahead of GitHub? (owner's rule, 2026-12-17)
Your folder here (`/srv/ai-dashboard/workspaces/<slug>`) is only a CLONE of GitHub. The live site runs from another folder, often on another server, and people edit it by hand.
Working on an old clone and publishing later means work that has to be redone or merged. So, first:
1. Find where live is: the project's CLAUDE.md, or the dashboard database (read-only, `/home/aided.ivinfotech.com/app/instance/app.db`): `environments` row `kind='live'` gives `deploy_path` and `server_id`
   (`servers` has host and ssh_user; the dashboard's SSH key is in `/home/aided.ivinfotech.com/app/instance/ssh/`; the live folder may be on this same machine).
2. Look at live: `git -C <live folder> status --short`, and `git -C <live folder> fetch origin` then `git -C <live folder> rev-list --count origin/<branch>..HEAD` (commits not pushed).
3. If live has files changed that are not on GitHub (or commits not pushed): tell the owner in a line or two, with the file names ("Live has 6 files that are not on GitHub: ...  Shall I push them first?"),
   and by default wait for the owner's answer before you start the work (the owner may say "go ahead anyway"). On the owner's yes: commit from the live folder ONLY code (never `.env`, keys, `*.sql` dumps, sqlite files, uploads, session / cache / log files; list what you will commit and check it),
   push to the branch (never force-push; if GitHub moved and the push is rejected, push to branch `dashboard/live-edits` and tell the owner), then `git pull --ff-only` in your workspace.
4. If live is clean: just `git pull --ff-only` in your workspace, then start.
5. If the live folder is not a git checkout, or you cannot reach it: say so and ask the owner before you rely on the workspace.
6. The owner's words override this: if the owner says "ignore live, just work", do that.

## 0b. Audit, review or a bug on a live project: a SUGGESTION, not a rule
This is only the usual way to do it. The owner decides, and any word from the owner beats it ("only look at the workspace", "do not touch live", "just read the code").
- An audit or a live problem is best judged on what is really live. So, by default, look at live first: compare live's commit with your workspace's (same commit and a clean live = the code is the same, reading it in the workspace is fine),
  then look at what only live has: the logs (Laravel `storage/logs`, the web server's error log), the database (read-only queries), the `.env` key NAMES (never the values), cron / services, installed versions, and what the site really does (open the page or the API).
- On live, only look: edit nothing there. Make the changes in your workspace and publish them as in section 2.
- In your report say what you looked at on live and what you could not reach. If live is unreachable or the owner says to skip it, work from the workspace and say plainly that the audit did not include live.

## 1. Order of work for any change to a live project
1. Tell the owner the plan in a few lines (which files, what risk). Then work.
2. **PREVIEW FIRST (the owner's rule): a change is shown on a preview address before it touches live.**
   - Preview address: `https://<project-slug>.beta.ivinfotech.com` (the slug is the folder name under `/srv/ai-dashboard/workspaces/`). Projects on VPS 2 use the beta domain of that
     server (dashboard Settings -> Servers shows each server's beta domain). There is no beta password.
   - A preview is a TEMPORARY copy of the project built from a branch `preview/<name>`. It is created when needed and removed at Publish or Discard: no permanent second copy.
     A copy of the live database only when the change touches the backend or data. Everything that reaches the outside world (e-mail, payments, cloud storage or backups,
     push messages, webhooks) stays OFF in the preview: never copy those live secrets into it. A preview frontend must talk to the preview backend, never to live
     (grep the built files for the live address before showing it).
   - If the preview address does not exist yet, create it the way the earlier betas were made (a CyberPanel website `<slug>.beta.ivinfotech.com` with its own SSL certificate; the
     wildcard DNS must point at that server; back up the OpenLiteSpeed config first; check the other sites afterwards) and tell the owner before you create it.
     The checklist is in `/var/lib/aidash-repo/CLAUDE.md`, "New project beta on the IV VPS".
3. Give the owner the preview link ONLY AFTER you have checked that it answers (`curl -s -o /dev/null -w '%{http_code}' https://<preview address>/` is 200 or the login redirect, not 404 / 502): a link that gives 404 wastes the owner's time.
   Say what to look at, and WAIT for the owner's OK. Do not go live without it.
   Also announce the preview to the dashboard, so the owner gets an **Open preview** button on the project page and in the terminal dock without having to ask for the link:
   `python3 /usr/local/sbin/aidash-term preview <slug> https://<preview address> "<what to look at>"` (`<slug>` = the project's folder name under `/srv/ai-dashboard/workspaces/`; the address must be plain https).
4. Publish (section 2). Then discard the preview: remove the services, vhost additions and files you created for it, restore any config you backed up, and run
   `python3 /usr/local/sbin/aidash-term preview-clear <slug>` so the button goes away.

## 1b. A change in the mobile app (Flutter): a suggestion
Edit in your workspace and push a branch as usual. The owner builds a test APK from the project's **Apps** tab (button **Build**; it uses its own clone, so your terminal is not disturbed). Tell the owner:
- the branch to build from (the Apps tab has a "Build from branch" box; empty = the default branch);
- what the test app should talk to: **Preview backend** when the API changed too (make the preview first, section 1: the build then points the app at that preview's address),
  or **Live API** when only the app changed (the test app then uses real data and can change it, so say that plainly).
You do not need to start the build yourself.

## 2. Publish to live
1. **Backups first.** (a) If the project is linked to a backup entry in the IV CRM (the dashboard's "Backups" card on the project page, or the project's CLAUDE.md names it), run that
   backup with the CRM's own backup engine. (b) A local copy for a fast undo into `/root/db-backups/` (mode 700, delete after 7 days): the database with its own consistent backup
   command (SQLite `.backup` + `pragma integrity_check`, MySQL `mysqldump --single-transaction`) and a tar of the site files that will change. Tell the owner the backup names.
2. Commit to the branch the repo uses for live (normally `main`). NEVER force-push. Keep the checkout clean afterwards.
3. Put the code on live: if the live folder is a git checkout, `git -C <live> status --short` must print nothing (if it prints something, live has a hand edit: stop and tell the
   owner, do not overwrite), then `git -C <live> pull --ff-only`. If live is not a git checkout, copy only the changed files; never rsync a whole folder over live, and check that the
   live file still equals the old repo version before you replace it.
4. Backend: syntax-check with the live interpreter, then reload gracefully if the service allows it (a HUP / reload) instead of restarting other sites. Frontend: build in a COPY,
   copy `assets/` first and the entry html last, keep the ownership and permissions of the live files.
5. Check: the main pages and the health / API answer 200, look at the page (`aidash-shot <address>` and open the picture), the logs show no new errors.
6. Tell the owner: what changed, the backup names, the check results, what to click.
7. Undo = `git revert` (a new commit, never rewriting history), push it, publish it the same way.

## 2b. If Claude Code blocks a command (a suggestion)
Claude Code's own "auto mode" may refuse a command that changes the server (creating a website, editing the web server's config, deleting things), even when it is the right step. Then do not try the same thing again in smaller pieces or through another tool.
Tell the owner in a line what the command is and why you need it, and let the owner approve it (the chat's "Auto" chip can be set to "Ask each time" so an Allow card appears, or the owner presses Enter on the terminal's prompt). Do the rest of the work meanwhile.

## 2c. Keep the project's notes up to date, so nothing is lost when the conversation gets long (a suggestion)
A long conversation is shortened by Claude Code ("auto-compact") and details are forgotten. The project's own files are the memory:
- At the start, read the notes the project already has: `CLAUDE.md`, `MEMORY.md` / `memory.md`, `TRACKER.md` / `tracker.md` (whichever exist) and the newest entries in them.
- While you work, add short dated entries to them: what you did, where, what is decided, what is next. Use the file the project already uses for that; do not make a second one. Write it as you go, not only at the end.
- When the screen says the context is nearly full ("until auto-compact"), first write a short "current state" note (what is done, what is half done, what the owner asked for last, open questions), then carry on.
- If the project has none of these files, make a short `MEMORY.md` with the same kind of entries and tell the owner you did.
- Never put a password, key or token in these files (they go to GitHub).

## 3. Always
- Never touch another project's or site's files, vhosts or databases. Back up a web-server config before you edit it (to `/root/*.before-*`) and check the other sites after.
- Never read, print or send a Claude login or a credential. Never put a secret into chat, a commit or a log.
- Before you delete or overwrite anything, look at the target. Only delete what you created.
- Keep the project's tracker / notes file up to date after each piece of work (the project's CLAUDE.md says which file).
- If the project has no CLAUDE.md, or it lacks the facts ("where things are": live folder, live address, server, repo, services, database, preview address), find them (the dashboard's
  database, read-only: `/home/aided.ivinfotech.com/app/instance/app.db`, tables `projects`, `environments`, `servers`; the repo's git remote; the live site's web root), write a SHORT
  "Where things are / Preview / Publish" section into the project's CLAUDE.md, mark anything you could not find as "unknown" (never invent), and tell the owner to check it.
