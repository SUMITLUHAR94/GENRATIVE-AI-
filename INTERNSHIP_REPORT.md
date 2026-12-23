# Project Report: Study Buddy – Your Personal AI EdTech Tutor

> Replace the bracketed fields below (`[Student Name]`, `[Enrollment No.]`, etc.) with your college and internship details before printing or exporting to Word/PDF.

---

## Title Page

**PROJECT TITLE:** Study Buddy – Your Personal AI EdTech Tutor  
**REPORT TYPE:** College Internship Project Documentation  
**SUBMITTED BY:** `[Student Name]`  
**ENROLLMENT / ROLL NO.:** `[Enrollment / Roll Number]`  
**DEGREE & BRANCH:** `[e.g., B.Tech / BCA / MCA – Computer Science & Engineering]`  
**INSTITUTE / COLLEGE:** `[College / University Name]`  
**INTERNSHIP ORGANIZATION:** `[Company / Organization Name]`  
**INTERNAL / EXTERNAL GUIDE:** `[Guide Name & Designation]`  
**ACADEMIC YEAR:** `2026–2027`  

---

## Candidate Declaration

I hereby declare that the project report titled **"Study Buddy – Your Personal AI EdTech Tutor"** is an authentic record of my internship project work carried out under the supervision of `[Guide Name]`. All system modules, database schemas, API endpoints, and user interfaces documented in this report reflect the implemented software system.

**Date:** `21-12-2026`  
**Place:** `[City]`  
**Signature of Student:** `_______________________`

---

## Abstract

Students frequently study from fragmented PDF lecture slides, Word documents, and text notes without an interactive way to summarize key ideas, verify conceptual understanding, or obtain grounded answers to doubts. Generic AI chatbots can hallucinate facts outside the syllabus or fail to reference exact pages in a student's course material.

**Study Buddy** is a full-stack, AI-powered Educational Technology (EdTech) web application designed to solve this problem using **Retrieval-Augmented Generation (RAG)**, **vector similarity search**, and **structured LLM assessment generation**. Built with a **Python Starlette (ASGI) + Uvicorn** backend and a **single-file HTML5, CSS3, Vanilla JavaScript, and Bootstrap 5.3** frontend (`study.html`), the platform integrates **Google Gemini (`google-genai` SDK)**, **ChromaDB** persistent vector storage, **Sentence Transformers (`all-MiniLM-L6-v2`)** embeddings, and **SQLite** relational persistence.

The system provides 10 unified study tools: **Dashboard**, **Split-Screen Study Studio**, **Upload Notes**, **AI Summary Generator**, **Automatic MCQ Quiz Generator**, **Ask AI Tutor (RAG)**, **Active Recall 3D Flashcards**, **Focus Studio (Pomodoro Timer & Adaptive Study Planner)**, **My Performance Analytics**, and **Settings**. Learning depth automatically adapts to the student's prompt without manual difficulty toggles, and all generated summaries, quizzes, and tutor responses remain grounded in the student's uploaded materials with page-level source citations.

---

## 1. Introduction

### 1.1 Background
Modern higher education relies heavily on digital study handouts (`PDF`, `DOCX`, `TXT`). While reading static notes is passive, cognitive science demonstrates that active recall, spaced repetition, immediate formative feedback, and targeted remediation of weak topics significantly improve retention. **Study Buddy** brings all of these learning workflows into one local-first web application powered by semantic embeddings and Google Gemini.

### 1.2 Problem Statement
Traditional study workflows and generic AI assistants suffer from four core limitations:
1. **Unverified AI Hallucinations:** General-purpose chatbots often fabricate definitions or use external terminology that contradicts a student's specific syllabus.
2. **Lack of Source Attribution:** Students cannot easily verify which lecture slide or page number supports an AI explanation.
3. **Passive Reading Without Practice:** Reading long PDFs does not automatically produce exam-ready MCQ tests or flashcards.
4. **No Performance Tracking:** Students lack historical tracking across quiz attempts to identify weak subjects needing revision.

