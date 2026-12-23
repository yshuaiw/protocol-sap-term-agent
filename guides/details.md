# Details: providers, workflow, coverage and storage

Reference for the behaviour behind the short [README](../README.md).

## Keys and settings

**API settings** in the sidebar selects the text and visual provider and model separately and saves, replaces or deletes a key; no project is needed. Keys are stored in plain text in the local `.env.providers.json`, which Git ignores. They are never put in browser storage, project history, exports or project ZIPs, and saving settings makes no provider request.

Environment variables, `.env` and, for Groq, `API.txt` are read when no key is saved in the app. A saved key wins. **Delete key** also disables an older key from a file or the environment until a new key is saved. `.env.example` lists the variables; copying it to `.env` starts the app in offline mode (`TERM_AGENT_OFFLINE=1`). Saved settings apply to the next AI operation, and changes to `.env` need a restart.

## Provider adapters and verification

Set independent provider/model RPM and optional TPM caps in **API settings → Request rate limits**; see [request pacing](request-rate-limits.md). All model stages and retries share these caps. Set parallel requests, retries, batch sizes and per-stage reasoning effort in **API settings → Throughput**; see [long-document throughput](throughput.md). Ordinary failed batches are retried and then listed as unprocessed instead of stopping the run. Other quotas and network timeouts remain separate.

| Provider | Credential environment fallback | Implemented input | Live use so far |
|---|---|---|---|
| OpenAI | `OPENAI_API_KEY` | Text, images, original PDF | Version 2.0 test (`gpt-6-luna` for text, `gpt-6.1-terra` for images) |
| Google Gemini | `GOOGLE_API_KEY` / `GEMINI_API_KEY` | Text, images, original PDF | Used during development, not in the 2.0 test |
| Groq | `GROQ_API_KEY` / `API.txt` | Text, images | Used during development, not in the 2.0 test |
| Anthropic | `ANTHROPIC_API_KEY` | Text, images, original PDF | None |
| DeepSeek | `DEEPSEEK_API_KEY` | Text only | None |
| Qwen Model Studio (Singapore) | `DASHSCOPE_API_KEY` | Text, images | None |
| Kimi (international) | `MOONSHOT_API_KEY` | Text, images | None |

All rows have offline request/response/error contract tests. The fixed regional endpoints require matching credentials; regional/enterprise gateways and arbitrary base URLs are not supported in this version. Model fields are editable examples, not a guarantee of availability, pricing or capabilities. Without saved settings the app falls back to Groq `openai/gpt-oss-20b` and `qwen/qwen3.8-27b`; setup saves the OpenAI models of `model-settings.json` instead. A different model must accept its adapter's JSON/media parameters. Unsupported model/request combinations stop with a sanitized error; there is no silent provider or rule fallback.

