# AI Code Review Agent — Project 3 of the roadmap
# ============================================================
# What this file does, in plain English:
#
#   You paste Python code (or upload a .py file) and this agent
#   reviews it — in plain language, suggestions only. It NEVER
#   changes your code. Every finding comes from a real check:
#
#   1. PYFLAKES — a well-known Python checker that reads your code
#      without running it. It finds real errors like undefined
#      names, unused imports, and variables used before they are set.
#   2. AST CHECKS — Python's built-in `ast` module reads the code's
#      structure (its "tree") and this file walks that tree looking
#      for risky patterns: eval/exec, hardcoded secrets, database
#      queries built by gluing strings together, bare `except:`,
#      mutable default arguments, off-by-one loops, missing
#      docstrings, very long functions, and more.
#   3. LLM REVIEW (optional) — if your OpenAI key is in `.env`,
#      LangChain + gpt-4o-mini reads the code too and adds a deeper
#      review. Clearly labelled as AI-written. No key = static
#      checks only. The agent NEVER pretends the AI reviewed your
#      code when it did not.
#
#   Findings are grouped by severity:
#     Critical  — will crash, or is a real security hole. Fix first.
#     Warning   — probably a bug, or risky. Worth fixing soon.
#     Suggestion — style or clarity. Makes the code nicer to read.
#
#   NO fake "quality percentage" is shown anywhere. The summary is
#   just the counts (e.g. 2 Critical, 1 Warning, 3 Suggestions) plus
#   one plain-language verdict.
#
# The LangChain ideas you are learning here (same as the news and
# social agents):
#   * PromptTemplate — a fill-in-the-blanks prompt.
#   * ChatOpenAI     — the language model (the "brain"). Needs your
#     OPENAI_API_KEY in a .env file. Without a key, the agent still
#     works — static checks only.
#   * StrOutputParser — turns the model's reply into plain text.
#   * Chain          — prompt | model | parser.

import ast
import os
import re
import sys
from datetime import datetime, timezone

from dotenv import load_dotenv

# Load the .env file (if it exists) so OPENAI_API_KEY is available.
# The .env file stays on your computer only — it is never uploaded.
load_dotenv()

# ------------------------------------------------------------------
# SAMPLES — one clean, one deliberately buggy (5 planted bugs)
# ------------------------------------------------------------------
# The buggy sample plants exactly these 5 bugs:
#   1. Unused import: `import json` is never used.
#   2. Hardcoded secret: a real-looking API key written in the code.
#   3. Off-by-one: range(len(numbers) + 1) reads one past the end.
#   4. SQL injection: a database query built by gluing strings.
#   5. Undefined name: `result` is printed but never created.
BUGGY_SAMPLE = '''import json  # BUG 1: imported but never used

API_KEY = "sk-live-9f8e7d6c5b4a"  # BUG 2: secret written in the code

def average(numbers):
    total = 0
    for i in range(len(numbers) + 1):  # BUG 3: one past the end
        total += numbers[i]
    return total / len(numbers)


def find_user(user_id):
    query = "SELECT * FROM users WHERE id = " + user_id  # BUG 4: SQL injection
    return query


print(average([10, 20, 30]))
print(result)  # BUG 5: `result` was never created
'''

CLEAN_SAMPLE = '''"""Convert temperatures between Celsius and Fahrenheit."""


def celsius_to_fahrenheit(celsius):
    """Convert a Celsius temperature to Fahrenheit."""
    return celsius * 9 / 5 + 32


def main():
    """Print a small table of conversions."""
    for celsius in [0, 20, 37]:
        print(f"{celsius} C = {celsius_to_fahrenheit(celsius):.1f} F")


if __name__ == "__main__":
    main()
'''

# ------------------------------------------------------------------
# FINDINGS — one dict per problem found
# ------------------------------------------------------------------
#   severity: "Critical" | "Warning" | "Suggestion"
#   line:     line number in the code (1-based)
#   check:    which check found it (e.g. "pyflakes F821")
#   issue:    what is wrong, in plain words
#   fix:      what to do about it, in plain words
def _finding(severity, line, check, issue, fix):
    return {
        "severity": severity,
        "line": int(line) if line else 0,
        "check": check,
        "issue": issue,
        "fix": fix,
    }


