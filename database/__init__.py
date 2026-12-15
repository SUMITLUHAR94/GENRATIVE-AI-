"""Database package for Study Buddy."""

from database.db import DatabaseError, DatabaseManager

__all__ = ["DatabaseManager", "DatabaseError"]