Adapter references: [Groq JSON](https://console.groq.com/docs/structured-outputs), [Groq vision](https://console.groq.com/docs/vision), [Google generation contract](https://ai.google.dev/api/generate-content), [OpenAI Chat](https://platform.openai.com/docs/api-reference/chat/create), [OpenAI PDF](https://platform.openai.com/docs/guides/pdf-files), [Anthropic JSON](https://platform.claude.com/docs/en/build-with-claude/structured-outputs), [Anthropic PDF](https://platform.claude.com/docs/en/build-with-claude/pdf-support), [DeepSeek](https://api-docs.deepseek.com/api/create-chat-completion), [Qwen compatibility](https://help.aliyun.com/zh/model-studio/compatibility-of-openai-with-dashscope), [Kimi Chat](https://platform.moonshot.ai/docs/api/chat).

## Workflow

For a combined PDF, enter the Protocol and SAP page ranges manually on the import page; they must not overlap. An embedded statistics chapter is not an independent SAP.

1. Import separate Protocol/SAP files: two PDFs, two DOCX files or a mixed pair. A combined **PDF** supports nonoverlapping page ranges. **DOCX imports the whole document**; split combined DOCX documents first. Review titles and versions.
2. Save originals, then explicitly generate the AI register. Every text block is submitted in bounded discovery batches, followed by semantic linking against a concept ledger. Proposed evidence must match anchored source text. Invalid or missing batch decisions fail the run without replacing the existing register. History retains earlier states.
3. Review standard names, aliases and occurrence associations. Same spelling does not prove identity. Supported model links are active (**model-accepted**) until you change them; use **Only concepts needing review** to work through flagged, conflicting or unknown associations. Visual transcriptions require individual source comparison before modification. See [focused mode](focused-mode.md).
4. Select a concept and replacement forms, or ask AI to interpret a natural-language request and review its proposed mappings. The configured text provider reviews update/preserve/unresolved decisions with evidence. **View source** opens the original PDF page beside the review in the browser's own PDF reader with the occurrence highlighted in a temporary copy (DOCX originals are downloaded). Model advice cannot override human-preserved/unconfirmed occurrences, numeric protections or unsupported source regions.
5. Proposed updates start selected: untick any you reject, then approve the batch once. Applying changes only the project text; plan further renames, then **Export all applied changes** writes every applied rename since import together (export ID, change log with each change's plan and request): a **PDF** becomes a copy of the original pages with every changed term highlighted and a comment "Replace old with new"; a **DOCX** becomes a copy with Word tracked changes and a clean copy. **Revised pages** shows the applied changes highlighted on the original PDF pages. **PDF and DOCX originals remain unchanged. Every export is a new file.** Native DOCX export patches a copied OOXML package, preserving unrelated parts and run formatting. PDF export appends comments and does not rewrite the page text; a PDF protected against changes is reported instead of commented. Original inputs remain separate; exact text, approved differences and original-file hashes are checked.
6. Optionally use **Ask AI to review meaning** on an export: a model reads the changed before/after paragraphs and lists possible problems under that export. A finding whose quotation is not in the paragraph is left out and counted. The AI can miss problems; this does not replace the deterministic checks.
7. Export a project ZIP to continue on another computer. Inputs, corrections, model-run metadata, approvals, exports and snapshots travel together; keys and transient AI caches do not. Restore creates a new revision.

The **explicit rule baseline** (no model calls) is no longer offered on the pages; the API still accepts it (`engine: rules`, `mode: rules`) for tests and demos. Legacy projects remain loadable. Demo scripts that use it are not AI evaluation results.

## Permanently delete a project

Use **Delete** beside one project in **Saved projects**. Review the confirmation dialog: project name and ID, document names, first/last saved times, concept/occurrence counts, history snapshots and exports. **Cancel** (or Escape) keeps the project. **Permanently delete** removes that project's register, occurrences, all snapshots, model cache/run records, previews/approvals, generated files and internally stored source copies. No typed confirmation or application recycle bin is used. There is no batch deletion.

External originals, previously downloaded ZIP/Word copies, independently imported projects and API settings/credentials remain intact. An exported ZIP can still be imported as a new project later. This is normal filesystem deletion, not a secure disk erase or deletion of backups held elsewhere.

Active LLM work can be cancelled and then deleted after confirmation; other active exports/downloads still block deletion. Changed projects require refreshed confirmation. See [LLM cancellation](llm-cancellation.md). One backend process per data store is required; late writes cannot recreate deleted projects.

Deletion does not require intact input files. If Windows file locks or permissions interrupt removal, the app reports failure and warns that some files may already be gone; it retains the manifest where possible for a visible retry. Close files using the project, refresh its deletion details and retry. Linked project directories/descendants are refused before removal, so the action cannot traverse those links into external files. A corrupt project JSON or independent filesystem changes can require manual repair; no transactional rollback is promised for an interrupted filesystem deletion.

## Routing and coverage

- In `vision` mode only selected PDF pages with fewer than 30 extracted words (for example scans) are rendered locally and sent with native text to the visual provider. Images on pages with a text layer are read for rename reports only and never edited. Additional transcriptions remain unverified. PDF-to-Word is not a prerequisite.
- `native` mode is no longer offered on the pages (page images gave the same transcription on a synthetic check); the API still accepts it. In it, Google/OpenAI/Anthropic adapters submit the **original PDF bytes once per selected page**, with an explicit original page target and locally anchored native text. The full original, including pages outside the selected version/range, is sent. This can substantially increase tokens and cost. Originals above **15 MiB** are rejected with an explicit suggestion to choose page images; there is no automatic route switch. Page attribution/transcription remains model evidence requiring source review; it is not certified localization. Other adapters reject native PDF input.
- In `text` mode native text/table structure is submitted; missing image/scanned content is reported as a coverage gap, not complete editable coverage.
- DOCX indexing includes body paragraphs, nested tables, headers, footers, footnotes/endnotes, comments and text boxes. Names split across runs share a paragraph anchor. Fields, tracked revisions and comments are preserved but blocked from automatic edits.
- Embedded DOCX media, charts, equations and alternate-content imports are retained and reported as unsupported content; they are not visually transcribed. A text patch cannot rewrite pixels inside an original DOCX image.
- PDF paragraph grouping/reading order, complex structures, transcription accuracy and final layout require review. All-region scope remains a requirement; successful processing or valid JSON does not establish complete terminology recall.

Metadata records provider/model IDs, a non-secret configuration snapshot, request hashes, stage, cache use and reported token usage. Cache identity includes both task selections, processing mode, semantic batch settings, exact input, schema, prompt version and simulation status. Runtime budgets and RPM do not invalidate complete accepted results; compatible legacy cache filenames remain readable. Credential values are excluded. `TERM_AGENT_MAX_CALLS` bounds actual HTTP attempts, including retries but excluding cache hits; `TERM_AGENT_CHUNK_CHARS` controls batch size. Evidence-validated responses may be reused after failure. Free-tier limits can interrupt runs; partial work is not silently marked complete.

Discovery limits each batch to the configured number of text units (default 16) and budgets serialized units conservatively, preserving all selected blocks and long-block overlapping ranges. One long unit can exceed that serialized budget. Neighboring text is retained for semantic linking but is not duplicated into discovery targets: real testing found the model extracting neighboring context under the wrong block ID. Reasoning effort is configurable per stage for OpenAI and Groq GPT-OSS models (defaults: low for vision/discovery, medium for linking/explanations). Set output/attempt budgets in **API settings → Run budgets** (defaults: 16,384 output tokens and 10,000 HTTP attempts). Saved UI values override `TERM_AGENT_MAX_OUTPUT_TOKENS` / `TERM_AGENT_MAX_CALLS` environment defaults. See [run budgets and cached replay](run-budgets.md) for limits, provider compatibility and failure behavior. Linking merges identical spellings, then uses bounded groups (default 16 forms), paged concept indexes checked concurrently and separate full-source checks for proposed matches. Complete requests are capped at the configured linking size (default 60,000 serialized characters); every index page is checked before creating new groups. Active/saved progress distinguishes candidate, index, cache and HTTP counts. Exact compatible legacy batches replay from cache only. See [bounded linking](bounded-linking.md); pagination may add calls and does not guarantee full resume. These settings do not certify recall.

Provider JSON rejections are analyzed in memory for syntax/schema status and validation error types. Only structural summaries enter error messages/history; generated text, arbitrary field names and provider error bodies are withheld. `scripts/live/diagnose-groq.py` defaults to a dry run; `--live` explicitly sends at most two synthetic probes, not project documents.

Discovery asks for explicitly described `term_text` and `context_quote`, not character counts or a generic `text` field that can be confused with the whole input block. The program computes Unicode offsets from unique exact quotations within submitted ranges. A rejected proposal receives at most one model repair pass: the model must provide a verified correction, explicitly classify it as out of scope with a visible reason, or leave it unresolved and stop the run. No bad span is accepted, no silent rule fallback, case folding, approximate matching or first-match guessing is used. Missing/duplicated candidate IDs still stop linking. Unknown concept references and conflicting model group metadata remain separate, unresolved associations for manual review; they cannot overwrite a ledger concept or be bulk-confirmed as unambiguous.

For Groq HTTP 400 `json_validate_failed` from strict output, the adapter retries once with the same model/input in JSON-object mode; local validation remains mandatory. Each format permits at most two rate-limit waits, totaling at most 60 seconds, using `Retry-After` plus a small timing margin. Longer quota waits stop the operation. One server-error retry is allowed (at most seven HTTP attempts per model operation). The app never upgrades accounts or changes billing. Reported tokens cover successful responses, not a complete billing total for rejected attempts; cached responses do not report fresh usage.

## Offline checks

Use the [verification workflow](verification.md) for commands and the test/browser selection map. Run affected tests while iterating and the full offline suite before delivery. Tests block external connections and use scripted model responses; they verify real local parsing, persistence, approvals and new-file export, not model accuracy.

Setup installs the versioned size hook. Existing checkouts can run `python scripts/hooks/install-hooks.py`; unrelated hooks are retained. The hook runs with `TERM_AGENT_HOOK_PYTHON` if set, else the first working Python among the checkout's `.venv`, the main checkout's `.venv` (for linked worktrees), `python3` and `python`. The staged-source limit and splitting rule are in [AGENTS.md](../AGENTS.md).

## Opt-in live sample

Real synthetic Groq checks are separate from offline/browser tests and default to dry runs. See [real API checks](verification.md#real-api-checks-are-separate-and-opt-in) for the appropriate script and authorization limits. UI/documentation changes do not require fresh model calls.

## Storage and other platforms

Projects persist in `data/projects/`, independent of browser sessions and code Git history. `TERM_AGENT_DATA` can choose another folder. Run one backend process; multiple workers sharing storage are unsupported. To continue on another computer, set up the app there and import a project ZIP; do not copy `.venv`.

macOS scripts (`bash scripts/setup.sh`, `bash scripts/start.sh --offline`) are supplied but untested on macOS.

Sourced definitions and review: [Term explanations](term-explanations.md).
