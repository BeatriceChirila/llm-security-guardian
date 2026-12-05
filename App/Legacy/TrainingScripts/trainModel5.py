"""
trainModel5.py - Model 5: GraphCodeBERT embeddings + SVM RBF.

Run from the project root:
    python TrainingScripts/trainModel5.py
"""
import argparse
import json
import os
import tempfile
import time
from collections import Counter
from pathlib import Path

import joblib
import numpy as np
from sentence_transformers import SentenceTransformer
from sklearn.decomposition import PCA
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, classification_report, f1_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.svm import SVC
from sklearn.ensemble import VotingClassifier


SAFE_LABELS = {"none", "safe", ""}


def load_data(file_path):
    print(f"[*] Încărcăm datele din {file_path}...")
    with open(file_path, "r", encoding="utf-8") as f:
        dataset = json.load(f)

    texts = []
    labels = []
    for item in dataset:
        code = item.get("code", "")
        categories = item.get("categories") or []
        label = str(categories[0]) if categories else "SAFE"
        if label.strip().lower() in SAFE_LABELS:
            label = "SAFE"

        if code.strip():
            texts.append(code)
            labels.append(label)

    print(f"[+] Am încărcat {len(texts)} exemple valide.")
    print(f"[*] Distribuție clase: {dict(Counter(labels))}")
    return texts, labels


