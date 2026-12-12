### MIRPR 2026-2027 | Team 36

## Project 13 — LLM Security Guardian: OWASP Top 10 for LLM Applications Checker

**Project owner:** Laura Cernău  
**Team members:** Chirilă Beatrice, Cioată Ariana, Buzincu Emanuel  
**Live Demo & Reusable Action:** https://github.com/BeatriceChirila/llm-security-guardian.git

---
### Demo




https://github.com/user-attachments/assets/6b22ff07-d1a9-48e2-ba29-fdfa8624de41



### Problema
Odată cu adoptarea masivă a aplicațiilor bazate pe LLM-uri, securitatea acestora a devenit o prioritate critică. Instrumentele clasice de analiză statică (SAST bazat pe reguli/regex) eșuează adesea în înțelegerea contextului semantic al integrărilor AI, lăsând breșe de securitate.

### Soluția propusă
**LLM Security Guardian** este un scanner DevSecOps care funcționează local (CLI) și ca **GitHub Action reutilizabil** direct în pipeline-ul CI/CD. Acesta combină analiza semantică prin Transfer Learning (`all-MiniLM-L6-v2`) cu trăsături lexicale specifice codului (`TF-IDF`) pentru a detecta vulnerabilitățile din standardul **OWASP Top 10 for LLM Applications (2025)**.

La fiecare Pull Request, sistemul scanează fișierele modificate, postează automat un **OWASP Compliance Scorecard** sub formă de comentariu, oferă explicații și recomandări de remediere pentru fiecare linie afectată și **blochează merge-ul** până la rezolvarea problemelor.

### Arhitectura
<p align="center">
  <img width="800" alt="Arhitectura LLM Security Guardian" src="https://github.com/user-attachments/assets/9425d69a-8f01-4b18-9d5e-7be7a95cd92b" />
</p>

---

### Categorii detectate (OWASP Top 10 for LLM Applications 2025)
Scanner-ul analizează fișiere `.py`, `.js`, `.jsx`, `.ts` și `.tsx` folosind ferestre glisante de context (3 linii) cu eliminarea comentariilor:

| ID | Categorie OWASP | Severitate |
| :--- | :--- | :---: |
| `LLM01` | Prompt Injection | High |
| `LLM02` | Sensitive Information Disclosure | Critical |
| `LLM03` | Supply Chain | Medium |
| `LLM04` | Data and Model Poisoning | Medium |
| `LLM05` | Improper Output Handling | Critical |
| `LLM06` | Excessive Agency | High |
| `LLM07` | System Prompt Leakage | High |
| `LLM08` | Vector and Embedding Weaknesses | High |
| `LLM09` | Misinformation | Low |
| `LLM10` | Unbounded Consumption | Medium |

---

### Modelul ML și Performanță
Modelul integrat (`App/Models/model4.joblib`) utilizează o reprezentare hibridă:
* **Embeddings semantice:** `sentence-transformers/all-MiniLM-L6-v2` (normalizate L2).
* **Trăsături lexicale de cod:** `TfidfVectorizer` (unigrame + bigrame, `sublinear_tf=True`) pentru recunoașterea pattern-urilor critice (`eval`, `subprocess`, `pickle`, `SYSTEM_PROMPT`, chei API etc.).
* **Clasificare & Optimizare:** Selecție și tuning prin `GridSearchCV` (5-Fold Cross-Validation pe `f1_macro`) între `LogisticRegression` și `SVC (RBF)`.

| Metrică (Test Set — 236 exemple) | Valoare |
| :--- | :--- |
| **Accuracy** | `0.87` |
| **Macro F1-Score** | `0.77` |
| **Weighted F1-Score** | `0.88` |
| **Timp inferență (236 exemple)** | `0.0040 s` |
| **Dimensiune artefact (`model4.joblib`)** | `0.28 MB` |

---

### Integrare în orice repository (GitHub Action)

