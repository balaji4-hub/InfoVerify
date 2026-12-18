# InfoVerify

**An Evidence-Grounded Explainable AI Framework for Multi-Source Misinformation and Factual Claim Verification**

InfoVerify is a full-stack web application that verifies individual factual claims using external evidence rather than predicting whether an entire article is fake or genuine.

## Key Features
- **User Authentication:** Secure registration and login with `bcrypt` password hashing and Flask sessions.
- **Multi-Modal Input:** Verify raw text, news/website URLs (via `BeautifulSoup`), or screenshots/images (via Tesseract OCR).
- **NLP Claim Extraction:** Uses `spaCy` (`en_core_web_sm`) to filter out opinions and questions, isolating checkable factual claims.
- **Multi-Source RAG Retrieval:** Queries Wikipedia, DuckDuckGo, and Google Fact Check Tools API, then ranks snippets semantically using `SentenceTransformer` (`all-MiniLM-L6-v2`) and `ChromaDB`.
- **NLI Verification & Scoring:** Uses `cross-encoder/nli-deberta-v3-small` combined with domain credibility and publication recency to output a 4-way verdict:
  - `Supported`
  - `Contradicted`
  - `Partially Supported`
  - `Insufficient Evidence`
- **History & Admin Dashboard:** View past verification reports and system-wide analytics with Chart.js.

## Tech Stack
- **Backend:** Python, Flask, Flask-SQLAlchemy, PostgreSQL
- **AI / NLP:** spaCy, SentenceTransformers, ChromaDB, Hugging Face Transformers (DeBERTa-v3 NLI), PyTorch
- **OCR & Scraping:** Tesseract OCR (`pytesseract`, `Pillow`), `requests`, `BeautifulSoup4`
- **Frontend:** HTML, CSS, JavaScript, Chart.js

## Setup Instructions
1. **Clone the repository:**
   ```bash
   git clone https://github.com/balaji4-hub/InfoVerify.git
   cd InfoVerify
   ```
2. **Create and activate a virtual environment:**
   ```powershell
   python -m venv venv
   .\venv\Scripts\Activate.ps1
   ```
3. **Install dependencies:**
   ```powershell
   pip install -r requirements.txt
   python -m spacy download en_core_web_sm
   ```
4. **Configure `.env`:**
   Create a `.env` file in the root directory:
   ```env
   SECRET_KEY=your-secret-key
   DATABASE_URL=postgresql+psycopg2://postgres:YOUR_PASSWORD@localhost:5432/infoverify_db
   ```
5. **Run the application:**
   ```powershell
   python app.py
   ```
6. **Run evaluation (optional):**
   ```powershell
   python evaluation/eval_fever.py
   ```