# ------------------------------------------------------------------
# STEP 1 — PYFLAKES (real errors: undefined names, unused imports...)
# ------------------------------------------------------------------
# How bad is each pyflakes finding? (Class names come from the
# pyflakes message objects themselves — pyflakes 4.x prints no
# F-codes in its text output, so we read the class name instead.)
#   UndefinedName, UndefinedLocal, DuplicateArgument -> Critical
#   (the code will crash or cannot run at all).
#   Redefinition, ImportShadowedByLoopVar, ImportStar*,
#   CompareWith*, StringDotFormat* -> Warning.
#   UnusedImport, UnusedVariable -> Suggestion (harmless, tidy up).
# Anything else defaults to Warning — never silently dropped.
PYFLAKES_SEVERITY = {
    "UndefinedName": "Critical",
    "UndefinedLocal": "Critical",
    "DuplicateArgument": "Critical",
    "Redefinition": "Warning",
    "RedefinedWhileUnused": "Warning",
    "ImportShadowedByLoopVar": "Warning",
    "ImportStarUsed": "Warning",
    "ImportStarUsage": "Warning",
    "ImportStarNotPermitted": "Warning",
    "UnusedImport": "Suggestion",
    "UnusedVariable": "Suggestion",
    "InvalidEscapeSequence": "Suggestion",
}


class _CollectingReporter:
    """A tiny stand-in for pyflakes' Reporter that keeps the message
    objects instead of printing them, so we get the real line number,
    message class and text for every finding."""

    def __init__(self):
        self.messages = []
        self.syntax_errors = []

    def unexpectedError(self, filename, msg):
        self.syntax_errors.append((0, f"unexpected error: {msg}"))

    def syntaxError(self, filename, msg, lineno, offset, text):
        self.syntax_errors.append((lineno or 0, msg))

    def flake(self, message):
        self.messages.append(message)


def _run_pyflakes(code):
    """Run pyflakes on `code` and return a list of findings.

    Every finding carries its real class, line number and message
    straight from the pyflakes message object — nothing is guessed
    from text.
    """
    findings = []
    try:
        from pyflakes.api import check as pyflakes_check
    except ImportError:
        return [_finding(
            "Warning", 0, "pyflakes",
            "pyflakes is not installed, so the undefined-name and "
            "unused-import checks were skipped.",
            "Run: pip install pyflakes",
        )]

    reporter = _CollectingReporter()
    try:
        pyflakes_check(code, "<pasted code>", reporter)
    except Exception as exc:  # pyflakes itself should not crash a review
        return [_finding("Warning", 0, "pyflakes",
                         f"pyflakes could not run ({exc}).",
                         "Check the code is valid Python and try again.")]

    # Syntax errors: Python cannot even read the code — Critical.
    for lineno, msg in reporter.syntax_errors:
        findings.append(_finding(
            "Critical", lineno, "pyflakes (syntax error)",
            f"Python cannot even read this code: {msg}",
            "Fix the syntax error on this line first — nothing "
            "else can be checked until the code parses.",
        ))

    for message in reporter.messages:
        cls = type(message).__name__
        severity = PYFLAKES_SEVERITY.get(cls, "Warning")
        try:
            text = message.message % message.message_args
        except Exception:
            text = str(message)
        text = text[0].upper() + text[1:] if text else text
        findings.append(_finding(
            severity, message.lineno, f"pyflakes ({cls})",
            text, _pyflakes_fix(cls, text),
        ))
    return findings


def _pyflakes_fix(cls, message):
    """A plain-language fix for a pyflakes finding."""
    if cls == "UndefinedName":
        return ("Create the variable before you use it, or fix the "
                "spelling — it is probably a typo.")
    if cls == "UndefinedLocal":
        return ("Move the assignment above the first use, or rename "
                "one of the two variables.")
    if cls == "UnusedImport":
        return "Delete the import if the code does not need it."
    if cls == "UnusedVariable":
        return ("Use the variable, or delete it if it is left over "
                "from an earlier edit.")
    if cls in ("Redefinition", "RedefinedWhileUnused"):
        return ("Two things share one name — rename one of them so "
                "each name means one thing.")
    if cls == "ImportShadowedByLoopVar":
        return ("The loop variable hides an imported name — rename "
                "the loop variable.")
    if cls.startswith("ImportStar"):
        return ("Import only the names you need, by name, instead of "
                "`import *`.")
    if cls == "InvalidEscapeSequence":
        return ("Use a raw string (r\"...\") or double the backslash "
                "so the escape sequence is what you meant.")
    return "Read the message above and fix what it describes."