Dacă vrei să folosești tool-ul nostru în repostory-ul tău:

#### 1. Adaugă workflow-ul CI/CD
Creează fișierul `.github/workflows/llm-security.yml` în repository-ul tău:

```yaml
name: LLM Security Check

on:
  pull_request:
    branches: [main]

jobs:
  llm-security-scan:
    name: LLM Security Scan
    runs-on: ubuntu-latest
    permissions:
      contents: read
      pull-requests: write

    steps:
      - name: Check out code
        uses: actions/checkout@v4
        with:
          fetch-depth: 0

      - name: Run LLM Security Guardian
        uses: BeatriceChirila/llm-security-guardiano@v1
        with:
          fail_on_critical: false
          exclude_regex: '^(tests/|docs/)'
          post_comment: true
```

#### 2. Activează blocarea merge-ului (Branch Ruleset)
În GitHub, mergi la **Settings → Rules → Rulesets → New branch ruleset**:
1. Setează **Target branches** pe `main` și **Enforcement status** pe `Active`.
2. Bifează **Require a pull request before merging**.
3. Bifează **Require status checks to pass** și adaugă `LLM Security Scan` ca check obligatoriu.

#### Parametri disponibili (`action.yml`)
| Input | Default | Descriere |
| :--- | :--- | :--- |
| `target` | `.` | Directorul sau fișierul scanat când workflow-ul nu rulează pe diff de PR. |
| `fail_on_critical` | `false` | Dacă este `true`, blochează merge-ul doar pentru vulnerabilități `Critical` (`LLM02`, `LLM05`). |
| `exclude_regex` | `^$` | Regex pentru fișiere/foldere ignorate la scanare (ex. `^(tests/\|docs/)`). |
| `post_comment` | `true` | Postează comentariul cu OWASP Scorecard pe Pull Request. |

---

### Rulare locală (CLI)

#### Cerințe
* Python `3.10+`

#### 1. Clonare și instalare dependențe
```bash
git clone https://github.com/BeatriceChirila/llm-security-guardian.git
cd llm-security-demo

python -m venv .venv
# Windows (PowerShell):
.\.venv\Scripts\Activate.ps1

pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install sentence-transformers scikit-learn joblib numpy colorama
```

#### 2. Scanarea unui fișier sau director
Rulează din rădăcina proiectului:
```bash
# Scanare
python App/cli/app.py path/to/your_code

# Export raport JSON și LCOV
python App/cli/app.py path/to/your_code --export report.json --lcov lcov.info

# Blocare doar pe vulnerabilități Critical
python App/cli/app.py path/to/your_code --fail-on-critical

```

#### 3. Re-antrenarea modelului ML
```bash
cd App
python TrainingScripts/trainModel4.py
```
Scriptul încarcă dataset-ul din `App/Dataset/master_dataset_hf.json`, rulează `GridSearchCV` pentru `LogisticRegression` și `SVC`, afișează raportul de clasificare pe setul de test (20%) și salvează modelul câștigător în `App/Models/model4.joblib`.

---

### Structura proiectului
```text
.
├── action.yml                          # GitHub Action
├── .github/
│   └── workflows/
│       └── scan.yml                    # Workflow CI/CD pentru scanarea PR-urilor
├── App/
│   ├── cli/
│   │   ├── app.py                      # Interfața CLI, Scorecard, export JSON/LCOV și exit codes
│   │   └── MLDetector.py               # Inferență hibrid (MiniLM + TF-IDF) și sliding window
│   ├── Dataset/
│   │   └── master_dataset_hf.json      # Dataset
│   ├── Models/
│   │   └── model4.joblib               # Modelul ML optimizat + TfidfVectorizer
│   └── TrainingScripts/
│       └── trainModel4.py              # Pipeline de antrenare, 5-Fold CV și evaluare
└── Doc/                                # Documentație proiect și instrucțiuni de rulare
```


### Demo




