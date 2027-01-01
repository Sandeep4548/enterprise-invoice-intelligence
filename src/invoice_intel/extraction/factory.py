"""Factory selecting the configured extraction adapter without vendor lock-in."""

from __future__ import annotations

from invoice_intel.core.exceptions import ConfigurationError
from invoice_intel.extraction.base import ExtractionAdapter
from invoice_intel.extraction.rule_baseline import RuleBaselineExtractor
from invoice_intel.extraction.vlm_adapter import CloudVLMImportAdapter


def build_extraction_adapter(provider: str) -> ExtractionAdapter:
    """Instantiate the configured extraction adapter."""
    normalized = provider.strip().lower()
    if normalized == "rule_baseline":
        return RuleBaselineExtractor()
    if normalized == "cloud_vlm_import":
        return CloudVLMImportAdapter()
    raise ConfigurationError(
        f"Unknown extraction provider {provider!r}. "
        "Supported: 'rule_baseline', 'cloud_vlm_import'."
    )
