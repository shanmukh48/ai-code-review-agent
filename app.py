# AI Code Review Agent — Project 3 of the roadmap
# A Streamlit web app. Paste Python code or upload a .py file and get
# a code review in plain language — suggestions only, it never
# changes your code.
#
# How to run it (on your Mac):
#   python3 -m venv .venv
#   source .venv/bin/activate
#   pip install -r requirements.txt
#   cp .env.example .env   (then put your OpenAI key in .env — optional)
#   python3 -m streamlit run app.py
# Then open http://localhost:8501 in your browser.
#
# SUGGESTIONS ONLY — it reads your code and tells you what could be
# better. It never edits, fixes, or rewrites anything for you.

import os

import streamlit as st

from code_review_agent import (
    BUGGY_SAMPLE,
    CLEAN_SAMPLE,
    build_review_chain,
    llm_review,
    review_code,
)

st.set_page_config(page_title="AI Code Review Agent", page_icon="🔍")

st.title("🔍 AI Code Review Agent")
st.warning(
    "**Suggestions only — your code is never changed.** "
    "This agent reads Python code and explains, in plain language, "
    "what could be better: real bugs, style problems, and security "
    "spots. Every finding comes from an actual check (pyflakes plus "
    "Python's own code reader) — nothing is invented. Python only, "
    "for now."
)

# --- Which mode are we in? -----------------------------------------
has_key = bool(os.environ.get("OPENAI_API_KEY"))
if has_key:
    st.success(
        "AI review is ON — your OpenAI key was found, so the review "
        "below adds a deeper AI read (LangChain + gpt-4o-mini) on top "
        "of the static checks. AI findings are labelled 'AI review'."
    )
else:
    st.info(
        "Static checks only — no OpenAI key found in `.env`, so this "
        "review uses pyflakes + built-in code checks only. Add your "
        "key to `.env` to turn on the deeper AI review. Nothing here "
        "is AI-written."
    )

st.write(
    "Paste Python code below, or upload a `.py` file. Press the "
    "button and the agent reviews it. Built for learning — see "
    "`code_review_agent.py` for the commented code."
)

# --- Sidebar: what is happening under the hood ---------------------
st.sidebar.header("How it works")
st.sidebar.markdown(
    "1. **pyflakes** — a well-known Python checker. Finds undefined "
    "names, unused imports, and variables used before they are set.\\n"
    "2. **AST checks** — Python's built-in code reader walks the "
    "code's structure looking for risky patterns: eval/exec, "
    "hardcoded secrets, database queries built by gluing strings, "
    "bare `except:`, mutable default arguments, off-by-one loops, "
    "missing docstrings, and long functions.\\n"
    "3. **AI review (optional)** — LangChain + OpenAI gpt-4o-mini "
    "reads the code too, when a key is in `.env`. Labelled 'AI "
    "review', never mixed in with the static findings.\\n"
    "4. **Severity** — Critical (will crash, or a security hole), "
    "Warning (probably a bug, or risky), Suggestion (style or "
    "clarity).\\n"
    "5. **No fake score** — the summary is just the counts plus one "
    "plain-language verdict. There is no made-up 'quality "
    "percentage'."
)
st.sidebar.info(
    "Without an OpenAI key in your `.env` file, the review is "
    "static checks only — clearly labelled, never presented as "
    "AI-written."
)

# --- Inputs ---------------------------------------------------------
# Keep the pasted code in the session so the sample buttons can fill
# it in without wiping what you typed.
if "code_text" not in st.session_state:
    st.session_state["code_text"] = ""

col1, col2 = st.columns(2)
with col1:
    if st.button("🧪 Load buggy sample"):
        st.session_state["code_text"] = BUGGY_SAMPLE
        st.session_state["filename"] = "buggy sample (5 planted bugs)"
with col2:
    if st.button("✅ Load clean sample"):
        st.session_state["code_text"] = CLEAN_SAMPLE
        st.session_state["filename"] = "clean sample"

code = st.text_area(
    "Paste your Python code here",
    value=st.session_state["code_text"],
    height=300,
    key="code_area",
)
st.session_state["code_text"] = code

