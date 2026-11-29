---
name: A股 ETF 投资分析看板
description: A calm, evidence-led research workbench for personal ETF and market analysis.
colors:
  primary: "#2f6fed"
  primary-strong: "#1d56d9"
  primary-bg: "#eaf1ff"
  nav-bg: "#182e50"
  nav-bg-deep: "#122540"
  nav-text: "#eef4ff"
  nav-muted: "#a8bad4"
  positive: "#c9362b"
  negative: "#16834a"
  warning: "#b7791f"
  error: "#b42318"
  background: "#f2f6fc"
  surface: "#ffffff"
  surface-soft: "#f7faff"
  text-primary: "#10213f"
  text-secondary: "#5f6e84"
  border: "#dbe5f1"
typography:
  body:
    fontFamily: "-apple-system, BlinkMacSystemFont, Segoe UI, PingFang SC, Microsoft YaHei, sans-serif"
    fontSize: "15px"
    lineHeight: 1.5
  headline:
    fontFamily: "-apple-system, BlinkMacSystemFont, Segoe UI, PingFang SC, Microsoft YaHei, sans-serif"
    fontSize: "clamp(25px, 2.2vw, 32px)"
    fontWeight: 700
    lineHeight: 1.18
    letterSpacing: "-0.03em"
  title:
    fontFamily: "-apple-system, BlinkMacSystemFont, Segoe UI, PingFang SC, Microsoft YaHei, sans-serif"
    fontSize: "20px"
    fontWeight: 650
  label:
    fontFamily: "-apple-system, BlinkMacSystemFont, Segoe UI, PingFang SC, Microsoft YaHei, sans-serif"
    fontSize: "13px"
    lineHeight: 1.4
rounded:
  card: "16px"
  control: "10px"
  pill: "999px"
spacing:
  page-padding: "24px"
  layout-gap: "20px"
  card-gap: "16px"
  card-padding: "20px"
components:
  button-primary:
    backgroundColor: "{colors.primary}"
    textColor: "#ffffff"
    rounded: "{rounded.control}"
    height: "44px"
  card:
    backgroundColor: "{colors.surface}"
    rounded: "{rounded.card}"
    padding: "{spacing.card-padding}"
---

# Design System: A股 ETF 投资分析看板

## 2026-11-26 shared presentation contract

The user approved the full UI cohesion checklist. `web/ui-cohesion.css` is the
final shared presentation layer and supersedes older page-scoped visual tokens
below without changing content, calculation methods, module order or chart count.
`web/ui-bootstrap.js` establishes route identity before paint; data arrives into
the target view rather than showing an unrelated template while waiting.

- Shell: 248px desktop navigation / 60px rail, 56px single-row header baseline;
  controls wrap when needed, and header measurement follows actual content height.
- System font stack on all platforms; header 16px, body 14px, controls 14px,
  supporting text 12px and tabular numeric figures.
- Interaction blue #2563eb; gains #c9362b / losses #16834a; background #f4f6f9,
  surface white, primary text #0f172a, secondary text #526176.
- Independent outer cards/dialogs 12px, controls 8px; table and composite-chart
  interiors remain flat. Existing overview separators and page grids stay intact.
- Feedback 120ms, menu entrance 180ms, dialog entrance 220ms. Data cursors and
  values respond immediately. Reduced-motion has static feedback instead.
- Blue long-dashed averages, deep main lines, red/teal dotted RSI thresholds
  retain their confirmed roles and visible labels. UI status is separate from
  financial direction; never replace missing data with zero.
- Initial view loading uses structured placeholders. Same-context refresh can
  retain dated data; changed context hides old readings. Only the latest request
  may publish its UI result. No invented progress percentages.

## Approved reading refinements

The user approved all ten reading improvements. Shared controls use 14px,
necessary labels 13–14px, secondary copy 12–13px and tables 13–14px. Small chart
annotations remain role-specific; typography is not reduced to fit a toolbar.
The overview headline is 36–44px and the fund-flow summary is compact.

Long methodology/source explanations and complete prism metrics use native
disclosures. Dates, selection, actual data dates, verification exceptions,
missing data and common return bases remain next to the relevant information.
A calculation passing is not evidence of independent source verification.

Historical tables opt in to collapsed full-result pagination using
`data-ui-disclosure` and `data-ui-page-size`. Filtering and sorting include all
rows; original status and sample columns can be enabled by touch or keyboard.
CSV retains raw fields and quality codes. Display range does not change the
percentile calculation window. Each research loader owns a response generation.

Low-frequency actions use a bounded More surface with Escape/outside closing
and focus return. Parameter editors start collapsed, and responsive adaptation
does not discard an explicit user choice. See the UI-reading implementation plan.

## Shared component implementation tokens