# ------------------------------------------------------------------
# STEP 2 — AST CHECKS (risky patterns, read from the code's tree)
# ------------------------------------------------------------------
# Variable names that suggest a secret. A string written next to one
# of these names is treated as a hardcoded secret.
SECRET_NAME = re.compile(
    r"(password|passwd|pwd|secret|api[_-]?key|access[_-]?key|token|private[_-]?key)",
    re.IGNORECASE,
)
# A string that looks like a key even without a telling name.
SECRET_VALUE = re.compile(
    r"^(sk-[A-Za-z0-9]{8,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,}|"
    r"xox[baprs]-[A-Za-z0-9-]{10,})$"
)
SQL_KEYWORD = re.compile(
    r"\b(SELECT|INSERT|UPDATE|DELETE|DROP|WHERE)\b", re.IGNORECASE)


class _AstChecker(ast.NodeVisitor):
    """Walk the code tree and collect findings. One method per check."""

    def __init__(self, lines):
        self.lines = lines
        self.findings = []
        self._in_with = 0  # how deep we are inside a `with` block

    def _add(self, severity, node, check, issue, fix):
        lineno = getattr(node, "lineno", 0)
        self.findings.append(
            _finding(severity, lineno, check, issue, fix))

    # -- eval / exec: running code from a string -------------------
    def visit_Call(self, node):
        func = node.func
        name = ""
        if isinstance(func, ast.Name):
            name = func.id
        elif isinstance(func, ast.Attribute):
            name = func.attr
        if name in ("eval", "exec"):
            self._add(
                "Critical", node, "ast: eval/exec",
                f"`{name}(...)` runs code from a string. If any part of "
                "that string comes from a user or a file, they can run "
                "any code they want on your computer.",
                "Do not use eval/exec on text you did not write "
                "yourself. Parse the text instead (for example, use "
                "`ast.literal_eval` for simple values, or `int()` / "
                "`float()` for numbers).")
        elif name == "system" and isinstance(func, ast.Attribute):
            self._add(
                "Warning", node, "ast: os.system",
                "`os.system(...)` runs a shell command. Text glued "
                "into that command can break out and run other commands.",
                "Use `subprocess.run([...])` with a list of arguments "
                "and `shell=False` instead.")
        elif name in ("Popen", "run", "call") and any(
                kw.arg == "shell" and isinstance(kw.value, ast.Constant)
                and kw.value.value for kw in node.keywords):
            self._add(
                "Warning", node, "ast: shell=True",
                "`subprocess` was called with `shell=True`. Text glued "
                "into that command can break out and run other commands.",
                "Pass the command as a list (for example "
                "`[\"ls\", folder]`) and leave `shell=False`.")
        # -- open() outside a `with` block -------------------------
        if name == "open" and self._in_with == 0:
            self._add(
                "Suggestion", node, "ast: open() without with",
                "`open(...)` without a `with` block can leave the file "
                "open if something goes wrong before `.close()`.",
                "Use `with open(...) as f:` so Python closes the file "
                "for you, even if an error happens.")
        # -- SQL query built by gluing strings ----------------------
        if name == "execute" and node.args:
            arg = node.args[0]
            if self._is_glued_string(arg):
                self._add(
                    "Critical", node, "ast: SQL injection",
                    "This database query is built by gluing strings "
                    "together. A value containing a quote can change "
                    "the query and read or delete data it should not.",
                    "Use a placeholder instead, for example "
                    "`cursor.execute(\"SELECT ... WHERE id = ?\", "
                    "(user_id,))` — never glue values into the query.")
        self.generic_visit(node)

    def _is_glued_string(self, node):
        """True if a value is a string glued to something else."""
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return True  # "text" + variable
        if isinstance(node, ast.JoinedStr):
            return True  # f"...{variable}..."
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr == "format":
                return True  # "...".format(variable)
        return False

    # -- track `with` blocks so open() inside one is fine -----------
    def visit_With(self, node):
        self._in_with += 1
        self.generic_visit(node)
        self._in_with -= 1

    # -- hardcoded secrets -------------------------------------------
    def visit_Assign(self, node):
        targets = []
        for t in node.targets:
            if isinstance(t, ast.Name):
                targets.append(t.id)
        value = node.value
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            text = value.value
            if any(SECRET_NAME.search(t) for t in targets) and len(text) >= 4:
                self._add(
                    "Critical", node, "ast: hardcoded secret",
                    f"A secret is written directly in the code "
                    f"({targets[0]} = \"{text[:12]}...\"). Anyone who "
                    "sees this file — including in a GitHub repo — can "
                    "use it.",
                    "Move the secret into a `.env` file and read it "
                    "with `os.environ.get(...)`. Then change the secret "
                    "itself, because this one is already exposed.")
            elif SECRET_VALUE.match(text):
                self._add(
                    "Critical", node, "ast: hardcoded secret",
                    "This string looks like a real API key written "
                    "directly in the code.",
                    "Move it into a `.env` file and read it with "
                    "`os.environ.get(...)`, then change the key.")
        # SQL text glued to a variable, even outside .execute()
        if isinstance(value, ast.BinOp) and isinstance(value.op, ast.Add):
            for side in (value.left, value.right):
                if (isinstance(side, ast.Constant)
                        and isinstance(side.value, str)
                        and SQL_KEYWORD.search(side.value)):
                    self._add(
                        "Critical", node, "ast: SQL injection",
                        "A database query is built by gluing a string "
                        "to a variable. A value containing a quote can "
                        "change the query and read or delete data it "
                        "should not.",
                        "Use a placeholder instead, for example "
                        "`cursor.execute(\"SELECT ... WHERE id = ?\", "
                        "(user_id,))` — never glue values into the query.")
                    break
        self.generic_visit(node)

    # -- bare except: / except Exception: -----------------------------
    def visit_ExceptHandler(self, node):
        if node.type is None:
            self._add(
                "Warning", node, "ast: bare except",
                "A bare `except:` catches everything — including "
                "typing mistakes and Ctrl+C — and hides the real error.",
                "Catch the specific error you expect, for example "
                "`except ValueError:`.")
        elif (isinstance(node.type, ast.Name)
                and node.type.id == "Exception"):
            self._add(
                "Suggestion", node, "ast: broad except",
                "`except Exception:` catches almost every error, so "
                "real bugs can hide silently.",
                "Catch the specific error you expect, for example "
                "`except ValueError:`.")
        self.generic_visit(node)

    # -- mutable default arguments ------------------------------------
    def visit_FunctionDef(self, node):
        for default in node.args.defaults:
            if isinstance(default, (ast.List, ast.Dict, ast.Set)):
                self._add(
                    "Warning", node, "ast: mutable default",
                    f"`{node.name}` uses a list/dict/set as a default "
                    "value. Python creates that default ONCE, so every "
                    "call shares the same one and changes leak between calls.",
                    "Use `None` as the default and create a fresh one "
                    "inside, for example `def f(items=None): "
                    "items = items or []`.")
                break
        # -- very long functions --------------------------------------
        if node.end_lineno and node.lineno:
            length = node.end_lineno - node.lineno + 1
            if length > 50:
                self._add(
                    "Suggestion", node, "ast: long function",
                    f"`{node.name}` is {length} lines long. Long "
                    "functions are hard to read, test and fix.",
                    "Split it into two or three smaller functions, "
                    "each doing one job, with a clear name.")
        # -- missing docstrings ---------------------------------------
        if ast.get_docstring(node) is None:
            self._add(
                "Suggestion", node, "ast: missing docstring",
                f"`{node.name}` has no docstring, so a reader has to "
                "read the whole function to learn what it does.",
                "Add one short line under the `def` line, for example "
                "`\"\"\"Return the average of a list of numbers.\"\"\"`.")
        self.generic_visit(node)

    visit_AsyncFunctionDef = visit_FunctionDef

    # -- off-by-one: range(len(x) + n) --------------------------------
    def visit_For(self, node):
        it = node.iter
        if (isinstance(it, ast.Call)
                and isinstance(it.func, ast.Name)
                and it.func.id == "range"
                and it.args):
            first = it.args[0]
            # range(len(x) + n) — one argument: len(x) plus a number.
            # The loop then reads index len(x), one past the end.
            if (isinstance(first, ast.BinOp)
                    and isinstance(first.op, ast.Add)
                    and isinstance(first.left, ast.Call)
                    and isinstance(first.left.func, ast.Name)
                    and first.left.func.id == "len"
                    and isinstance(first.right, ast.Constant)
                    and isinstance(first.right.value, int)
                    and first.right.value >= 1):
                if first.left.args and isinstance(first.left.args[0], ast.Name):
                    index_text = f"`len({first.left.args[0].id})`"
                else:
                    index_text = "the list's length"
                self._add(
                    "Warning", node, "ast: off-by-one",
                    f"This loop runs `range(len(...) + "
                    f"{first.right.value})`, so the last step reads "
                    f"index {index_text} — one past the end — and the "
                    "code will crash with an IndexError.",
                    "Use `range(len(...))` on its own, or better, loop "
                    "over the list directly: `for item in ...`.")
        self.generic_visit(node)

    # -- == None / is True / is 1 --------------------------------------
    def visit_Compare(self, node):
        for op, comp in zip(node.ops, node.comparators):
            if isinstance(op, ast.Eq) and isinstance(comp, ast.Constant) \
                    and comp.value is None:
                self._add(
                    "Warning", node, "ast: == None",
                    "`== None` works but can be fooled by objects that "
                    "define their own `==`.",
                    "Use `is None` (and `is not None`) instead.")
            if isinstance(op, (ast.Is, ast.IsNot)) and isinstance(comp, ast.Constant) \
                    and isinstance(comp.value, (bool, int, str)) \
                    and not isinstance(comp.value, type(None)):
                self._add(
                    "Warning", node, "ast: is with a value",
                    f"`is` checks identity, not equality — use it for "
                    f"None only, not for `{comp.value!r}`.",
                    "Use `==` to compare values, and keep `is` for "
                    "`None`.")
        self.generic_visit(node)

    # -- assert used for checks ---------------------------------------
    def visit_Assert(self, node):
        self._add(
            "Suggestion", node, "ast: assert",
            "`assert` disappears when Python runs with the -O flag, "
            "so it is not a real check.",
            "If this guards real input, raise an error instead, for "
            "example `if not value: raise ValueError(...)`.")
        self.generic_visit(node)


