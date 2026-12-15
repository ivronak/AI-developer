# Components and motion

Complements the recipes in `aidash-design/design-system.md`. This file adds the rules learned from the videos and the motion rulebook.

## 1. Components

### Cards
- One card = one question. Label (small caps), answer (largest text), evidence (small), actions at the bottom.
- Surface = border + background step. Shadow only on floating layers. Hover on a clickable card: border darkens one step, no movement, 120 ms.
- Nested card (a card inside a card) uses the next surface step, not another border colour. Never nest more than two levels.
- A card that peeks: in horizontal strips, show about a third of the next card so scrolling is discoverable.

### Tables and lists
- Header row 11.5 caps on a subtle fill, rows 44 to 48, hairlines only, row hover = subtle fill.
- Status as pill (dot + word), numbers right-aligned and tabular, relative times with exact time in `title`, hash in mono with copy.
- Sorting and filters above the table; 3 primary filters visible, "More filters" for the rest (fewer choices up front).
- Selected row: accent-soft background plus a 2 px accent marker on the left; do not fill the whole row with a strong accent.
- On phones each row becomes a stacked card; keep the status and one primary datum visible.
- Long tables: sticky header and a faint bottom shadow when more rows are below (the "peek" for lists).

### Forms
- One column, label above the field, helper below, error replaces helper in red with an icon.
- Show only the fields needed now; prefill everything known; group the rest in "Advanced". A shorter form gets completed faster.
- Validate on blur, not on every key press. Keep the primary button enabled and explain errors on submit, instead of a disabled button with no reason.
- Long forms: sticky save bar. Destructive actions: confirm dialog naming the exact thing.
- Inputs 36 px high (40 on touch), 6 to 8 px radius, 1 px border that darkens on hover and gets the focus ring on focus.

### Buttons
- Primary: solid accent (one per view). Secondary: surface with 1 px border. Tertiary/ghost: text only. Danger: red text, soft red on hover; solid red only in the confirm dialog.
- The call to action always contrasts with what is behind it. A filled accent button on a calm surface works; a thin outline on a busy area does not.
- Loading: keep the label, swap the icon for a spinner, keep the width fixed.

### Empty states
- Three parts: what this place is (1 line), why it is empty or how to fill it (1 line), one primary action. Example: "No backups yet" / "Backups protect the live site and database." / [Run first backup].
- Keep the table or card frame visible so the layout does not change when data arrives. Small, calm line icon at most; no mascots.
- Different empty reasons need different copy: first-use, filtered-to-zero ("Clear filters"), no permission, error.

### Skeletons and loading
- Show a skeleton only after about 400 ms; below that show nothing and then content (avoids flicker).
- Skeleton has the real height and rough shape of the content (lines, avatar circle, pill), a soft opacity pulse (not a shimmering gradient wall), and swaps to content without a jump.
- For actions: optimistic update where reversible (toggle, rename), a progress line or step list where long (deploy, backup), and a final success state that stays visible a moment (peak-end).

### Toasts
- Bottom-right, one at a time or a short stack, 4 s auto-dismiss (6 to 8 s if it has an action), icon + one sentence, "Undo" when the action can be reversed.
- Errors are not toasts when they need action: show them inline in the place that failed, and keep them until fixed.
- Respect `aria-live="polite"`; pause the timer on hover or focus.

### Dialogs, popovers, command palette
- Dim what is behind (about 40 to 50 % ink); the layer above gets the elevated surface; Esc closes; focus trapped and returned.
- Command palette (Cmd/Ctrl+K): search + actions, first result pre-selected, arrow keys, recent items on top. It removes the need for a crowded toolbar.

### Charts and numbers
- One accent for the series that matters, grey for the rest, status colours only for thresholds.
- Label values directly where possible; tabular figures; axis text 12 px muted; legend only if more than one series.

## 2. Micro-interactions that feel premium (and cheap to build)
| Moment | What to do | Time |
|---|---|---|
| Hover on row or card | subtle fill or border step | 120 ms |
| Press on button | 1 px darker, optionally scale 0.98 | 80 to 120 ms |
| Focus | 2 px ring with 2 px offset, appears instantly | 0 to 80 ms |
| Toggle / checkbox | knob slides, colour crossfade | 160 ms |
| Dropdown / menu / popover | opacity 0 to 1, scale 0.96 to 1 from the trigger | 160 ms ease-out |
| Dialog | opacity + 8 px rise from slightly below, backdrop fade | 240 to 280 ms |
| Toast | slides in 12 px from its edge | 240 ms in, 160 ms out |
| Accordion / expand | height + opacity, content fades a beat later | 200 ms |
| Save succeeded | button label changes to a check + "Saved" for about 1.5 s | 200 ms |
| New live status | dot pulses (ok only) every 2.6 s, off for reduced motion | slow loop |
| Copy | icon swaps to a check for about 1.2 s | 150 ms |