uploaded = st.file_uploader("…or upload a .py file", type=["py"])
filename = st.session_state.get("filename", "<pasted code>")
if uploaded is not None:
    code = uploaded.read().decode("utf-8", errors="replace")
    filename = uploaded.name
    st.session_state["code_text"] = code

# --- Run ------------------------------------------------------------
if st.button("🔍 Review my code", type="primary"):
    if not (code or "").strip():
        st.error("Paste some code first, upload a file, or load a sample.")
        st.stop()

    with st.spinner("Reviewing your code..."):
        result = review_code(code, filename)

    st.success(f"Review ready — generated {result['generated_at']}")

    # --- Summary: counts + verdict ----------------------------------
    counts = result["counts"]
    st.header("Summary")
    c1, c2, c3 = st.columns(3)
    c1.metric("🔴 Critical", counts["Critical"])
    c2.metric("🟡 Warning", counts["Warning"])
    c3.metric("🟢 Suggestion", counts["Suggestion"])
    st.write(f"**Verdict:** {result['verdict']}")
    if result["syntax_error"]:
        st.error(
            "The code has a syntax error: "
            f"{result['syntax_error']}. Fix that first — the checks "
            "below only cover the parts Python could read."
        )

    # --- Static findings, grouped by severity -----------------------
    st.header("Findings — static checks")
    if not result["findings"]:
        st.write("No problems found by the static checks. 🎉")
    else:
        for severity in ("Critical", "Warning", "Suggestion"):
            group = [f for f in result["findings"] if f["severity"] == severity]
            if not group:
                continue
            icon = {"Critical": "🔴", "Warning": "🟡", "Suggestion": "🟢"}[severity]
            st.subheader(f"{icon} {severity} ({len(group)})")
            for f in group:
                line = f"line {f['line']}" if f["line"] else "whole file"
                st.markdown(
                    f"**{line}** — {f['issue']}  \n"
                    f"*Check: {f['check']}*  \n"
                    f"**Fix:** {f['fix']}"
                )

    # --- AI review (only with a key) --------------------------------
    st.header("AI review")
    if not has_key:
        st.write(
            "Off — no OpenAI key in `.env`. The findings above are "
            "static checks only. Add your key to `.env` and re-run to "
            "get the deeper AI review."
        )
    else:
        chain = build_review_chain()
        with st.spinner("Asking the AI model to read your code..."):
            ai_findings, raw, error = llm_review(chain, code)
        if error:
            st.warning(error)
        elif not ai_findings and raw.strip().upper().startswith("CLEAN"):
            st.write("The AI model found nothing to add — it agrees the code looks clean.")
        else:
            st.write(
                "Written by AI (LangChain + OpenAI gpt-4o-mini). "
                "Check each one yourself — the model can be wrong."
            )
            for f in ai_findings:
                line = f"line {f['line']}" if f["line"] else "whole file"
                st.markdown(
                    f"**[AI {f['severity']}] {line}** — {f['issue']}  \n"
                    f"**Fix:** {f['fix']}"
                )
            if ai_findings:
                with st.expander("See the AI model's raw reply"):
                    st.text(raw)

    # --- Honest limits ----------------------------------------------
    st.header("Honest limits")
    st.markdown(
        "- **Python only.** The static checks read Python code. "
        "Other languages are not checked — the app will still try to "
        "read them as Python and report a syntax error.\n"
        "- **Suggestions only.** Nothing is fixed or rewritten for "
        "you. You decide what to change.\n"
        "- **Static checks cannot run your code.** They find "
        "undefined names and risky patterns, but not bugs that only "
        "appear with real data — for those, run the code and read the "
        "error message.\n"
        "- **The AI review can be wrong.** It reads the same code you "
        "do, and it can miss things or flag something that is fine. "
        "Treat it as a second pair of eyes, not the truth.\n"
        "- **AI review needs your own OpenAI key** in `.env`. "
        "Without it, the review is static checks only — and the app "
        "says so.\n"
        "- **Your code stays on your computer.** Nothing is uploaded "
        "anywhere by this app (except to OpenAI, when the AI review "
        "is on)."
    )
