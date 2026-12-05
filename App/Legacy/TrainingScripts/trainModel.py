"""
trainModel.py - Model 1 (TF-IDF + Linear / Chi2 / SVD / Ensemble) trained on master_dataset_hf.json.

Run from project root:
    python TrainingScripts/trainModel.py
"""
import argparse
import hashlib
import json
import os
import random
import re
import sys
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path

import joblib
import numpy as np
from sklearn.decomposition import TruncatedSVD
from sklearn.ensemble import VotingClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.feature_selection import SelectKBest, chi2
from sklearn.linear_model import LogisticRegression, SGDClassifier
from sklearn.metrics import accuracy_score, classification_report, f1_score, precision_recall_fscore_support
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.naive_bayes import ComplementNB
from sklearn.pipeline import FeatureUnion, Pipeline

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "cli"))

from cli.MLDetector import CONTEXT, lang_of, make_windows, strip_comments

SAFE_LABELS = {"none", "safe", ""}
TRIVIAL = re.compile(r"^(import\s|from\s+\S+\s+import\s|[\)\]\}\(\[\{,:;'\"`]*$|try:|else:|finally:|except\b)")
HF_VULN_MARKER = re.compile(
    r"(?i)(?:#|//).*(vulnerab|insecure|unsafe|injection|critical|attack|flaw|risk|danger|exploit|poison|leak|unbounded|no\s+validation|without\s+validation|raw\s+model)"
)
HF_RISKY_CALL = re.compile(
    r"(?i)(messages\.create|completions\.create|generate_content|invoke_model|eval\(|exec\(|subprocess|os\.system|cursor\.execute|PromptTemplate|ChatOpenAI)"
)
REPLACEMENTS = [
    ("prompt", ["user_query", "input_text", "user_prompt"]),
    ("messages", ["chat_history", "msg_list", "dialogue"]),
    ("openai", ["llm_client", "ai_client", "model_api"]),
    ("response", ["llm_res", "completion", "output_data"]),
]


def _norm(line):
    return re.sub(r"\s+", " ", line.strip())


def load_records(path):
    with open(path, encoding="utf-8") as f:
        text = f.read().strip()
    return json.loads(text) if text.startswith("[") else [json.loads(l) for l in text.splitlines() if l.strip()]


def _infer_hf_vulnerable_lines(code):
    """Infers actual vulnerable code lines in HuggingFace records where convert_to_json.py used [1,2,3] fallback."""
    lines = code.splitlines()
    vlines = set()
    for i, line in enumerate(lines, 1):
        if HF_VULN_MARKER.search(line):
            if not line.strip().startswith(("#", "//")):
                vlines.add(i)
            else:
                for j in range(i + 1, min(i + 8, len(lines) + 1)):
                    st = lines[j - 1].strip()
                    if st and not st.startswith(("#", "//", '"""', "'''")) and not TRIVIAL.match(st):
                        vlines.update(range(j, min(j + 3, len(lines) + 1)))
                        break
    if not vlines:
        for i, line in enumerate(lines, 1):
            st = line.strip()
            if HF_RISKY_CALL.search(line) and not st.startswith(("#", "//")) and not TRIVIAL.match(st):
                vlines.add(i)
    return vlines


def cleanup(records):
    seen, raw_files, notes = set(), [], Counter()
    flagged_in = defaultdict(set)

    for r in records:
        file_id = hashlib.md5(r["code"].encode("utf-8")).hexdigest()
        if file_id in seen:
            notes["duplicate files removed"] += 1
            continue
        seen.add(file_id)

        cats = r.get("categories") or []
        category = str(cats[0]) if cats else "SAFE"
        origin = r.get("origin", "")
        lang = lang_of(r.get("language", r.get("file_path", "python")))
        stripped_lines = strip_comments(r["code"], lang).split("\n")

        if category.strip().lower() in SAFE_LABELS:
            category, risky_lines = "SAFE", set()
        else:
            raw_lines = list(r.get("vulnerable_lines") or [])
            if origin == "huggingface" and raw_lines == [1, 2, 3]:
                risky_lines = _infer_hf_vulnerable_lines(r["code"]) or set(raw_lines)
                notes["hf files with refined vulnerable lines"] += 1
            else:
                risky_lines = set(raw_lines)
            for ln in risky_lines:
                if 1 <= ln <= len(stripped_lines):
                    nl = _norm(stripped_lines[ln - 1])
                    if nl and not TRIVIAL.match(nl):
                        flagged_in[nl].add(category)

        raw_files.append((r, file_id, category, origin, lang, stripped_lines, risky_lines))

    files = []
    for r, file_id, category, origin, lang, stripped_lines, risky_lines in raw_files:
        if category != "SAFE" and origin == "huggingface":
            clean_risky = {
                ln for ln in risky_lines
                if 1 <= ln <= len(stripped_lines)
                and _norm(stripped_lines[ln - 1])
                and not TRIVIAL.match(_norm(stripped_lines[ln - 1]))
                and len(flagged_in[_norm(stripped_lines[ln - 1])]) == 1
            }
            risky_lines = clean_risky or risky_lines
        if category != "SAFE" and not risky_lines:
            notes["files dropped (category but no marked lines)"] += 1
            continue

        files.append({
            "code": r["code"],
            "category": category,
            "risky_lines": risky_lines,
            "language": lang,
            "kind": "real" if origin == "real" else ("huggingface" if origin == "huggingface" else "synthetic"),
            "original_file": r.get("file_path", r.get("id", "?")),
            "file_id": file_id,
        })
    return files, notes