`web/theme.css` owns the reusable `--ui-*` tokens. The compact control and caption
sizes are 13px and 12px (`--ui-font-control`, `--ui-font-caption`); 6px small radii
(`--ui-radius-sm`) serve badges and items inside controls. Page cards and standard
controls retain the existing 16px and 10px scale. Warning, success and error
background/text pairs use independent UI semantic tokens; financial gains and
losses continue to use `--positive` and `--negative`.

Table columns explicitly declare `data-ui-column`, `data-ui-type` and optional
status/essential/default-hidden attributes. Raw `data-sort-value` takes precedence
over formatted display text. Column labels are presentation, not identifiers.
Only UI column visibility is stored by page and table key. External business
filters retain ownership of their data and must not be duplicated by local tools.

Shared status styling lives in `ui-components.css`; `workbench-ui.css` owns only
the supplemental interactive components and their viewport-aware surfaces.

## Overview

Every shared dashboard page has a header “导出 / 分享” menu for PNG and PDF.
Reports freeze current choices, readouts, chart zoom and legend state; necessary
source notes and folded primary charts are included. Navigation, operation menus,
raw historical tables and credential inputs are excluded. Preparation happens in
an isolated 1200px report container without opening or changing the live page.
PNG is 2x with an explicit size limit; PDF keeps individual chart captions and
plots together and scales tall plots to avoid clipping. File rendering is local.

The CSI300 fund-flow topic uses a compact four-member cumulative line chart
instead of daily amount rows. It fixes the core-four ETF selection, shares
`FlowModel.build` with the detail page, and offers 3M/6M/1Y/3Y/5Y/all windows.
Interval accumulation restarts with each window, stops after missing inputs,
and never fills gaps with zero. Data is cut off at the overview observation date;
actual coverage and historical-baseline exceptions remain visible under the chart.

The growth/dividend return comparison shows two bordered boxes simultaneously
in one row: ETF price returns on the left, total-return index returns on the
right. Each owns its explanation and unavailable state; they share the date
range and chart scale. Narrow screens retain the two-column comparison with
compact internal chart rows; no basis-switching interaction is required.

The approved overview monitor sits directly below the date/update controls.
It combines existing published strategy events, groups conditions by strategy and
trading day, and keeps new-trigger counts separate from ongoing conditions and
missing inputs. Anchor, industry RS and industry prism rules remain visibly
unconfigured until the user confirms them; they never count as zero signals.
Three fixed MA1250 anchor readings (881001.WI, H20903, H00922) follow the monitor,
with a common ruler scale and explicit data/source exceptions. Overview detail
links carry their calculation context temporarily without replacing saved anchor
preferences. Actual trigger rules and chart-channel parameters are independent.

**Creative North Star: “The Research Workbench”**

The interface is a calm, dependable workspace for examining ETF performance, strategy rotation, industry strength, dividends, fund flows, and the evidence behind market data. Its visual voice is practical and data-first: information density is expected, but dates, labels, and supporting context should remain easy to scan.

Deep navy anchors navigation; bright blue marks interaction and selection. White panels sit on a cool, pale background, with restrained borders and soft shadows separating work areas. The system supports research and comparison. Historical indicators are observations, not instructions to trade.

**Key Characteristics:**
- Calm, credible, and practical
- Data hierarchy over decoration
- Clear separation between navigation, work surfaces, and supporting evidence

## Colors

The palette pairs a deep navy navigation rail with a bright blue interaction accent, cool neutral surfaces, and distinct financial status colors.

### Primary
- **Clear Action Blue** (`#2f6fed`): Links, selected navigation, focus and primary interactive states.
- **Deep Action Blue** (`#1d56d9`): Hover and stronger active states.
- **Pale Action Blue** (`#eaf1ff`): Selected or lightly emphasized control backgrounds.

### Secondary
- **Positive Red** (`#c9362b`): Positive market movement and financial gains, following the project’s market convention.
- **Negative Green** (`#16834a`): Negative market movement and losses, following the project’s market convention.
- **Caution Amber** (`#b7791f`): Warnings and attention states.
- **Error Red** (`#b42318`): Errors and failed operations.

### Neutral
- **Deep Navy** (`#182e50`, `#122540`): Primary and deeper navigation backgrounds.
- **Navigation White** (`#eef4ff`): Main navigation text; muted navigation text uses `#a8bad4`.
- **Cool Mist** (`#f2f6fc`): Application background.
- **Soft Panel** (`#f7faff`): Soft surfaces and subtle panel fills.
- **White Surface** (`#ffffff`): Cards, panels, and raised surfaces.
- **Ink Navy** (`#10213f`): Primary text.
- **Slate Muted** (`#5f6e84`): Supporting labels and secondary text, adjusted to maintain WCAG AA contrast on the cool page and panel surfaces.
- **Fine Border** (`#dbe5f1`): Panel outlines, separators, and control borders.