### 1.3 Objectives
- Build an end-to-end document ingestion pipeline supporting `PDF`, `DOCX`, and `TXT` notes with duplicate detection (`SHA-256`) and page-level metadata preservation.
- Implement semantic vector indexing using `all-MiniLM-L6-v2` embeddings and persistent `ChromaDB` storage.
- Deliver a source-cited RAG AI Tutor that separates note-grounded facts from optional general intuition.
- Generate validated 4-option MCQ quizzes with automatic JSON schema validation, retry recovery, grading, and full or incorrect-only retakes.
- Provide prompt-adaptive difficulty (`infer_difficulty_from_prompt`) so complexity adjusts automatically from the student's prompt.
- Package the complete responsive UI (Light and Dark mode, Bootstrap 5.3, fluid scaling, 3D flashcards, Pomodoro timer, and Canvas performance charts) inside a single self-contained frontend file (`study.html`).

---

## 2. System Analysis & Requirements

### 2.1 Existing System vs. Proposed System

| Aspect | Traditional Study / Generic Chatbots | Proposed System (Study Buddy) |
| --- | --- | --- |
| Grounding | Relies on general pre-training; prone to off-syllabus hallucinations | Grounded strictly in student-uploaded `PDF`/`DOCX`/`TXT` chunks via ChromaDB |
| Source Traceability | No page citations | Inline source chips showing filename, page number, and cosine similarity % |
| Active Recall | Manual note rewriting or separate flashcard apps | Built-in AI Summary, 3D Flip Flashcards (CSV export), and validated MCQ Quizzes |
| Difficulty Control | Static responses or manual settings | Prompt-adaptive difficulty inference (`Beginner`, `Intermediate`, `Advanced`) |
| Analytics | No mastery tracking | SQLite history, Canvas trend/bar charts, and weak-topic revision alerts (`< 60%`) |
| Frontend Delivery | Heavy multi-page reloads | Single-file HTML5 + CSS3 + JS + Bootstrap 5.3 SPA served via Starlette ASGI |

### 2.2 Functional Requirements
- **Document Management:** Upload multiple `.pdf`, `.docx`, or `.txt` files (up to `250 MB` each), reject empty or scanned image-only PDFs, prevent duplicates via `SHA-256` hash, and delete documents cleanly from SQLite, ChromaDB, and disk.
- **Split-Screen Study Studio:** Browse extracted chunks page-by-page, highlight search keywords, and chat with the AI Tutor alongside the source reader with clickable page citations.
- **AI Summary Generator:** Generate *Short*, *Medium*, *Detailed*, *Bullet Point*, or *Exam-Oriented* summaries with configurable sections (*Definitions*, *Key Concepts*, *Keywords*, *Exam Points*, *Chapter-wise*) and `.md` export.
- **Automatic Quiz Generator:** Generate `5`, `10`, `15`, or `20` validated MCQs (`Easy`, `Medium`, `Hard`) with interactive question navigation, instant grading, explanations, and **Full / Incorrect-Only Retakes**.
- **RAG AI Tutor:** Semantic top-K retrieval (`top_k = 2..10`), conversation history persistence in SQLite, quick starter prompts, and retrieved excerpt inspection.
- **Flashcards & Focus Studio:** 3D flip flashcards (`Again` / `Good` / `Easy` confidence counters + CSV export), 1-second Pomodoro timer, adaptive weak-topic task planner, and 1-page cheat-sheet extractor.
- **Performance Analytics & Settings:** Quiz score history chart, document average bar chart, attempt-by-attempt answer review, Gemini model configuration, and Light/Dark theme persistence.

### 2.3 Non-Functional Requirements
- **Security & Integrity:** Parameterized SQLite queries (`PRAGMA foreign_keys = ON`), HTML escaping on all dynamic UI text (`escapeHtml`), sanitized filenames (`sanitize_filename`), and `.env` API key isolation.
- **Responsiveness & Accessibility:** Responsive layout across Mobile (`390x844`), Tablet, Desktop (`1280x800`), and Widescreen (`1536x864`), plus UI scaling (`compact` / `normal` / `large`).
- **Reliability:** Up to `3` automatic JSON validation retries for MCQ generation and automatic chunk-derived flashcard fallback when Gemini is unconfigured or unavailable.

