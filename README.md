# AI Code Review Agent — Project 3 of the roadmap

Paste Python code (or upload a `.py` file) and get a code review in
**plain language — suggestions only**. It never changes your code.

## What it reviews

| Area | What it looks for |
|---|---|
| **Bugs** | Undefined names, variables used before they are set, off-by-one loops, syntax errors |
| **Style & readability** | Unused imports/variables, very long functions, missing docstrings |
| **Security** | Hardcoded secrets (passwords, API keys), `eval`/`exec`, database queries built by gluing strings, `os.system` / `shell=True` |
| **Clarity** | Bare `except:`, too-broad `except Exception:`, mutable default arguments, `== None`, `assert` used as a check |

Findings are grouped by severity:

- 🔴 **Critical** — will crash, or is a real security hole. Fix first.
- 🟡 **Warning** — probably a bug, or risky. Worth fixing soon.
- 🟢 **Suggestion** — style or clarity. Makes the code nicer to read.

The summary is just the counts (e.g. 2 Critical, 1 Warning,
3 Suggestions) plus one plain-language verdict. There is **no fake
"quality percentage"** anywhere.

## How it works — two modes

1. **No API key (static checks only).** The review uses
   [pyflakes](https://github.com/PyCQA/pyflakes) (a well-known
   Python checker) plus Python's built-in `ast` module, which reads
   the code's structure. Every finding comes from an actual check —
   nothing is invented. The app says clearly that it is running in
   this mode.
2. **With your OpenAI key (static checks + AI review).** If your
   `OPENAI_API_KEY` is in a `.env` file, LangChain + `gpt-4o-mini`
   reads the code too and adds a deeper review. AI findings are
   labelled **"AI review"** and shown separately. No key = static
   checks only, never fake AI output.

## How to run it (on your Mac)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # optional — only if you want the AI review
# put your OpenAI key in .env:  OPENAI_API_KEY=sk-...
python3 -m streamlit run app.py
```

Then open http://localhost:8501 in your browser.

You can also test the engine without Streamlit:

```bash
python3 code_review_agent.py buggy   # reviews the buggy sample
python3 code_review_agent.py clean   # reviews the clean sample
python3 code_review_agent.py my_file.py
```

## Try it first

Two one-click samples are built into the app:

- **🧪 Buggy sample** — 5 planted bugs: an unused import, a
  hardcoded API key, an off-by-one loop, a database query built by
  gluing strings (SQL injection), and an undefined name.
- **✅ Clean sample** — a small temperature converter with zero
  Critical findings.

## Files

| File | What it is |
|---|---|
| `code_review_agent.py` | The review engine (pyflakes + AST checks + LangChain review) |
| `app.py` | The Streamlit web app |
| `requirements.txt` | Python packages to install |
| `README.md` | This file |
| `.env.example` | Template for your `.env` file (key goes here) |
| `.gitignore` | Keeps `.env` and the virtual environment out of Git |

## Honest limits

- **Python only.** The static checks read Python code. Other
  languages are not checked — the app will try to read them as
  Python and report a syntax error.
- **Suggestions only.** Nothing is fixed or rewritten for you. You
  decide what to change.
- **Static checks cannot run your code.** They find undefined names
  and risky patterns, but not bugs that only appear with real data —
  for those, run the code and read the error message.
- **The AI review can be wrong.** It reads the same code you do, and
  it can miss things or flag something that is fine. Treat it as a
  second pair of eyes, not the truth.
- **AI review needs your own OpenAI key** in `.env`. Without it, the
  review is static checks only — and the app says so.
- **Your code stays on your computer.** Nothing is uploaded anywhere
  by this app (except to OpenAI, when the AI review is on).
- **Your `.env` file is never pushed to GitHub.** It is in
  `.gitignore` — check before you push that it is not listed by
  `git status`.
