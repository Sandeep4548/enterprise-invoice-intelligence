"""AI and rule-based structured invoice extraction with field-level evidence."""

from invoice_intel.extraction.base import ExtractionAdapter, ExtractionOutput
from invoice_intel.extraction.factory import build_extraction_adapter
from invoice_intel.extraction.rule_baseline import RuleBaselineExtractor
from invoice_intel.extraction.vlm_adapter import CloudVLMImportAdapter

__all__ = [
    "CloudVLMImportAdapter",
    "ExtractionAdapter",
    "ExtractionOutput",
    "RuleBaselineExtractor",
    "build_extraction_adapter",
]
