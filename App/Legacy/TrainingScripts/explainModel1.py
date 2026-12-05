"""
explainModel1.py - LIME Explainability for Model 1 (TF-IDF + Linear/Ensemble).

Run from project root:
    python TrainingScripts/explainModel1.py
"""
import html
import os
import re
import joblib
import numpy as np
from sklearn.linear_model import Ridge


def explain_with_lime(pipeline, code, classes, num_features=6, num_samples=250):
    probs = pipeline.predict_proba([code])[0]
    safe_idx = classes.index("SAFE")
    non_safe = probs.copy()
    non_safe[safe_idx] = -1.0
    pred_idx = int(non_safe.argmax())

    tokens = list(dict.fromkeys(t for t in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", code) if len(t) > 1))
    d = max(1, len(tokens))
    rng = np.random.default_rng(42)
    masks = rng.integers(0, 2, size=(num_samples, d))
    masks[0, :] = 1

    perturbed = []
    for row in masks:
        p = code
        for j, tok in enumerate(tokens):
            if row[j] == 0:
                p = re.sub(r"\b" + re.escape(tok) + r"\b", " ", p)
        perturbed.append(p)

    y_local = pipeline.predict_proba(perturbed)[:, pred_idx]
    weights = np.exp(-((1.0 - masks.mean(axis=1)) ** 2) / 0.25)
    surrogate = Ridge(alpha=1.0, random_state=42).fit(masks, y_local, sample_weight=weights)
    order = np.argsort(np.abs(surrogate.coef_))[::-1][:num_features]
    return classes[pred_idx], float(1.0 - probs[safe_idx]), [(tokens[i], float(surrogate.coef_[i])) for i in order]


def main():
    import sys
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    model_path = "Models/model.joblib"
    print(f"[*] Incarcam Modelul 1 optimizat din {model_path}...")
    pipeline = joblib.load(model_path)
    classes = [str(c) for c in pipeline.classes_]

    examples = [
        ("exemplu_1_prompt_injection", 'user_query = request.args.get("prompt")\npayload = {"prompt": SYSTEM_PROMPT + "\\n" + user_query}'),
        ("exemplu_2_improper_output_eval", 'response = client.chat.completions.create(model="gpt-4", messages=messages)\neval(response.choices[0].message.content)'),
    ]
    os.makedirs("Reports", exist_ok=True)

    for name, code in examples:
        pred_label, risk, weights = explain_with_lime(pipeline, code, classes)
        print(f"\n=== Analiză LIME Model 1: {name} ===")
        print(f"Predicție: {pred_label} (Scor risc: {risk * 100:.2f}%)")
        for tok, w in weights:
            print(f"  {tok:20s} -> {w:+.4f}")

        rows = "".join(f"<tr><td><code>{html.escape(t)}</code></td><td>{w:+.4f}</td></tr>" for t, w in weights)
        html_path = f"Reports/lime_model1_{name}.html"
        with open(html_path, "w", encoding="utf-8") as fh:
            fh.write(f"<html><body style='font-family:sans-serif;margin:24px'><h2>LIME Model 1: {name} -> {pred_label} ({risk*100:.1f}%)</h2>"
                     f"<pre style='background:#1e293b;color:#fff;padding:12px'>{html.escape(code)}</pre>"
                     f"<table border='1' cellpadding='6' style='border-collapse:collapse'><tr><th>Token</th><th>Weight</th></tr>{rows}</table></body></html>")
        print(f"[+] Raport LIME salvat în: {html_path}")


if __name__ == "__main__":
    main()
