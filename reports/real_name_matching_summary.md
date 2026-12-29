# Product matching on real shop listing names

This evaluation tests product matching on the names MSK Computers (Shop B) published, before those names were standardised to match Shop A.

## Result

**Shop-to-shop linking (B1).** Exact names link 151 of 269 shared products in November (56.1%). On the other 118:

- The saved Model B links 89 correctly with 0 wrong links, but rejects 28 products that do have a match.
- A tuned fuzzy score links more (106) but makes 3 wrong links.
- Model B retrained on original names links 113 with 0 wrong links, on products it had not seen in training.

**Benchmark linking (B2).** The saved Model B links 129 of 137 and clearly beats fuzzy matching (75). Retraining does not help (127).

**December adds almost no new evidence.** Only one December product is new, and every other listing name is unchanged from November.

## Data and labels

| Snapshot | Rows | Row, category, brand, model code, price or date mismatches | Names changed by the standardisation |
|---|---|---|---|
| November (`2026-11-14_1`) | 289 | 0 | 129 |
| December (`2026-12-16_1`) | 279 | 0 | 127 |

- **B1 labels are human-made:** row N of the original file and row N of the standardised catalogue are the same product.
- **B2 labels are not independent:** they are the catalogue's benchmark links, which the project's rule-based matcher made from the standardised names.
- Items with no true match stay in the test (20 in B1, 7 in B2), so false links can be counted.

## Exact-name matching

It links **151/269 = 56.1%** of shared products in November (95% CI 50.2% to 61.9%) and **142/259 = 54.8%** in December (48.7% to 60.8%), with 0 wrong links. The published overlap of 269 and 259 products therefore depends on the manual standardisation.

| Slot | Nov products | Nov shared | Nov exact | Dec shared | Dec exact |
|---|---|---|---|---|---|
| case | 36 | 34 | 32 | 34 | 32 |
| cooler | 16 | 16 | 14 | 16 | 14 |
| cpu | 39 | 36 | 0 | 36 | 0 |
| gpu | 33 | 28 | 20 | 27 | 20 |
| hdd | 15 | 10 | 0 | 10 | 0 |
| motherboard | 56 | 56 | 47 | 56 | 47 |
| psu | 40 | 40 | 7 | 40 | 7 |
| ram | 32 | 32 | 14 | 23 | 5 |
| ssd | 22 | 17 | 17 | 17 | 17 |

## B1: listings without an exact Shop A name (November)

118 products have a Shop A match and 20 do not. The pipeline uses a matcher only for listings like these.

| Method | True record ranked first | Correct automatic links | Wrong automatic links | Sent to review | Wrongly rejected | PR-AUC |
|---|---|---|---|---|---|---|
| Fuzzy, project rule | 117/118 | 4/118 | 0 | 114 | 0 | 0.912 |
| Fuzzy, tuned rule | 117/118 | 106/118 | 3 | 12 | 0 | 0.912 |
| Saved Model B (as published) | 116/118 | 89/118 | 0 | 1 | 28 | 0.980 |
| Saved recipe, product held out | 116/118 | 77/118 | 0 | 13 | 28 | 0.973 |
| Retrained, project rule | 118/118 | 113/118 | 0 | 2 | 3 | 0.999 |
| Retrained, tuned rule | 118/118 | 113/118 | 0 | 2 | 3 | 0.999 |

- **Fuzzy against the saved model:** fuzzy alone was right on 19 products and the saved model alone on 2 (exact McNemar p = 0.00022). Fuzzy finds more links but is less safe.
- **Retrained against the saved model:** 24 against 0 (p = 1.2e-07).
- **Retrained against fuzzy:** 9 against 2 (p = 0.065), not conclusive on correct links alone.
- **Over five fold assignments:** the retrained model made 110 to 114 correct and 0 wrong links; tuned fuzzy made 105 to 110 correct and 2 to 3 wrong.
- **Why the saved model fails:** all of its B1 training pairs were exact copies, so it never saw a renamed listing.

## B2: benchmark links (November)

| Method | True record ranked first | Correct automatic links | Wrong automatic links | Sent to review | Wrongly rejected | PR-AUC |
|---|---|---|---|---|---|---|
| Fuzzy, project rule | 121/137 | 0/137 | 0 | 137 | 0 | 0.633 |
| Fuzzy, tuned rule | 121/137 | 75/137 | 2 | 62 | 0 | 0.633 |
| Saved Model B (as published) | 131/137 | 129/137 | 1 | 0 | 8 | 0.976 |
| Saved recipe, product held out | 131/137 | 128/137 | 1 | 1 | 8 | 0.974 |
| Retrained, project rule | 133/137 | 127/137 | 1 | 3 | 7 | 0.982 |
| Retrained, tuned rule | 133/137 | 125/137 | 1 | 5 | 7 | 0.982 |