### 2.4 Software & Hardware Requirements

| Category | Specification |
| --- | --- |
| Operating System | Windows 10/11 (or Linux / macOS) |
| Runtime | Python `3.14` (Virtual Environment `.venv`) |
| Backend Packages | `starlette>=0.40.0`, `uvicorn>=0.30.0`, `python-multipart>=0.0.9`, `httpx>=0.27.0` |
| AI & Vector Packages | `google-genai>=1.0.0`, `chromadb>=0.5.0`, `sentence-transformers>=3.0.0` |
| Parsing & Data | `pypdf>=5.0.0`, `python-docx>=1.1.0`, `python-dotenv>=1.0.1`, `pandas>=2.2.0` |
| Frontend Stack | HTML5, CSS3, Vanilla ES6+ JavaScript, Bootstrap `5.3.3`, Bootstrap Icons `1.11.3` |
| Testing | `pytest>=8.0.0`, `starlette.testclient.TestClient` |
| Hardware (Minimum) | 4 GB RAM (8 GB recommended for Sentence Transformers), 2 GB free disk space |

---

## 3. System Architecture & Technology Stack

### 3.1 High-Level Architecture

Study Buddy follows a clean three-tier modular architecture:
1. **Presentation Layer (`study.html`):** Single-file responsive SPA using Bootstrap 5.3, Light/Dark CSS custom properties, 3D CSS transforms, and HTML5 Canvas charts communicating asynchronously via `fetch()` JSON/multipart APIs.
2. **Application / API Layer (`app.py`):** Starlette ASGI server running on Uvicorn, dispatching requests to threadpool-executed Python services.
3. **Service & Persistence Layer (`services/`, `database/`, `utils/`):** Independent business services backed by SQLite (`data/study_buddy.db`), ChromaDB (`data/chroma_db/`), local disk uploads (`data/uploads/`), and Google Gemini API (`gemini-2.5-flash`).

```mermaid
flowchart TD
    User["Student Browser (study.html: HTML5, CSS3, JS, Bootstrap 5.3)"] -->|HTTP / JSON / Multipart| API["Starlette ASGI Server (app.py on Uvicorn)"]

    subgraph Services["Modular Python Service Layer"]
        DocSvc["DocumentService (pypdf, python-docx, chunking)"]
        EmbedSvc["EmbeddingService (all-MiniLM-L6-v2)"]
        SumSvc["SummaryService"]
        QuizSvc["QuizService (JSON Validation & Grading)"]
        RagSvc["RAGService (Semantic Context + Citations)"]
        AnaSvc["AnalyticsService (KPIs & Weak Topics)"]
        GemSvc["GeminiService (google-genai SDK)"]
    end

    subgraph Storage["Local Persistence & External AI"]
        SQLite[("SQLite DB (data/study_buddy.db)")]
        Chroma[("ChromaDB Vector Store (data/chroma_db)")]
        Uploads[("Local File Uploads (data/uploads)")]
        GeminiCloud["Google Gemini API"]
    end

    API --> DocSvc
    API --> SumSvc
    API --> QuizSvc
    API --> RagSvc
    API --> AnaSvc

    DocSvc --> EmbedSvc
    DocSvc --> Chroma
    DocSvc --> SQLite
    DocSvc --> Uploads

    SumSvc --> DocSvc
    SumSvc --> GemSvc
    QuizSvc --> DocSvc
    QuizSvc --> GemSvc
    QuizSvc --> SQLite
    RagSvc --> EmbedSvc
    RagSvc --> Chroma
    RagSvc --> GemSvc
    RagSvc --> SQLite
    AnaSvc --> SQLite
    GemSvc --> GeminiCloud
```

### 3.2 Directory Structure

