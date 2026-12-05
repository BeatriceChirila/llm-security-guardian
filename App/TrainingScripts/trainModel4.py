import json
import os
import time
import joblib
from scipy.sparse import hstack, csr_matrix
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.model_selection import train_test_split, GridSearchCV
from sklearn.linear_model import LogisticRegression
from sklearn.svm import SVC
from sklearn.metrics import classification_report, f1_score
from sentence_transformers import SentenceTransformer


def load_data(file_path):
    print(f"[*] Load data from {file_path}...")
    with open(file_path, "r", encoding="utf-8") as f:
        dataset = json.load(f)

    texts, labels = [], []
    for item in dataset:
        code = item.get("code", "")
        categories = item.get("categories", ["SAFE"])
        label = categories[0] if categories else "SAFE"
        if code.strip():
            texts.append(code)
            labels.append(label)

    print(f"[+] Loaded {len(texts)} valid examples.")
    return texts, labels


def main():
    dataset_path = "Dataset/master_dataset_hf.json"
    model_out_path = "Models/model4.joblib"

    texts, labels = load_data(dataset_path)

    print("\n[*] Splitting data: 80% train (+ 5-Fold CV), 20% test...")
    texts_train, texts_test, y_train, y_test = train_test_split(
        texts, labels, test_size=0.2, random_state=42, stratify=labels
    )

    print("\n[*] Loading pre-trained model (all-MiniLM-L6-v2)...")
    embedder = SentenceTransformer("all-MiniLM-L6-v2")

    print("[*] Generating semantic embeddings + TF-IDF...")
    start_time = time.time()
    emb_train = embedder.encode(texts_train, normalize_embeddings=True, show_progress_bar=True)
    emb_test = embedder.encode(texts_test, normalize_embeddings=True, show_progress_bar=True)

    vectorizer = TfidfVectorizer(max_features=2000, ngram_range=(1, 2), sublinear_tf=True)
    tfidf_train = vectorizer.fit_transform(texts_train)
    tfidf_test = vectorizer.transform(texts_test)

    X_train = hstack([csr_matrix(emb_train), tfidf_train])
    X_test = hstack([csr_matrix(emb_test), tfidf_test])
    print(f"[+] Features hibride generate în {time.time() - start_time:.2f} secunde.")

    print("\n[*] GridSearchCV (5-Fold CV) for Logistic Regression...")
    lr_grid = GridSearchCV(
        LogisticRegression(max_iter=2000, random_state=42),
        {"C": [0.5, 1, 5, 10], "class_weight": ["balanced", None]},
        cv=5,
        scoring="f1_macro",
        n_jobs=1,
    )
    lr_grid.fit(X_train, y_train)
    print(f"    -> The best LR: {lr_grid.best_params_} | CV Macro-F1: {lr_grid.best_score_:.4f}")

    print("\n[*] Running GridSearchCV (5-Fold CV) for SVM (RBF)...")
    svm_grid = GridSearchCV(
        SVC(kernel="rbf", probability=True, random_state=42),
        {"C": [1, 5, 10], "class_weight": ["balanced"]},
        cv=5,
        scoring="f1_macro",
        n_jobs=1,
    )
    svm_grid.fit(X_train, y_train)
    print(f"    -> The best SVM: {svm_grid.best_params_} | CV Macro-F1: {svm_grid.best_score_:.4f}")

    if svm_grid.best_score_ > lr_grid.best_score_:
        best_name = "SVM RBF + Hybrid Features (Optimizat)"
        best_clf = svm_grid.best_estimator_
    else:
        best_name = "Logistic Regression + Hybrid Features (Optimizat)"
        best_clf = lr_grid.best_estimator_

    print(f"\n[+] Winner: {best_name}")

    t0 = time.time()
    y_pred = best_clf.predict(X_test)
    infer_time = time.time() - t0

    macro_f1 = f1_score(y_test, y_pred, average="macro", zero_division=0)
    print(f"\n=== RESULTS STEP 4: {best_name} ===")
    print(f"Test Macro F1-Score: {macro_f1:.4f}")
    print(f"Inference Time on {len(y_test)} examples: {infer_time:.4f} seconds\n")
    print(classification_report(y_test, y_pred, zero_division=0))

    os.makedirs(os.path.dirname(model_out_path), exist_ok=True)
    joblib.dump(
        {
            "classifier": best_clf,
            "embedder_name": "all-MiniLM-L6-v2",
            "vectorizer": vectorizer,
        },
        model_out_path,
    )
    size_mb = os.path.getsize(model_out_path) / (1024 * 1024)
    print(f"[+] Model saved to '{model_out_path}' (Size: {size_mb:.2f} MB).")


if __name__ == "__main__":
    main()