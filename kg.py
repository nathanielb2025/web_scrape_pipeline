import re
import sys
import json
import zipfile
import argparse
import requests
import hashlib
import os
from dotenv import load_dotenv
from io import BytesIO
from typing import Dict, Any, Optional, Tuple

try:
    import fitz  # PyMuPDF
except ImportError:  # pragma: no cover
    fitz = None

try:
    import trafilatura
except ImportError:  # pragma: no cover
    trafilatura = None

from google import genai
from google.genai import types


# ---- Fetch gemini api key from the local .env file ----
load_dotenv()
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
if not GEMINI_API_KEY:
    raise ValueError("Error: GEMINI_API_KEY not found. Ensure your local .env file exists properly.")


EXTRACTION_PROMPT = (
    "You extract structured facts from scientific text.\n\n"
    "Return ONLY valid JSON (no extra text, no markdown), shaped exactly:\n\n"
    "{\n"
    "  \"paper\": {\n"
    "    \"doi\": \"string|null\",\n"
    "    \"title\": \"string|null\",\n"
    "    \"url\": \"string|null\",\n"
    "    \"authors\": [\"Last F\", \"...\"]|[],\n"
    "    \"journal\": \"string|null\",\n"
    "    \"year\": 2020|null,\n"
    "    \"level_of_evidence\": \"systematic_review|randomized_control_trial|cohort|case_control|case_series|expert_opinion|null\"\n"
    "  },\n"
    "  \"modalities\": [\n"
    "    {\n"
    "      \"name\": \"string\",\n"
    "      \"modality_type\": \"compound|extract|diet|device|drug|supplement|null\",\n"
    "      \"source_origin\": \"string|null\",\n"
    "      \"mechanism_of_action\": \"string|null\",\n"
    "      \"effective_dose_range\": \"string|null\",\n"
    "      \"bioavailability\": \"string|null\",\n"
    "      \"safety_profile\": \"string|null\",\n"
    "      \"cost_per_dose\": null,\n"
    "      \"compliance_burden\": null\n"
    "    }\n"
    "  ],\n"
    "  \"outcomes\": [\n"
    "    {\n"
    "      \"name\": \"string\",\n"
    "      \"category\": \"biomarker|clinical|pathway\",\n"
    "      \"measurement_unit\": \"string|null\",\n"
    "      \"clinical_relevance\": \"string|null\",\n"
    "      \"associated_condition\": \"string|null\",\n"
    "      \"timescale\": \"string|null\"\n"
    "    }\n"
    "  ],\n"
    "  \"links\": {\n"
    "    \"evidences\": [\n"
    "      { \"doi\": \"paper-doi-or-null\", \"modality\": \"name\", \"confidence\": 0.0, \"evidence_section\": \"Results|Abstract|null\", \"text_excerpt\": \"short quote or null\" }\n"
    "    ],\n"
    "    \"effects\": [\n"
    "      { \"modality\": \"name\", \"outcome\": \"name\", \"direction\": \"INCREASES|DECREASES\", \"effect_size\": 0.0|null, \"unit\": \"string|null\", \"context\": \"string|null\", \"confidence\": 0.0|null, \"dose\": \"string|null\", \"paper_doi\": \"string|null\" }\n"
    "    ],\n"
    "    \"modulates\": [\n"
    "      { \"a\": \"modality1\", \"b\": \"modality2\", \"synergy_type\": \"synergy|antagonism|stack|sequence|null\", \"confidence\": 0.0|null, \"paper_doi\": \"string|null\" }\n"
    "    ],\n"
    "    \"paper_outcomes\": [\n"
    "      { \"paper_doi\": \"paper-doi-or-null\", \"outcome\": \"name\", \"dose\": \"string|null\", \"direction\": \"INCREASES|DECREASES|null\", \"effect_size\": 0.0|null, \"unit\": \"string|null\", \"context\": \"string|null\", \"confidence\": 0.0|null, \"level_of_evidence\": \"string|null\" }\n"
    "    ]\n"
    "  }\n"
    "}\n\n"
    "If something is not found, set it to null or [] — do not invent facts."
)


DOI_RE = re.compile(r"\b10\.\d{4,9}/[-._;()/:A-Za-z0-9]+\b")


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def html_to_text(html_bytes: bytes) -> str:
    html = html_bytes.decode("utf-8", errors="ignore")
    if trafilatura:
        out = trafilatura.extract(html)
        if out:
            return out.strip()
    cleaned = re.sub(r"<(script|style)[^>]*>.*?</\\1>", "", html, flags=re.S | re.I)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.strip()


def pdf_to_text(pdf_bytes: bytes) -> str:
    if not fitz:
        raise RuntimeError("PyMuPDF (fitz) not installed. `pip install PyMuPDF`")
    text_chunks = []
    with fitz.open(stream=pdf_bytes, filetype="pdf") as doc:
        for pg in doc:
            text_chunks.append(pg.get_text() or "")
    return "\n".join(text_chunks).strip()


def fetch_url(url: str) -> Tuple[str, bytes, str]:
    r = requests.get(url, timeout=45)
    r.raise_for_status()
    ctype = r.headers.get("Content-Type", "") or ""
    return ctype, r.content, r.url


def guess_meta_from_text(text: str, url: Optional[str]) -> Dict[str, Any]:
    doi = None
    m = DOI_RE.search(text)
    if m:
        doi = m.group(0)
    title = None
    for line in text.splitlines():
        s = line.strip()
        if 8 < len(s) < 180:
            title = s
            break
    return {"doi": doi, "title": title, "url": url}


