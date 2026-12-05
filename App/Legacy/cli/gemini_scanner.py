import os
import json
import argparse
import time
from google import genai
from google.genai import types
import sys


# Initialize the Gemini client. 
# It automatically picks up the GEMINI_API_KEY environment variable.
client = genai.Client()
MODEL_NAME = "gemini-3.5-flash"

# Extension filter for standard LLM app stacks
EXTENSIONS = (".py", ".ts", ".tsx", ".js", ".jsx")
SKIP_DIRS = {".git", "node_modules", "venv", ".venv", "__pycache__", "dist", "build"}

OWASP_DEFINITIONS = """
LLM01: Prompt Injection (user input modifies LLM instructions).
LLM02: Sensitive Information Disclosure (API keys, PII in prompts/code).
LLM03: Supply Chain Vulnerabilities (unpinned/unverified models or packages).
LLM04: Data and Model Poisoning (unvalidated data loaded for RAG/training).
LLM05: Improper Output Handling (LLM output passed directly to eval(), SQL, shell, or HTML).
LLM06: Excessive Agency (LLM tools with unrestricted write/delete access or no human-in-the-loop).
LLM07: System Prompt Leakage (confidential business logic in the prompt).
LLM08: Vector and Embedding Weaknesses (querying vector DBs without tenant isolation).
LLM09: Misinformation (returning LLM output without grounding/verification).
LLM10: Unbounded Consumption (missing token limits, rate limits, or timeouts on API calls).
"""

def scan_file_with_llm(file_path, code_content):
    """Sends the file content to Gemini to identify OWASP vulnerabilities with auto-retries."""
    
    prompt = f"""
    You are an expert AI security auditor. Analyze the provided code for the OWASP Top 10 for LLM Applications.
    
    {OWASP_DEFINITIONS}
    
    Respond ONLY with a valid JSON array of objects. Do not include markdown formatting, backticks, or any other text.
    If the code is perfectly safe, return an empty array: []
    
    If vulnerabilities exist, return this exact format:
    [
      {{
        "file": "{file_path}",
        "line": <approximate_line_number_integer>,
        "category": "<LLM01 through LLM10>",
        "severity": "<Critical, High, Medium, or Low>",
        "explanation": "<1 sentence explaining why it is vulnerable>",
        "fix": "<1 sentence suggesting how to fix it>"
      }}
    ]
    
    CODE TO ANALYZE:
    {code_content}
    """

    max_retries = 5
    retry_delay = 5  # Start with a 5-second wait

    for attempt in range(max_retries):
        try:
            # Call the Gemini API
            response = client.models.generate_content(
                model=MODEL_NAME,  # Use "gemini-3.5-flash-lite" or "gemini-3.8-flash"
                contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=0.1, 
                    response_mime_type="application/json", 
                )
            )
            
            result_text = response.text.strip()
            
            if result_text.startswith("```json"):
                result_text = result_text.strip("`").replace("json\n", "", 1)
                
            findings = json.loads(result_text)
            
            if isinstance(findings, dict):
                findings = findings.get("findings", list(findings.values())[0])
                
            return findings

        except Exception as e:
            error_message = str(e)
            if "503" in error_message or "UNAVAILABLE" in error_message:
                print(f"    [~] Google is busy (503). Retrying in {retry_delay} seconds... (Attempt {attempt + 1} of {max_retries})")
                time.sleep(retry_delay)
                retry_delay *= 2  # Double the wait time for the next attempt (5s, 10s, 20s...)
            else:
                print(f"[!] Failed to analyze {file_path}: {e}")
                return []
                
    print(f"[!] Skipped {file_path} after {max_retries} failed attempts due to server overload.")
    return []
def main():
    parser = argparse.ArgumentParser(description="AI-Driven OWASP LLM Scanner (Gemini Edition)")
    parser.add_argument("target", help="Directory or file to scan")
    parser.add_argument("--out", default="security_report.json", help="Output JSON report")
    args = parser.parse_args()

    target = args.target
    all_findings = []

    # Gather files to scan
    files_to_scan = []
    if os.path.isfile(target):
        files_to_scan.append(target)
    else:
        for root, dirs, files in os.walk(target):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            for file in files:
                if file.endswith(EXTENSIONS):
                    files_to_scan.append(os.path.join(root, file))

    print(f"[*] Starting AI semantic analysis on {len(files_to_scan)} files...")

    for path in files_to_scan:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            code = f.read()
            
        if not code.strip():
            continue
            
        rel_path = os.path.relpath(path, target if os.path.isdir(target) else os.path.dirname(target))
        print(f"  -> Scanning {rel_path}...")
        
        findings = scan_file_with_llm(rel_path, code)
        if findings:
            all_findings.extend(findings)
        time.sleep(3)

    # Save structured JSON report
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(all_findings, f, indent=2)
        
    print(f"\n[+] Scan complete. Found {len(all_findings)} vulnerabilities.")
    print(f"[+] Report saved to {args.out}")
    
    # Generate compliance scorecard
    if all_findings:
        print("\n=== Compliance Scorecard ===")
        scorecard = {}
        for f in all_findings:
            cat = f.get("category", "Unknown")
            scorecard[cat] = scorecard.get(cat, 0) + 1
            
        for cat, count in sorted(scorecard.items()):
            print(f" - {cat}: {count} violations")

    criticals = [f for f in all_findings if f.get("severity", "").lower() == "critical"]
    if criticals:
        print("Blocking merge: Critical vulnerabilities found!")
        sys.exit(1) # This tells GitHub Actions to fail the pipeline


if __name__ == "__main__":
    main()