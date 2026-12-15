# Colours and themes

Rules in sections 1 to 5 are theme-neutral. Section 6 gives three worked themes (A Graphite, B Indigo, C Azure) so the owner can pick one. Section 7 lists saturated reference palettes seen in the videos: reference only, not for the dashboard.

## 1. 60-30-10 for a dashboard
| Share | Job | Dashboard example |
|---|---|---|
| ~60 % | Background / canvas | page frame and large empty areas (`--bg`, `--surface`) |
| ~30 % | Supporting colour for content blocks | cards, sidebar, table header fills, text colours (`--surface-2`, `--fg`, `--muted`, `--line`) |
| ~10 % | Accent: the one thing to look at | primary button, active tab underline, selected row marker, focus ring, one key link |

Check: take a screenshot, count the accent pixels. More than about a tenth of the viewport means the accent is decorating, not guiding. Status colours are a separate layer on top (tiny: a dot, a pill) and do not count toward the accent budget.

## 2. Picking an accent (steps)
1. Pick the mood: calm and technical (Graphite / ink), friendly and product-like (Indigo), classic and trustworthy (Azure).
2. The accent must not look like a status. Green, amber, red and blue mean something on this dashboard, so the accent cannot be one of them. Indigo (a violet-leaning blue) and Graphite stay clear; a pure Azure is close to "info blue" and needs the fix in section 6C.
3. Needs 3:1 against its surface as a UI part and 4.5:1 against its label text if it is a filled button (white or off-white label).
4. Make 3 steps from it: solid, hover (slightly darker in light mode, slightly lighter in dark mode), soft background tint (about 10 to 12 % mix into the surface) for selected rows.
5. Test the accent next to every status colour in one screenshot; if you hesitate about which is which, change it.

## 3. Neutrals
- Use a slightly cool grey (zinc-like). A faint tint of the accent hue in the greys (1 to 2 % chroma) makes a theme feel designed without adding a visible colour.
- Light mode needs at least 4 grey steps of surface: page frame, card, subtle fill (table header, code chip), hover fill. Borders are one step darker than the fill.
- Text has three levels: primary, secondary, tertiary. Tertiary is still 4.5:1 on its surface (use it for 12 to 12.5 px meta only).
- Prefer solid greys for borders and fills; use transparency only for shadows and overlays, otherwise overlapping borders show darker intersections.

## 4. Dark mode
Seen in the dark-theme carousel (values approximate, read off slides, adapt them):
- Primary surface about `#1D2127`, secondary surface (nested card) about `#252930`. Both are dark grey with a hint of blue, not black.
- Headline text about `#D1D7E0`, body text about `#AAAEB6`. Neither is pure white.
- Shadows can still be used in dark mode, but subtle: a faint darker shade below and a very light top edge give a layered look.
- Accent in dark mode is deeper than the light-mode accent (the example used a lighter, glowing button in light mode and a darker, calmer one in dark mode).

Rules for us:
1. Elevation = lighter surface, not a bigger shadow. Order from back to front: page (darkest) < card < nested card < popover < dialog.
2. No `#000` page and no `#fff` text. Target text contrast about 10:1 to 14:1 for primary, 6:1 to 7:1 for secondary; more than 15:1 causes glare.
3. Re-tune status colours instead of inverting: use lighter tints (`#4ade80`, `#fbbf24`, `#f87171`, `#60a5fa`) and keep their soft backgrounds at 12 to 16 % into the surface.
4. Images, logos and charts get a pass too: add a 1 px inner border to white logos, lower saturation of charts.
5. Offer System / Light / Dark. Default System. Store per user, apply before first paint to avoid a white flash.

Starter dark tokens (soft dark, works for all three accents):

| Token | Value |
|---|---|
| `--bg` | `#0f1115` |
| `--surface` | `#16191e` |
| `--surface-2` | `#1d2127` |
| `--surface-3` | `#252930` |
| `--line` | `#2c3038` |
| `--line-strong` | `#3a3f49` |
| `--fg` | `#e6e9ee` (titles; `#d1d7e0` is also fine) |
| `--muted` | `#aaaeb6` |
| `--faint` | `#8b909a` |

## 5. Contrast cheat sheet
- Body text 4.5:1, large text (18 px regular or 14 px bold and up) 3:1, icons, input borders, focus rings 3:1.
- Never put accent-coloured text on an accent-tinted background without checking; tinted backgrounds lower the ratio.
- Do not communicate with colour alone: pair status colour with an icon or a word.

## 6. Worked themes (labelled, hex values)

All three share the neutrals above and the same status colours:

| Status | Light solid | Light soft bg (mix into surface) | Dark solid |
|---|---|---|---|
| ok (green) | `#15803d` | 10 % | `#4ade80` |
| warn (amber) | `#b45309` | 10 % | `#fbbf24` |
| bad (red) | `#dc2626` | 10 % | `#f87171` |
| info (blue) | `#2563eb` | 10 % | `#60a5fa` |

