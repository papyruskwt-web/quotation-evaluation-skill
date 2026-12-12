# Data file (JSON) for `scripts/build_report.py`

`assets/example_input.json` is a complete, working example (4 suppliers, 3 BOQ lines). Copy its shape. All text must be in English (Latin script); amounts are plain numbers without currency symbols or thousands separators.

## Top level

| Key | Required | What it is |
|---|---|---|
| `report` | yes | Header information (below) |
| `brief` | yes | List of 2-3 paragraphs for section 1 |
| `boq` | recommended | The requirement baseline. If omitted, the first supplier's lines are used |
| `suppliers` | yes | 1-10 supplier objects (below) |
| `weights` | no | `{"price":50,"technical":20,"payment":15,"delivery":10,"warranty":5}` (default). Any subset overrides; they are normalised to 100 |
| `technical_summary` | recommended | `{"verdict": "identical" \| "minor" \| "material", "headline": "...", "details": ["..."]}` |
| `recommendation` | yes | See below |
| `notes` | no | List of observations / risks |
| `clarifications` | no | List of questions to obtain from suppliers |
| `approvals` | no | Sign-off rows. Default `["Prepared by (Procurement)", "Reviewed by", "Approved by"]`. Items may be strings or `{"role","name","date"}`. Use `[]` to hide |

## `report`

| Key | Notes |
|---|---|
| `title` | Default "Quotation Evaluation Report" |
| `subject` | One line: what is being bought, e.g. "Supply of 25 x MacBook Pro 14\" laptops" |
| `reference` | PR / RFQ number if known |
| `date` | Report date, YYYY-MM-DD |
| `organization` | Shown small above the title; leave "" if unknown |
| `department` | Requesting department |
| `prepared_by` | Name of the procurement officer, if known |
| `currency` | Base currency for the evaluation, default "KWD" (KWD/BHD/OMR show 3 decimals) |
| `budget` | Optional number in base currency; adds a budget tile |
| `required_delivery_days` | Optional; offers beyond it get an automatic note |
| `auto_load_missing` | Default true: un-quoted lines are loaded at the highest competing price |
| `show_split_award` | Default true. Set false when the BOQ lines only make sense from one supplier (a system: switches with matching optics and support, a software stack, a turnkey project) |

## `boq` items

`{"id": "1", "description": "...", "qty": 25, "uom": "EA"}`. `id` is a string and must match the supplier item ids.

## Supplier object

| Key | Notes |
|---|---|
| `name` | Full legal/trading name (transliterated to English) |
| `short` | Optional short label for charts, e.g. "Gulf Digital" |
| `quote_ref`, `quote_date`, `validity` | As written on the quotation |
| `currency` | Quote currency; if not the base currency also give `fx_rate` |
| `fx_rate` | 1 unit of quote currency = x base currency (e.g. USD→KWD 0.307) |
| `items` | List of `{"id", "offered", "unit_price", "qty"(optional), "status", "remark"}`. `status` is `compliant`, `partial`, `non_compliant` or `not_quoted`. Unit prices are in the quote currency. If `qty` differs from the BOQ, the price is normalised to the BOQ quantity and a warning printed |
| `discount` | Total discount amount (positive number), quote currency |
| `charges` | List of `{"label", "amount"}`: delivery, installation, customs, etc. |
| `tax` | Tax/VAT amount in quote currency |
| `stated_total` | Grand total exactly as written on the quote, for the arithmetic check |
| `adjustments` | List of `{"label", "amount"}` evaluation loadings for scope gaps (quote currency) |
| `payment_terms` | Wording as quoted |
| `payment_score` | 0-100 from the rubric in `evaluation-guide.md` |
| `payment_assessment` | One sentence, procurement's view, with exposure quantified |
| `advance_pct` | Percentage of the quoted total paid before the goods arrive (0 for credit or on-delivery terms, 100 for full advance). Drives the "when money leaves" timeline |
| `credit_days` | Days after delivery when the balance is due (0 = on delivery, 30 = 30 days credit) |
| `lead_time_days` | Number or `null` (see conversion table) |
| `delivery_text` | Wording as quoted, incl. Incoterm/place |
| `warranty_months` | Number or `null` |
| `warranty_text` | Wording as quoted |
| `technical_remark` | Optional overall technical remark |
| `eligible` | Optional override (true/false) of the automatic eligibility |

## `recommendation`

| Key | Notes |
|---|---|
| `supplier` | Name (or `short`) of the recommended supplier. If omitted, the top-ranked eligible supplier is used |
| `headline` | "Proceed with …" |
| `summary` | 1-2 sentences |
| `justification` | 3-5 bullets with figures |
| `ranking_notes` | `{"Supplier name": "one-line reason for its position"}` for every supplier |
| `negotiation_points` | Bullets |
| `conditions` | Bullets (before PO) |

## How the script scores (so your text matches it)

- Evaluated total = items subtotal − discount + charges + tax + adjustments (+ automatic loading for un-quoted lines), converted to base currency.
- Price score = lowest evaluated total among eligible offers ÷ supplier's evaluated total × 100 (capped at 100).
- Technical score = average of line points: compliant 100, partial 60, non_compliant 0, not_quoted 0.
- Payment score = your `payment_score`.
- Delivery score = shortest lead time ÷ supplier lead time × 100; `null` = 0.
- Warranty score = supplier months ÷ longest months × 100; `null` = 0.
- Weighted score = Σ score × weight ÷ Σ weights. Eligible offers rank first, by weighted score (ties → lower price).
- L1, L2 … = price order among eligible offers; non-eligible offers show "NC".
