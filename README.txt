========================================================================
                      NUTRACEUTICAL HEALTH RESEARCH PIPELINE
========================================================================

An automated ingestion and extraction pipeline built to compile publicly available 
scientific research on nutraceuticals (tiny, natural molecules) into structured 
JSON text files.

Originally developed for my computer science capstone project with biotech startup 
LEVL Health, this refactored pipeline searches academic databases, 
for research publications, parses text content from either HTML or PDF structures,
and uses Google's Gemini 2.5-flash-lite LLM to extract structured facts.

------------------------------------------------------------------------
1. PROJECT ARCHITECTURE & COMPONENTS
------------------------------------------------------------------------

* kg.py
  The core extraction and ingestion engine. It handles:
  - Downloading/fetching content from local files or web URLs.
  - Parsing PDFs using PyMuPDF (fitz) and HTML using trafilatura.
  - Using extraction prompt to query Google's Gemini API 
    (gemini-2.5-flash-lite) to output structured JSON.
  - Saving JSON files locally in a "json/" directory.

* nate_crossref_searcher.py
  An academic search script using the CrossRef REST API. It handles:
  - Cursor deep pagination (academic search technique)
  - Filtering searches for open-access journal articles with full text.
  - Prioritizing direct PDFs or HTML copies.

* nate_main_populator.py
  The orchestrator that wires up the searcher and the ingestion engine. It handles:
  - Continuous pipeline population.
  - Exponential backoff when queries fail to circumvent API rate limit bottlenecks.
  - Limiting ingestion based on user parameters.
  - Compiling a performance report upon completion.

------------------------------------------------------------------------
2. DEPENDENCIES & REQUIREMENTS
------------------------------------------------------------------------

To run this pipeline, you need Python 3.8+ and the following external packages:

* requests      - For querying APIs and downloading HTML/PDF files.
* python-dotenv - For loading environment variables (specifically, your Gemini API key) from a .env file.
* PyMuPDF       - For extracting structured text from PDF research articles (imported as 'fitz').
* trafilatura   - For extracting structured text from from HTML web pages 
* google-genai  - To interface with the Gemini model in order to convert the reserach paper into a JSON

------------------------------------------------------------------------
3. INSTALLATION & SETUP
------------------------------------------------------------------------

Follow these steps to set up and run the pipeline locally:

Step 1: Set up a virtual environment (Recommended)
  $ python -m venv venv
  $ source venv/bin/activate  # On macOS/Linux
  $ venv\Scripts\activate     # On Windows (Command Prompt)
  $ .\venv\Scripts\Activate.ps1 # On Windows (PowerShell)

Step 2: Install dependencies
  Run the following command to install all required third-party packages:
  $ pip install requests python-dotenv PyMuPDF trafilatura google-genai

Step 3: Configure Environment Variables
  Create a file named ".env" in the root directory of this project. Add your Gemini 
  API key to it like this:
  
  GEMINI_API_KEY=your_actual_gemini_api_key_here

------------------------------------------------------------------------
4. HOW TO USE / RUN DEMONSTRATIONS
------------------------------------------------------------------------


* RUNNING THE FULL CONTINUOUS SEARCH & PIPELINE (via nate_main_populator.py)
  
  You can run an automated query loop. The populator will continously search CrossRef, 
  download available open-access articles, use Gemini API to extract a JSON, and save results.

  Search for a scientific topic (e.g., "rapamycin longevity") and limit to 5 articles:
    $ python nate_main_populator.py "rapamycin longevity" --ingest-limit 5

  Search indefinitely (no limit):
    $ python nate_main_populator.py "resveratrol metabolism"
    
* INGESTING AN INDIVIDUAL FILE OR URL (using kg.py)
  
  Ingest a single local PDF:
    $ python kg.py --pdf "/path/to/research_paper.pdf"

  Ingest a ZIP file containing multiple PDFs:
    $ python kg.py --zip "/path/to/archive_of_papers.zip"

  Ingest from a web URL (HTML web page or a direct PDF link):
    $ python kg.py --url "https://pmc.ncbi.nlm.nih.gov/articles/PMC10150117/"

  Ingest a local HTML file:
    $ python kg.py --html "/path/to/downloaded_page.html"


------------------------------------------------------------------------
5. OUTPUTS & PIPELINE REPORTS
------------------------------------------------------------------------

* JSON Outputs:
  All processed and successfully extracted facts will be written to individual JSON 
  files inside the "json/" directory. They are named by their DOI.

* Ingestion Report:
  At the end of a populator run, a performance report is generated under the format:
  "ingestion_report_<query>_<timestamp>.txt". It contains:
  - Successful/failed URL tallies and success rates.
  - Processing durations.
  - A sample list of failed URLs for diagnostic tracking.
========================================================================