```text
study-buddy/
├── app.py                     # Starlette ASGI web server & REST API (717 lines)
├── study.html                 # Unified single-file HTML5 + CSS3 + JS + Bootstrap 5.3 UI (3,333 lines)
├── config.py                  # Paths, chunk limits, env loading, Gemini config helpers
├── requirements.txt           # Project dependencies
├── README.md                  # Setup & usage documentation
├── database/
│   ├── __init__.py
│   ├── db.py                  # Parameterized SQLite DatabaseManager
│   └── schema.sql             # Relational schema (6 tables, 5 indexes)
├── services/
│   ├── __init__.py
│   ├── analytics_service.py   # Dashboard KPIs, history, subject stats, weak topics
│   ├── chroma_service.py      # Persistent ChromaDB cosine-similarity client
│   ├── document_service.py    # Validation, PDF/DOCX/TXT extraction, chunking, rollback
│   ├── embedding_service.py   # SentenceTransformer all-MiniLM-L6-v2 wrapper
│   ├── gemini_service.py      # google-genai text & JSON client
│   ├── quiz_service.py        # Quiz generation, retries, retakes, grading
│   ├── rag_service.py         # End-to-end RAG query, filtering, citation extraction
│   └── summary_service.py     # Note-grounded AI summary builder
├── utils/
│   ├── __init__.py
│   ├── helpers.py             # SHA-256 hash, filename sanitizer, text cleaner, chunker
│   ├── prompts.py             # Prompt templates & infer_difficulty_from_prompt
│   └── validators.py          # File validation, JSON extraction, MCQ schema validation
├── data/
│   ├── study_buddy.db         # SQLite database (auto-initialized)
│   ├── chroma_db/             # Persistent ChromaDB vector store
│   └── uploads/               # Stored original uploaded files
└── tests/
    ├── __init__.py
    ├── test_documents.py      # Upload, extraction, chunking, duplicate tests
    ├── test_quiz.py           # Quiz JSON validation, retries, grading tests
    ├── test_rag.py            # ChromaDB + RAG pipeline + chat persistence tests
    └── test_web_app.py        # HTML structural checks, API workflow, difficulty inference tests
```

---

## 4. Database Design & Vector Storage

### 4.1 Relational Database Entity-Relationship Diagram (SQLite)

Defined in `database/schema.sql` with `PRAGMA foreign_keys = ON`:

```mermaid
erDiagram
    DOCUMENTS ||--o{ QUIZZES : "generates"
    DOCUMENTS ||--o{ CHAT_HISTORY : "scopes"
    QUIZZES ||--o{ QUIZ_RESULTS : "evaluated_by"
    QUIZ_RESULTS ||--o{ QUIZ_ANSWERS : "contains"

    DOCUMENTS {
        TEXT id PK
        TEXT filename
        TEXT file_hash UK
        INTEGER file_size
        TEXT upload_date
        TEXT file_type
        TEXT processing_status
        INTEGER page_count
        INTEGER chunk_count
    }

    QUIZZES {
        TEXT id PK
        TEXT quiz_name
        TEXT document_id FK
        TEXT difficulty
        INTEGER total_questions
        TEXT questions_json
        TEXT created_at
    }

    QUIZ_RESULTS {
        TEXT id PK
        TEXT quiz_id FK
        INTEGER total_questions
        INTEGER correct_answers
        INTEGER wrong_answers
        REAL score_percentage
        TEXT completed_at
    }

    QUIZ_ANSWERS {
        TEXT id PK
        TEXT result_id FK
        INTEGER question_id
        TEXT selected_answer
        TEXT correct_answer
        INTEGER is_correct
    }

    CHAT_HISTORY {
        TEXT id PK
        TEXT session_id
        TEXT user_message
        TEXT ai_response
        TEXT document_id FK
        TEXT sources_json
        TEXT created_at
    }

    APP_SETTINGS {
        TEXT key PK
        TEXT value
        TEXT updated_at
    }
```

