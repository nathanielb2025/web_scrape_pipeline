import requests
import time
from typing import List, Optional, Tuple

def fetch_crossref_urls(query: str, rows: int = 10, cursor: Optional[str] = None) -> Tuple[List[str], Optional[str]]:
    """
    Queries CrossRef for Open Access Journal Articles using cursor-based pagination.
    Prioritizes direct PDF/HTML links and falls back to the main article URL.
    Returns a list of URLs and the next cursor for pagination.
    """
    base_url = "https://api.crossref.org/works"
    
    params = {
        "query": query,
        "rows": rows,
        "cursor": cursor,
        # Filter for Open Access content AND limit to Journal Articles
        "filter": "has-full-text:true,type:journal-article",
    }

    try:
        response = requests.get(base_url, params=params, timeout=10)
        response.raise_for_status() 

    except requests.exceptions.HTTPError as e:
        # Check specifically for 404 error
        if e.response.status_code == 404:
            print("CrossRef API returned 404: Assuming end of search results/invalid cursor. Terminating search.")
            # Return empty list and None cursor to gracefully exit the outer loop
            return [], None 
        
        # Handle all other HTTP errors (4xx or 5xx) as a general failure for retry/exit
        print(f"Error making request to CrossRef (Connection/Timeout): {e}")
        return [], None

    except requests.exceptions.RequestException as e:
        print(f"Error making request to CrossRef: {e}")
        return [], None

    data = response.json()
    next_cursor = data["message"].get("next-cursor")
    
    if "message" not in data or "items" not in data["message"]:
        print("Unexpected response format from CrossRef.")
        return [], None

    urls = []
    for item in data["message"]["items"]:
        found_link = False
        if "link" in item:
            for link in item["link"]:
                if link.get("content-type") in ["application/pdf", "text/html"]:
                    if link.get("content-version") in ["vor", "am"] or link.get("intended-application") == "text-mining":
                        urls.append(link.get("URL"))
                        found_link = True
                        break

        if not found_link and "URL" in item:
            urls.append(item["URL"])

    return urls, next_cursor

def generate_article_urls(query: str):
    """
    Given a query, yield article URLs from CrossRef continuously until no more
    results or an API error occurs. This uses the * cursor for deep pagination.
    """
    cursor = '*'
    seen_urls = set()
    
    print(f"Starting continuous search for articles related to '{query}'...")
    
    while True:
        # Fetch a batch of URLs (rows=10 is a good default batch size)
        urls, next_cursor = fetch_crossref_urls(query, rows=100, cursor=cursor)

        if not urls:
            if cursor is None:
                print("CrossRef: Reached end of results for the current query.")
                break
            # If cursor is present but no URLs, sometimes CrossRef has empty pages.
            print("CrossRef: Received empty batch. Pausing and trying again.")
            time.sleep(5)
            continue 
        
        new_urls = []
        for url in urls:
            # Check for local duplicates within the search session
            if url not in seen_urls:
                seen_urls.add(url)
                new_urls.append(url)
        
        # Yield the new unique URLs found in this batch
        yield new_urls

        if next_cursor is None:
            print("CrossRef: Reached the last page of results.")
            break
        
        # Update cursor for the next iteration
        cursor = next_cursor
        
        # Be polite to the CrossRef API
        time.sleep(1)