def llm_extract_structured(text: str, meta_hint: Dict[str, Any]) -> Dict[str, Any]:
    try:
        # Initialize google-genai Client with hard-coded key
        client = genai.Client(api_key=GEMINI_API_KEY)
        response = client.models.generate_content(
            model='gemini-2.5-flash-lite',
            contents=[EXTRACTION_PROMPT, text[:120000]],
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.1,
            ),
        )
        raw = response.text.strip()
    except Exception as e:
        print(f"! Gemini API error: {e}")
        return {
            "paper": {
                "doi": meta_hint.get("doi"),
                "title": meta_hint.get("title") or "Untitled",
                "url": meta_hint.get("url"),
                "authors": [],
                "journal": None,
                "year": None,
                "level_of_evidence": None,
            },
            "modalities": [],
            "outcomes": [],
            "links": {"evidences": [], "effects": [], "modulates": [], "paper_outcomes": []},
        }

    raw = raw.strip().strip("`")
    if not (raw.startswith("{") and raw.endswith("}")):
        m = re.search(r"\{.*\}", raw, flags=re.S)
        raw = m.group(0) if m else "{}"
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        data = {
            "paper": {
                "doi": meta_hint.get("doi"),
                "title": meta_hint.get("title") or "Untitled",
                "url": meta_hint.get("url"),
                "authors": [],
                "journal": None,
                "year": None,
                "level_of_evidence": None,
            },
            "modalities": [],
            "outcomes": [],
            "links": {"evidences": [], "effects": [], "modulates": [], "paper_outcomes": []},
        }

    if not data.get("paper"):
        data["paper"] = {}
    for k in ("doi", "title", "url"):
        if not data["paper"].get(k):
            data["paper"][k] = meta_hint.get(k)
    if not data["paper"].get("title"):
        data["paper"]["title"] = "Untitled"
    if "level_of_evidence" not in data["paper"]:
        data["paper"]["level_of_evidence"] = None
    return data


def sanitize_filename(name: str) -> str:
    # Replace characters not allowed in filenames
    return re.sub(r'[^A-Za-z0-9._-]', '_', name)


def save_json_locally(data: dict, filename_hint: str):
    os.makedirs("json", exist_ok=True)
    sanitized = sanitize_filename(filename_hint)
    filepath = os.path.join("json", f"{sanitized}.json")
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    print(f"✔ Saved extracted JSON to {filepath}")


def process_text_to_json(text: str, url_hint: Optional[str] = None) -> Dict[str, Any]:
    meta_hint = guess_meta_from_text(text, url_hint)
    data = llm_extract_structured(text, meta_hint)

    paper = data.get("paper") or {}
    paper_doi = paper.get("doi") or f"temp_{sha256_bytes(text.encode())[:16]}"

    if "doi" not in paper or not paper["doi"]:
        paper["doi"] = paper_doi
        data["paper"] = paper

    save_json_locally(data, paper_doi)
    return data


def ingest_pdf_bytes(pdf_bytes: bytes, url_hint: Optional[str] = None):
    text = pdf_to_text(pdf_bytes)
    if not text.strip():
        print("! No extractable text in PDF.")
        return
    process_text_to_json(text, url_hint)


def ingest_zip_bytes(zip_bytes: bytes):
    with zipfile.ZipFile(BytesIO(zip_bytes)) as zf:
        names = [n for n in zf.namelist() if n.lower().endswith(".pdf")]
        if not names:
            print("! ZIP has no PDFs.")
            return
        for n in names:
            try:
                data = zf.read(n)
                ingest_pdf_bytes(data, url_hint=n)
                print(f"✔ Ingested {n}")
            except Exception as e:
                print(f"! Skipped {n}: {e}")


def ingest_url(url: str):
    ctype, content, final_url = fetch_url(url)
    is_pdf = ("pdf" in ctype.lower()) or final_url.lower().endswith(".pdf")
    if is_pdf:
        ingest_pdf_bytes(content, url_hint=final_url)
    else:
        text = html_to_text(content)
        if not text:
            print("! Could not extract text from HTML.")
            return
        process_text_to_json(text, final_url)
        print(f"✔ Ingested HTML {final_url}")


def main():
    if not GEMINI_API_KEY:
        print("Missing GEMINI_API_KEY configuration.")
        sys.exit(1)

    ap = argparse.ArgumentParser(description="LEVL Local JSON Pipeline Builder")
    grp = ap.add_mutually_exclusive_group(required=True)
    grp.add_argument("--pdf", help="Path to a single PDF")
    grp.add_argument("--zip", help="Path to a ZIP of PDFs")
    grp.add_argument("--url", help="URL to PDF or HTML page")
    grp.add_argument("--html", help="Path to a local HTML file")
    args = ap.parse_args()

    print("LLM provider: gemini")

    if args.pdf:
        with open(args.pdf, "rb") as f:
            ingest_pdf_bytes(f.read(), url_hint=args.pdf)
        print("✔ Done (PDF)")

    elif args.zip:
        with open(args.zip, "rb") as f:
            ingest_zip_bytes(f.read())
        print("✔ Done (ZIP)")

    elif args.url or getattr(args, "html", None):
        if args.url:
            ingest_url(args.url)
        else:
            try:
                with open(args.html, "rb") as f:
                    html_bytes = f.read()
                text = html_to_text(html_bytes)
                if not text:
                    print("! Could not extract text from HTML file.")
                    return
                process_text_to_json(text, args.html)
                print(f"Ingested HTML file {args.html}")
            except FileNotFoundError:
                print(f"! HTML file not found: {args.html}")
                return
            except Exception as e:
                print(f"! Failed to ingest HTML file {args.html}: {e}")
                return
        print("✔ Done (URL/HTML)")


if __name__ == "__main__":
    main()