### 4.2 Vector Database Schema (`ChromaDB`)
Managed by `services/chroma_service.py` using `PersistentClient` (`hnsw:space = cosine`) on collection `study_buddy_notes`:
- **ID Format:** `{document_id}_chunk_{idx}`
- **Embedding Model:** `all-MiniLM-L6-v2` (normalized float vectors via `EmbeddingService.embed_texts`)
- **Stored Metadata per Chunk:** `document_id`, `filename`, `page_number`, `chunk_index`
- **Batch Upsert:** Chunks are upserted in batches of `100` to handle large study documents safely, with automatic rollback if SQLite insertion fails.

---

## 5. Core Modules & Algorithms

### 5.1 Document Ingestion, Cleaning & Overlapping Chunking
Implemented across `services/document_service.py` and `utils/helpers.py`:
1. **Validation (`validate_uploaded_file`):** Restricts extensions to `.pdf`, `.docx`, `.txt`, checks non-empty bytes, and enforces `MAX_UPLOAD_SIZE_MB = 250`.
2. **Duplicate Prevention:** Computes a `SHA-256` hash (`compute_file_hash`); if `db.get_document_by_hash` finds a match, raises `DuplicateDocumentError`.
3. **Extraction:** Uses `pypdf.PdfReader` (page-by-page), `python-docx` (paragraphs + tables), and `UTF-8`/`latin-1` decoding for `.txt`. Empty or image-only PDFs trigger a descriptive OCR guidance error.
4. **Overlapping Boundary-Aware Chunking (`chunk_text`):** Uses `CHUNK_SIZE = 900` characters and `CHUNK_OVERLAP = 150` characters, preferring breaks on `\n\n`, `. `, `? `, `! `, `\n`, or spaces near the window end.

### 5.2 Retrieval-Augmented Generation (RAG) Pipeline
Implemented in `services/rag_service.py`:

```mermaid
sequenceDiagram
    actor Student
    participant UI as "study.html (AI Tutor / Studio)"
    participant API as "app.py (/api/tutor/ask)"
    participant RAG as "RAGService"
    participant Emb as "EmbeddingService"
    participant VDB as "ChromaService"
    participant LLM as "GeminiService"
    participant DB as "SQLite DatabaseManager"

    Student->>UI: Submits question (e.g., "Explain simply...")
    UI->>API: POST /api/tutor/ask
    API->>RAG: ask_tutor(question, session_id, document_id)
    RAG->>RAG: infer_difficulty_from_prompt(question)
    RAG->>Emb: embed_query(question)
    Emb-->>RAG: Query vector
    RAG->>VDB: query_similar(vector, n_results=top_k, document_id)
    VDB-->>RAG: Top-K chunks with similarity scores
    RAG->>DB: get_chat_history(session_id, limit=12)
    RAG->>LLM: generate_text(grounded prompt + citations rule)
    LLM-->>RAG: Markdown answer citing [filename, p. X]
    RAG->>DB: save_chat_message(question, answer, sources_json)
    RAG-->>API: {answer, sources, retrieved_chunks, adapted_difficulty}
    API-->>UI: Render answer, citation chips & adapted badge
```

### 5.3 Prompt-Adaptive Difficulty Inference
Implemented in `infer_difficulty_from_prompt` (`utils/prompts.py`):
- Scans the student's question or optional prompt instruction for complexity cues without requiring manual sidebar dropdowns:
  - **Beginner Cues:** `"beginner"`, `"simple"`, `"simply"`, `"easy"`, `"basic"`, `"eli5"`, `"from scratch"`, `"step by step"`, `"no jargon"`, `"intro"`.
  - **Advanced Cues:** `"advanced"`, `"rigorous"`, `"proof"`, `"derive"`, `"in-depth"`, `"deep dive"`, `"edge case"`, `"technical"`, `"formal"`, `"complex"`, `"graduate"`.
  - **Intermediate (Default):** Used when balanced or unspecified.
- Applied uniformly across `SummaryService`, `QuizService`, `RAGService`, Flashcard generation, and Cheat-Sheet extraction.

