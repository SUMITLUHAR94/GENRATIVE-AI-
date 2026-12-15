"""Tests for the Streamlit settings page."""

from streamlit.testing.v1 import AppTest


def test_settings_uses_environment_api_key_instead_of_prompting_for_one():
    app = AppTest.from_string(
        """
from unittest.mock import MagicMock

from pages.settings import render

document_service = MagicMock()
document_service.list_documents.return_value = []
chroma_service = MagicMock()
chroma_service.count_chunks.return_value = 0
gemini_service = MagicMock()
gemini_service.is_configured.return_value = True
gemini_service.model_name = "gemini-2.5-flash"

render({
    "db": MagicMock(),
    "document_service": document_service,
    "chroma_service": chroma_service,
    "gemini_service": gemini_service,
})
"""
    ).run()

    assert not app.exception
    assert [widget.label for widget in app.text_input] == ["Gemini Model Name"]
