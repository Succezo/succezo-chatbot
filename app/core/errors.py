"""Typed application errors; the API layer maps these to HTTP statuses."""

from __future__ import annotations


class AppError(Exception):
    status_code: int = 400

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class NotFoundError(AppError):
    status_code = 404


class ModelNotLoadedError(AppError):
    status_code = 409


class ValidationError(AppError):
    status_code = 422


class IngestError(AppError):
    status_code = 400
