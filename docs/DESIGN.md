# SanoX design system

One system for the patient app (mobile, Arabic Darija, RTL) and the doctor portal (desktop, French, LTR).
The brand is the SanoX logo and its indigo; everything else stays quiet so the content leads.

## Audit (before)

| Problem | Where |
|---|---|
| No hierarchy: titles, intros and lists had near-equal weight; 14 different text sizes | everywhere |
| Brand used as heavy blocks: full-pill buttons, gradients, lavender glow | buttons, home card, background |
| Default-looking controls: browser radios and checkboxes, 1px grey boxes | profile questions, sign-up |
| Floating decoration (swan) and large dead space between content and actions | landing, intros |
| Emergency line styled like an error toast | every patient screen |
| Text-only links as controls ("نخرج"); Profil as a navigation tab | headers |
| Three radii (10, 12, 14, 18, 24px) used at random | cards, bubbles, sheets |
| Two Arabic families (Sans + Naskh) and a third face on the doctor side | layouts |

## Principles

1. **Content first.** One question, one decision per screen. The indigo marks the one action that moves forward.
2. **Quiet surfaces.** Warm neutral canvas, white surfaces, 1px lines, shadows only to lift what can be touched.
3. **Arabic is set, not translated.** Arabic sizes and line heights are tuned for Arabic (taller line height), French terms
   sit in the same family as quiet captions, Arabizi and numbers are isolated with `<bdi>`.
4. **States are designed.** Every control has rest, hover, pressed, focus, selected, disabled and loading.

## Typography

Family: **IBM Plex Sans Arabic** (Arabic + Latin in one family). Weights: 400, 500, 600. No second display face.

| Token | Patient (mobile) | Doctor (desktop) | Use |
|---|---|---|---|
| `display` | 24 / 1.4 / 600 | 26 / 1.25 / 600 | first screen title only |
| `title` | 20 / 1.45 / 600 | 20 / 1.3 / 600 | screen title, question |
| `heading` | 16 / 1.5 / 600 | 15.5 / 1.4 / 600 | section titles, card titles |
| `body` | 15 / 1.75 / 400 | 14.5 / 1.55 / 400 | reading text |
| `label` | 14 / 1.5 / 500 | 13.5 / 1.4 / 500 | buttons, fields, tags |
| `caption` | 12.5 / 1.6 / 400 | 12.5 / 1.45 / 400 | hints, French terms, meta |
| `overline` | 12 / 1.4 / 500 | 11.5 / 1.3 / 600 uppercase | section markers, step counter |

Colors for text: `ink` (titles, body), `ink-2` (supporting), `ink-3` (meta, placeholders; never for essential text).

## Color

Brand: `primary #332867` (indigo) for the forward action, selection, focus and progress. Nothing else is indigo.

| Token | Value | Use |
|---|---|---|
| `canvas` | #F7F6F3 | page background (warm, not clinical white) |
| `surface` | #FFFFFF | cards, fields, options |
| `line` | #E8E5EE | borders, dividers |
| `line-strong` | #D3CFDE | hover borders, control outlines |
| `ink` / `ink-2` / `ink-3` | #1B1830 / #5C5876 / #8A86A0 | text |
| `primary-soft` | #F0EDF9 | selected backgrounds, avatars |
| `primary-line` | #C9C1E8 | selected borders |
| `danger` / `danger-soft` | #B4232C / #FBF1F1 | emergency, errors |
| `warning` / `warning-soft` | #8A5A0B / #FBF4E6 | incomplete, missing answers |
| `success` / `success-soft` | #2F6F4E / #EDF6F1 | completed, validated |

## Shape, space, elevation

- Radius: **8** small (chips, tags), **12** controls (buttons, fields, options), **16** cards and sheets.
  Full round only for avatars, icon buttons and status dots.
- Spacing: 4-point scale (4, 8, 12, 16, 20, 24, 32, 40). Screen gutter 20px on phones, 32px on desktop.
- Elevation: `e1` rests on canvas (`0 1px 2px rgba(27,24,48,.05)`); `e2` floats (sheets, menus, sticky bars).

## Components

- **Button**: 48px patient / 40px doctor, radius 12, label 14-15/500. Primary flat indigo with a 1px inner highlight;
  secondary white with `line`; ghost text-only. Disabled: `line` fill and `ink-3` text, no shadow. Loading: inline spinner.
- **Option card**: radius 12, 14px padding, white, indicator on the end side. Selected: `primary-line` border,
  `primary-soft` fill, filled indicator. A French medical term sits under the Darija label as a caption.
- **Field**: 48px, radius 12, label above, hint below, error replaces hint in `danger`.
- **Progress**: 3px track, indigo fill, with an overline "section · 2 / 4" above the title.
- **Card**: radius 16, white, `line` border, `e1`. Lists inside cards use dividers, not separate boxes.
- **Icon button**: 40px circle, `line` border, accessible name, tooltip on desktop.
- **Status**: dot + label, colored by meaning; never color alone.
- **Emergency line**: a quiet line with a phone icon; only "14" is red and tappable.

## Motion

150-200ms, ease-out `cubic-bezier(.22,.61,.36,1)`; press feedback is a 1-2% scale. `prefers-reduced-motion` turns it off.
