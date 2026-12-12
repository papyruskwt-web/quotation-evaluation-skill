# Quotation Evaluation, a Claude Skill for procurement teams

Attach 2 to 10 supplier quotations, type `/quotation-evaluation`, and Claude returns a colourful, committee-ready PDF evaluation:

- **Brief**: what is being bought, the quotations received and the headline recommendation
- **Commercial evaluation**: price table, bar chart, line-by-line unit-price comparison, split-award check
- **Technical compliance**: BOQ / specification matrix showing whether the offers are like-for-like
- **Payment terms**: each supplier's terms scored from the buyer's side, with the money at risk before delivery
- **Weighted evaluation**: price 50% · technical 20% · payment 15% · delivery 10% · warranty 5%, with charts
- **Recommendation**: who to proceed with and why, the 1-2-3 ranking, negotiation points and conditions before the PO
- **Notes and clarifications**: risks, observations and questions for suppliers

It reads PDFs, scans, photos, Excel, Word or pasted text, normalises currencies and missing scope, catches arithmetic errors in quotations, and flags risks such as full advance payment, short validity or abnormally low bids.

The report is designed as an award dossier in baby blue and navy: a blue cover with the recommended supplier and an award stamp carrying the score, binder-style section tabs down the page edge, Harvey-ball compliance matrix, and a timeline showing when money leaves against when the goods arrive.

| Sample A: identical products | Sample B: different products |
|---|---|
| ![Sample A](examples/preview/sample-a-1.png) | ![Sample B](examples/preview/sample-b-1.png) |
| [Full PDF](examples/reports/Quotation%20Evaluation%20-%20Sample%20A%20-%20Identical%20products.pdf) | [Full PDF](examples/reports/Quotation%20Evaluation%20-%20Sample%20B%20-%20Different%20products.pdf) |

The quotations used for these samples are in [`examples/sample-quotations`](examples/sample-quotations). The companies and figures are fictional, so you can use them to try the skill.

---

## Install on Claude (claude.ai web or desktop app)

1. **Download** [`dist/quotation-evaluation.zip`](dist/quotation-evaluation.zip) (open the file, then click *Download raw file*). Don't use GitHub's green *Code → Download ZIP* button, because Claude expects the skill folder at the top of the ZIP.
2. **Turn on code execution**: *Settings → Capabilities → Code execution and file creation* (called *Create and edit files* in newer layouts). On Team/Enterprise plans an owner may need to enable Skills for the organisation.
3. **Upload the skill**: *Plugins → Add → Upload plugin*, or on older layouts *Customize → Skills → + → Create skill → Upload a skill*. Choose the ZIP.
4. Make sure the skill is **toggled on**.

## Use it

Open a new chat, type `/quotation-evaluation` (or just ask Claude to compare the quotations), attach the quotations and send. Optional context helps: the RFQ/BOQ, budget, required delivery date, PR number or custom weights.

```
/quotation-evaluation
Budget KWD 21,000, needed within 3 weeks, PR-2026-0412.
[attach the quotations]
```

## Install in Claude Code

```bash
git clone https://github.com/papyruskwt-web/quotation-evaluation-skill.git
cp -r quotation-evaluation-skill/quotation-evaluation ~/.claude/skills/
```

## How the scoring works

| Criterion | Weight | Score |
|---|---|---|
| Price | 50% | lowest evaluated total of eligible offers ÷ supplier's evaluated total |
| Technical compliance | 20% | share of BOQ lines compliant (minor deviation = 60%) |
| Payment terms | 15% | rubric: credit after delivery scores highest, full advance lowest |
| Delivery | 10% | shortest lead time ÷ supplier's lead time |
| Warranty | 5% | supplier's months ÷ longest offered |

Offers with a non-compliant or missing line are ranked after eligible offers. Missing lines are loaded at the highest competing price, and excluded scope (installation, customs, delivery) is added as an evaluation adjustment, so totals are compared like-for-like. Weights can be changed per request. The full rubric is in [`quotation-evaluation/references/evaluation-guide.md`](quotation-evaluation/references/evaluation-guide.md).

## Repository layout

```
quotation-evaluation/            the skill (upload this folder, zipped)
  SKILL.md                       workflow Claude follows
  scripts/build_report.py        scoring engine + PDF and chart builder
  references/                    evaluation rubric and data format
  assets/example_input.json      worked example
dist/quotation-evaluation.zip    ready-to-upload package
examples/                        sample quotations, sample reports, previews
```

## Notes

- The report is decision support. The procurement officer remains responsible for checking the figures against the original quotations before an award.
- The PDF is generated in English. Quotations in Arabic are read and translated.
- Requires Claude with code execution; the script uses Python with `reportlab` and `matplotlib`.
- Typeface: Barlow by Jeremy Tribby, bundled under the SIL Open Font License (`quotation-evaluation/assets/fonts/OFL-Barlow.txt`).

---

## بالعربي

سكيل لـClaude يخدم فرق المشتريات. ترفق من 2 إلى 10 عروض أسعار وتكتب `/quotation-evaluation`، ويطلع لك Claude تقرير PDF ملوّن ومرتب، جاهز تعرضه على اللجنة. التقرير فيه بريف عن الطلب، ومقارنة الأسعار بالجرافات، ومطابقة المواصفات والـBOQ، وتقييم شروط الدفع من منظور المشتريات، وتقييم موزون، وتوصية بالمورد مع المبررات والترتيب، ونقاط للتفاوض، وملاحظات واستيضاحات مطلوبة من الموردين.

**طريقة التركيب:** نزّل ملف `dist/quotation-evaluation.zip`. بعدين من إعدادات Claude فعّل *Code execution*، وارفع الملف من *Plugins → Upload plugin* أو من *Customize → Skills → Upload a skill*.

**طريقة الاستخدام:** افتح شات جديد واكتب `/quotation-evaluation`، بعدين ارفق العروض وأرسل.

---

Created by [Yaqoub AlModhahkah](https://www.linkedin.com/in/yaqoub-almodhahkah-mba-ciscp-0a6823137), Supply Chain & Procurement. Released under the MIT License.
