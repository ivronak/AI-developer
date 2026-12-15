# Layout, spacing and type

## 1. What makes an interface look premium (the short list)
1. Obvious hierarchy: one focal point, clear second and third level.
2. Generous but consistent spacing; more air around important blocks.
3. A tiny palette: grey base, one accent, meaningful status colours.
4. Few type sizes with real contrast between them, and good weight/colour contrast for secondary text.
5. Precise alignment (grid plus optical alignment) and equal radii and heights for the same kind of control.
6. Restraint: hairline borders, almost no shadow, no decorative gradients or glow.
7. Quiet, fast motion and complete states (loading, empty, error).

## 2. Hierarchy recipes
**The 1-2-3 rule.** Level 1 (one item): biggest, boldest, highest contrast. Level 2 (one or two items): medium size, normal contrast. Level 3 (everything else): small, lighter. Build every card and header with this.

**Tools for hierarchy, in order of strength:** size, weight, contrast (colour intensity), space around it, position (top-left first), then colour. Combine at least two; size alone is weak.

**Typography hierarchy rules** (from a bad vs good typography series):
- Do not rely on font size alone. Combine size, weight and colour: bold dark title, regular lighter subtitle, small muted meta.
- Secondary information is smaller and lighter but still readable (contrast target 4.5:1).
- Make the call-to-action stand out with a contrasting solid colour; do not leave it as a tiny outline.
- On a dark or photo background, lighten the secondary text and lift its contrast so it does not sink.
- Keep sizes on one scale. Example from the series, scaled to a mobile card: heading about 24 and body about 16, not heading 26 with 11 px sub-text and 18 px buttons that fight each other.
- Check one more thing: the headline and the CTA should never have the same weight and colour as the rest of the text.

## 3. Spacing and breathing room
- Base unit 4 px. Steps: 4, 8, 12, 16, 20, 24, 32, 40, 48, 64.
- Padding inside cards 20 to 24 (18 on dense lists). Between cards 16 to 24. Between page sections 32 to 40. Page edge 24 (16 on phones).
- Proximity ratio: space between groups at least twice the space inside groups (label to field 4 to 6, field to field 16 to 20, section to section 32 or more).
- "Give it room to breathe": when something looks cheap or crowded, increase margin and padding first (not font size). A subject (card, chart, image) inside more empty space reads as higher quality.
- Do not fill space just because it exists; empty space around the primary action is part of making it primary.

## 4. Grid and layout
- Shell: left sidebar 240 (collapsible to 64), main content in one panel with 24 padding, optional right rail 320.
- Content max width: reading text 70ch; forms 480 to 640; tables and dashboards fluid up to about 1400.
- 12-column grid with 16 or 24 gaps for dashboards; common splits 8/4 and 4/4/4. KPI strip: 3 to 4 equal cells.
- Use container queries for components so they behave next to the docked terminal as well as on a wide screen (check about 390, 900, 1440).
- Left to right, top to bottom reading order: identity and primary action on top, status next, details below, rare actions last.

## 5. Density
- Overviews: airy (card padding 24, row 48+). Lists and logs: dense (row 36 to 44, 13 px text). Offer a density toggle only if users ask for it.
- Do not mix densities inside one card.
- Data tables: right-align numbers with tabular figures, left-align text, hairlines instead of zebra stripes, sticky header.

## 6. Type scale (dashboard)
| Role | Size / line-height | Weight | Notes |
|---|---|---|---|
| Micro label | 11.5 / 16 | 600 | caps, +0.07em, muted |
| Meta | 12.5 / 18 | 400 | muted |
| Secondary body | 13.5 / 20 | 400 | |
| Base body | 14 / 22 | 400 | |
| Lead | 16 / 24 | 400 to 500 | |
| Card title / key state | 20 / 28 | 600 | -0.015em tracking |
| Page title / key number | 24 to 28 / 32 | 600 | tabular figures |
| Hero (landing only) | 36+ | 600 | |

Fonts: Geist for UI, Geist Mono for hashes, paths, URLs and code. Max 3 weights (400, 500, 600). Sentence case. Line length 60 to 75 characters for prose. Never centre paragraphs longer than 2 lines.

## 7. Optical alignment (details that separate good from great)
- Technical alignment means shapes sit on the same line; optical alignment means they look like they do. Round or pointed shapes (circles, "O", play icons, avatars) look smaller than flat ones of the same size, so make them 1 to 4 % larger or shift them to compensate. Typefaces do this themselves: the letter "O" is drawn slightly taller than flat letters.
- Icons beside text: centre on the x-height of the text, not the line box; stroke width equal to the text weight.
- Multi-line buttons, badges and dots: nudge by 0.5 to 1 px if the text looks low or high; pill labels often need 1 px extra on top to look centred.
- Chevrons and play icons look off-centre when mathematically centred; shift them toward their visual centre of mass.

## 8. Responsive and states checklist
- Phone (390): single column, bottom navigation or top bar, tables become stacked cards, tap targets 44.
- Docked (about 900): two columns collapse to one where cards would be narrower than 320.
- Wide (1440+): do not stretch text; cap prose and forms, let tables and charts use the width.
- Every view has loading, empty, error, partial and no-permission states.
