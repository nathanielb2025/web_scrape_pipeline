import argparse
import sys
import time
import requests
from typing import Set
import os 
from datetime import datetime

# Import necessary components from kg.py
from kg import (
    ingest_url, 
    GEMINI_API_KEY
)

# Import search function from crossref_searcher.py
from nate_crossref_searcher import generate_article_urls

MAX_RETRIES = 3
INITIAL_DELAY = 3 
LLM_WAIT_TIME = 12


def generate_report(args, ingested_count: int, successful_urls: Set[str], failed_urls: Set[str], start_time: float):
    """Generates a performance report and writes it to a file."""
    
    # 1. Calculate Metrics
    end_time = time.time()
    total_time = end_time - start_time
    
    total_processed = len(successful_urls) + len(failed_urls)
    
    # Safely calculate success rate
    success_rate = (len(successful_urls) / total_processed * 100) if total_processed > 0 else 0
    
    # Sanitize the query to create a clean filename
    safe_query = args.query.replace(' ', '_').replace('"', '').replace("'", "")
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"ingestion_report_{safe_query}_{timestamp}.txt"
    
    # 2. Build Report Content
    report_lines = [
        "="*60,
        f"LOCAL JSON PIPELINE PERFORMANCE REPORT: {args.query}",
        "="*60,
        f"RUN TIMESTAMP: {datetime.fromtimestamp(start_time).strftime('%Y-%m-%d %H:%M:%S')}",
        f"TOTAL DURATION: {total_time:.2f} seconds ({total_time / 60:.2f} minutes)",
        "-"*60,
        f"TARGET INGESTION LIMIT: {args.ingest_limit} (0 = infinite)",
        f"TOTAL URLs ATTEMPTED: {total_processed}",
        f"TOTAL ARTICLES PROCESSED: {len(successful_urls)}",
        f"TOTAL FAILURES/SKIPPED: {len(failed_urls)}",
        f"SUCCESS RATE (Processed/Attempted): {success_rate:.2f}%",
        "-"*60,
        
        "\nFAILED URLS (Top 20 Samples):"
    ]
    
    # Add up to 20 failed URLs to the report
    for url in list(failed_urls)[:20]:
        report_lines.append(f"  - {url}")
        
    report_lines.append("\n" + "="*60 + "\n")
    
    # 3. Write to File
    try:
        with open(filename, 'w') as f:
            f.write('\n'.join(report_lines))
        print(f"\n✅ Performance report saved to: {filename}")
    except IOError as io_error:
        print(f"\n⚠️ Could not write report file: {io_error}")


def main_populator():
    """
    Main function for continuous CrossRef search and JSON ingestion.
    """
    if not GEMINI_API_KEY:
        print("Missing GEMINI_API_KEY configuration in kg.py")
        sys.exit(1)

    ap = argparse.ArgumentParser(
        description="Continuous Local JSON Pipeline Populator: Searches CrossRef and downloads articles to JSON."
    )
    ap.add_argument(
        "query", 
        help="Keyword or phrase to search for scientific articles (e.g., 'rapamycin longevity')."
    )
    ap.add_argument(
        "--ingest-limit", 
        type=int, 
        default=0, 
        help="Maximum number of articles to process before stopping (0 for infinite). Default: 0."
    )
    args = ap.parse_args()

    print("--- Starting Continuous JSON Population Workflow ---")
    print(f"Search Query: '{args.query}'")
    print(f"Ingestion Limit: {args.ingest_limit} (0 = infinite)")
   
    start_time = time.time() # Record start time
    successful_urls: Set[str] = set() 
    failed_urls: Set[str] = set()
   
    ingested_count = 0
    
    try:
        # Use the generator for continuous search
        url_generator = generate_article_urls(args.query)

        print("\n--- Starting Ingestion Loop ---")
        
        for batch_urls in url_generator:
            print(f"\nProcessing batch of {len(batch_urls)} URLs...")
            
            for url in batch_urls:
                successful_ingestion = False
                
                for attempt in range(MAX_RETRIES):
                    try:
                        print(f"Attempt {attempt + 1}/{MAX_RETRIES}: Processing {url}")
                        ingest_url(url)
                        successful_ingestion = True
                        break # Success! Exit the retry loop
                        
                    except requests.exceptions.HTTPError as e:
                        # Catch 4xx (Client Error) and 5xx (Server Error)
                        status_code = e.response.status_code
                        
                        if status_code == 403:
                            print(f"! Failed (403 Forbidden). Cannot bypass block. Skipping URL.")
                            break # Cannot retry this; move to next URL
                        
                        # For other errors (e.g., 503, temporary network issues), retry
                        wait_time = INITIAL_DELAY * (2 ** attempt) 
                        print(f"! Failed ({status_code}). Retrying in {wait_time}s...")
                        time.sleep(wait_time)
                    
                    except Exception as e:
                        # Catch other general errors (e.g., LLM rate limit, PDF processing issues)
                        wait_time = INITIAL_DELAY * (2 ** attempt)
                        print(f"! Processing failed: {type(e).__name__}. Retrying in {wait_time}s...")
                        time.sleep(wait_time)
                        
                if successful_ingestion:
                    ingested_count += 1
                    successful_urls.add(url)
                    print(f"✔ Successfully processed. Total processed: {ingested_count}")
                    # Use the LLM_WAIT_TIME here
                    time.sleep(LLM_WAIT_TIME)
                else:
                    failed_urls.add(url)
                    print(f"❌ Failed to process {url} after {MAX_RETRIES} attempts.")
                    # Use a shorter wait time (no LLM call occurred)
                    time.sleep(5) 

                # Check for limit
                if args.ingest_limit > 0 and ingested_count >= args.ingest_limit:
                    print(f"\n--- Ingestion limit of {args.ingest_limit} reached. Stopping. ---")
                    return
                

    finally:
        generate_report(args, ingested_count, successful_urls, failed_urls, start_time)
        print(f"\nTotal articles processed: {ingested_count}")


if __name__ == "__main__":
    main_populator()
