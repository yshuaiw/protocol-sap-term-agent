# Focused mode

The first paid long-document run with the throughput changes (HPTN 084, 230 + 71 pages) took 4 h 41 min and about $35. It stopped at the 10,000-attempt budget with every explanation partial. Comparing the pipeline with proposal 05 showed several steps that were stricter than the evaluation needs, and these steps also inflated the work left for reviewers. Focused mode keeps what the evaluation measures and drops the rest from batch processing.

## What stays

- Exact Unicode anchors for every occurrence, evidence for model links, and separate handling of ambiguous mentions.
- Deterministic patches applied only to approved occurrences, a reparse of every export, retained originals and project history.
- Full-region coverage (body, tables, headers, footers, footnotes) and explicit reports for anything not processed.

## What changed

| Area | Before | Focused mode |
|---|---|---|
| `label` scope | Any label-like term; adverse-event names and lab analytes leaked in | Only objects the documents define or name: every abbreviation-list entry (including laboratory tests, diagnoses, organizations and systems; abbreviation and expansion are two occurrences; the annotation guideline and plain baseline use the same rule), analysis populations, substudies, study steps, group names and terms the documents explicitly define |
| Ambiguous spelling | Every occurrence became its own concept (one run: TDF/FTC → 187 concepts) | One concept per spelling; its occurrences stay **unresolved** for reviewer association. When the index pages or the evidence check name one existing concept but the model is uncertain, the occurrences stay under that concept (unresolved) instead of becoming a duplicate. An index answer of "no match here" (`new:*`) counts as no hit even when flagged, so related but distinct terms (time-to-first endpoints vs their component events) are created as new concepts; creation can still flag them. Only a model ambiguity flag adds the "different meanings" note; program holds state their own reason |
| Case variants | Case-sensitive forms (`Full analysis set` and `full analysis set` were linked separately) | Case variants merge into one form; abbreviation-like spellings (≥2 uppercase letters that make up at least half of the letters, no word over 5 letters: `CAB LA`, `FAS`, `eGFR`) stay case-sensitive |
| Repeated occurrences | Only spans discovery reported; it often reports a term once per chunk, and rename previews read only stored mentions | **Exact-form completion** after linking (no model call): every spelling the model linked is searched in all selected blocks. Abbreviation-like forms are case-sensitive, line breaks may differ, longer forms win, hyphenated compounds ("placebo-controlled") are skipped. A form owned by one confirmed concept with no flagged occurrence becomes an active **exact match** (`review_origin: program`); flagged or shared forms are added unresolved. Single plain words need to be the concept name (or the name before a trailing parenthetical: "Pembrolizumab" for "Pembrolizumab (Keytruda®)"), a marked token (MedDRA, E-code) or linked at least 3 times. A form also matches before a plural "s" ("DLTs"); the span stays the linked form, so a "DLT" rename mapping applies and keeps the "s" (an irregular plural such as "toxicitys" needs reviewer correction). Completion cannot tell a same-name product in another trial from the study's own; those links are active and need review. Counts are in the run's `exact_form_completion` |
| Model links | Every link waited for human confirmation | Supported links are **model-accepted** and active for renames. Flagged, conflicting and unknown associations need a reviewer. Any reviewer edit records `review_origin: reviewer` |
| Rename approval | Each row ticked individually | Proposed updates start selected; the reviewer clears rejections, decides unresolved rows in the register and approves the batch once |
| Explanations | Full occurrence scan for every concept during generation | Generation keeps discovery's definition and its first source location. **Generate sourced explanation** runs the scan for one concept; the bulk button remains for small projects |
| Visual transcription | Every PDF page sent to the visual model | Only pages with fewer than 30 extracted words, such as scans. Images on other pages are listed in coverage gaps as unsupported content. DOCX media is reported, not transcribed |
| Cancellation | Accepted responses stayed in memory and were discarded on cancel | Accepted responses are written to `ai-cache` immediately and atomically. A cancelled run still saves no project result or history, but a rerun reuses the cached work |

The evaluation baseline is a separate plain API tool that calls the same model with the same inputs. Agent-like products such as ChatGPT desktop or Antigravity are not identical-input baselines.

## Run hygiene

- Every failed HTTP attempt sequence now leaves a `failed: true` call record with the stage, a sanitized error, the HTTP status, attempts, wait and elapsed time. The paid run above had about 6,200 unrecorded failed attempts.
- A 429 that persists after the in-call waits is not retried again by the unit. One unit therefore makes at most 3 attempts instead of 9; the failure is isolated as unprocessed, and a rerun resumes it from cache.
- A fatal stop (budget, credentials, quota) keeps explanation packets that already finished instead of marking every concept partial.
- OpenAI counts the requested output maximum toward TPM, so OpenAI requests use stage-sized output budgets: discovery and explanation 12,288; linking 8,192; vision, repair and relation 4,096. These are at least twice the observed maxima. Rendered pages are estimated at 3,000 tokens each instead of by base64 length. Other providers keep the run output cap.

## Cache compatibility

The discovery prompt changed (`discovery-v6-focused-labels`, `discovery-v7-abbreviation-list`, then `discovery-v8-no-topic-headings`), so earlier discovery caches are not reused. v7 exists because the v6 exclusion of laboratory and diagnosis names also suppressed abbreviation-list rows: on the DAPA-CKD trial the agent covered 37 of 89 list rows, missing ALT and BUN but also ITT, IxRS and ESRD. v7 reached 89/89 but its "do not skip any row" wording spilled onto table-of-contents rows (15 topic headings such as "Vital signs" became labels); v8 limits that rule to the list and states that contents entries and headings count only when they name an in-scope term. Linking prompts and explanation prompts are unchanged; their caches remain valid for identical requests.

## Verification boundaries

Covered by `tests/test_focused_mode.py`, `tests/test_cancellation.py` (cancel keeps accepted cache only, rerun resumes), `tests/test_linking_forms.py`, `tests/test_discovery_anchors.py`, `tests/test_explanations.py` and `tests/test_ai_offline.py` (text-less page routing, model-accepted links, reviewer override). A manual browser pass against `scripts/serve-workflow-fixture.py` confirmed the model-accepted labels, the needs-review filter, per-concept explanations and preselected rename updates. The Playwright scripts were updated but not run, because Playwright is not installed on this machine. None of this measures recall, label precision or real-provider time and cost; that needs a live run on the evaluation pairs.
