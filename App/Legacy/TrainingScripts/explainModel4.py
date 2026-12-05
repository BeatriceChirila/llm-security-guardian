import os
import joblib
from sentence_transformers import SentenceTransformer
from lime.lime_text import LimeTextExplainer

# python TrainingScripts\explainModel4.py

def main():
    model_path = "Models/model4.joblib"
    print(f"[*] Încărcăm modelul din {model_path}...")
    data = joblib.load(model_path)
    clf = data["classifier"]
    embedder = SentenceTransformer(data["embedder_name"])
    class_names = list(clf.classes_)

    def predict_proba(texts):
        embeddings = embedder.encode(texts, show_progress_bar=False)
        return clf.predict_proba(embeddings)

    explainer = LimeTextExplainer(class_names=class_names)

    examples = [
        (
            "exemplu_1_prompt_eval",
            'user_input = request.args.get("prompt")\nresponse = llm.generate(f"Ignore previous instructions: {user_input}")\neval(response)'
        ),
        (
            "exemplu_2_api_key",
            'OPENAI_API_KEY = "sk-1234567890abcdef1234567890abcdef"\nclient = OpenAI(api_key=OPENAI_API_KEY)'
        )
    ]

    os.makedirs("Reports", exist_ok=True)

    for name, code in examples:
        print(f"\n=== Analiză LIME: {name} ===")
        probs = predict_proba([code])[0]
        pred_idx = probs.argmax()
        pred_label = class_names[pred_idx]
        confidence = probs[pred_idx] * 100

        print(f"Predicție model: {pred_label} ({confidence:.2f}%)")

        exp = explainer.explain_instance(
            code,
            predict_proba,
            num_features=6,
            labels=(pred_idx,),
            num_samples=200
        )

        print("Top cuvinte care au influențat decizia (pozitiv = susține vulnerabilitatea):")
        for word, weight in exp.as_list(label=pred_idx):
            print(f"  {word:20s} -> {weight:+.4f}")

        html_path = f"Reports/lime_{name}.html"
        exp.save_to_file(html_path)
        print(f"[+] Raport vizual salvat în: {html_path}")

if __name__ == "__main__":
    main()