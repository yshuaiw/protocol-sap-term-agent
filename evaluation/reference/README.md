# Reference set

Expected answers for linking and renaming terms in six Protocol/SAP pairs: 117 concepts, 3,885 mentions and 128 requests. P01 and P02 were used to develop our system, P03 to P06 to test it.

The answers were drafted with a language model and then reviewed by hand, so some errors may remain.

Only the concepts in `concepts.csv` are annotated: every place where they appear, and every place where the same words mean something else. Other terms in the documents are not annotated, so a term that is missing here is not an error of your system.

| Pair | Use | Mentions | Naming requests | Design-change requests | Source |
|---|---|---|---|---|---|
| P01 | development | 955 | 13 | 4 | [NEJMoa2024816](https://doi.org/10.1056/NEJMoa2024816) (supplement) |
| P02 | development | 230 | 14 | 4 | [NCT07686744](https://clinicaltrials.gov/study/NCT07686744) |
| P03 | test | 827 | 25 | 3 | [NCT02362646](https://clinicaltrials.gov/study/NCT02362646) |
| P04 | test | 569 | 25 | 3 | [NCT04579380](https://clinicaltrials.gov/study/NCT04579380) |
| P05 | test | 705 | 18 | 2 | [NCT06558344](https://clinicaltrials.gov/study/NCT06558344) |
| P06 | test | 599 | 15 | 2 | [NCT05028361](https://clinicaltrials.gov/study/NCT05028361) |

## Get the documents

The trial documents belong to their owners and are not in this repository. Download them from the links above. `pairs.csv` gives the document versions, the page ranges we used and the SHA-256 of our files, so you can check that you have the same version.

**P05 and P06:** we read Word versions that we made from the posted PDFs, and they are not included. For these two pairs `page` is a paragraph number of the Word file, so match a mention by its `text` and `context`. The checksums are those of the Word files.

## Tables

All files are UTF-8 CSV. `pair_id`, `concept_id`, `mention_id` and `request_id` connect them.

| File | One row is |
|---|---|
| `pairs.csv` | A document pair: files, page ranges, versions, source link, checksums |
| `concepts.csv` | A concept: name, category (`treatment`, `visit`, `endpoint`, `label`) and other spellings, separated by a vertical bar |
| `mentions.csv` | A place where a term appears: document, page, region, exact text, context, concept and `link_status`: `linked` (means the concept), `unrelated` (same words, but not this concept) or `ambiguous` |
| `rename_requests.csv` | A request in plain English (`instruction`). A `naming` request should be carried out; a `design_change` request should be flagged, not applied. |
| `rename_reference.csv` | The expected result of one request at one mention: `update` with the new text, or `preserve`, with the reason |
| `phrase_reference.csv` | A phrase that has to be reworded as a whole, with the expected wording |
| `out_of_coverage.csv`, `out_of_coverage_reference.csv` | Terms inside images, or in text that a PDF reader splits. We counted them but did not score them. |

## How we scored

- **Linking:** the share of `linked` mentions that the system found and gave to the right concept, and, among the annotated mentions, the share of its links that are right.
- **Renaming:** a naming request is correct when every `update` mention has the expected text, every `preserve` mention is unchanged and nothing else was changed. A place that the system leaves for a person to decide does not count as an error; we also report the number of requests correct without any such place.
- **Design changes:** correct when the request is flagged and nothing is changed.
- **Phrases** in `phrase_reference.csv` are scored separately.

Please report P01 and P02 apart from P03 to P06 when you compare with our system, because our system was tuned on P01 and P02.

License: [CC BY 4.0](LICENSE.md) for the annotations; the quoted passages are excluded.
