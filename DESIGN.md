# EtherCS design system

A buyer comparing two listings for the same skin should be able to scan straight across the row for wear, float and price. Keep those fields in the same place on every card. Give the artwork the most space and save solid gold for the main action.

Shared styles live in `ethercs/static/styles.css`. Keep reusable markup in `ethercs/templates/_macros.html`.

## Black and gold

Use pure black behind the page and charcoal for the cards. Leave prices white so a grid of twenty listings still has a single clear action. On the order page, use gold for the lock icon beside **Funds held in escrow** only once the hold is confirmed.

| CSS token | Hex | Use |
| --- | --- | --- |
| `--bg` | `#000000` | Page |
| `--surface` | `#111111` | Navigation, cards and panels |
| `--raised` | `#1C1C1C` | Image wells, inputs and hover states |
| `--line` | `#303030` | Dividers and card edges |
| `--control-line` | `#707070` | Input outlines |
| `--text` | `#F5F5F5` | Names, prices and body text |
| `--muted` | `#ABABAB` | Wear, float, seed and supporting text |
| `--accent` | `#FFCC33` | Primary action, focus ring and confirmed escrow |
| `--accent-hover` | `#FFDA66` | Primary action on hover |
| `--accent-ink` | `#171100` | Text and icons on gold |
| `--warn` | `#FFAA70` | Pending steps and deadlines |
| `--bad` | `#FF8078` | Errors, refunds and destructive actions |

The catalogue supplies the rarity color. Use it on a 3px strip along the left edge of the image well. Keep the rest of the card neutral, including its hover border.

## Market grid

Start with search and filters, then go straight into the listings. Cap the content width at 1200px with 16px outer gutters. Use two columns on phones and up to five on desktop. At 360px, a 12px gap leaves 158px for each card.

`item_card()` renders a single link to the listing. Use a square image well with `object-fit: contain` so long rifles and short knives both fit. Reserve two lines for the item name and align prices along the bottom of each row.

| Example listing | Treatment |
| --- | --- |
| AK-47 \| Redline | White, medium weight, up to two lines |
| Field-Tested | Muted, 13px |
| 0.182431 | Monospace, 13px, on its own line when space is tight |
| $42.50 | White, bold monospace, 17px |

On the listing page, show the full name, float and pattern seed. Draw the five bands in `float_bar()` at the wear boundaries of 0.07, 0.15, 0.38 and 0.45. Position the marker using the unrounded float. Keep the wear label and numeric value visible beside the bar.

Put filters and sorting in the URL. When a buyer opens a listing and goes back, restore the results, scroll position and keyboard focus to the card they opened.

## Loading listings

Render the navigation, search field and filters immediately. If Jinja already has the listings, render the real names and prices on the first response. Only the images need placeholders.

For an empty grid waiting on data, use an `item_card_skeleton()` macro that shares the real card’s grid, padding and line heights. Fill the first screen with these cards. Each one has a square charcoal block, two short title bars, a thinner line for wear and a price block at the bottom. Leave out the rarity strip until the item is known.

| While the buyer… | What stays on screen |
| --- | --- |
| Opens the market | Each card fills in as its data arrives. An image can finish later without moving the price. |
| Changes a filter | Keep the current results visible and show “Updating listings…” beside the count. Only the latest request can replace the grid. |
| Loads another page | Append placeholders below the last row. Keep the existing cards in place. |
| Loses connection | Keep loaded items. Replace unresolved placeholders with “Couldn’t load listings” and a **Retry** button. |

Load images in the first visible row eagerly and lazy-load those below the fold. Reserve the square before requesting the image. Remove its `.skeleton` after decoding. If the image fails, show **Image unavailable** in the same space and keep the listing link usable.

Use a subtle charcoal shimmer on placeholders. With `prefers-reduced-motion: reduce`, use static blocks and text for progress. Hide skeletons from assistive technology with `aria-hidden="true"`. Set `aria-busy` on the results region and announce the final count once in a separate status region.

## Orders and feedback

Use a `.panel` for the item, total and next action. Give the primary button a specific label such as **Buy for $42.50**. While submitting, keep the button width fixed, show **Processing…** with a spinner, set `aria-busy` and prevent duplicate submissions.

If the request times out after payment starts, show **Checking payment status…** and fetch the order state before offering another purchase attempt.

- **Order history** uses an ordered `.timeline`. Mark completed steps with a check, the current step with `aria-current="step"`, and upcoming steps with muted text. Put any problem and its next action beside the affected step.
- **Status** uses `.badge` with a written label. Use `.badge-warn` for “Awaiting trade”, `.badge-good` for “Funds held in escrow” and `.badge-bad` for “Refunded”.
- **Empty results** use `empty_state()` with “No listings match these filters” and **Clear filters**. Show it only after a successful search.
- **Errors** stay visible in `.notice-bad` or `error.html` until resolved. Reserve toasts for brief confirmations such as “Float copied”.

## Shared styles

Use `system-ui` for text. Set prices, floats and seeds in `ui-monospace, monospace` with tabular figures.

| Style | Size | Weight |
| --- | ---: | ---: |
| Page title | 26px | 700 |
| Section heading | 18px | 650 |
| Body | 15px | 400 |
| Labels and supporting text | 13px | 500 |
| Card price | 17px | 700 |

Use 4, 8, 12, 16, 24, 32 and 48px for spacing. Cards and panels have a 10px radius. Controls use 7px.

All `.btn` controls are at least 40px tall. Use one `.btn-primary` per view, `.btn-quiet` for secondary actions and `.btn-danger` for destructive actions. Give every control a text label and a visible keyboard focus ring with a 2px gold outline and 3px offset.

Below 820px, collapse navigation behind **Menu** and filters under **Filters** with the active count. Stack wide tables into labeled rows. Check at 360px with a long item name and a four-digit price. The page should fit without horizontal scrolling.

Limit motion to loading indicators. Delay the navigation progress bar by 200ms so quick page changes don’t flash it. Respect reduced motion for the bar and button spinners as well as the grid.