def make_examples(files, max_safe_per_file=10):
    """Chops input files into 3-line sliding windows."""
    texts, labels, file_ids, original_files, kinds, names = [], [], [], [], [], []
    for f in files:
        windows = list(make_windows(f["code"], f["language"]))
        if f["kind"] == "huggingface":
            if f["category"] == "SAFE":
                non_trivial = [(ln, txt) for ln, txt in windows if not TRIVIAL.match(_norm(txt))]
                pool = non_trivial or windows
                step = max(1, len(pool) // max_safe_per_file)
                selected = [(ln, txt, "SAFE") for ln, txt in pool[::step][:max_safe_per_file]]
            else:
                selected = [(ln, txt, f["category"]) for ln, txt in windows if ln in f["risky_lines"]]
        else:
            selected = [(ln, txt, f["category"] if ln in f["risky_lines"] else "SAFE") for ln, txt in windows]

        for line_number, text, lbl in selected:
            texts.append(text)
            labels.append(lbl)
            file_ids.append(f["file_id"])
            original_files.append(f["original_file"])
            kinds.append(f["kind"])
            names.append(f'{f["original_file"]}:{line_number}')
    return (np.array(texts, dtype=object), np.array(labels), np.array(file_ids),
            np.array(original_files), np.array(kinds), np.array(names))


def augment_train(texts, labels, seed=42):
    """Data augmentation on vulnerable training windows via variable renaming & spacing."""
    rng = random.Random(seed)
    out_x, out_y = list(texts), list(labels)
    for t, y in zip(texts, labels):
        if y == "SAFE":
            continue
        m = str(t)
        for src, opts in rng.sample(REPLACEMENTS, k=2):
            m = m.replace(src, rng.choice(opts))
        m = m.replace(" = ", "=") if rng.random() > 0.5 else m.replace(", ", ",")
        if m != t:
            out_x.append(m)
            out_y.append(y)
    return np.array(out_x, dtype=object), np.array(out_y)


def build_features(pruned=False):
    kw = {"min_df": 2, "max_df": 0.95, "max_features": 15000, "dtype": np.float32} if pruned else {}
    return FeatureUnion([
        ("characters", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), lowercase=True, sublinear_tf=True, **kw)),
        ("words", TfidfVectorizer(token_pattern=r"[A-Za-z_][A-Za-z0-9_]*|[^\sA-Za-z0-9_]", ngram_range=(1, 3), lowercase=True, sublinear_tf=True, **kw)),
    ])


def build_model(C=10, pruned=False):
    """Step 3 Baseline (pruned=False, C=10) or Step 4 Regularized LogReg (pruned=True, tuned C)."""
    return Pipeline([
        ("features", build_features(pruned=pruned)),
        ("classifier", LogisticRegression(C=C, max_iter=2000, class_weight="balanced", random_state=42)),
    ])


def decide(probabilities, classes, threshold):
    safe = classes.index("SAFE")
    how_risky = 1.0 - probabilities[:, safe]
    risky_only = probabilities.copy()
    risky_only[:, safe] = -1.0
    best_category = np.array(classes)[risky_only.argmax(1)]
    return np.where(how_risky >= threshold, best_category, "SAFE")


