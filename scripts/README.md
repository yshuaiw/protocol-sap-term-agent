# Scripts

Run every script from the project root.

| Location | Purpose |
|---|---|
| `setup.ps1`, `setup.sh` | Create the environment, build the frontend and install the size hook |
| `start.ps1`, `start.sh` | Start the local app (`-Offline` / `--offline` for simulated providers) |
| `browser/` | Playwright browser flows against the offline fixture server; see [verification](../guides/verification.md) |
| `fixtures/` | Create synthetic Protocol/SAP fixtures and serve the offline fixture app |
| `live/` | Opt-in real-provider checks (dry run by default) and Groq diagnostics |
| `demo/` | Build a real-PDF demo project, verify it through the live API and capture screenshots |
| `hooks/` | Pre-commit file-size guard and its installer |