### 5.4 Validated MCQ Quiz Generation & Retakes
Implemented in `services/quiz_service.py` and `utils/validators.py`:
- Strips optional Markdown code fences (`extract_json_payload`), enforces 4 distinct non-empty options (`A`, `B`, `C`, `D`), validates `correct_answer` in `{A, B, C, D}`, enforces non-empty explanations, deduplicates questions, and retries up to `3` times on malformed JSON.
- Grades answers against stored keys, stores attempt summaries and per-question answers in SQLite, computes pass status (`PASS_SCORE_PERCENTAGE = 60.0`), and supports **Full Retake** or **Incorrect-Only Retake** sessions.

### 5.5 Learning Analytics & Weak-Topic Detection
Implemented in `services/analytics_service.py`:
- Computes a composite `learning_progress` score (0–100%) combining activity (`min(30, total_docs * 6 + total_quizzes * 4)`) and mastery (`average_score * 0.7`).
- Flags any document whose average quiz score falls below `60.0%` as a **Weak Topic** with actionable revision recommendations, feeding directly into **My Performance** and **Focus Studio's Adaptive Study Plan**.

---

## 6. REST API Specification

All endpoints are served by `app.py`:

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/` and `/study.html` | Serves single-file `study.html` with `Cache-Control: no-store` |
| `GET` | `/favicon.ico` | Returns `204 No Content` (favicon is embedded inline in `study.html`) |
| `GET` | `/api/bootstrap` | Returns app metadata, config lists, preferences, dashboard KPIs, and document list |
| `GET` | `/api/dashboard` | Returns updated dashboard summary KPIs and recent activity |
| `GET` | `/api/documents` | Lists all indexed documents ordered by upload date descending |
| `POST` | `/api/documents/upload` | Multipart multi-file upload (`PDF`, `DOCX`, `TXT`) into ChromaDB & SQLite |
| `GET` | `/api/documents/{doc_id}/chunks` | Returns page-grouped text chunks for the Split-Screen Study Studio reader |
| `DELETE` | `/api/documents/{doc_id}` | Deletes a document from SQLite, ChromaDB, and `data/uploads/` |
| `POST` | `/api/summary` | Generates a prompt-adapted Markdown summary from document notes |
| `POST` | `/api/quiz/generate` | Generates, validates, and persists an MCQ quiz |
| `POST` | `/api/quiz/retake` | Creates a persisted Full or Incorrect-Only retake quiz |
| `POST` | `/api/quiz/submit` | Grades answers, saves `quiz_results` & `quiz_answers`, and returns detailed review |
| `GET` | `/api/tutor/history` | Fetches recent chat history turns for a session |
| `DELETE` | `/api/tutor/history` | Clears chat history from SQLite |
| `POST` | `/api/tutor/ask` | Executes RAG retrieval + Gemini response + citation extraction |
| `POST` | `/api/flashcards/generate` | Generates JSON flashcards via Gemini (with chunk-derived offline fallback) |
| `POST` | `/api/focus/cheatsheet` | Extracts a 1-page exam cheat sheet with formulas, terms, and traps |
| `GET` | `/api/performance` | Returns summary KPIs, score history, document breakdown, weak topics, and chunk count |
| `GET` | `/api/performance/{result_id}` | Returns question-by-question answer review for a saved quiz attempt |
| `POST` | `/api/settings` | Persists theme, AI Tutor preferences, and Gemini model config |
| `POST` | `/api/settings/test-gemini` | Verifies live connectivity to the configured Gemini model |

---

## 7. User Interface Overview

The entire user interface resides in `study.html` (`3,333` lines) powered by **Bootstrap 5.3.3** and **Bootstrap Icons 1.11.3**:
- **Responsive Shell:** Sticky desktop sidebar (`clamp(284px, 20vw, 316px)`), mobile offcanvas drawer (`< 992px`), global top command bar with **Quick Jump (`Ctrl+K`)** modal, and **UI Scale (`A-` / `A` / `A+`)** persistence.
- **Dual Theme System:** Dynamic Light (`[data-bs-theme="light"]`) and Dark (`[data-bs-theme="dark"]`) CSS custom properties with high-contrast inputs, selects, checkboxes, and animated hover effects on all buttons.
- **10 Interactive Tools:** Dashboard (with SVG Overall Mastery ring), Split-Screen Study Studio, Upload Notes (drag-and-drop), AI Summary, Generate Quiz, Ask AI Tutor, 3D Flashcards (`.csv` export), Focus Studio (live 1-second Pomodoro timer + study checklist + cheat sheet), My Performance (HTML5 Canvas trend & bar charts), and Settings.

---

## 8. Software Testing & Verification

### 8.1 Automated Backend, HTML & API Test Suite
Executed via `.\.venv\Scripts\python.exe -m pytest -v` (`9 passed in 4.40s`):

| Test Module | Scope Verified | Cases | Status |
| --- | --- | --- | --- |
| `tests/test_documents.py` | File extension/size rules, text cleaning, overlapping chunking, TXT/DOCX extraction, SHA-256 duplicate rejection, deletion | 3 | Passed |
| `tests/test_quiz.py` | Fenced JSON extraction, invalid answer rejection, retry on malformed LLM JSON, grading & SQLite persistence (mocked Gemini) | 2 | Passed |
| `tests/test_rag.py` | ChromaDB vector insertion/query/deletion, RAG answer + citation persistence (mocked embeddings/Gemini) | 1 | Passed |
| `tests/test_web_app.py` | Single-file `study.html` delivery (`/` & `/study.html`), balanced HTML tags & unique DOM IDs, CSS hover rules, `Cache-Control: no-store`, `infer_difficulty_from_prompt`, full mocked Starlette `TestClient` API workflow | 3 | Passed |

### 8.2 Live Browser Verification
Verified on the running Uvicorn server (`http://127.0.0.1:8000`) across Desktop (`1280x800`) and Mobile (`390x844`) viewports in both Light and Dark modes:
- Confirmed `GET /` (`200 OK`), `GET /api/bootstrap` (`200 OK`), zero `/static/` requests, zero `404` errors, and zero browser console errors.
- Confirmed single-line responsive controls, zero horizontal body overflow on mobile, working Light/Dark toggling, UI scaling (`A-`/`A`/`A+`), Quick Jump modal, Pomodoro timer, adaptive study checklist, and prompt-adaptive inputs across AI Summary, Generate Quiz, Flashcards, and Focus Studio.

