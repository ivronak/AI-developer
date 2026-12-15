---
name: modern-ui-ux
description: Modern, premium UI/UX rules for web dashboards and websites, learned from Instagram design videos and carousels. Use when designing, redesigning or reviewing the look of any screen: layout, spacing, type hierarchy, colour theme, dark mode, cards, tables, forms, empty states, skeletons, toasts, motion. It extends (does not replace) the aidash-design skill and adds the colour and motion rules, worked accent palettes (Graphite, Indigo, Azure) and a Do/Don't list.
---

# modern-ui-ux

Companion to `aidash-design` (tokens, recipes, page patterns). This skill adds what the design videos taught: how hierarchy, colour proportion, dark themes, type contrast, spacing and motion make an interface look premium. Everything here is written in our own words; the creators are listed in `sources.md`.

## Files
| File | Use it for |
|---|---|
| `rules.md` | The core rules in priority order + the Do / Don't list with examples |
| `layout-and-type.md` | Spacing, grid, density, type scale, alignment, hierarchy recipes |
| `colors-and-themes.md` | 60-30-10, picking an accent, neutrals, dark mode, 3 worked themes with hex, contrast |
| `components.md` | Cards, tables, forms, empty states, skeletons, toasts, micro-interactions and the motion rulebook |
| `sources.md` | Which creators / posts each idea came from, and what was NOT learned from them |

## The 8 ideas that matter most
1. **Hierarchy = 1 big, 1 or 2 medium, the rest small.** Size and colour intensity tell the eye where to start. If two things shout, nothing is read.
2. **60-30-10 colour.** About 60 % calm background, 30 % supporting surface/content colour, 10 % accent kept for the few things that matter (primary button, key number, active state).
3. **Do not use pure black or pure white in dark themes.** Use a soft dark surface and an off-white text (about 85 % white for headlines, about 65 % for body). Dark accents are a bit darker or deeper than their light-mode twins.
4. **Weight and colour make hierarchy, not only size.** A bold dark title over a lighter grey subtitle beats a big title over an equally dark subtitle.
5. **Give it room to breathe.** More padding and margin around a block makes it look expensive. Tight padding looks cheap even with good colours.
6. **Align by eye, not only by the ruler.** Round and pointed shapes look smaller than square ones of the same height, so nudge them (optical alignment).
7. **Motion is short, purposeful and rare for frequent actions.** Under 300 ms, ease-out, starts where the user clicked, can be interrupted, and the more often an action happens the less it animates.
8. **Respond fast, then explain.** Feedback inside 400 ms; show a skeleton or optimistic state instead of a blank wait.

## How to use it
1. Open `aidash-design/SKILL.md` first (tokens, workflow). Then use the matching file here for the detail you need.
2. The theme is not chosen yet. Colour rules are theme-neutral; `colors-and-themes.md` has worked examples for A Graphite, B Indigo and C Azure. Apply the chosen one through tokens only.
3. Run the Do / Don't list in `rules.md` as the last review pass over any finished screen.

## Hard guardrails (inherited from the dashboard owner)
- Neutral greys plus ONE accent. Green, amber, red and blue are only for status meaning. The accent must never be a status colour.
- UI text is English, sentence case. No emoji, no decorative gradients, glows or glass blur in the dashboard.
- Light and dark are equal citizens; only tokens in components, no raw hex.
- WCAG 2.2 AA: 4.5:1 text, 3:1 large text and UI parts, visible focus ring, `prefers-reduced-motion`.
