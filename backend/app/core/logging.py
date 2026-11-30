"""Structured logging configuration."""

import logging
import sys


def configure_logging(level: str = "INFO") -> None:
    """Initialize consistent root logging for FastAPI and Uvicorn workers."""
    normalized_level = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(
        level=normalized_level,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        stream=sys.stdout,
        force=True,
    )
