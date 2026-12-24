# SDA: Study & Discovery AI

**Live Website:** https://sda-kd.cloud.run *(backup URL: https://study-bhooot-72414021361.asia-east1.run.app)*

**SDA: Study & Discovery AI** *(formerly Study Buddy / Study Bhooot)* is a full-stack, mobile-responsive AI EdTech learning assistant built with **HTML5**, **CSS3**, **JavaScript**, **Bootstrap 5**, **Python (Starlette + Uvicorn)**, **Firebase Auth**, **Google Gemini (`google-genai`) + Free OpenAI-Compatible Providers (Groq, OpenRouter, Mistral, Hugging Face)**, **ChromaDB** *(with lightweight SQLite fallback)*, **Sentence Transformers** *(with lightweight pure-Python embedding fallback)*, and **SQLite**. Students can sign in with **Google, Email, or Phone OTP** to sync workspaces across devices and receive an auto-generated **SDA Access ID**, upload lecture notes (PDF, DOCX, TXT) in isolated workspaces, generate tailored summaries with PDF export, take validated MCQ quizzes, practice with 3D active-recall flashcards, focus with a live Pomodoro timer, ask questions through a source-cited RAG AI Tutor, and connect free AI platforms from the **Connect Free AI** modal (no raw API key input inside **Settings**).

---

## Key Features

- **Student Dashboard**: Real-time overview of uploaded documents, quizzes attempted, average score, overall progress, quick actions, and recent activity.
- **Firebase Auth & SDA Access ID**: Sign in with **Google** (enabled out of the box), **Email/Password**, or **Phone SMS OTP** (enable in Firebase Console). Automatically provisions a unique personal **SDA Access ID** per verified account and scopes study data across devices.
- **Multi-Platform Free AI Engine**: Use server **Inbuilt AI** (via `.env` / Secret Manager) or connect free-tier keys from **Google Gemini**, **Groq**, **OpenRouter**, **Mistral AI**, or **Hugging Face** in the separate **Connect Free AI** dialog.
- **Notes Upload & Vector Indexing**: Drag-and-drop multi-file upload (`PDF`, `DOCX`, `TXT`) with SHA-256 duplicate prevention, empty/scanned PDF detection, page-level metadata extraction, Sentence Transformer embeddings, and persistent ChromaDB storage.
- **AI Summary Generator**: Generate *Short*, *Medium*, *Detailed*, *Bullet Point*, or *Exam-Oriented* summaries with optional definitions, key concepts, keywords, exam points, and chapter-wise breakdowns.
- **Automatic MCQ Quiz Generator**: Generates strictly validated 4-option MCQs (`5`, `10`, `15`, or `20` questions) at *Easy*, *Medium*, or *Hard* difficulty with automatic JSON retry, one-question-at-a-time interface, question navigation, explanations, and **Full / Incorrect-Only Quiz Retakes**.
- **AI Doubt-Solving Chatbot (RAG)**: Semantic search over uploaded notes via ChromaDB + Sentence Transformers, answering with inline source document & page citations and separating note-grounded facts from optional general explanations.
- **Global Difficulty Selector**: Switch between *Beginner*, *Intermediate*, and *Advanced* anytime to adapt summaries, quizzes, and tutor explanations.
- **Active Recall Flashcards & Focus Studio**: 3D flip flashcards (`Again / Good / Easy`) with Anki CSV export, live Pomodoro timer, adaptive weak-topic study planner, and cheat-sheet extractor.
- **Performance Analytics & Weak-Topic Analysis**: Interactive HTML5 Canvas charts for quiz trends and document-wise accuracy, weak-topic revision alerts, and full past-attempt review.
- **Settings & Theming**: Clean Light and Dark mode UI (`data-bs-theme`), page scaling, account overview, and AI Engine status (no raw API key input box inside Settings).

---

## Technology Stack

| Layer | Technology |
| --- | --- |
| Frontend / UI | HTML5, CSS3, JavaScript, Bootstrap 5.3, Bootstrap Icons |
| Backend / API | Python, Starlette (ASGI), Uvicorn |
| Auth | Firebase Authentication (Google, Email/Password, Phone OTP) |
| AI / LLM | Inbuilt Server Keys + Google Gemini, Groq, OpenRouter, Mistral, Hugging Face |
| Vector Database | ChromaDB (Persistent Local Client) |
| Embeddings | Sentence Transformers (`all-MiniLM-L6-v2`) |
| Document Parsing | `pypdf`, `python-docx` |
| Relational Storage | SQLite (`database/schema.sql`) |
| Testing | `pytest`, `httpx` / `starlette.testclient` |

---

## Project Architecture

```text
study-buddy/
├── app.py
├── study.html
├── config.py
├── requirements.txt
├── .env.example
├── .gitignore
├── README.md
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
├── utils/
│   ├── __init__.py
│   ├── helpers.py
│   ├── prompts.py
│   └── validators.py
├── data/
│   └── uploads/
└── tests/
    ├── __init__.py
    ├── test_documents.py
    ├── test_quiz.py
    ├── test_rag.py
    └── test_web_app.py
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
python app.py
# Or with auto-reload:
uvicorn app:app --reload
```
Then open `http://127.0.0.1:8000` in your browser.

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
