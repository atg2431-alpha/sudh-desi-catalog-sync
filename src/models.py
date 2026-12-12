"""Typed data structures and configuration models for catalog synchronization."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Optional
import yaml


MatchDecision = Literal["AUTO_MATCHED", "AMBIGUOUS_REVIEW", "UNMATCHED"]
IssueSeverity = Literal["INFO", "WARNING", "ERROR"]


@dataclass
class CatalogItem:
    """Represents a single product SKU row from the Product Details Excel."""

    row_idx: int
    product_id: str
    parent_name: str
    child_name: str
    item_code: str
    price: Optional[float]
    mrp_price: Optional[float]
    stock: Optional[float]
    quantity: Optional[float]
    unit: str
    product_type: str
    category: str
    subcategory: str
    brand: str
    status: str
    clean_name: str = ""
    aliases: tuple[str, ...] = ()
    core_tokens: tuple[str, ...] = ()
    canonical_qty: Optional[float] = None
    canonical_unit: str = ""
    child_alt_qty: Optional[float] = None
    child_alt_unit: str = ""
    size_source: str = ""
    raw_row: dict[str, Any] = field(default_factory=dict)

    @property
    def display_label(self) -> str:
        """Human-readable SKU label combining parent name, child variant, and size."""
        size_str = (
            f"{self.quantity:g} {self.unit}".strip()
            if self.quantity is not None
            else self.unit
        )
        parts = [self.parent_name.strip()]
        if self.child_name.strip() and self.child_name.strip() != "-":
            parts.append(f"[{self.child_name.strip()}]")
        if size_str:
            parts.append(f"({size_str})")
        return " ".join(parts)


@dataclass
class FarmerItem:
    """Represents a product delivery row (possibly aggregated) from Farmer Extract."""

    row_indices: list[int]
    product_name: str
    category: str
    ordered_qty: Optional[float]
    delivered_qty: Optional[float]
    unit: str
    cost_price: Optional[float]
    pack_size: Optional[float]
    count_of_pack: Optional[float]
    sale_price: Optional[float]
    mrp: Optional[float]
    clean_name: str = ""
    aliases: tuple[str, ...] = ()
    core_tokens: tuple[str, ...] = ()
    canonical_qty: Optional[float] = None
    canonical_unit: str = ""
    stock_increment: Optional[float] = None
    price_conflict: bool = False


@dataclass
class CandidateScore:
    """Scoring breakdown for a candidate match between a FarmerItem and CatalogItem."""

    catalog_item: CatalogItem
    final_score: float
    lexical_score: float
    semantic_score: float
    tfidf_score: float
    pack_compatibility: str  # exact | approx | unit_equiv | mismatch | unit_mismatch | unknown
    category_compatible: bool
    is_active_category: bool
    is_enabled: bool
    notes: list[str] = field(default_factory=list)


@dataclass
class MatchResult:
    """Final matching and update decision for a single FarmerItem."""

    farmer_item: FarmerItem
    decision: MatchDecision
    matched_item: Optional[CatalogItem]
    confidence: float
    reason: str
    match_method: str
    candidates: list[CandidateScore] = field(default_factory=list)
    new_price: Optional[float] = None
    new_mrp: Optional[float] = None
    stock_delta: Optional[float] = None
    new_stock: Optional[float] = None
    warnings: list[str] = field(default_factory=list)


@dataclass
class DataIssue:
    """Logged data hygiene, format, or validation issue encountered during sync."""

    source_file: str
    row_idx: Optional[int]
    severity: IssueSeverity
    issue_type: str
    details: str


@dataclass
class SyncSummary:
    """End-to-end execution result returned by the pipeline."""

    catalog_items: list[CatalogItem]
    farmer_items: list[FarmerItem]
    results: list[MatchResult]
    issues: list[DataIssue]
    detected_formats: dict[str, str]
    output_product_path: Optional[Path] = None
    output_report_path: Optional[Path] = None


def load_config(config_path: Optional[Path | str] = None) -> dict[str, Any]:
    """Load YAML configuration, defaulting to project-root config.yaml."""
    if config_path is None:
        config_path = Path(__file__).resolve().parent.parent / "config.yaml"
    with open(Path(config_path), "r", encoding="utf-8") as f:
        return yaml.safe_load(f)