The rule-based matcher that production uses for B2 finds 137/137 from the original names with 0 wrong (December: 133/133). It also created the labels, so this shows only that the original names do not break it.

## December

Models were fitted on all of November and then applied to December.

**Products already seen in November, B1** (all listings, including exact names):

| Method | True record ranked first | Correct automatic links | Wrong automatic links | Sent to review | Wrongly rejected | PR-AUC |
|---|---|---|---|---|---|---|
| Fuzzy, project rule | 258/259 | 40/259 | 0 | 219 | 0 | 0.966 |
| Fuzzy, tuned rule | 258/259 | 252/259 | 2 | 7 | 0 | 0.966 |
| Saved Model B (as published) | 257/259 | 230/259 | 0 | 1 | 28 | 0.992 |
| Retrained, project rule | 259/259 | 259/259 | 0 | 0 | 0 | 1.000 |
| Retrained, tuned rule | 259/259 | 259/259 | 0 | 0 | 0 | 1.000 |

The retrained model's perfect score is memory: it trained on these same products and names. With each product held out of training, it links 112/117 of the non-exact listings, against 105 for tuned fuzzy (3 wrong).

**Products already seen in November, B2:**

| Method | True record ranked first | Correct automatic links | Wrong automatic links | Sent to review | Wrongly rejected | PR-AUC |
|---|---|---|---|---|---|---|
| Fuzzy, project rule | 115/131 | 0/131 | 0 | 131 | 0 | 0.633 |
| Fuzzy, tuned rule | 115/131 | 70/131 | 1 | 61 | 0 | 0.633 |
| Saved Model B (as published) | 125/131 | 123/131 | 1 | 0 | 8 | 0.975 |
| Retrained, project rule | 128/131 | 125/131 | 0 | 3 | 3 | 1.000 |
| Retrained, tuned rule | 128/131 | 125/131 | 0 | 3 | 3 | 1.000 |

**New in December:** one product, the AMD Ryzen 7 9700X. Shop A does not sell it, so the right B1 answer is no link; the saved model, tuned fuzzy and the retrained model made 0, 0 and 0 wrong links. They found 2, 2 and 2 of its 2 benchmark records. One product cannot support a claim about new items.

## Wrong automatic links (November)

| Method | Task | Listing | Linked to |
|---|---|---|---|
| Fuzzy, tuned | B2 | AMD RYZEN 5 PRO 8600G | Ryzen 5 8600G |
| Fuzzy, tuned | B2 | INTEL CORE I3 14100 | Intel Core 3 100U |
| Fuzzy, tuned | B1 | AMD RYZEN 5 7600X3D | AMD RYZEN 5 7500X3D |
| Fuzzy, tuned | B1 | MSI GEFORCE RTX 5050 8GB SHADOW 2X OC | MSI GEFORCE RTX 5060 8G SHADOW 2X OC |
| Fuzzy, tuned | B1 | PNY CS900 SATA III SSD 2.5 INCH 1TB | ADDLINK S20 SATA SSD 3D NAND 2.5 INCH 1TB |
| Saved Model B | B2 | AMD RYZEN 5 PRO 8600G | Ryzen 5 8600G |
| Retrained | B2 | AMD RYZEN 5 PRO 8600G | Ryzen 5 8600G |

None of these products has a true match in the pool searched. The hard veto does not compare model numbers, so it does not stop a link such as 7600X3D to 7500X3D.

## Method

- **Project rule:** the lowest score of at least 0.50 that reaches 98% precision on training pairs, a lead of at least 0.20 over the second candidate, and no hard veto.
- **Tuned rule:** score and lead chosen to give the most correct links at 98% precision on training listings, plus the hard veto. This is mainly for fuzzy matching, whose scores sit too close together for a 0.20 lead.
- **November:** 5-fold cross-validation grouped by product. A held-out product is removed from both the original and the standardised training pairs, and thresholds are set inside each training fold.
- **Saved recipe, product held out:** the saved model trained on these same products. This row repeats its training data and classifier without them.
- **Retrained model:** `hist_gb/original` (classifier / training names), the best of four by the project's own criterion, PR-AUC. Training on standardised and original names together is almost equal. All variants are in the JSON file.

## Limits

- All renamed listings come from one shop and one manual standardisation. Many changes repeat, such as adding "Power Supply", so results for another shop could be lower.
- The retrained model was chosen from four variants on the same November folds, which can make its result slightly optimistic.
- Zero wrong links among 20 unmatched listings is weak evidence of safety.
- No production model, catalogue or snapshot was changed.

Reproduce: `python reports/real_name_matching_eval.py` (needs the two git-ignored original files in `data/raw/`). Add `--render` to rebuild this page from the JSON.