### Named Rules
**The Data-Status Color Rule.** Keep positive/negative colors consistent with the project's Chinese market convention. Pair color with a label, symbol, or value; never rely on color alone to communicate status.

## Typography

**Display Font:** System sans-serif stack with Segoe UI and PingFang SC / Microsoft YaHei fallbacks.
**Body Font:** The same system sans-serif stack.
**Label/Mono Font:** No separate label or monospace family is established. Numeric displays use tabular figures.

**Character:** Neutral, compact, and legible for repeated comparison. Strong weights and tabular numerals make key values scannable without introducing a separate display voice.

### Hierarchy
- **Display / page headline** (700, `clamp(25px, 2.2vw, 32px)`, line-height 1.18): Page titles; tight `-0.03em` tracking.
- **Section title** (650, 20px): Panel and major section headings.
- **Body** (400, 15px, line-height 1.5): General explanatory and interface copy; the mobile base rises to 16px.
- **Label** (400–600, 12–13px): Supporting metadata, controls, and compact field labels.
- **Key figures** (700, commonly 28px; overview headline values scale with viewport): KPI and summary values, with tabular numerals.

## Layout

The desktop application uses a persistent left navigation rail and a flexible content column. The shared shell caps content at 1680px, uses 24px page padding, a 20px layout gap, and 16px card gaps. The desktop sidebar width is 248px.

At narrower widths the navigation becomes a compact top bar with an expandable navigation surface. Page padding reduces to 12px and card padding to 14px at small widths. Multi-column KPI and strategy layouts collapse progressively; charts and tables retain their own responsive treatments. Keep data date and units close to the values they qualify.

## Elevation & Depth

Depth uses both tonal layering and soft ambient shadows. Borders remain visible so adjacent white surfaces do not depend on shadow alone.

### Shadow Vocabulary
- **Card ambient** (`0 10px 30px rgba(30, 64, 120, 0.07)`): Default large card separation.
- **Raised surface** (`0 18px 48px rgba(30, 64, 120, 0.11)`): Navigation overlays and prominent raised surfaces.

## Shapes

Panels use a 16px radius; controls and compact surfaces use 10px; filter pills use a full pill radius. The visual language is rounded but restrained, with thin cool borders and clear grouping. Preserve adequate control height and visible focus outlines.

## Components

### Buttons
- **Shape:** 10px control radius; standard control height is 44px.
- **Primary:** Bright action blue with white text; use for the main action in a local group.
- **Hover / Focus:** Hover deepens the blue; keyboard focus uses a clearly visible outline.
- **Secondary:** White or pale-blue surface with a cool border and dark text.

### Chips
- **Style:** Compact, softly filled status or filter labels; use semantic colors with readable text.
- **State:** Selected filters use the pale action-blue background and action-blue text; status must remain understandable without color.

### Cards / Containers
- **Corner Style:** 16px for panels and cards.
- **Background:** White surface, with pale neutral or blue-tinted fills for secondary emphasis.
- **Shadow Strategy:** Soft ambient card shadow; retain a fine border.
- **Internal Padding:** 20px standard, compacted at narrow breakpoints.

### Inputs / Fields
- **Style:** White surface, cool border, 10px radius, 44px minimum shared control height where applied.
- **Focus:** Visible high-contrast blue outline with offset.
- **Error / Disabled:** Use explicit text and status treatment; do not rely on color alone.

### Navigation
- **Style:** Deep navy sidebar with light text and muted secondary labels. The current destination uses bright blue emphasis and a clear active state.
- **Responsive:** Compact top bar with an expandable navigation panel on smaller screens.

## Do's and Don'ts

### Do:
- **Do** keep source date, comparison basis, and data status adjacent to financial figures.
- **Do** use the established navy, blue, and neutral tokens for shared navigation and surfaces.
- **Do** preserve visible keyboard focus and readable labels at responsive sizes.
- **Do** use tabular numerals for values users compare across rows or periods.
- **Do** state historical signals as observations and retain their methodology and limitations.

### Don't:
- **Don't** treat a successful fetch or structural validation as independent market-data verification.
- **Don't** describe historical indicators as buy or sell instructions.
- **Don't** use red/green color without a text, symbol, or numeric cue.
- **Don't** invent metrics, performance figures, provider status, or user outcomes.

三棱镜参考线：40日收益差的零线使用深琥珀色 #b45309、2px 实线及 0 基准线标注，与指标线、均线和普通网格区分。

比值 RSI 的50基准线同样使用深琥珀色 #b45309、2px 实线，图例同步着色；30/70阈值保留原有红/青点线。
