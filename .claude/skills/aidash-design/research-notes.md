# Research notes (2026-12-15) — what was looked at and what it teaches

Method: the owner asked to "learn from modern design". Instagram / his Chrome profile are not reachable from this server session and video cannot be watched, so the learning came from real shipped product screens (Mobbin) and the published rules of leading design systems.

## Real products (Mobbin, web)
| Product | What to copy |
|---|---|
| Vercel project Overview | identity header with context switchers; ONE dark primary button ("Visit"); deployment block as key-value rows (Domains, Status dot, Created, Source branch + commit message); small cards with a title, a count and a chevron (Checklist 4/5, Observability, Analytics); pale blue progress states; plenty of white space |
| Railway deployment panel | active deployment in a green-tinted card with a status chip and a one-line message; history rows with muted chips ("REMOVED"); row "…" menu (View logs / Restart / Redeploy / Remove in red) |
| Cloudflare Workers deployments | "Active deployment" as a bordered stat strip (Version, Deployed, Traffic %, Requests, Error rate) over a Version history list; mono hashes with copy icons; relative times ("58 s ago") |
| Render dashboard | grouped list (Services / Projects / Environment groups) with right-aligned status chips ("Deployed" green, "Available"), relative time column |
| Webflow deployments | commit hash as link, status text + icon, durations; a filter/search bar with a primary "Deploy latest commit" |
| Modal / Railway (dark) | dark = near-black surface + 1 px borders, green only for live/active, small caps tabs |
| Resend / ElevenLabs / Mintlify / Laravel Cloud settings | left sub-nav; sections as bordered cards; each setting row = title + one-line description left, control right; "Danger" card last with red title; Save button inside the card |
| Airtable / Contra / Bonsai project lists | status chips in a column, filter chips with counts, view toggle (list/board), primary "New project" top right, toast "Project created" bottom right |

## Design-system rules (sources: Vercel Geist colours, Radix Colors, Linear redesign, Laws of UX)
- **Colour scale with roles** (Geist 100-1000, Radix 1-12): 1-2 backgrounds, 3-5 component states (default/hover/active), 6-8 borders (subtle/interactive/focus), 9-10 solid, 11-12 text (secondary/primary). Gray for borders/fills; alpha only where the background must show through (shadows, overlays). Draw each border once. Shadows translucent. Dark mode: use step 1-2 of a neutral as the app background via an alias token that changes per mode.
- **Contrast is generated, not guessed** (Linear): few inputs (base, accent, contrast) produce the theme; perceptual (LCH/OKLCH) lightness so equal steps look equal across hues; light mode text and icons made darker, dark mode lighter. Keep the chrome colour restrained ("more neutral, timeless").
- **Alignment and noise** (Linear): align labels, icons and buttons on both axes in sidebar/tabs/headers; reduce visual noise; raise hierarchy and density; test hierarchy on each view type (list, board, detail, fullscreen).
- **Typography** (Linear): a display cut for headings, a text cut for the rest; we use Geist + Geist Mono.
- **Laws of UX:** Hick, Fitts, Miller, Jakob, Doherty (< 400 ms), proximity, similarity, Von Restorff, aesthetic-usability, peak-end, Tesler, Zeigarnik. Applied in `SKILL.md`.

## What this means for the AI Dashboard
Today's UI is "restrained v3": correct, but flat. Premium = the same calm palette plus stronger hierarchy (one answer per card, bigger key state), richer state design (living dot, segment bars, skeletons, empty states, toasts), real settings layout (sub-nav + title/description/control rows), a proper table/list pattern for Projects, Cmd+K, and a chosen accent. See `design-system.md`.
