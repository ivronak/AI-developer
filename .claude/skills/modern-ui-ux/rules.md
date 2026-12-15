# Rules (priority order) and Do / Don't

## A. Priority order when rules collide
1. Usability and accessibility (can it be read, found, operated?)
2. Hierarchy (what is the first, second, third thing the eye should see?)
3. Consistency (same thing = same look everywhere)
4. Calm (remove anything that does not carry meaning)
5. Delight (motion and polish), only after 1 to 4 are right

## B. Core rules

**R1. One focal point per view.** Decide the single most important thing (a status, a number, a primary action) and make it the biggest or highest-contrast item. Dashboard use: a project page leads with "Is live OK?" as the largest text, not with a row of five equal stat boxes.

**R2. 1 big, 1 to 2 medium, rest small.** Three size steps are enough to build a clear hierarchy inside a card. Dashboard use: card = small caps label, big answer (22 to 28 px), small evidence (12.5 to 13.5 px).

**R3. Use weight and colour intensity together with size.** Primary text full contrast, secondary text one step lighter, tertiary lighter again but still 4.5:1. Dashboard use: project name 600 weight in `--fg`, the repo path in `--muted` mono.

**R4. Colour proportion 60-30-10.** Background about 60 %, supporting surfaces and content about 30 %, accent about 10 %. If the accent shows up on more than about a tenth of a screen it stops guiding the eye. Dashboard use: one filled accent button per view, accent on the active tab underline and focus ring, nothing else.

**R5. Neutral first, colour is a signal.** The base of the UI is grey. Accent = "you can act here / this is selected". Status colours = "state of the system". Never let these two jobs share a colour.

**R6. Soft dark, not black.** Dark theme surfaces sit slightly above black and text slightly below white; separate layers with lighter surface steps, hairlines and (optionally) very faint shadows. Accent in dark mode is deeper or less glaring than in light mode, never neon.

**R7. Space is a feature.** Use a 4 px base and a short list of steps (4, 8, 12, 16, 20, 24, 32, 40, 48). Group by proximity: space inside a group is clearly smaller than space between groups (about 1:2 or more).

**R8. Alignment is checked twice.** Once by edges and grid, once by eye. Icons next to text, circles next to squares and play-triangle shapes usually need a 1 to 2 px optical nudge.

**R9. Type is a system, not a choice per screen.** One UI font and one mono font, 6 sizes, 3 weights. Size contrast between heading, sub-heading and body should be obvious (not 14 vs 13 px).

**R10. Actions look like actions.** Primary: solid accent or ink. Secondary: outline. Tertiary: text/ghost. A call to action never relies on a thin outline on a busy background.

**R11. Motion explains, it does not decorate.** Every animation answers "what just changed and where did it come from?" Under 300 ms, ease-out for entering, ease-in for leaving, interruptible, off under `prefers-reduced-motion`. Frequent actions get almost none (see `components.md` motion table).

**R12. Fast feels premium.** Reply inside 400 ms. Slower: skeleton shaped like the final content, then the real content without a layout jump.

**R13. Fewer choices on screen.** Show 3 to 7 options; hide the rest behind "More", tabs, filters or a palette (Hick, Choice overload). Offer sensible defaults.

**R14. Let the next thing peek.** In carousels, horizontal lists and steppers, show a sliver of the next item so people know there is more (Closure). In tables, a sticky header and a visible scroll shadow do the same job.

**R15. Focus by dimming the rest.** Dialogs, command palettes and inline edits dim or lower the contrast of what is behind (Figure-ground), instead of adding louder borders.

**R16. Important things must not look like ads.** Banners, coloured strips and big illustrated blocks get ignored (banner blindness). Put critical alerts inline, in plain card styling, close to the thing they are about.

**R17. Show the connection in multi-step flows.** Steps (deploy, backup, setup) are joined by a line or numbered, with the current step marked (Connectedness, Zeigarnik).

