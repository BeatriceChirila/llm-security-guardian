"""
Scans a repository with the trained Model 4 classifier and returns findings in the format used by app.py.

A line is reported when 1 - P(SAFE) >= threshold,
and its category is the most probable non-safe class. The threshold is chosen during
training (stored in <model>.json next to the model) and can be overridden.
"""
import ast
import json
import os
import re
import warnings

import joblib
from scipy.sparse import csr_matrix, hstack

EXTENSIONS = (".py", ".ts", ".tsx", ".js", ".jsx")
SKIP_DIRS = {".git", "node_modules", "venv", ".venv", "__pycache__", "dist", "build"}
CONTEXT = 1               # neighbouring lines on each side of the analysed line (3-line sliding window)
DEFAULT_THRESHOLD = 0.35   # used only if the model has no <model>.json metadata

# Words that give the answer away
HINT = re.compile(r"(vulnerab|insecure|unsafe|exploit|secure|safe|fix|bad|good|danger|risk|malicious|attack|inject)")

SEVERITY = {
    "LLM01": "High", "LLM02": "Critical", "LLM03": "Medium", "LLM04": "Medium",
    "LLM05": "Critical", "LLM06": "High", "LLM07": "High", "LLM08": "High",
    "LLM09": "Low", "LLM10": "Medium",
}
EXPLANATION = {
    "LLM01": "User input appears to be concatenated into the prompt without separation or sanitisation.",
    "LLM02": "Secrets or sensitive data may be exposed to the model or in responses.",
    "LLM03": "Unpinned or unverified model, plugin or dependency.",
    "LLM04": "Untrusted data may be used for training, fine-tuning or retrieval.",
    "LLM05": "LLM output appears to be passed to a dangerous sink (eval, shell, SQL, HTML).",
    "LLM06": "Agent/tool has broad permissions or no human approval step.",
    "LLM07": "System prompt appears to contain credentials or business logic.",
    "LLM08": "Vector store/RAG without access control or tenant isolation.",
    "LLM09": "Model output is used without verification.",
    "LLM10": "Missing token cap, timeout or rate limit on model calls.",
}
FIX = {
    "LLM01": "Send user input as a separate message and sanitise/validate it.",
    "LLM02": "Load secrets from environment variables and redact PII before sending.",
    "LLM03": "Pin versions/hashes and load models from verified sources.",
    "LLM04": "Validate and provenance-check all training/retrieval data.",
    "LLM05": "Never execute model output directly; validate and encode it first.",
    "LLM06": "Apply least privilege and require human approval for risky actions.",
    "LLM07": "Keep secrets and sensitive logic out of prompts.",
    "LLM08": "Add per-tenant access control and filtering to the vector store.",
    "LLM09": "Add verification/grounding and show uncertainty to users.",
    "LLM10": "Add max_tokens, timeouts and rate limiting.",
}


def lang_of(path_or_lang):
    """'python' for .py / 'python', anything else is treated as JS/TS."""
    s = str(path_or_lang).lower()
    return "python" if s.endswith(".py") or s == "python" else "typescript"


def _string_statement_lines(code):
    """Line numbers (1-indexed) of docstrings / bare string statements in Python code.

    These are documentation, not behaviour.
    Strings that are assigned or passed (SYSTEM_PROMPT = \"\"\"...\"\"\") are kept.
    """
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return set()
    lines = set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
                and isinstance(node.value.value, str)):
            lines.update(range(node.lineno, (node.end_lineno or node.lineno) + 1))
    return lines