## 3. Motion rulebook: 19 principles and how they apply to a dashboard
Collected from the animation-principles reel and the UX-law posts, restated for an ops dashboard. Defaults: duration under 300 ms; ease-out for things appearing, ease-in for things leaving; animate `opacity` and `transform` only; everything off under `prefers-reduced-motion`.

| Principle | Meaning | Dashboard application |
|---|---|---|
| Timing | keep UI animation short | Under 300 ms everywhere; hover 120 ms, menus 160 ms, dialogs 240 to 280 ms |
| Slow in, slow out | motion eases at both ends, not linear | `cubic-bezier(.2,.8,.2,1)` ease-out on entry; ease-in on exit; never `linear` for movement |
| Origin awareness | things grow from where they were triggered | Dropdown, popover and dialog `transform-origin` = the button that opened them; a toast comes from its corner |
| Staggering | items enter one after another, not all at once | List or card grid first load only: 20 to 30 ms offset per item, whole sequence under 250 ms; never on refresh or filter change |
| Exaggeration | emphasise the key moment | Reserve for one moment such as "Deploy succeeded" (check mark draws, button flashes soft green); nowhere else |
| Anticipation | a small wind-up before the main action | Destructive or long actions: button text changes to "Hold to confirm" or shows a 120 ms press-in before the dialog; not for routine clicks |
| Follow-through | details settle a beat after the main motion | A panel stops and its inner content fades in 40 ms later; keep it to one secondary element |
| Secondary action | a small flourish backing up the main one | Copy icon turns into a check while the toast says "Copied"; the flourish never competes with the main result |
| Squash and stretch | things deform slightly on impact | Skip on dashboards (looks playful, hurts the calm tone); at most a 0.98 press scale on buttons |
| Rubber banding | overscroll stretches and springs back | Only inherit native overscroll on touch lists and drawers; do not build it for desktop tables |
| Arcs | natural motion curves, not straight lines | Rarely needed; only for an element flying to a target (e.g. item to a cart/badge). Do not use for menus or panels |
| Solid drawing | give flat things depth | Layering by surface step and a faint shadow on floating layers is enough; no 3D tilt or parallax on controls |
| Interruptible motion | people can change their mind mid-animation | Drawers, menus and toasts can be reversed or dismissed while animating; use transitions (not keyframes that must finish) and never block clicks during an animation |
| Frequency of use | the more often it happens, the less it animates | Row selection, filter chips, tab switches, sorting, typing in search: instant or at most 80 ms. Rare events (first deploy, backup finished) may get a longer, richer animation |
| Doherty threshold | respond within 400 ms | Acknowledge every click inside 100 ms (pressed state), show a skeleton or progress by 400 ms, never leave a silent wait |
| Fitts's law | big, close targets are easier | Primary buttons 36 to 40 px, 44 on touch; put the main action near the pointer's path (page header right, card footer) |
| Hick's law | more choices means slower decisions | Max 3 to 7 visible choices; menus grouped; palette for the rest |
| Von Restorff effect | the one different thing is noticed | One solid accent button per view; one red item for the only critical problem |
| Peak-end rule | people remember the best moment and the end | Make the end of a flow (deploy done, backup done, setup finished) clear and satisfying; keep the middle fast and plain |

### Extra rules from the UX-law posts
- **Closure:** let the next item peek (about 32 % visible beat 0 % in the example) so people know a strip scrolls.
- **Figure-ground:** dim what is behind the focused layer; the example went from about 17:1 contrast to about 2.5:1 for the background content.
- **Banner blindness:** important messages must not look like ads; use plain, inline cards next to the thing they concern.
- **Parkinson's law:** prefill or auto-detect what you know; the example cut about 30 required keys to 7.
- **Connectedness:** draw a line or numbers between steps in a flow so users see they belong together.
- **Choice overload:** show fewer options first; the example saw 3 % of people buying with a big menu vs 30 % with fewer choices. Treat the numbers as an illustration and test locally.

## 4. Implementation notes for the Flask/Jinja dashboard
- Define motion as tokens: `--dur-fast:120ms; --dur-base:200ms; --dur-slow:280ms; --ease-out:cubic-bezier(.2,.8,.2,1); --ease-in:cubic-bezier(.4,0,1,1)`.
- A single `@media (prefers-reduced-motion: reduce)` block sets durations to 0 and removes pulses.
- Prefer CSS transitions on `opacity` and `transform`; avoid animating `height`, `top`, `left`, `box-shadow` on large areas (use `grid-template-rows` 0fr to 1fr for expand/collapse).
- Origin awareness in CSS: set `transform-origin` from the trigger's position with a small piece of JS when opening a popover.