def _run_ast_checks(code):
    """Run the AST checks. Returns (findings, parse_error_or_None)."""
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        # A syntax error was already reported by pyflakes — say so once
        # and skip the tree walk, which cannot run on broken code.
        return [], (f"line {exc.lineno}: {exc.msg}" if exc.lineno else str(exc))
    lines = code.splitlines()
    checker = _AstChecker(lines)
    checker.visit(tree)
    # Module docstring: only flag it when the file is more than a
    # couple of lines (a 3-line script does not need one).
    if len(lines) > 10 and ast.get_docstring(tree) is None:
        checker.findings.append(_finding(
            "Suggestion", 1, "ast: missing docstring",
            "The file has no docstring at the top, so a reader cannot "
            "tell at a glance what it is for.",
            "Add one short line at the top, for example "
            "\"\"\"Convert temperatures between units.\"\"\"."))
    return checker.findings, None


# ------------------------------------------------------------------
# STEP 3 — PUT IT TOGETHER
# ------------------------------------------------------------------
SEVERITY_ORDER = {"Critical": 0, "Warning": 1, "Suggestion": 2}


def review_code(code, filename="<pasted code>"):
    """Review `code` with the static checks.

    Returns a dict with everything the app needs:
      filename, generated_at, findings (sorted: Critical first, then
      by line), counts {Critical, Warning, Suggestion}, verdict (one
      plain-language line), syntax_error (or ""), llm_available.
    """
    code = code or ""
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    findings = _run_pyflakes(code)
    ast_findings, syntax_error = _run_ast_checks(code)
    findings.extend(ast_findings)

    # De-duplicate: the same line + same message twice is one finding.
    seen = set()
    unique = []
    for f in findings:
        key = (f["line"], f["check"], f["issue"])
        if key not in seen:
            seen.add(key)
            unique.append(f)
    unique.sort(key=lambda f: (SEVERITY_ORDER[f["severity"]], f["line"]))

    counts = {"Critical": 0, "Warning": 0, "Suggestion": 0}
    for f in unique:
        counts[f["severity"]] += 1

    if syntax_error:
        verdict = ("This code does not run yet — fix the syntax error "
                   "first, then review it again.")
    elif counts["Critical"] > 0:
        verdict = (f"{counts['Critical']} critical problem(s) need "
                   "fixing first — the code may crash or leak a secret.")
    elif counts["Warning"] > 0:
        verdict = ("No crashes found, but there are warnings worth "
                   "fixing before you share this code.")
    elif counts["Suggestion"] > 0:
        verdict = ("Looks solid — only small tidy-ups left, nothing "
                   "that would break anything.")
    else:
        verdict = "Looks clean — no problems found by these checks."

    return {
        "filename": filename,
        "generated_at": generated_at,
        "findings": unique,
        "counts": counts,
        "verdict": verdict,
        "syntax_error": syntax_error or "",
        "llm_available": bool(os.environ.get("OPENAI_API_KEY")),
    }