def main():
    project_root = Path(__file__).resolve().parent.parent

    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        default=str(project_root / "Dataset" / "master_dataset_hf.json"),
    )
    parser.add_argument(
        "--out",
        default=str(project_root / "Models" / "model5.joblib"),
    )
    parser.add_argument("--encoder", default="microsoft/graphcodebert-base")
    parser.add_argument("--C", type=float, default=10)
    parser.add_argument("--pca-components", type=int, default=256)
    parser.add_argument("--report", default="Reports/model5_benchmark.json")
    args = parser.parse_args()

    texts, labels = load_data(args.dataset)
    if len(set(labels)) < 2:
        raise RuntimeError("Setul de date trebuie sa contina cel putin doua clase.")

    if min(Counter(labels).values()) < 2:
        print("[!] Cel putin una dintre clase apare o singura data; stratificarea nu poate fi folosita.")
        stratify = None
    else:
        stratify = labels

    print(f"\n[*] Încărcăm encoderul pre-antrenat pentru cod: {args.encoder}")
    embedder = SentenceTransformer(args.encoder)

    print("[*] Transformăm codul sursă în embeddings GraphCodeBERT...")
    start_time = time.time()
    X = embedder.encode(
        texts,
        show_progress_bar=True,
        convert_to_numpy=True,
        normalize_embeddings=True,
    )
    print(f"[+] Embeddings generate în {time.time() - start_time:.2f} secunde.")

    X_trainval, X_test, y_trainval, y_test = train_test_split(
        X,
        labels,
        test_size=0.2,
        random_state=42,
        stratify=stratify,
    )
    X_train, X_val, y_train, y_val = train_test_split(
        X_trainval,
        y_trainval,
        test_size=0.2,
        random_state=42,
        stratify=y_trainval,
    )

    configs = {
        "graphcodebert_svm_rbf": SVC(
            kernel="rbf",
            C=args.C,
            gamma="scale",
            class_weight="balanced",
            probability=True,
            random_state=42,
        ),
        "graphcodebert_pca_svm_rbf": Pipeline([
            ("pca", PCA(n_components=args.pca_components, random_state=42)),
            ("classifier", SVC(
                kernel="rbf",
                C=args.C,
                gamma="scale",
                class_weight="balanced",
                probability=True,
                random_state=42,
            )),
        ]),
        "graphcodebert_ensemble": VotingClassifier(
            estimators=[
                ("rbf", SVC(
                    kernel="rbf",
                    C=args.C,
                    gamma="scale",
                    class_weight="balanced",
                    probability=True,
                    random_state=42,
                )),
                ("logistic", LogisticRegression(
                    C=args.C,
                    max_iter=3000,
                    class_weight="balanced",
                    random_state=42,
                )),
            ],
            voting="soft",
        ),
    }

    benchmark = {}
    fitted_models = {}

    for name, clf in configs.items():
        print(f"\n[*] Comparăm varianta: {name}")
        train_start = time.time()
        clf.fit(X_train, y_train)
        train_seconds = time.time() - train_start

        predict_start = time.time()
        y_pred = clf.predict(X_test)
        predict_seconds = time.time() - predict_start

        accuracy = accuracy_score(y_test, y_pred)
        macro_f1 = f1_score(y_test, y_pred, average="macro", zero_division=0)

        with tempfile.NamedTemporaryFile(suffix=".joblib", delete=False) as fh:
            temp_path = fh.name
        joblib.dump(clf, temp_path)
        model_bytes = os.path.getsize(temp_path)
        os.unlink(temp_path)

        benchmark[name] = {
            "accuracy": round(float(accuracy), 4),
            "macro_f1": round(float(macro_f1), 4),
            "train_seconds": round(float(train_seconds), 3),
            "predict_seconds": round(float(predict_seconds), 3),
            "model_bytes": model_bytes,
            "interpretability": (
                "medium: calibrated class probabilities and ensemble"
                if name == "graphcodebert_ensemble"
                else "medium: calibrated class probabilities"
                if name == "graphcodebert_svm_rbf"
                else "high: reduced dimensions, probability scores and PCA components"
            ),
        }
        fitted_models[name] = clf

        print(classification_report(y_test, y_pred, zero_division=0))
        print(
            f"   accuracy={accuracy:.4f}, macro_f1={macro_f1:.4f}, "
            f"train={train_seconds:.2f}s, predict={predict_seconds:.2f}s"
        )

    selected_name = min(
        benchmark,
        key=lambda name: (
            -benchmark[name]["macro_f1"],
            benchmark[name]["model_bytes"],
            benchmark[name]["predict_seconds"],
        ),
    )
    clf = fitted_models[selected_name]
    clf.fit(X_trainval, y_trainval)
    print(f"\n[+] Cea mai buna varianta dupa macro F1: {selected_name}")

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(
        {
            "classifier": clf,
            "embedder_name": args.encoder,
            "model_name": f"model5_{selected_name}",
            "benchmark_variant": selected_name,
            "benchmark": benchmark,
        },
        out_path,
    )

    y_val_array = np.asarray(y_val)
    classes = [str(c) for c in clf.classes_]
    if "SAFE" in classes:
        safe_idx = classes.index("SAFE")
        risk_scores = 1.0 - clf.predict_proba(X_val)[:, safe_idx]
        thresholds = np.linspace(0.1, 0.9, 81)
        risky_truth = y_val_array != "SAFE"
        best_threshold = 0.5
        best_risky_f1 = -1.0
        for threshold in thresholds:
            risky_pred = risk_scores >= threshold
            score = f1_score(risky_truth, risky_pred, zero_division=0)
            if score > best_risky_f1:
                best_risky_f1 = score
                best_threshold = float(threshold)
    else:
        best_threshold = 0.5
        best_risky_f1 = 0.0

    metadata_path = Path(str(out_path) + ".json")
    with open(metadata_path, "w", encoding="utf-8") as fh:
        json.dump(
            {
                "threshold": round(best_threshold, 4),
                "classes": classes,
                "encoder": args.encoder,
                "model_name": f"model5_{selected_name}",
                "benchmark_variant": selected_name,
                "benchmark": benchmark,
                "risk_detection_f1_at_selected_threshold": round(float(best_risky_f1), 4),
            },
            fh,
            indent=2,
        )

    report_path = Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    with open(report_path, "w", encoding="utf-8") as fh:
        json.dump(
            {
                "dataset": str(Path(args.dataset).resolve()),
                "samples": len(labels),
                "encoder": args.encoder,
                "selected_variant": selected_name,
                "threshold": round(best_threshold, 4),
                "criteria": {
                    "performance": "Accuracy and macro-F1 on a stratified 20% test split.",
                    "size_speed": "Serialized model size, training time and test prediction time.",
                    "transparency": "Probability scores, class reporting and PCA/ensemble metadata.",
                },
                "variants": benchmark,
            },
            fh,
            indent=2,
        )

    print(f"\n[+] Modelul a fost salvat în '{out_path}'")
    print(f"[+] Metadatele au fost salvate în '{metadata_path}'")
    print(f"[+] Raportul comparativ a fost salvat în '{report_path}'")


if __name__ == "__main__":
    main()
