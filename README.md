# Protocol and SAP Terminology Agent

A local web app that finds the terms a clinical trial **Protocol** and its **Statistical Analysis Plan (SAP)** share, links the places that mean the same thing, and carries a renaming through both documents.

You type a request such as *"Rename Visit 2 to Randomization Visit"*. The app lists every place it would change, keep or leave for you to decide, with the reason. Nothing changes until you approve it, and your original files are never edited.

The repository also contains a [reference set](evaluation/reference/README.md) of 3,885 annotated mentions and 128 requests from six real document pairs, for evaluating other terminology agents on the same task.

## What it does

1. **Import** a Protocol and an SAP: PDF, Word (`.docx`), or one PDF that contains both.
2. **Generate a register** of treatment groups, visits, endpoints and terms the documents define. A language model finds the terms and links the ones with the same meaning; you can correct any link.
3. **Request a rename** in plain English. Requests that would change the study design, such as a new dose, are flagged instead of applied.
4. **Review** the proposed changes next to the source page, then approve them.
5. **Export** all approved changes. A PDF comes back with each change as a comment; a Word file comes back with tracked changes and as a clean copy.

Projects, with their full history, stay on your computer and can be moved to another one as a ZIP file.

## Quick start

You need [Python](https://www.python.org/) 3.12 or later, [Node.js](https://nodejs.org/) 22.12 or later, Git, and an API key for a model provider.

**Windows (PowerShell)**

```powershell
git clone https://github.com/yshuaiw/protocol-sap-term-agent.git
cd protocol-sap-term-agent
powershell -ExecutionPolicy Bypass -File scripts/setup.ps1
powershell -ExecutionPolicy Bypass -File scripts/start.ps1
```

**macOS / Linux** (scripts provided, not yet tested on these systems)

```bash
git clone https://github.com/yshuaiw/protocol-sap-term-agent.git
cd protocol-sap-term-agent
bash scripts/setup.sh
bash scripts/start.sh
```

Then:

1. Open http://127.0.0.1:8765.
2. In **API settings**, save your OpenAI key. The models we tested are already selected; you can choose others.
3. If your account has low rate limits, lower the request and token limits on the same page. The preset values suit a high-tier account.
4. Import two documents and generate the register. For our test pairs this took 9 to 16 minutes.

To look around without a key, add `-Offline` (Windows) or `--offline` (macOS / Linux) to the start command. Importing and viewing work; generating a register and typing requests need a model.

## Privacy and cost

The app runs on your computer and has no accounts. When you generate a register, submit a request or ask for a meaning check, the text needed for it is sent to the model provider you selected, and the provider charges you. **API settings → Run budgets** caps the number of requests per run. Do not send confidential documents to a provider you are not allowed to share them with.

Keys are saved unencrypted in `.env.providers.json` on your computer and are excluded from Git and from exported projects.

## Models

`model-settings.json` holds the settings used in our test: OpenAI `gpt-6-luna` for text and `gpt-6.1-terra` for page images. Adapters for Google, Groq, Anthropic, DeepSeek, Qwen and Kimi are included, but version 2.0 was not evaluated with them. See [providers](guides/details.md#provider-adapters-and-verification).

## Limits

- It is a research prototype. It misses some required changes, so it does not replace a complete review.
- It renames one concept per request, and you decide what to rename. It does not search for inconsistencies between the two documents.
- Phrases that share a word, such as "CV or renal death", are handled only for a few fixed patterns.
- Text inside images is reported when it contains an old name, but not edited.
- Exports were checked by reading the files back. Check the result in Word or a PDF reader before you use it.

## Reference set

[`evaluation/reference/`](evaluation/reference/README.md) contains the annotated concepts, mentions, rename requests and expected results as CSV files, with a description of every table and how to score a system. The trial documents are not included; the tables give the source links and page ranges.

## Development

```powershell
.venv/Scripts/python.exe -m pip install -r requirements-dev.txt
.venv/Scripts/python.exe -m pytest -q
node --test "frontend/tests/*.test.js"
```

The tests run without network access or a key. They check the program's rules, not how well a model answers.

| Path | Content |
|---|---|
| `backend/` | FastAPI server: reading documents, register, renaming, export. `backend/ai/` holds the prompts and model calls. |
| `frontend/` | React page |
| `tests/`, `frontend/tests/` | Offline tests |
| `guides/` | How each part works and its limits: start with [details](guides/details.md), [focused mode](guides/focused-mode.md) and [version 2.0](guides/version-2.md) |
| `scripts/` | Setup, start and development tools ([list](scripts/README.md)) |
| `evaluation/reference/` | Reference set |

Bug reports and pull requests are welcome. Please run the tests first; [verification](guides/verification.md) says which checks a change needs. Do not attach confidential documents or API keys to an issue.

## License

The code is under the [MIT License](LICENSE). The reference set is under [CC BY 4.0](evaluation/reference/LICENSE.md), except for the short quotations from the trial documents.