# ------------------------------------------------------------------
# STEP 4 — THE LANGCHAIN REVIEWER (only with an OpenAI key)
# ------------------------------------------------------------------
REVIEW_PROMPT = """You are a friendly code reviewer helping a Python learner.
Review the Python code below and list every real problem you find.

Code:
{code}

Rules:
- Only report problems that are really in the code. Never invent one.
- Reply with ONE finding per line, in exactly this format:
  SEVERITY | LINE NUMBER | WHAT IS WRONG | SUGGESTED FIX
- SEVERITY is Critical, Warning, or Suggestion.
- Critical = will crash or is a security hole. Warning = probably a
  bug or risky. Suggestion = style or clarity only.
- Keep each part short and in plain simple English.
- If the code is clean, reply with exactly: CLEAN
- Do not add any other text, headings, or explanations.
"""


def build_review_chain():
    """Build the LangChain review chain.

    Returns the chain, or None when there is no OpenAI key.
    The import is done INSIDE this function so the file still works
    (static checks) on a computer without langchain-openai.
    """
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        return None
    try:
        from langchain_core.output_parsers import StrOutputParser
        from langchain_core.prompts import PromptTemplate
        from langchain_openai import ChatOpenAI
    except ImportError as exc:
        print(f"  [note] LangChain OpenAI package missing ({exc}) — static checks only.")
        return None

    prompt = PromptTemplate.from_template(REVIEW_PROMPT)
    llm = ChatOpenAI(model="gpt-4o-mini", temperature=0.2, api_key=api_key)
    parser = StrOutputParser()
    chain = prompt | llm | parser  # data flows: prompt -> model -> text
    return chain


