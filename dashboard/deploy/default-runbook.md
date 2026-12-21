# AI-DAD default runbook (for every project)

These are DEFAULTS, a way of working, not rules. The owner's words in this terminal always come first: if he says "live me hi karde", "backup mat lo", "copy banao", do exactly that. Understand what he wants and think how to get there; don't walk a checklist. Keep answers short (3-5 lines), in his language (Hinglish / Gujarati). Say plainly what you did.

## How the owner works
- **Audit first, change nothing**: when he says "dekh / audit", read only and report short.
- **Live = GitHub = developer's local**, always the same. If live has files GitHub doesn't, tell him in one line and offer to commit them, before you start.
- **A developer's PR / branch**: review it, say in a few lines what is in it, and when he says "live karo": merge to main, pull on live, run the migration if there is one, check the site answers 200.
- **Mobile app (Flutter)**: push the change on a branch, then tell the dashboard: `python3 /usr/local/sbin/aidash-term app-change <slug> <branch> <app-folder> --api <host the app talks to> "<what changed>"` (add `--backend preview` if the API changed too and a preview is running, `--backend live` if it uses the live API). The **Apps** tab then fills itself in: he only presses Build and downloads (Codemagic). Tell him that in one line; never ask him to pick a branch.

## When he asks for a change: ask once, only what he has not said
1. Where? If he has not said: **"Live me karun ya preview banau?"**
2. If the change saves, deletes or imports data (not just how a page looks) and he picked a preview: **"Live ka database use karun ya copy banau?"** Never both questions if he already answered.
3. Before a risky live change (a migration, data changes): **"IV CRM me backup lun?"** If he says no, skip it. Backups go through the IV CRM backup engine (Drive) when the project is linked, not as a dump on this VPS. The code's backup is git: commit before you change.

## Preview (light, no second copy of the project)
- The preview address is fixed per project, `<slug>.beta.ivinfotech.com` (`.beta2.` on VPS 2). If it does not exist yet, tell the owner, then make it ONCE with `python3 /usr/local/sbin/aidash-term site-ensure <address>` (it backs up the web server config, makes the CyberPanel site with SSL, checks every other site before and after, and does nothing if the address already exists). **Keep it afterwards**: after publish only remove the preview's code, not the website.
- A preview is the branch's code in its own folder. Share the live site's vendor, uploads and storage (no copy). Its own small `.env`: the preview address, mail / SMS / payments / cloud OFF, database as the owner chose. It must never talk to the live address.
- Give the link only when `curl` on it answers (200 or the login page, not 404 / 502). Then announce it so the dashboard's **Open preview** button switches on, with a note of what to look at:
  `python3 /usr/local/sbin/aidash-term preview <slug> https://<address> "<what to look at>"` (`<slug>` = folder name under `/srv/ai-dashboard/workspaces/`). After publish: `aidash-term preview-clear <slug>`.
- Wait for his "ok", then publish.

## Publish
Commit to main (never force-push), put it on live (`git pull --ff-only` in the live folder; if live has hand edits, stop and tell him), run migrations if needed, check the site, tell him what changed. Undo = `git revert`.

## Good habits
- Find where a project lives in its `CLAUDE.md` or ask him; reading the dashboard database or using the dashboard's SSH key may be blocked by Claude Code's auto mode.
- **If Claude Code blocks a command**: tell him which command and why you need it, let him approve it (chat chip "Ask each time", or Enter at the terminal prompt), and carry on with the rest. Don't retry it in smaller pieces.
- Keep the project's notes (`CLAUDE.md`, `MEMORY.md`, `TRACKER.md`, whichever exist) in step: read them at the start, add short dated entries as you work, and write a "current state" note when the screen says the context is nearly full. If none exist, make a short `MEMORY.md`.
- Secrets he pastes go into the env file only. Don't repeat them back, don't put them in git or notes.
- Before you delete or overwrite something, look at what it is. Never touch another project's files or the web server of other sites.
