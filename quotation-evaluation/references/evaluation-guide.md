# Evaluation guide

How to turn what suppliers wrote into the scores the report uses, plus the checks an experienced procurement advisor runs before recommending anyone.

## Contents
1. Payment-terms rubric
2. Converting delivery wording into days
3. Warranty
4. Technical status: quick decision table
5. Red-flag checklist
6. Negotiation levers
7. Suggested weights by purchase type (for your chat reply only)

---

## 1. Payment-terms rubric (buyer's perspective)

The question is: how much of our money is at risk before we receive and accept what we ordered, and how much leverage do we keep? Credit after delivery protects cash flow and leverage; advance payment hands both to the supplier.

| Payment terms as quoted | Score |
|---|---|
| Credit 60 days or more after delivery/invoice | 100 |
| Credit 45 days | 90 |
| Credit 30 days after delivery/acceptance | 85 |
| Credit under 30 days (e.g. 15 days) | 80 |
| 100% on delivery / against delivery note and invoice | 75 |
| Milestones with 10% or less up-front, balance on delivery/acceptance | 72 |
| Letter of credit, deferred 60-90 days | 85 |
| Letter of credit at sight | 60 |
| Advance up to 30%, balance on delivery | 55 |
| Advance 31-50%, balance on delivery | 45 |
| Advance 51-99% | 30 |
| 100% advance / cash with order | 15 |
| Not stated | 0 (and add a clarification) |

Adjustments (cap at 100, floor at 0):
- +15 if the advance is covered by an advance-payment bank guarantee (APG) of equal value.
- +5 if retention (e.g. 10% until final acceptance or end of warranty) is offered.
- −10 if payment falls due on shipment, on proforma, or before inspection/acceptance.
- If terms are "negotiable" or "as per your standard terms", score them as your organisation's standard terms and note it.

Bands used in the report: 80+ Favourable, 55-79 Acceptable, 35-54 Elevated risk, below 35 High risk.

In `payment_assessment`, quantify exposure: "50% advance with no guarantee: KWD 9,775 paid before delivery."

Also fill the timing fields used by the cash timeline chart:

| Terms | `advance_pct` | `credit_days` |
|---|---|---|
| 30 days credit after delivery | 0 | 30 |
| 100% on delivery | 0 | 0 |
| 30% advance, 70% on delivery | 30 | 0 |
| 50% advance, 50% 30 days after delivery | 50 | 30 |
| 100% advance / cash with order | 100 | 0 |
| Milestones 10% PO, 60% delivery, 30% acceptance | 10 | days to acceptance if stated, else 0 |
| LC at sight (paid against shipping documents) | 100 | 0 (note the LC protection in the assessment) |
| LC deferred 90 days | 0 | 90 |

## 2. Converting delivery wording into days (`lead_time_days`)

Use the upper end of any range, because that is what the supplier has committed to.

| Wording | Days |
|---|---|
| Ex-stock / immediate / available | 3 (unless a number is given) |
| 1 week | 7 |
| 2-3 weeks | 21 |
| 4-6 weeks | 42 |
| 30-45 working days | about 63 calendar days (working days × 1.4) |
| 8-10 weeks | 70 |
| "Subject to stock" / "TBC" / not stated | leave `null` (scores 0, clarification added) |

Put the supplier's wording, including Incoterm or delivery place, in `delivery_text`. If the user gave a required delivery date, set `report.required_delivery_days`; offers beyond it get an automatic note.

## 3. Warranty (`warranty_months`)

Months of cover. Manufacturer warranty that the supplier merely passes through still counts. If only "standard warranty" is written, use the manufacturer's standard only if you know it with confidence for that exact product; otherwise `null` and a clarification. Mention on-site vs. carry-in, response times or AppleCare-type extensions in `warranty_text`.

## 4. Technical status: quick decision table

| Situation | Status |
|---|---|
| Same make/model/part number and configuration | compliant |
| Higher specification, same or lower price | compliant (remark: added value) |
| Equivalent brand where the BOQ allows "or equivalent" | partial |
| Minor deviation that does not affect fitness for purpose (colour, packaging, keyboard layout swap the user accepts) | partial |
| Lower specification (CPU, RAM, storage, capacity, rating, licence tier) | non_compliant |
| Refurbished / grey-market / unknown origin when new was required | non_compliant |
| Different quantity that cannot be normalised (minimum order) | non_compliant (note it) |
| Line missing | not_quoted |

## 5. Red-flag checklist (add findings to `notes` or `clarifications`)

- Fewer than three quotations, or one supplier's quote clearly prepared as a "cover" quote (same format/typos as another).
- Offer more than about 20-25% below the average of compliant offers: possible abnormally low bid.
- Validity expired or expiring before the PO can realistically be issued.
- Arithmetic errors (the script detects them from `stated_total`).
- Quantity or UOM different from the request.
- Exclusions buried in terms: delivery, installation, customs, licences, training, cabling.
- Currency other than base: exchange-rate exposure until payment.
- Price escalation clauses, "prices subject to change", or "subject to availability".
- Warranty or support missing, or only "standard".
- Supplier not on the approved vendor list (put under conditions: verify before PO).

## 6. Negotiation levers (for `negotiation_points`)

Make every point specific and actionable, and never reveal a competitor's identity or prices to a supplier:

- Ask the recommended supplier for a best-and-final offer at a target price (the lowest compliant market price you saw).
- Ask a supplier with a strong price but weak terms to improve the terms (convert advance to credit, or offer an advance-payment guarantee).
- Ask for delivery commitments with a late-delivery penalty.
- Ask for extended warranty, spares, training or free delivery/installation instead of a price cut.
- For multi-line BOQs where the split-award check shows a meaningful saving, consider awarding lines separately and weigh it against the extra POs and coordination.

## 7. Suggested weights by purchase type (suggest in chat, don't silently apply)

| Purchase type | Price | Technical | Payment | Delivery | Warranty |
|---|---|---|---|---|---|
| Standard IT hardware / commodities (default) | 50 | 20 | 15 | 10 | 5 |
| Urgent / project-critical supply | 40 | 20 | 10 | 25 | 5 |
| Complex equipment with service element | 40 | 30 | 10 | 10 | 10 |
| Services / consultancy | 30 | 50 | 10 | 5 | 5 |