Light neutrals: `--bg #f4f4f5`, `--surface #ffffff`, `--surface-2 #f6f6f7`, `--line #e4e4e7`, `--fg #18181b`, `--muted #52525b`, `--faint #6b6b73` (same as aidash-design).

### A. Graphite (ink accent): calm, technical, most "Vercel/Linear"
| Role | Light | Dark |
|---|---|---|
| `--accent` | `#18181b` | `#fafafa` |
| `--accent-fg` (label on accent) | `#fafafa` | `#18181b` |
| `--accent-hover` | `#27272a` | `#e4e4e7` |
| `--accent-soft` (selected row, active tab fill) | `#f1f1f3` | `#25252a` |
| `--focus` ring | `#18181b` 2 px + 2 px offset | `#fafafa` 2 px + 2 px offset |
| Link text | `#18181b` underlined | `#d4d4d8` underlined |

Use when: the owner wants the least colour and the most "premium neutral" feel. Strength: zero conflict with status colours. Risk: the active state is carried by weight/contrast, so keep selected-state tints and underlines very clear.

### B. Indigo (`#5b5bd6`): friendly, modern product feel
| Role | Light | Dark |
|---|---|---|
| `--accent` | `#5b5bd6` (white label 5.3:1) | `#6161d9` (deeper, white label about 5:1) |
| `--accent-fg` | `#ffffff` | `#ffffff` |
| `--accent-hover` | `#4f4fc4` | `#7373e6` |
| `--accent-soft` | `#eeeefc` | `#23233f` |
| `--focus` ring | `#5b5bd6` | `#8e8ef0` |
| Link text | `#4f4fc4` | `#a5a5f5` |

Use when: the owner wants a visible brand colour. Keep it away from the status blue: always show "info" with an icon, and never use Indigo for an info/status pill.

### C. Azure (`#0969da`): classic, trusted, developer-tool feel
| Role | Light | Dark |
|---|---|---|
| `--accent` | `#0969da` (white label about 5.2:1) | `#1f6feb` (white label about 4.6:1) |
| `--accent-fg` | `#ffffff` | `#ffffff` |
| `--accent-hover` | `#0550ae` | `#388bfd` |
| `--accent-soft` | `#ddf4ff` | `#0d2240` |
| `--focus` ring | `#0969da` | `#58a6ff` |
| Link text | `#0969da` | `#58a6ff` |

Use when: the owner wants a familiar blue. Caveat: Azure is almost the same family as the `info` status. If C is chosen, change `info` to a distinct tone (e.g. cyan `#0e7490` light / `#22d3ee` dark) or render info as neutral grey with an icon, so the accent never doubles as a status colour.

How to wire any theme: put the role tokens above into `tokens.css` under `:root[data-theme="light|dark"]`; components read only `var(--accent)`, `var(--accent-fg)`, `var(--accent-soft)`; do not write the hex in a component.

## 7. Reference only: saturated palettes seen in the videos
These six-step palettes (dark to light) are fine for marketing pages, posters and landing heroes. They are too saturated for a calm dashboard and several are status-coloured (green, red/coral, blue). Do not use them as the dashboard accent. Hex read from the slides, approximate.

| Name | Steps (dark to light) | Where it fits |
|---|---|---|
| Midnight Emerald | `#071D16` `#0E3B2E` `#174D38` `#2E7D5B` `#5EBE97` `#D6F7E8` | Finance, eco, "growth" marketing sites (collides with status green on a dashboard) |
| Sunset Coral | `#351016` `#A52E36` `#E25454` `#FF806A` `#FFB29D` `#FFE5DE` | Food, lifestyle, promos (collides with status red) |
| Arctic Ice | `#0B2A3D` `#104E6F` `#1E7EA0` `#4DB6D6` `#A9E4F7` `#E6F8FF` | Travel, water, health landing pages |
| Royal Sapphire | `#091747` `#0D2C8E` `#1746A2` `#3B82F6` `#7DB2FF` `#E6F0FF` | Fintech, enterprise marketing (collides with status blue) |
| Champagne Gold | `#2E1A05` `#5C3311` `#A66B2E` `#D1A450` `#F2D7A4` `#FFF5E1` | Luxury, hospitality (close to status amber) |

The same series also named Dusty Rose, Cyber Lime, Teal Ocean, Amethyst and Burnt Copper. Amethyst (violet) is the only one that could sit near our Indigo accent; derive our own scale rather than copying it.

Useful method taken from the palette posts: every palette is one hue in six lightness steps from near-black to near-white. Build your accent scale the same way (dark text/background step, solid step, hover step, soft tint step) and generate it in OKLCH so steps look even.

## 8. Tools mentioned for building palettes
Coolors (generate), Adobe Color (harmony rules), Color Hunt (curated sets), Huemint (AI palettes), Paletton (colour-theory combinations). Use them to explore, then re-derive tokens by role and check contrast yourself.