---

## 9. Conclusion & Future Scope

### 9.1 Conclusion
**Study Buddy** demonstrates how Retrieval-Augmented Generation, local vector databases, relational analytics, and a lightweight single-file Bootstrap 5 web interface can work together to turn passive lecture notes into an interactive personal tutor. By enforcing strict grounding, page-level citations, automated MCQ validation, and prompt-adaptive depth, the platform directly solves the reliability and workflow gaps of generic chatbots.

### 9.2 Future Scope
1. **OCR Support for Scanned PDFs:** Integrate `pytesseract` or multimodal vision extraction for image-only lecture slides.
2. **Multi-User Authentication & Cloud Sync:** Add user accounts with per-student isolated ChromaDB collections and SQLite/PostgreSQL storage.
3. **Spaced-Repetition Scheduling (SM-2):** Persist flashcard `Again` / `Good` / `Easy` ratings in SQLite with due-date reminders.
4. **Audio Summary & Voice Doubt Mode:** Add Web Speech API or TTS playback for hands-free revision.

---

## References
1. Starlette ASGI Framework Documentation — https://www.starlette.io/
2. Google Gemini API (`google-genai` Python SDK) — https://ai.google.dev/
3. ChromaDB Vector Database Documentation — https://docs.trychroma.com/
4. Sentence Transformers (`all-MiniLM-L6-v2`) — https://www.sbert.net/
5. Bootstrap 5.3 Documentation — https://getbootstrap.com/docs/5.3/
6. SQLite Relational Database Engine — https://www.sqlite.org/docs.html