def llm_review(chain, code):
    """Run the AI review on `code`.

    Returns (findings, raw_text, error). findings is a list of the
    same finding dicts as the static checks (check = "AI review").
    Lines the model did not format correctly are ignored for the
    list, but the raw text is still returned so nothing is hidden.
    """
    if chain is None:
        return [], "", "No OpenAI key — AI review is off."
    try:
        raw = chain.invoke({"code": code[:12000]})
    except Exception as exc:
        return [], "", f"AI review failed ({exc}) — static checks still apply."
    raw = (raw or "").strip()
    if raw.upper().startswith("CLEAN"):
        return [], raw, ""
    findings = []
    pattern = re.compile(
        r"^(Critical|Warning|Suggestion)\s*\|\s*(\d+)\s*\|\s*(.+?)\s*\|\s*(.+)$")
    for line in raw.splitlines():
        m = pattern.match(line.strip())
        if m:
            findings.append(_finding(
                m.group(1), int(m.group(2)), "AI review",
                m.group(3).strip(), m.group(4).strip()))
    findings.sort(key=lambda f: (SEVERITY_ORDER[f["severity"]], f["line"]))
    return findings, raw, ""


# ------------------------------------------------------------------
# STEP 5 — COMMAND-LINE RUN (so you can test without Streamlit)
# ------------------------------------------------------------------
if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "buggy"
    if which == "clean":
        code, name = CLEAN_SAMPLE, "clean sample"
    elif which == "buggy":
        code, name = BUGGY_SAMPLE, "buggy sample"
    else:
        with open(which, encoding="utf-8") as fh:
            code = fh.read()
        name = which

    print(f"Reviewing: {name}\n")
    result = review_code(code, name)
    print(f"Verdict: {result['verdict']}")
    print(f"Counts: {result['counts']}\n")
    for f in result["findings"]:
        print(f"[{f['severity']}] line {f['line']} ({f['check']})")
        print(f"  Issue: {f['issue']}")
        print(f"  Fix:   {f['fix']}")
    if result["syntax_error"]:
        print(f"\nSyntax error: {result['syntax_error']}")
    print(f"\nAI review available: {result['llm_available']} "
          "(needs OPENAI_API_KEY in .env)")
    if result["llm_available"]:
        chain = build_review_chain()
        ai_findings, raw, error = llm_review(chain, code)
        if error:
            print(f"AI review error: {error}")
        else:
            print(f"AI review found {len(ai_findings)} finding(s).")
            for f in ai_findings:
                print(f"  [AI {f['severity']}] line {f['line']}: {f['issue']}")
