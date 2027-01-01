"""Domain exception hierarchy for Enterprise Invoice Intelligence."""

from __future__ import annotations


class InvoiceIntelError(Exception):
    """Base exception for all platform errors."""


class ConfigurationError(InvoiceIntelError):
    """Raised when application configuration cannot be loaded or is invalid."""


class SchemaValidationError(InvoiceIntelError):
    """Raised when canonical invoice or evidence data violates contract rules."""


class UnknownValidationProfileError(InvoiceIntelError):
    """Raised when an unsupported jurisdiction validation profile is requested."""


class FinancialPrecisionError(InvoiceIntelError):
    """Raised when floating-point or non-finite values enter financial arithmetic."""


class UnsupportedFileTypeError(InvoiceIntelError):
    """Raised when an uploaded file fails extension or magic-byte verification."""


class FileTooLargeError(InvoiceIntelError):
    """Raised when an uploaded file exceeds the configured maximum size."""


class EmptyFileError(InvoiceIntelError):
    """Raised when an uploaded file contains zero bytes."""


class InvoiceNotFoundError(InvoiceIntelError):
    """Raised when an invoice does not exist within the caller's tenant scope."""


class InvalidStatusTransitionError(InvoiceIntelError):
    """Raised when attempting an illegal invoice lifecycle state transition."""


class StorageError(InvoiceIntelError):
    """Raised when reading, writing, or resolving a document in storage fails."""


class DocumentProcessingError(InvoiceIntelError):
    """Raised when rendering, parsing, or extracting layout from a document fails."""