def strip_comments(code, lang="python"):
    marker = "#" if lang == "python" else "//"
    doc_lines = _string_statement_lines(code) if lang == "python" else set()
    out, in_block = [], False
    for lineno, line in enumerate(code.split("\n"), start=1):
        if lineno in doc_lines:
            out.append("")
            continue
        s = line.strip()
        if lang != "python":
            if in_block:
                out.append("")
                if "*/" in s:
                    in_block = False
                continue
            if s.startswith("/*"):
                out.append("")
                if "*/" not in s:
                    in_block = True
                continue
        if s.startswith(marker):
            out.append("")
            continue
        m = re.search(r"\s" + re.escape(marker) + r"\s.*$", line)  # trailing comment with a giveaway word
        if m and HINT.search(m.group(0)):
            line = line[:m.start()]
        out.append(line)
    return "\n".join(out)


def make_windows(code, lang="python"):
    """Yield (line_number_1_indexed, window_text) fed into the model."""
    lines = strip_comments(code, lang).split("\n")
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        yield i + 1, "\n".join(lines[max(0, i - CONTEXT): i + CONTEXT + 1])


def _iter_files(root):
    """Recursively search the directory for supported source files."""
    if os.path.isfile(root):
        yield root
        return
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for name in filenames:
            if name.endswith(EXTENSIONS):
                yield os.path.join(dirpath, name)


def load_threshold(model_path):
    """Loads the F1-optimal probability threshold saved during training."""
    meta_path = model_path + ".json"
    if os.path.exists(meta_path):
        with open(meta_path, encoding="utf-8") as fh:
            return float(json.load(fh).get("threshold", DEFAULT_THRESHOLD))
    return DEFAULT_THRESHOLD


def scan_repo(target, model_path="Models/model4.joblib", threshold=None):
    """Loads Model 4, encodes sliding windows, and returns sorted vulnerability findings."""
    data = joblib.load(model_path)
    clf = data["classifier"]
    vectorizer = data.get("vectorizer")
    normalize = data.get("normalize_embeddings", vectorizer is not None)

    from sentence_transformers import SentenceTransformer
    warnings.filterwarnings("ignore", category=UserWarning)
    embedder = SentenceTransformer(data["embedder_name"])

    classes = [str(c) for c in clf.classes_]
    safe_idx = classes.index("SAFE")

    if threshold is None:
        threshold = load_threshold(model_path)

    base = target if os.path.isdir(target) else os.path.dirname(target) or "."

    windows, meta = [], []
    for path in _iter_files(target):
        try:
            with open(path, encoding="utf-8", errors="ignore") as fh:
                code = fh.read()
        except OSError:
            continue
        rel = os.path.relpath(path, base)

        for lineno, window in make_windows(code, lang_of(path)):
            windows.append(window)
            meta.append((rel, lineno))

    if not windows:
        return []

    embs = embedder.encode(windows, normalize_embeddings=normalize, show_progress_bar=False)
    X = hstack([csr_matrix(embs), vectorizer.transform(windows)], format="csr") if vectorizer is not None else embs
    probas = clf.predict_proba(X)

    safe_probs = probas[:, safe_idx]
    non_safe = probas.copy()
    non_safe[:, safe_idx] = -1.0

    findings = []
    for (file, line), safe_p, p in zip(meta, safe_probs, non_safe):
        best_idx = int(p.argmax())
        best_p = float(p[best_idx])

        # Only flag if a specific vulnerability actually beats SAFE and passes the threshold
        if best_p <= safe_p or best_p < threshold:
            continue

        label = classes[best_idx]
        finding = {
            "file": file,
            "line": line,
            "category": label,
            "severity": SEVERITY.get(label, "Medium"),
            "explanation": EXPLANATION.get(label, ""),
            "fix": FIX.get(label, ""),
            "confidence": round(best_p, 2),
        }

        # Collapse sliding-window duplicates on consecutive lines of the same category
        if (findings
                and findings[-1]["file"] == file
                and findings[-1]["category"] == label
                and line - findings[-1]["line"] <= CONTEXT):
            if finding["confidence"] > findings[-1]["confidence"]:
                findings[-1] = finding
        else:
            findings.append(finding)

    findings.sort(key=lambda f: (f["file"], f["line"]))
    return findings