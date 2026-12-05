#!/usr/bin/env python3
"""Convert SecureCode AI/ML into code -> issue/CWE rows.

Install: pip install datasets
Run:     python extract_llm_security.py --output llm_security.csv
          python extract_llm_security.py --provider-only --output provider_calls.csv

Output rows carry extraction quality indicators. Review `needs_review=True` rows
before training. This script does not infer or manufacture missing CWE IDs.
"""
import argparse
import csv
import json
import re
from collections import Counter
from pathlib import Path

DATASET = "scthornton/securecode-aiml"
FENCE = re.compile(r"```([^\n`]*)\n(.*?)```", re.DOTALL)
VULNERABLE = re.compile(r"\b(vulnerable|insecure|unsafe|anti.pattern|bad example|bad code|before fix)\b", re.I)
SECURE = re.compile(r"\b(secure|safe|hardened|remediat|mitigat|fixed|corrected|recommended|after fix)\b", re.I)
HEADING = re.compile(r"(?m)^\s{0,3}(?:#{1,6}\s+|\*\*|[0-9]+[.)]\s+)(.{3,150})$")
PROVIDERS = re.compile(
    r"\b(openai|anthropic|google\.generativeai|google\.genai|genai\.Client|"
    r"ChatOpenAI|ChatAnthropic|ChatGoogleGenerativeAI|AzureOpenAI|"
    r"boto3.*bedrock|bedrock-runtime|mistralai|groq|cohere|together|"
    r"ollama|litellm|Cerebras|DeepSeek|vllm)\b|"
    r"\b(chat\.completions\.create|responses\.create|messages\.create|"
    r"generate_content|generateContent|invoke_model|invokeModel)\s*\(",
    re.I | re.S,
)
CODE_LANGUAGE = {"python", "py", "javascript", "js", "typescript", "ts", "java", "php", "kotlin", "swift", "dart", "go", "rust", "bash", "shell", "json", ""}


def section_type(prefix):
    """Classify by nearest section heading, not words inside the code."""
    lines = prefix.splitlines()
    for line in reversed(lines[-45:]):
        stripped = line.strip().strip("*:# ")
        if not stripped or len(stripped) > 125:
            continue
        is_heading = (line.lstrip().startswith(("#", "**")) or
                      line.strip().endswith(":") or
                      re.match(r"^\s*\d+[.)]\s", line))
        if not is_heading:
            continue
        v, s = bool(VULNERABLE.search(stripped)), bool(SECURE.search(stripped))
        if v and not s:
            return "vulnerable"
        if s and not v:
            return "secure"
    return "unknown"


def extract_blocks(content):
    return [(m.group(1).strip().lower().split()[0] if m.group(1).strip() else "",
             m.group(2).strip(), section_type(content[:m.start()]),
             m.start()) for m in FENCE.finditer(content)]


def build_rows(records, include_secure, provider_only):
    stats = Counter()
    for record in records:
        meta = record.get("metadata") or {}
        category = str(meta.get("category") or "").strip()
        label = category.split(":", 1)[-1].strip() if ":" in category else category
        cwe = str(meta.get("cwe") or "").strip()
        language = str(meta.get("lang") or "").strip()
        for turn_idx, turn in enumerate(record.get("conversations") or []):
            if (turn.get("role") or "").lower() != "assistant":
                continue
            # The first assistant message has the vulnerable and fixed code.
            # Later responses generally contain tests; intentionally exclude them.
            if turn_idx != 1:
                continue
            content = turn.get("content") or ""
            blocks = extract_blocks(content)
            stats["code_blocks_seen"] += len(blocks)
            for block_idx, (lang, code, kind, _start) in enumerate(blocks):
                if not code or lang not in CODE_LANGUAGE:
                    continue
                # JSON/shell configuration snippets may be security-relevant,
                # so keep them when properly associated with a section.
                if kind == "secure" and not include_secure:
                    continue
                if provider_only and not PROVIDERS.search(code):
                    stats["skipped_non_provider"] += 1
                    continue
                # If source sections are ambiguous, do not assert 'healthy'.
                if kind == "secure":
                    issue = "Healthy"
                    vulnerable = False
                    output_cwe = ""  # Remediated code does NOT have an active CWE.
                elif kind == "vulnerable":
                    issue = label
                    vulnerable = True
                    output_cwe = cwe
                else:
                    issue = "UNKNOWN_REVIEW"
                    vulnerable = ""
                    output_cwe = ""
                row = {
                    "source_id": record.get("id") or "",
                    "block_index": block_idx,
                    "code": code,
                    "label": issue,
                    "cwe": output_cwe,
                    "language": lang or language,
                    "is_vulnerable": vulnerable,
                    "owasp_category": category,
                    "owasp_id": meta.get("owasp_llm_2025") or "",
                    "source_cwe": cwe,
                    "section_type": kind,
                    "needs_review": kind == "unknown" or (kind == "vulnerable" and not cwe),
                    "dataset": DATASET,
                }
                stats["extracted"] += 1
                stats[kind] += 1
                yield row
    # Counter updated as generator gets consumed.
    print("Extraction stats:", dict(stats))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="llm_security.csv")
    parser.add_argument("--jsonl", default=None, help="Optional local train.jsonl; skips download")
    parser.add_argument("--provider-only", action="store_true", help="Keep only snippets visibly calling/using LLM providers (heuristic)")
    parser.add_argument("--include-secure", action="store_true", help="Also extract secure-section code as Healthy (review recommended)")
    args = parser.parse_args()

    if args.jsonl:
        with open(args.jsonl, encoding="utf-8") as fh:
            records = [json.loads(line) for line in fh if line.strip()]
    else:
        try:
            from datasets import load_dataset
        except ImportError:
            parser.error("Install dependency first: pip install datasets")
        print(f"Downloading {DATASET} ...")
        records = load_dataset(DATASET, split="train")

    fields = ["source_id", "block_index", "code", "label", "cwe", "language",
              "is_vulnerable", "owasp_category", "owasp_id", "source_cwe",
              "section_type", "needs_review", "dataset"]
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        n = 0
        for row in build_rows(records, args.include_secure, args.provider_only):
            writer.writerow(row)
            n += 1
    print(f"Wrote {n} code blocks to {out.resolve()}")
    print("IMPORTANT: Section detection is heuristic. Review labels and code boundaries before model training.")

if __name__ == "__main__":
    main()