def show_scores(title, truth, answer):
    risky, flagged = truth != "SAFE", answer != "SAFE"
    precision, recall, _, _ = precision_recall_fscore_support(risky, flagged, average="binary", zero_division=0)
    right_cat = (answer[risky] == truth[risky]).mean() if risky.any() else float("nan")
    overall = f1_score(truth, answer, average="macro", zero_division=0)
    print(f"{title:<42} precision {precision:.2f} | recall {recall:.2f} | right category {right_cat:.2f} | overall F1 {overall:.2f}")


def evaluate_variant(model, X_tr, y_tr, X_val, y_val, X_te, y_te, tune_th=True):
    t0 = time.perf_counter()
    model.fit(X_tr, y_tr)
    train_s = time.perf_counter() - t0
    cls = [str(c) for c in model.classes_]

    th = 0.50
    if tune_th:
        val_p = model.predict_proba(X_val)
        th = float(max(np.linspace(0.35, 0.85, 21), key=lambda t: f1_score(y_val, decide(val_p, cls, t), average="macro", zero_division=0)))

    t1 = time.perf_counter()
    te_p = model.predict_proba(X_te)
    preds = decide(te_p, cls, th)
    pred_s = time.perf_counter() - t1

    with tempfile.NamedTemporaryFile(suffix=".joblib", delete=False) as f:
        tmp = f.name
    joblib.dump(model, tmp)
    size_kb = round(os.path.getsize(tmp) / 1024.0, 1)
    os.unlink(tmp)

    risky, flagged = y_te != "SAFE", preds != "SAFE"
    prec, rec, rf1, _ = precision_recall_fscore_support(risky, flagged, average="binary", zero_division=0)
    right_cat = float((preds[risky] == y_te[risky]).mean()) if risky.any() else 0.0
    return preds, {
        "threshold": round(th, 2),
        "accuracy": round(float(accuracy_score(y_te, preds)), 4),
        "macro_f1": round(float(f1_score(y_te, preds, average="macro", zero_division=0)), 4),
        "risk_precision": round(float(prec), 4),
        "risk_recall": round(float(rec), 4),
        "risk_f1": round(float(rf1), 4),
        "right_category": round(right_cat, 4),
        "size_kb": size_kb,
        "train_seconds": round(train_s, 3),
        "predict_seconds": round(pred_s, 4),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset", nargs="?", default=str(PROJECT_ROOT / "Dataset" / "master_dataset_hf.json"))
    ap.add_argument("--out", default=str(PROJECT_ROOT / "Models" / "model.joblib"))
    ap.add_argument("--report", default=str(PROJECT_ROOT / "Reports" / "model1_benchmark.json"))
    ap.add_argument("--folds", type=int, default=5)
    args = ap.parse_args()

    files, notes = cleanup(load_records(args.dataset))
    texts, labels, file_ids, original_files, kinds, names = make_examples(files)
    classes = sorted(set(labels))
    print(f"Loaded {len(files)} files ({len(labels)} windows) from {args.dataset}\nNotes: {dict(notes)}")
    print(f"Class distribution: {dict(Counter(map(str, labels)))}")

    # Group-aware split: Train (64%) / Val (16%) / Test (20%)
    outer = list(StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=42).split(texts, labels, groups=file_ids))
    tv_idx, test_idx = outer[0]
    inner = list(StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=42).split(texts[tv_idx], labels[tv_idx], groups=file_ids[tv_idx]))
    train_idx, val_idx = tv_idx[inner[0][0]], tv_idx[inner[0][1]]

    X_tr, y_tr = texts[train_idx], labels[train_idx]
    X_val, y_val = texts[val_idx], labels[val_idx]
    X_te, y_te = texts[test_idx], labels[test_idx]
    X_tr_aug, y_tr_aug = augment_train(X_tr, y_tr)
    print(f"Split -> Train: {len(X_tr)} (Aug: {len(X_tr_aug)}) | Val: {len(X_val)} | Test: {len(X_te)}\n")

    best_c = max((0.5, 1.0, 2.0, 5.0, 10.0), key=lambda c: f1_score(
        y_val, decide(build_model(C=c, pruned=True).fit(X_tr, y_tr).predict_proba(X_val), classes, 0.5), average="macro", zero_division=0
    ))
    print(f"[*] Best L2 regularization hyperparameter on Val: C={best_c}")

    variants = {
        "step3_baseline": (build_model(C=10, pruned=False), False, False, "high: linear n-gram weights + LIME"),
        "v1_regularized_logreg": (build_model(C=best_c, pruned=True), False, True, "high: pruned linear weights + LIME"),
        "v2_chi2_dim_reduction": (Pipeline([("features", build_features(True)), ("chi2", SelectKBest(chi2, k=5000)), ("classifier", LogisticRegression(C=best_c, max_iter=2000, class_weight="balanced", random_state=42))]), False, True, "high: top-5000 chi2 n-grams + LIME"),
        "v3_svd_dim_reduction": (Pipeline([("features", build_features(True)), ("svd", TruncatedSVD(n_components=100, random_state=42)), ("classifier", LogisticRegression(C=best_c, max_iter=2000, class_weight="balanced", random_state=42))]), False, True, "medium: 100 SVD latent components + LIME"),
        "v4_augmented_ensemble": (Pipeline([("features", build_features(True)), ("classifier", VotingClassifier([
            ("lr", LogisticRegression(C=best_c, max_iter=2000, class_weight="balanced", random_state=42)),
            ("sgd_elasticnet", SGDClassifier(loss="log_loss", penalty="elasticnet", alpha=1e-4, l1_ratio=0.15, class_weight="balanced", max_iter=2000, random_state=42)),
            ("cnb", ComplementNB(alpha=0.5)),
        ], voting="soft", weights=[2, 2, 1]))]), True, True, "medium-high: soft-voting ensemble + LIME"),
        "v5_augmented_logreg": (build_model(C=best_c, pruned=True), True, True, "high: compact linear weights + LIME"),
    }

    benchmark, preds_map = {}, {}
    for name, (mdl, use_aug, tune_th, interp) in variants.items():
        preds, stats = evaluate_variant(mdl, X_tr_aug if use_aug else X_tr, y_tr_aug if use_aug else y_tr, X_val, y_val, X_te, y_te, tune_th)
        stats["explainability"] = interp
        benchmark[name], preds_map[name] = stats, preds
        show_scores(f"{name} (th={stats['threshold']}, {stats['size_kb']}KB)", y_te, preds)

    candidates = [k for k in benchmark if k != "step3_baseline"]
    winner = max(candidates, key=lambda k: (benchmark[k]["macro_f1"], benchmark[k]["risk_f1"], -benchmark[k]["size_kb"]))
    win_th = benchmark[winner]["threshold"]
    print(f"\n[+] Selected Winner: {winner} (Macro-F1={benchmark[winner]['macro_f1']}, Size={benchmark[winner]['size_kb']} KB, th={win_th})")
    print(classification_report(y_te, preds_map[winner], zero_division=0))

    te_names = names[test_idx]
    tp_idx = np.where((y_te != "SAFE") & (preds_map[winner] == y_te))[0]
    fn_idx = np.where((y_te != "SAFE") & (preds_map[winner] == "SAFE"))[0]
    fp_idx = np.where((y_te == "SAFE") & (preds_map[winner] != "SAFE"))[0]
    print(f"Test examples -> TP: {len(tp_idx)} | FN: {len(fn_idx)} | FP: {len(fp_idx)}")
    for label_title, indices in (("TRUE POSITIVE", tp_idx[:2]), ("FALSE NEGATIVE", fn_idx[:2]), ("FALSE POSITIVE", fp_idx[:2])):
        for i in indices:
            print(f"[{label_title}] {te_names[i]} | real: {y_te[i]} | pred: {preds_map[winner][i]}\n{X_te[i]}\n---")

    win_mdl, win_aug, _, _ = variants[winner]
    fx, fy = augment_train(texts, labels) if win_aug else (texts, labels)
    win_mdl.fit(fx, fy)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(win_mdl, args.out)
    with open(args.out + ".json", "w", encoding="utf-8") as fh:
        json.dump({"threshold": win_th, "context": CONTEXT, "classes": classes, "selected_variant": winner, "best_C": best_c, "dataset": "Dataset/master_dataset_hf.json"}, fh, indent=2)

    Path(args.report).parent.mkdir(parents=True, exist_ok=True)
    with open(args.report, "w", encoding="utf-8") as fh:
        json.dump({"dataset": "Dataset/master_dataset_hf.json", "selected_variant": winner, "best_C": best_c, "threshold": win_th, "variants": benchmark}, fh, indent=2)
    print(f"[+] Saved optimized Model 1 to {args.out} and benchmark to {args.report}")


if __name__ == "__main__":
    main()
