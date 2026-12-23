# Long-document throughput

Long Protocol/SAP pairs used to run one model request at a time. Every failed batch stopped the whole operation, and explanations scanned the full text once per group of six concepts. Five changes address this. All of them keep full-document coverage, exact Unicode evidence, reviewer approval, cancellation cleanup and cache isolation.

## Settings (API settings → Throughput, applies to the next operation)

| Setting | Default | Range | Effect |
|---|---|---|---|
| Parallel requests | 8 | 1–64 | Maximum requests in flight. RPM/TPM caps still pace them. |
| Retries per failed batch | 1 | 0–5 | Extra attempts after an ordinary failure. 0 disables retries. Request interpretation, rename review and the meaning check ask again at most once, and only after an answer in a wrong format or with missing decisions. |
| Text blocks per discovery batch | 16 | 1–64 | Fewer, larger discovery requests. Also caps ranges per explanation request. |
| Characters per discovery batch | 20,000 | 1,000–60,000 | Counts block text plus neighbouring context and identifiers. |
| Spellings per linking group | 16 | 1–40 | Number of merged spellings decided together. |
| Characters per linking request | 60,000 | 20,000–400,000 | Larger-context models need fewer index pages. |
| Reasoning effort by stage | vision/discovery `low`, linking/explanations `medium` | model default, none, minimal, low, medium, high | Sent only to OpenAI and Groq GPT-OSS models. A model that rejects the field is retried once without it. |

These are application starting values, not provider capacity, cost or quality claims. Environment variables `TERM_AGENT_<SETTING>` (for example `TERM_AGENT_CHUNK_UNITS`) are used only until a value is saved in the UI.

**Request rate limits** now take an optional **TPM** next to RPM, per provider and model. Each attempt reserves its estimated input (about 3 characters per token, media included) plus an output share. For OpenAI, which counts the requested maximum output toward TPM, the share is the full output budget; for other providers it is up to 1,024 tokens. After the response, the reservation is raised to the reported usage, never lowered. A single request larger than the cap waits for an empty window instead of blocking forever. Daily quotas and other applications are not controlled.

## Behaviour

- **Concurrency.** Visual pages, discovery batches, the index pages and evidence packets inside one linking group, explanation packets and relationship reviews run in parallel. Results are always applied in source order, so block order, candidates and cache identities match a serial run. Linking groups themselves stay sequential because each group depends on the concepts created by earlier groups.
- **Live progress.** The Active LLM operations panel shows the current stage's counts: discovery batches, visual pages, explanation packets or relationship reviews completed/total, failures after retries, cache hits, and HTTP attempts for the whole run so far. Linking shows its own candidate and index-page counts. The counts are live only. A cancelled run keeps none of them, and they are not cost estimates.
- **Failure isolation.** Credential, quota, model-access, offline and attempt-budget errors stop the operation, as does cancellation. Any other failure is retried as configured. If it still fails, the run continues:
  - A failed discovery batch or visual page is listed in the run's `unprocessed` entries with its exact source ranges or page.
  - A failed linking group becomes reviewer-required associations.
  - A failed explanation packet marks only its concepts as partial.

  The run ends `completed_with_gaps`. Rerunning retries only the unprocessed work, because accepted results are cached. If every batch of a stage fails, the run fails as before.
- **Merged identical spellings.** Before linking, identical spellings across both documents become one form, and one decision applies to every occurrence. Case variants merge (`Full analysis set`, `full analysis set`, `FULL ANALYSIS SET`), except abbreviation-like spellings such as `CAB LA`, `FAS`, `eGFR`, which stay case-sensitive. The model sees the first occurrence plus up to four more contexts, preferring the other document, then other pages. If the model flags the form as ambiguous (different populations, doses, timepoints, versions or abbreviation collisions), or the program detects a conflict, the form stays one concept and all its occurrences are unresolved for reviewer association ([focused mode](focused-mode.md)). Limitation: the context check sees at most five occurrences, not every one.
- **Explanations from occurrences** (on demand per concept since focused mode). Each concept reads every selected range that names it or an alias (word-bounded, case-insensitive) or that holds one of its linked mentions. Blocks shorter than 200 characters also bring their neighbours, so split table cells and wrapped abbreviation lists are covered. Up to six concepts share a request. A concept with more material is paged alone, and every range is still sent. A concept never named in the selection is reported as not found without a model call. Known limit: a description that names neither the term nor any alias, for example only "this group", is not retrieved.

## Reusing earlier paid results

Accepted caches are reused only for byte-identical requests. Focused mode changed the discovery prompt, so discovery results from earlier runs are not reused. Concurrency, retries, TPM, RPM and run budgets never affect cache identity. Accepted responses are written to `ai-cache` immediately, so an interrupted or cancelled run resumes from them.

## Verification boundaries

`tests/test_throughput.py`, `tests/test_linking_forms.py` and `tests/test_explanation_sources.py` use scripted transports. They cover ordering versus serial runs, overlap, isolation with exact ranges, retry counts, fatal stops, cancellation, token windows, reasoning cache identity and recovery, settings validation, merged-form splitting, retries that re-send only failed index pages, and occurrence retrieval. These tests do not measure real latency, cost, recall or clinical accuracy. Real-provider timing must be reported separately from them.
