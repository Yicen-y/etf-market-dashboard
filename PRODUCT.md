# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

The primary user is the project owner, using the dashboard for personal A-share ETF and market research.

## Product Purpose

The dashboard brings together ETF performance, strategy rotation, industry relative strength, dividend research, fund flows, and market-data quality so the owner can understand market conditions, inspect changes, and inform personal financial decisions. Success means being able to find relevant changes and trace them to their dates, data sources, and calculation methods.

## Positioning

A single-user research dashboard that combines market signals with their underlying data-quality and calculation evidence. It supports analysis; historical indicators are not trade instructions or investment advice.

## Operating Context

- Used as a local web application, with a documented FastAPI service and browser-based dashboards.
- The overview is an entry point to strategy and research pages; the data center exposes data status and diagnostics.
- Typical research includes checking published market data, reviewing recent strategy or industry changes, comparing ETF performance, and opening detailed evidence or methodology.

## Capabilities and Constraints

- Existing areas include ETF strategy comparisons and rotation, industry rotation and relative strength, dividend/bond research (中证红利与国债 and 沪深300与国债; standalone ETF/stock yield monitoring is retired), ETF fund flows, a five-year valuation anchor, bond value, data center, and local provider settings.
- The project uses Python/FastAPI with SQLite-backed data services and HTML, CSS, JavaScript, and ECharts in the web interface, as documented in project materials.
- Data updates use validation and publication workflows; a successful fetch or structural check must not be presented as independent external verification.
- Keep source, observation date, calculation basis, missing data, and known limitations distinguishable. Historical signals must not be phrased as buy or sell advice.
- Preserve existing functions, factual copy, navigation, and established product identity unless a task explicitly changes scope.
- User-confirmed priority: support all current overview capabilities together, including market changes, strategy state, returns, and data quality.

## Evidence on Hand

- Project documentation and release/verification records under `docs/`.
- Current product pages and implementation under `web/`.
- The project README states that full V2 acceptance is not yet complete; offline checks must not be represented as verified live market facts.
- Do not invent performance figures, provider verification, testimonials, or investment outcomes.

## Product Principles

1. Make market changes discoverable, then let the user inspect the supporting data.
2. Keep data freshness, completeness, provenance, and calculation basis visible where they affect interpretation.
3. Distinguish historical observation from a recommendation or executable investment action.
4. Preserve a single-user research scope; do not imply personalized advice or automated trade selection.