**R18. Prefill what you already know.** Remember the project, repo, last used option; ask only for what is missing (Parkinson's law: the form grows to fill the time you give it, so shrink it).

## C. Do / Don't (each with a short example)

| # | Do | Don't |
|---|---|---|
| 1 | **Make one thing biggest.** Example: "Live is up, last check 2 min ago" at 24 px, details at 13 px. | Give 6 stats the same 20 px bold. The eye has no start point. |
| 2 | **Lighten secondary text, keep it readable.** Example: subtitle `#52525b` on white (7.7:1). | Pale grey `#b4b4bb` "for elegance" (2.1:1, unreadable). |
| 3 | **Use the accent sparingly (~10 %).** Example: one solid Indigo "Deploy" button, Indigo active tab underline. | Colour every icon, chip and heading with the accent. |
| 4 | **Soft dark surfaces.** Example: page `#0f1115`, card `#1d2127`, secondary card `#252930`. | Pure `#000` page with pure `#fff` text (glare, halo effect). |
| 5 | **Dark text colours off-white.** Example: title `#d1d7e0`, body `#aaaeb6`. | White `#fff` body text on dark. |
| 6 | **Deeper accent in dark mode.** Example: Indigo `#6161d9` button with white label. | Same bright pastel accent as light mode, which vibrates on dark. |
| 7 | **Add padding.** Example: card padding 24, gap 16 to 24. | Squeeze content to 8 px padding to "fit more". |
| 8 | **Group by proximity.** Example: label 4 px above its field, 20 px between fields. | Equal gaps everywhere so groups are invisible. |
| 9 | **Optical alignment.** Example: make a round avatar 1 to 2 px larger than a square one beside it. | Trust the bounding box; the circle looks smaller and misaligned. |
| 10 | **Clear type contrast.** Example: title 20/600, body 14/400, caption 12.5/400. | Title 15, body 14, caption 13: all look the same. |
| 11 | **Primary action pops, secondary recedes.** Example: solid "Save", outlined "Cancel". | Two equally filled buttons side by side. |
| 12 | **Consistent scale.** Example: every button 36 px high, 8 px radius. | A 34 px button here, 38 px there, different radii. |
| 13 | **Skeleton the shape.** Example: table skeleton with 5 rows of the real row height. | Centered spinner that makes the page jump when data arrives. |
| 14 | **Animate fast and from the source.** Example: menu scales from the button, 160 ms ease-out. | 600 ms fade-in from the screen centre. |
| 15 | **Stagger lists lightly.** Example: 6 rows appear with 20 ms offsets, total under 200 ms, first load only. | All rows pop in at once, or each delays 150 ms so a list takes a second. |
| 16 | **Keep frequent actions instant.** Example: toggling a filter chip changes state with no animation. | Bounce, shake or confetti on something used 50 times a day. |
| 17 | **Let people cancel.** Example: a closing drawer reverses if the user clicks again mid-way. | Lock the UI until the animation ends. |
| 18 | **Few options up front.** Example: 3 primary filters, "More filters" for the rest. | A 14-control toolbar. |
| 19 | **Show a peek of what is next.** Example: horizontal card strip with the next card 32 % visible. | Cut cards exactly at the container edge so scroll is invisible. |
| 20 | **Dim the background of a focus layer.** Example: dialog backdrop at 40 to 50 % ink. | Leave the page at full contrast behind a dialog. |
| 21 | **Inline alerts.** Example: red text row inside the failing backup card. | A full-width coloured banner at the top that people learn to skip. |
| 22 | **Status = icon + word + colour.** Example: green dot + "Healthy". | Colour only (fails for colour-blind users). |
| 23 | **Reuse the status palette for meaning only.** Example: Indigo accent, green for "Live". | Green accent theme, then "Live" in green as well: ambiguous. |
| 24 | **Real data in empty states.** Example: "No backups yet. Run the first one." + primary button. | "Nothing here!" with a big cartoon. |
| 25 | **Contrast the call to action with its background.** Example: accent solid button on a calm card. | Thin outline button on a photo or gradient. |

## D. Quick screen review (2 minutes)
1. Squint test: blur the screenshot; can you still find the focal point and the primary action?
2. Count colours: grey + 1 accent + only meaningful status colours?
3. Count font sizes in a card (max 3) and weights (max 3 overall).
4. Is padding at least 20 inside cards and are groups separated more than their items?
5. Light and dark side by side: contrast 4.5:1 on all text? No pure black/white?
6. Hover the controls, tab through them: focus ring visible, nothing animates over 300 ms?
7. Throw bad data at it: empty, error, long name, 2000 rows.
