---
name: aidash-design
description: Design system + UI/UX rules for the AI Dashboard (aided.ivinfotech.com, Flask/Jinja, no frontend framework). Use before designing, redesigning or reviewing ANY page, component, colour, spacing or layout of the dashboard (project page, projects list, settings, users, AI cost, login), and when the owner talks about "UI", "UX", "theme", "design", "premium", "modern", "dark mode". Gives the tokens, type scale, component recipes, page patterns, UX laws, accessibility rules, the verification routine and the anti-patterns.
---

# AI Dashboard design skill

Built 2026-12-15 from: real product screens on Mobbin (Vercel, Railway, Render, Cloudflare, Modal, Webflow, Resend, Mintlify, Laravel Cloud, ElevenLabs, Greptile, Airtable, Contra), Vercel Geist colour rules, Radix 12-step colour scale, Linear's UI redesign write-up, Laws of UX, WCAG 2.2. Details and what was seen: `research-notes.md`. Tokens and recipes: `design-system.md`. The owner's picked theme is recorded at the top of `design-system.md` ("Chosen theme").

## The standard (what "premium" means here)
1. **One question per card.** Every block answers one question the owner actually has ("is it up?", "is live the same as GitHub?", "are backups fine?"). Title = that question's topic in 11.5 px caps label, then the answer big, then the evidence small.
2. **Hierarchy before decoration.** Exactly one primary action per view (ink/accent button). Everything else secondary (outline) or ghost. The most important number/state is the biggest thing in its card (20 to 28 px, 600). Never give everything the same weight.
3. **Calm surfaces, colour = meaning.** Neutral greys for 90 % of pixels; one accent for actions/selection/focus; green/amber/red/blue ONLY for status. Never decorative gradients, glows, coloured icon tiles, or shadows on every card.
4. **Density with air.** 14 px base text, 8 px spacing rhythm (4/8/12/16/20/24/32/40/48), card padding 20 to 24, gaps 16 to 24 between cards, 1 px hairlines. Dense lists (row 40 to 48 px), airy overviews.
5. **State is always visible and never colour-only:** dot/icon + word ("Healthy", "Late"). Time is relative ("86 min ago") with the exact time in a `title`. Hashes/URLs/paths in mono with a copy button.
6. **Every view has all its states designed:** loading (skeleton after 400 ms, not a spinner wall), empty (what this is + one CTA), partial, error (what happened + what to do), success (toast, auto-dismiss), no-permission, dormant/disabled.
7. **Fast and forgiving:** respond < 400 ms or show a skeleton/optimistic state (Doherty); undo beats "are you sure?"; destructive actions live in a "Danger zone" card with a red title and a typed/confirm step.
8. **Responsive by container, not by device:** components size themselves with container queries (`container-type: inline-size`) because the page is also squeezed beside the docked Claude terminal. Check 390, ~900 (docked), 1440+ px.
9. **Light and dark are equal citizens.** Only tokens, no hex in components. Dark = lighter surface steps instead of shadows; text a little off-white (not pure #fff); status colours re-tuned, not inverted.
10. **Accessible by default (WCAG 2.2 AA):** text contrast 4.5:1 (secondary text at least 4.5:1 on its surface too), large text and UI borders/icons 3:1, visible `:focus-visible` ring on everything interactive, tap targets 44 px on touch (24 px minimum on desktop), `prefers-reduced-motion` respected, status announced (`aria-live="polite"`), semantic headings/landmarks, form labels always visible.

## UX laws to apply (short)
Hick: few choices per screen, stage the rest behind "More" / tabs. Fitts: frequent actions big and near where the eye is (page header right, card footer). Miller: groups of about 7 or fewer, otherwise label sections. Jakob: keep SaaS conventions (left nav, breadcrumbs, underline tabs, table sort, Cmd+K). Proximity/similarity: related things close, same element = same style everywhere (one status pill, one button set). Von Restorff: only the single critical alert/CTA is visually loud. Tesler: hide unavoidable complexity behind smart defaults (e.g. the terminal knows the project), do not push it onto the owner. Zeigarnik: show progress of multi-step setups. Aesthetic-usability: polish matters, but never use it to hide a usability gap.

## Workflow for any page
1. Write the 3 to 5 questions the page answers and the one primary action.
2. Sketch hierarchy: header (identity + primary action) → status cards → content (tabs/table) → secondary info. Put it in words first (5 lines) if the page is new.
3. Build with the tokens and recipes in `design-system.md`; new CSS in its own file with a prefix (`.po-` = project overview, next: `.pl-` projects list, `.st-` settings ...), loaded in the page's `{% block head %}` before `v3.css`. Do not add more overrides to `v2.css` / `v3.css`; when a page is rebuilt, its old rules become dead code to delete later.
4. Keep what JS/tests rely on: element ids, `data-*` hooks, `.phead-id h1` (first text node = project name, ux.js reads it), forms + csrf, `data-open` dialogs.
5. Design all states (see rule 6). Seed odd data on a DB copy to see them (down, differs, empty, long names, no logo).
6. Verify in a real browser: throwaway server on :5071 with a DB copy and auto-login, `/usr/lib64/chromium-browser/headless_shell --screenshot` (recipe in `design-system.md`). Look at light + dark + phone + docked. Do NOT edit the live DB for this.
7. Testing level while the whole UI is being redone (owner, 2026-12-15): run the existing suite once, look at one or two screenshots; no new state-by-state tests. Deep tests are for deploy/backup/publish logic.
8. Deploy only after checking that the live file equals the repo's base (live is sometimes ahead): `git show HEAD:<file> | cmp - <live file>`.

## Anti-patterns (reject on sight)
Decorative gradients/glow/blur backgrounds; coloured icon tiles; a shadow on every card; more than 3 font sizes inside one card; ALL CAPS beyond 11.5 px micro-labels; grey text under 4.5:1; status shown only by colour; centred paragraphs; truncated text without a `title`; hover states that do nothing; layout that jumps while data loads (reserve the height); spinners with no skeleton; five equal-weight buttons in a row; long forms in two columns on mobile; modals for things that can be inline; jargon ("Environment", "drift") where the owner's word exists ("Live", "Code on live").

## Content rules
Sentence case. Buttons start with a verb ("Visit live site", "Check live now"). Say what happened and what to do next in errors. Numbers with units and tabular figures. No exclamation marks, no emoji in UI. Hinglish is only for chat with the owner; the UI stays English (owner, 2026-10-14).
