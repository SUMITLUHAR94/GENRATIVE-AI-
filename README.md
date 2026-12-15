# Study Buddy – Your Personal AI EdTech Tutor

**Study Buddy** is a full-stack, AI-powered EdTech learning assistant built with **Python**, **Streamlit**, **Google Gemini (`google-genai`)**, **ChromaDB**, **Sentence Transformers**, and **SQLite**. Students can upload lecture notes (PDF, DOCX, TXT), generate tailored summaries, take validated MCQ quizzes, ask questions through a source-cited RAG AI Tutor, and track learning performance over time.

---

## Key Features

- **Student Dashboard**: Real-time overview of uploaded documents, quizzes attempted, average score, overall progress, quick actions, and recent activity.
- **Notes Upload & Vector Indexing**: Drag-and-drop multi-file upload (`PDF`, `DOCX`, `TXT`) with SHA-256 duplicate prevention, empty/scanned PDF detection, page-level metadata extraction, Sentence Transformer embeddings, and persistent ChromaDB storage.
- **AI Summary Generator**: Generate *Short*, *Medium*, *Detailed*, *Bullet Point*, or *Exam-Oriented* summaries with optional definitions, key concepts, keywords, exam points, and chapter-wise breakdowns.
- **Automatic MCQ Quiz Generator**: Generates strictly validated 4-option MCQs (`5`, `10`, `15`, or `20` questions) at *Easy*, *Medium*, or *Hard* difficulty with automatic JSON retry, one-question-at-a-time interface, question navigation, explanations, and **Full / Incorrect-Only Quiz Retakes**.
- **AI Doubt-Solving Chatbot (RAG)**: Semantic search over uploaded notes via ChromaDB + Sentence Transformers, answering with inline source document & page citations and separating note-grounded facts from optional general explanations.
- **Global Difficulty Selector**: Switch between *Beginner*, *Intermediate*, and *Advanced* anytime to adapt summaries, quizzes, and tutor explanations.
- **Performance Analytics & Weak-Topic Analysis**: Interactive Plotly charts for quiz trends and document-wise accuracy, weak-topic revision alerts, and full past-attempt review.
- **Settings & Theming**: Light and Dark mode UI, persistent preferences, Gemini model configuration using the API key from `.env`, and chat/note management.

---

## Technology Stack

| Layer | Technology |
| --- | --- |
| Frontend / UI | Python, Streamlit, Custom CSS, Plotly |
| AI / LLM | Google Gemini API (`google-genai` SDK) |
| Vector Database | ChromaDB (Persistent Local Client) |
| Embeddings | Sentence Transformers (`all-MiniLM-L6-v2`) |
| Document Parsing | `pypdf`, `python-docx` |
| Relational Storage | SQLite (`database/schema.sql`) |
| Testing | `pytest` |

---

## Project Architecture

```text
study-buddy/
├── app.py
├── config.py
├── requirements.txt
├── .env.example
├── .gitignore
├── README.md
├── .streamlit/
│   └── config.toml
├── database/
│   ├── __init__.py
│   ├── db.py
│   └── schema.sql
├── services/
│   ├── __init__.py
│   ├── gemini_service.py
│   ├── document_service.py
│   ├── embedding_service.py
│   ├── chroma_service.py
│   ├── rag_service.py
│   ├── summary_service.py
│   ├── quiz_service.py
│   └── analytics_service.py
├── pages/
│   ├── __init__.py
│   ├── dashboard.py
│   ├── upload_notes.py
│   ├── summary.py
│   ├── quiz.py
│   ├── ai_tutor.py
│   ├── performance.py
│   └── settings.py
├── utils/
│   ├── __init__.py
│   ├── helpers.py
│   ├── prompts.py
│   ├── validators.py
│   └── styles.py
├── data/
│   └── uploads/
└── tests/
    ├── __init__.py
    ├── test_documents.py
    ├── test_quiz.py
    └── test_rag.py
```

---

## Setup & Installation

### 1. Create a Virtual Environment

```bash
cd study-buddy
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
source .venv/bin/activate
```

### 2. Install Dependencies

```bash
pip install -r requirements.txt
```

### 3. Configure Gemini API Key

1. Obtain an API key from [Google AI Studio](https://aistudio.google.com/).
2. Copy `.env.example` to `.env`:
   ```bash
   cp .env.example .env
   ```
3. Set your API key and model in `.env`:
   ```env
   GEMINI_API_KEY=your_actual_gemini_api_key
   GEMINI_MODEL=gemini-2.5-flash
   ```
   *(The API key is loaded from `.env`; model preferences can also be updated from the **Settings** page.)*

### 4. Initialize & Run the Application

SQLite (`data/study_buddy.db`) and ChromaDB (`data/chroma_db/`) initialize automatically on first launch.

```bash
streamlit run app.py
```

### 5. Run Automated Tests

```bash
pytest -v
```

---

## Screenshots

*(Add screenshots of your Dashboard, Notes Upload, AI Summary, Quiz Player, AI Tutor, and Performance Analytics pages here after running the app.)*

---

## Git & GitHub Setup

```bash
git init
git add .
git status   # Verify .env, data/*.db, data/chroma_db/, and data/uploads/ are ignored
git commit -m "Initial commit: Study Buddy AI EdTech Tutor"
git branch -M main
git remote add origin https://github.com/<your-username>/study-buddy.git
git push -u origin main
```

Never commit `.env`, API keys, SQLite databases, uploaded student files, or ChromaDB vector directories.
