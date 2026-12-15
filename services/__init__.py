"""Services package for Study Buddy."""

from services.analytics_service import AnalyticsService
from services.chroma_service import ChromaService, ChromaServiceError
from services.document_service import (
    DocumentProcessingError,
    DocumentService,
    DuplicateDocumentError,
)
from services.embedding_service import EmbeddingError, EmbeddingService
from services.gemini_service import (
    GeminiAPIError,
    GeminiConfigurationError,
    GeminiService,
)
from services.quiz_service import QuizService, QuizServiceError
from services.rag_service import RAGService, RAGServiceError
from services.summary_service import SummaryService, SummaryServiceError

__all__ = [
    "AnalyticsService",
    "ChromaService",
    "ChromaServiceError",
    "DocumentProcessingError",
    "DocumentService",
    "DuplicateDocumentError",
    "EmbeddingError",
    "EmbeddingService",
    "GeminiAPIError",
    "GeminiConfigurationError",
    "GeminiService",
    "QuizService",
    "QuizServiceError",
    "RAGService",
    "RAGServiceError",
    "SummaryService",
    "SummaryServiceError",
]
