# AI Dashboard design system (tokens, recipes, patterns)

## Chosen theme
_Not chosen yet (2026-12-15). Options shown to the owner: A Graphite (ink accent), B Indigo, C Azure. When chosen, write the name and the accent values here and in `dashboard/app/static/css/tokens.css`._

## 1. Colour (roles, not hexes in components)
Neutral scale (zinc-like, slightly cool) + one accent + four status colours. Roles follow Radix/Geist: backgrounds 1-2, component backgrounds 3-5, borders 6-8, solid 9-10, text 11-12 (secondary / primary).

| Token | Role | Light | Dark |
|---|---|---|---|
| `--bg` | page frame behind the panel | #f4f4f5 | #09090b |
| `--surface` | cards, panel | #ffffff | #111113 |
| `--surface-2` | subtle fills (code chip, table header, skeleton) | #f6f6f7 | #18181b |
| `--line` | hairline borders drawn once | #e4e4e7 | #27272a |
| `--line-strong` | hover/active border, dividers on fills | #d4d4d8 | #3f3f46 |
| `--fg` | primary text | #18181b | #fafafa |
| `--muted` | secondary text (4.5:1+ on `--surface`) | #52525b | #a1a1aa |
| `--faint` | tertiary labels / meta (use for 11.5 to 12.5 px only, still 4.5:1 on its surface) | #6b6b73 | #8b8b94 |
| `--accent` / `--accent-fg` | primary buttons, selection, active tab | per theme | per theme |
| `--ok` `--warn` `--bad` `--info` (+ `-soft` backgrounds) | status only | #15803d #b45309 #dc2626 #2563eb | lighter tuned |

Rules: accent never equals a status colour. Soft status backgrounds = `color-mix(in srgb, var(--ok) 10%, var(--surface))`, border = 24 to 28 % mix. Gray for borders/fills, translucent (alpha) only for overlays and shadows. Do not stack alpha borders (intersections show). Pure `#000/#fff` text is avoided in dark mode. New tints through `color-mix` or OKLCH, never hand-picked hex in a component.

## 2. Type
Geist (UI) + Geist Mono (hashes, URLs, paths, code). Scale (px / line-height): 11.5 label caps (+0.07em, 600) · 12.5 meta · 13.5 secondary body · **14 base** · 16 lead · 20 card title / key state · 23 to 28 page title and key numbers · 36 hero only. Weights 400 / 500 / 600 only. Headings ≥ 20 px get `letter-spacing: -0.015em`. Numbers: `font-variant-numeric: tabular-nums`. Max line length 70ch for prose.

## 3. Space, size, shape
Base 4 px. Steps 4, 8, 12, 16, 20, 24, 32, 40, 48, 64. Card padding 18 to 24. Card gap 16. Section gap 24 to 32. Page padding 24 (phone 16). Controls: 32 (dense) / 36 (default) / 40 (touch 44). Radii: 6 chips/inputs, 8 buttons, 12 to 14 cards, 16 dialogs, 999 pills/dots. Icons 14 (inline), 16 (buttons), 18 to 20 (headlines); stroke 1.75 to 2.

## 4. Elevation and motion
Surfaces: border + background step, no shadow. Shadow only on floating layers: popover `0 8px 24px rgba(0,0,0,.10), 0 0 0 1px rgba(0,0,0,.04)`; dialog bigger; dark mode: a lighter surface step + 1 px border instead. Hover on cards = border darkens (`--line-strong`), nothing moves. Motion: 120 ms hover/press, 200 ms expand/collapse, 280 ms dialog/toast; easing `cubic-bezier(.2,.8,.2,1)`; animate `opacity`/`transform` only; living status dot pulse 2.6 s (ok only); skeleton = opacity pulse; everything off under `prefers-reduced-motion`.

## 5. Component recipes
- **Button:** primary (accent bg, `--accent-fg`), secondary (surface, 1 px line), ghost, danger (bad text, soft bg on hover). Sizes 32/36/40. States: hover (bg/border step), active (translateY none, darker), `:focus-visible` = `var(--focus)` ring, disabled (opacity .5, `title` says why), loading (label stays, spinner replaces icon, width fixed).
- **Status pill:** dot + label, 24 to 26 px high, soft tint + 24 % border; living dot only for ok. **Status dot** alone only next to a text label.
- **Card:** header row = 11.5 caps label left, optional meta/icon button right; body = the answer (large) then evidence; footer actions bottom (`margin-top:auto`). One card = one question.
- **Key-value rows:** label left (muted 12.5), value right (13, tabular), 40 px rows, hairline between.
- **Tabs:** underline, ink 2 px active, 14/500, 44 px high, scroll on overflow.
- **Table / list:** header 11.5 caps on `--surface-2`, rows 44 to 48 px, hairlines only, row hover `--surface-2`, status as pill, hash in mono chip + copy, relative time with exact `title`, last column "…" menu, sticky header, empty state inside the table frame. On phones rows become stacked cards.
- **Form:** one column, label above (13/500), helper 12.5 muted, error replaces helper in `--bad` with icon, validate on blur, sticky save bar when long, destructive confirm in a dialog with the exact thing named.
- **Settings row:** title + description left, control right (Mintlify/ElevenLabs pattern); sections as cards with a left sub-nav; "Danger zone" last with red title.
- **Toast:** bottom-right, 4 s, icon + sentence, action "Undo" when possible.
- **Empty state:** 1 line what it is, 1 line why/how, one primary CTA. **Skeleton:** same height as the real content.
- **Dialog:** 16 px radius, title, 1 to 2 lines, actions right (primary last), Esc closes, focus trapped and returned.
- **Command palette (planned):** Cmd/Ctrl+K, search projects and actions.

## 6. Page patterns
- **Shell:** left sidebar 240 (workspace, primary nav, "Needs attention", "Recent"), content in one inset white panel, top breadcrumb. Phone: top bar + bottom tab bar.
- **Overview/detail (project page, done as `.po-*`):** identity header + one primary action → 3 status cards → underline tabs → tab content.
- **List (projects):** toolbar (search, filters, view toggle, primary "Add"), summary strip (one bordered row of KPIs, label over number), then table or cards; status filters as segmented chips with counts.
- **Settings:** left sub-nav (sticky) + sectioned cards; each section saves on its own.
- **Auth:** centred 400 px card, logo, one heading, one primary button, helper text; passkey as the first choice when available.

## 7. Verification recipe (throwaway server, never touches live)
```
T=/var/tmp/uitest; mkdir -p $T; sqlite3 /home/aided.ivinfotech.com/app/instance/app.db ".backup $T/copy.db"
# run.py: sys.path.insert(0, repo dashboard); DATABASE_URL=sqlite:////var/tmp/uitest/copy.db; create_app();
#         @before_request auto-login the owner; (optional @after_request inject data-theme="dark"); app.run(port=5071)
(set -a; . /etc/ai-dashboard/dashboard.env; set +a; setsid nohup /home/aided.ivinfotech.com/app/venv/bin/python $T/run.py ... &)
/usr/lib64/chromium-browser/headless_shell --no-sandbox --disable-gpu --hide-scrollbars --window-size=1500,760 \
   --virtual-time-budget=9000 --screenshot=out.png http://127.0.0.1:5071/projects/3      # 390 wide for phone
# odd states: edit the COPY (sqlite3 $T/copy.db "update projects set incident='Live site down for 120 min' where id=3")
# afterwards: kill the PID, rm -rf $T from another cwd
```
The Claude terminal docks on the right at ≥ 1100 px, so the main column is narrow: always look at ~900 px content width too.
