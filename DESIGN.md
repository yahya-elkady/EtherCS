# EtherCS design system

Dark, quiet surfaces so item images carry the page. One accent, used for the thing to press and for "your money is safe". Built with plain CSS in `ethercs/static/styles.css` and Jinja macros in `ethercs/templates/_macros.html`.

## Colors

| Token | Value | Use |
|---|---|---|
| `--bg` | `#0d0f12` | Page |
| `--surface` | `#15181d` | Cards, nav, panels |
| `--raised` | `#1d2128` | Inputs, hover, image wells |
| `--line` | `#2b313a` | Borders |
| `--text` | `#eceef1` | Body |
| `--muted` | `#9ba3ae` | Secondary text (6.9:1 on `--bg`) |
| `--accent` | `#57d9a3` | Primary action, money held, focus ring |
| `--accent-ink` | `#06231a` | Text on accent |
| `--warn` | `#f2c14e` | Waiting, deadlines |
| `--bad` | `#ff7d72` | Errors, refunds, destructive actions |

Rarity color comes from the catalogue and appears only as a 3px edge on an item's image.

## Type

System sans (`system-ui`). Numbers that are compared (price, float, seed) use `ui-monospace` with tabular figures.

| Role | Size / weight |
|---|---|
| Page title | 26px / 700 |
| Section title | 18px / 650 |
| Body | 15px / 400 |
| Small, labels | 13px / 500 |
| Price on a card | 17px / 700 mono |

## Spacing and shape

Steps of 4: 4, 8, 12, 16, 24, 32, 48. Radius 10px for cards, 7px for controls. Page width 1200px with 16px gutters.

## Components

| Component | Class / macro | Notes |
|---|---|---|
| Button | `.btn`, `.btn-primary`, `.btn-danger`, `.btn-quiet` | At least 40px tall. One primary per view |
| Item card | `item_card()` | Image on a square well, name, wear and float, price |
| Float bar | `float_bar()` | Five wear bands with a marker |
| Card grid | `.grid` | 2 columns on phones, up to 5 |
| Panel | `.panel` | Grouped content |
| Badge | `.badge`, `.badge-warn`, `.badge-bad`, `.badge-good` | Status |
| Timeline | `.timeline` | Order steps: done, current, to do, problem |
| Empty state | `empty_state()` | Says what is empty and gives the next step |
| Error state | `error.html`, `.notice-bad`, toast | Says what failed and what to do |
| Loading state | top bar on navigation, `aria-busy` spinner on buttons, `.skeleton` while images load | |

## Layout rules

- Phone first. The nav folds behind a Menu button under 820px; filters fold into a disclosure.
- Nothing scrolls sideways at 360px. Wide tables become stacked rows.
- Every control is reachable by keyboard, has a visible focus ring and a text label.
- Motion is limited to the loading indicators and stops with `prefers-reduced-motion`.
