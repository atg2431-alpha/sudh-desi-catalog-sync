"""Hybrid lexical, semantic, attribute-guarded matcher with optional LLM cascade."""

from __future__ import annotations

from functools import lru_cache
import json
import os
import re
import sys
from typing import Any, Optional

# Suppress TensorFlow initialization before importing transformers/sentence-transformers
os.environ.setdefault("USE_TF", "0")
os.environ.setdefault("TRANSFORMERS_NO_TF", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

import numpy as np
from rapidfuzz import fuzz
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from src.models import CandidateScore, CatalogItem, FarmerItem, MatchResult


def _assess_pack_compatibility(
    farmer: FarmerItem, catalog: CatalogItem, tolerance: float
) -> tuple[str, list[str]]:
    """Evaluate unit and pack-size compatibility between farmer SKU and catalog SKU."""
    notes: list[str] = []
    f_qty, f_unit = farmer.canonical_qty, farmer.canonical_unit
    c_qty, c_unit = catalog.canonical_qty, catalog.canonical_unit

    if f_qty is None or not f_unit or c_qty is None or not c_unit:
        return ("unknown", notes)

    if f_unit == c_unit:
        denom = max(f_qty, c_qty, 1e-9)
        rel_diff = abs(f_qty - c_qty) / denom
        if rel_diff <= 0.01:
            return ("exact", notes)
        if rel_diff <= tolerance:
            notes.append(f"Approx pack match ({f_qty:g}{f_unit} vs {c_qty:g}{c_unit}).")
            return ("approx", notes)
        notes.append(f"Pack size mismatch: farmer {f_qty:g}{f_unit} vs catalog {c_qty:g}{c_unit}.")
        return ("mismatch", notes)

    # Reconcile cross-unit weights parsed from child_product_name (e.g., Papaya '950 - 1050 gm')
    if catalog.child_alt_qty is not None and catalog.child_alt_unit == f_unit:
        denom = max(f_qty, catalog.child_alt_qty, 1e-9)
        if abs(f_qty - catalog.child_alt_qty) / denom <= tolerance:
            notes.append(
                f"Unit '{farmer.unit}' reconciled with '{catalog.unit}' via variant "
                f"'{catalog.child_name}' (~{catalog.child_alt_qty:g}{catalog.child_alt_unit})."
            )
            return ("unit_equiv", notes)

    notes.append(f"Unit mismatch: farmer '{f_unit}' vs catalog '{c_unit}'.")
    return ("unit_mismatch", notes)


def _is_category_compatible(
    farmer: FarmerItem, catalog: CatalogItem, guardrails: dict[str, Any]
) -> bool:
    """Block fresh-produce farmer rows from auto-matching processed/non-food categories."""
    f_cat = farmer.category.strip().lower()
    c_cat = catalog.category.strip().lower()
    produce_cats = {c.lower() for c in guardrails.get("produce_farmer_categories", [])}
    disallowed = {c.lower() for c in guardrails.get("disallowed_catalog_categories_for_produce", [])}
    if f_cat in produce_cats and c_cat in disallowed:
        return False
    return True


def _lexical_alias_score(farmer: FarmerItem, catalog: CatalogItem) -> float:
    """Compute best normalized fuzzy similarity across cleaned product aliases."""
    f_aliases = farmer.aliases or (farmer.clean_name,)
    c_aliases = catalog.aliases or (catalog.clean_name,)
    best = 0.0
    for fa in f_aliases:
        if not fa:
            continue
        for ca in c_aliases:
            if not ca:
                continue
            sort_sim = fuzz.token_sort_ratio(fa, ca) / 100.0
            set_sim = fuzz.token_set_ratio(fa, ca) / 100.0
            # Blend balances word reordering (sort) and extra catalog descriptors (set)
            blended = 0.65 * sort_sim + 0.35 * set_sim
            if blended > best:
                best = blended
    return best


@lru_cache(maxsize=2)
def _get_cached_embedder(primary: str, fallback: str) -> Any:
    """Load and cache SentenceTransformer once per model pair for fast Streamlit reruns."""
    try:
        # On Windows, importing sentencepiece after pandas/pyarrow/sklearn can access-violate
        # during transformers' eager model-registry load; MPNet/MiniLM use fast tokenizers.
        if sys.platform == "win32" and "sentencepiece" not in sys.modules:
            try:
                from transformers.utils import import_utils as _tf_import_utils

                _tf_import_utils._sentencepiece_available = False
            except Exception:
                pass

        from sentence_transformers import SentenceTransformer

        for model_name in (primary, fallback):
            try:
                return SentenceTransformer(model_name, local_files_only=True)
            except Exception:
                try:
                    return SentenceTransformer(model_name)
                except Exception:
                    continue
    except Exception:
        return None
    return None


class HybridCatalogMatcher:
    """
    Multi-stage entity matcher combining lexical fuzzy scoring, corpus TF-IDF,
    local dense sentence embeddings, attribute guardrails, and optional LLM cascade.
    """

    def __init__(self, catalog_items: list[CatalogItem], config: dict[str, Any]) -> None:
        self.catalog_items = catalog_items
        self.config = config
        self.match_cfg = config["matching"]
        self.guardrails = config["guardrails"]
        self.stock_cfg = config["stock_update"]
        self.llm_cfg = config.get("llm_cascade", {})

        # Pre-compute flattened alias texts for TF-IDF and dense embeddings
        self._catalog_alias_texts: list[str] = []
        self._catalog_alias_owner: list[int] = []
        for idx, item in enumerate(catalog_items):
            aliases = item.aliases or (item.clean_name,)
            for alias in aliases:
                if alias:
                    self._catalog_alias_texts.append(alias)
                    self._catalog_alias_owner.append(idx)

        self._word_vec = TfidfVectorizer(ngram_range=(1, 2), lowercase=True)
        self._char_vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), lowercase=True)
        if self._catalog_alias_texts:
            self._cat_word_mat = self._word_vec.fit_transform(self._catalog_alias_texts)
            self._cat_char_mat = self._char_vec.fit_transform(self._catalog_alias_texts)
        else:
            self._cat_word_mat = None
            self._cat_char_mat = None

        self._embedder = self._load_embedder()
        self._cat_embeddings = (
            self._embedder.encode(
                self._catalog_alias_texts, normalize_embeddings=True, show_progress_bar=False
            )
            if (self._embedder is not None and self._catalog_alias_texts)
            else None
        )

    def _load_embedder(self) -> Any:
        """Load cached local SentenceTransformer with graceful offline fallback."""
        if not self.match_cfg.get("use_embeddings", True):
            return None
        primary = self.match_cfg.get("embedding_model", "sentence-transformers/all-mpnet-base-v2")
        fallback = self.match_cfg.get(
            "fallback_embedding_model", "sentence-transformers/all-MiniLM-L6-v2"
        )
        return _get_cached_embedder(primary, fallback)

    def _tfidf_scores_for_farmer(self, farmer: FarmerItem) -> np.ndarray:
        """Compute max word+char TF-IDF cosine similarity per catalog row."""
        n = len(self.catalog_items)
        scores = np.zeros(n, dtype=float)
        if not self._catalog_alias_texts or self._cat_word_mat is None:
            return scores

        f_aliases = [a for a in (farmer.aliases or (farmer.clean_name,)) if a]
        if not f_aliases:
            return scores

        f_word = self._word_vec.transform(f_aliases)
        f_char = self._char_vec.transform(f_aliases)
        word_sims = cosine_similarity(f_word, self._cat_word_mat)
        char_sims = cosine_similarity(f_char, self._cat_char_mat)
        combined = 0.55 * word_sims + 0.45 * char_sims
        max_per_alias = combined.max(axis=0)

        for alias_idx, sim in enumerate(max_per_alias):
            cat_idx = self._catalog_alias_owner[alias_idx]
            if sim > scores[cat_idx]:
                scores[cat_idx] = float(sim)
        return scores

    def _semantic_scores_for_farmer(self, farmer: FarmerItem) -> Optional[np.ndarray]:
        """Compute max dense embedding cosine similarity per catalog row."""
        if self._embedder is None or self._cat_embeddings is None:
            return None
        f_aliases = [a for a in (farmer.aliases or (farmer.clean_name,)) if a]
        if not f_aliases:
            return np.zeros(len(self.catalog_items), dtype=float)

        f_emb = self._embedder.encode(f_aliases, normalize_embeddings=True, show_progress_bar=False)
        sims = np.matmul(f_emb, self._cat_embeddings.T)
        max_per_alias = sims.max(axis=0)

        scores = np.zeros(len(self.catalog_items), dtype=float)
        for alias_idx, sim in enumerate(max_per_alias):
            cat_idx = self._catalog_alias_owner[alias_idx]
            clipped = float(max(0.0, min(1.0, sim)))
            if clipped > scores[cat_idx]:
                scores[cat_idx] = clipped
        return scores

    def score_candidates(self, farmer: FarmerItem) -> list[CandidateScore]:
        """Retrieve and score all catalog rows, returning the top-K shortlist."""
        weights = self.match_cfg["weights"]
        thresholds = self.match_cfg["thresholds"]
        tol = float(self.guardrails.get("pack_size_tolerance", 0.15))
        pack_penalty = float(thresholds.get("multi_variant_pack_penalty", 0.25))
        price_ratio_warn = float(thresholds.get("price_ratio_warning", 2.0))

        tfidf_arr = self._tfidf_scores_for_farmer(farmer)
        sem_arr = self._semantic_scores_for_farmer(farmer)

        # Re-normalize weights if dense embeddings are disabled/unavailable
        w_lex = float(weights["lexical"])
        w_sem = float(weights["semantic"]) if sem_arr is not None else 0.0
        w_tfidf = float(weights["tfidf"])
        w_sum = max(w_lex + w_sem + w_tfidf, 1e-9)
        w_lex, w_sem, w_tfidf = w_lex / w_sum, w_sem / w_sum, w_tfidf / w_sum

        scored: list[CandidateScore] = []
        for idx, cat in enumerate(self.catalog_items):
            lex = _lexical_alias_score(farmer, cat)
            tf = float(tfidf_arr[idx])
            sem = float(sem_arr[idx]) if sem_arr is not None else 0.0

            base = w_lex * lex + w_sem * sem + w_tfidf * tf
            pack_compat, notes = _assess_pack_compatibility(farmer, cat, tol)
            cat_compat = _is_category_compatible(farmer, cat, self.guardrails)
            is_active = cat.category.strip().lower() != "not used"
            is_enabled = cat.status.strip().lower() in {"", "enabled", "active"}

            adj = 0.0
            if not cat_compat:
                adj -= 0.35
                notes.append(
                    f"Category mismatch: '{farmer.category}' vs catalog '{cat.category}'."
                )

            if pack_compat == "exact" and base >= 0.55:
                adj += 0.05
            elif pack_compat in {"approx", "unit_equiv"} and base >= 0.55:
                adj += 0.03
            elif pack_compat in {"mismatch", "unit_mismatch"}:
                adj -= pack_penalty

            if not is_active:
                adj -= 0.03
                notes.append("Catalog row is categorized as 'Not Used'.")

            # Check severe price divergence as an ambiguity/review warning signal
            if (
                farmer.sale_price
                and cat.price
                and farmer.sale_price > 0
                and cat.price > 0
            ):
                ratio = max(farmer.sale_price / cat.price, cat.price / farmer.sale_price)
                if ratio >= price_ratio_warn:
                    notes.append(
                        f"Large price divergence ({ratio:.1f}x): farmer ₹{farmer.sale_price:g} "
                        f"vs catalog ₹{cat.price:g}."
                    )

            final_score = max(0.0, min(1.0, base + adj))
            scored.append(
                CandidateScore(
                    catalog_item=cat,
                    final_score=final_score,
                    lexical_score=lex,
                    semantic_score=sem,
                    tfidf_score=tf,
                    pack_compatibility=pack_compat,
                    category_compatible=cat_compat,
                    is_active_category=is_active,
                    is_enabled=is_enabled,
                    notes=notes,
                )
            )

        scored.sort(key=lambda c: c.final_score, reverse=True)
        top_k = int(self.match_cfg.get("top_k", 5))
        return scored[:top_k]

    def _compute_updates(
        self, farmer: FarmerItem, matched: CatalogItem
    ) -> tuple[Optional[float], Optional[float], Optional[float], Optional[float], list[str]]:
        """Compute updated Sale Price, MRP, stock delta, and new stock safely."""
        warnings: list[str] = []
        overwrite_missing = bool(self.stock_cfg.get("overwrite_missing_prices", False))

        new_price = matched.price
        if farmer.sale_price is not None:
            new_price = farmer.sale_price
        elif overwrite_missing:
            new_price = None
        else:
            warnings.append("Missing Sale Price in Farmer Extract; preserved existing price.")

        new_mrp = matched.mrp_price
        if farmer.mrp is not None:
            new_mrp = farmer.mrp
        elif overwrite_missing:
            new_mrp = None
        else:
            warnings.append("Missing MRP in Farmer Extract; preserved existing MRP.")

        delta = farmer.stock_increment
        base_stock = matched.stock if matched.stock is not None else 0.0
        if matched.stock is None:
            warnings.append("Existing stock was blank; treated as 0 before adding delivery.")

        new_stock = (base_stock + delta) if delta is not None else matched.stock
        if delta is None:
            warnings.append("Missing Delivered Qnty; stock left unchanged.")
        elif farmer.price_conflict:
            warnings.append("Farmer Extract contained duplicate rows with conflicting prices.")

        return new_price, new_mrp, delta, new_stock, warnings

    def _triage_candidates(
        self, farmer: FarmerItem, candidates: list[CandidateScore]
    ) -> MatchResult:
        """Triage top-K candidate pool into AUTO_MATCHED, AMBIGUOUS_REVIEW, or UNMATCHED."""
        thresholds = self.match_cfg["thresholds"]
        auto_thresh = float(thresholds["auto_match"])
        review_thresh = float(thresholds["review"])
        margin_min = float(thresholds["ambiguity_margin"])
        excl_not_used = bool(self.guardrails.get("exclude_not_used_from_auto", True))
        excl_disabled = bool(self.guardrails.get("exclude_disabled_from_auto", True))
        price_ratio_warn = float(thresholds.get("price_ratio_warning", 2.0))

        if not candidates:
            return MatchResult(
                farmer_item=farmer,
                decision="UNMATCHED",
                matched_item=None,
                confidence=0.0,
                reason="Catalog is empty.",
                match_method="hybrid_rules",
                candidates=[],
            )

        top = candidates[0]
        # Compare against the strongest distinct competitor (another product or another variant)
        runner_up = candidates[1] if len(candidates) > 1 else None
        margin = (top.final_score - runner_up.final_score) if runner_up else 1.0

        # Check if strong name match exists in catalog even if pack-size penalty pushed score down
        raw_name_sim = max(
            top.lexical_score, top.semantic_score, top.tfidf_score
        )

        # Case 1: Clearly below review floor -> Unmatched
        if top.final_score < review_thresh and not (
            top.category_compatible and top.lexical_score >= 0.75
        ):
            return MatchResult(
                farmer_item=farmer,
                decision="UNMATCHED",
                matched_item=None,
                confidence=top.final_score,
                reason=(
                    f"No compatible catalog match found (best candidate: '{top.catalog_item.parent_name}' "
                    f"scored {top.final_score:.2f} < {review_thresh:.2f})."
                ),
                match_method="hybrid_rules",
                candidates=candidates,
            )

        # Collect ambiguity / safety blockers preventing silent auto-update
        blockers: list[str] = []
        if not top.category_compatible:
            blockers.append(
                f"Category conflict ('{farmer.category}' vs '{top.catalog_item.category}')"
            )
        if excl_not_used and not top.is_active_category:
            blockers.append("Best candidate belongs to 'Not Used' category")
        if excl_disabled and not top.is_enabled:
            blockers.append(f"Best candidate status is '{top.catalog_item.status}'")
        if top.pack_compatibility in {"mismatch", "unit_mismatch"}:
            blockers.append(
                f"Pack/unit discrepancy ({farmer.canonical_qty:g} {farmer.canonical_unit} vs "
                f"{top.catalog_item.canonical_qty:g} {top.catalog_item.canonical_unit})"
                if farmer.canonical_qty is not None and top.catalog_item.canonical_qty is not None
                else "Pack/unit discrepancy"
            )
        if runner_up and margin < margin_min and runner_up.final_score >= review_thresh:
            blockers.append(
                f"Close competing candidate '{runner_up.catalog_item.display_label}' "
                f"(margin {margin:.2f} < {margin_min:.2f})"
            )
        if (
            farmer.sale_price
            and top.catalog_item.price
            and farmer.sale_price > 0
            and top.catalog_item.price > 0
            and max(farmer.sale_price / top.catalog_item.price, top.catalog_item.price / farmer.sale_price)
            >= price_ratio_warn
        ):
            blockers.append(
                f"Price diverges sharply from catalog (₹{farmer.sale_price:g} vs ₹{top.catalog_item.price:g})"
            )
        if farmer.price_conflict:
            blockers.append("Conflicting prices across duplicate Farmer Extract rows")

        # Require both high score and absence of safety blockers for silent auto-update
        if top.final_score >= auto_thresh and not blockers:
            new_price, new_mrp, delta, new_stock, warnings = self._compute_updates(
                farmer, top.catalog_item
            )
            notes_str = f" Notes: {'; '.join(top.notes)}" if top.notes else ""
            return MatchResult(
                farmer_item=farmer,
                decision="AUTO_MATCHED",
                matched_item=top.catalog_item,
                confidence=top.final_score,
                reason=(
                    f"Matched '{top.catalog_item.display_label}' "
                    f"(score={top.final_score:.2f}, lex={top.lexical_score:.2f}, "
                    f"sem={top.semantic_score:.2f}, pack={top.pack_compatibility}).{notes_str}"
                ),
                match_method="hybrid_rules",
                candidates=candidates,
                new_price=new_price,
                new_mrp=new_mrp,
                stock_delta=delta,
                new_stock=new_stock,
                warnings=warnings,
            )

        # If score is below auto threshold and no strong lexical match exists, treat as unmatched
        if top.final_score < review_thresh and raw_name_sim < 0.75:
            return MatchResult(
                farmer_item=farmer,
                decision="UNMATCHED",
                matched_item=None,
                confidence=top.final_score,
                reason=f"No reliable match (score={top.final_score:.2f}).",
                match_method="hybrid_rules",
                candidates=candidates,
            )

        # If category is incompatible and lexical core match is weak, it's a false positive -> Unmatched
        if not top.category_compatible and top.lexical_score < 0.55:
            return MatchResult(
                farmer_item=farmer,
                decision="UNMATCHED",
                matched_item=None,
                confidence=top.final_score,
                reason=(
                    f"Rejected cross-category false positive '{top.catalog_item.parent_name}' "
                    f"({top.catalog_item.category})."
                ),
                match_method="hybrid_rules",
                candidates=candidates,
            )

        # Otherwise abstain and escalate to manual review
        blocker_text = "; ".join(blockers) if blockers else (
            f"Borderline confidence ({top.final_score:.2f} < {auto_thresh:.2f})"
        )
        return MatchResult(
            farmer_item=farmer,
            decision="AMBIGUOUS_REVIEW",
            matched_item=None,
            confidence=top.final_score,
            reason=f"Flagged for manual review: {blocker_text}.",
            match_method="hybrid_rules",
            candidates=candidates,
        )

    def _call_llm_selector(
        self, farmer: FarmerItem, candidates: list[CandidateScore]
    ) -> Optional[dict[str, Any]]:
        """Optional ComEM-style top-K selector cascade using Gemini or OpenAI."""
        if not self.llm_cfg.get("enabled", False):
            return None

        provider = self.llm_cfg.get("provider", "auto")
        gemini_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        openai_key = os.getenv("OPENAI_API_KEY")

        use_provider = None
        if provider == "gemini" and gemini_key:
            use_provider = "gemini"
        elif provider == "openai" and openai_key:
            use_provider = "openai"
        elif provider == "auto":
            use_provider = "gemini" if gemini_key else ("openai" if openai_key else None)

        if not use_provider:
            return None

        cand_lines = []
        for idx, c in enumerate(candidates[: int(self.llm_cfg.get("max_candidates", 5))], 1):
            it = c.catalog_item
            cand_lines.append(
                f"{idx}. product_id={it.product_id!r} | parent={it.parent_name!r} | "
                f"child={it.child_name!r} | size={it.quantity} {it.unit} | "
                f"category={it.category!r} | price={it.price} | mrp={it.mrp_price} | "
                f"score={c.final_score:.2f} | pack={c.pack_compatibility}"
            )

        prompt = (
            "You are an e-commerce catalog matching judge for an Indian organic grocery store.\n"
            "Decide whether the incoming Farmer Extract product matches EXACTLY ONE catalog SKU, "
            "is AMBIGUOUS (needs human review, e.g., pack size mismatch or conflicting variants), "
            "or has NO_MATCH.\n\n"
            "Rules:\n"
            "1. Only choose MATCH if both the product identity AND pack size/unit are compatible.\n"
            "2. Fresh produce must NEVER match processed drinks, soaps, or unrelated items.\n"
            "3. If a pack size is missing in the catalog or multiple variants conflict, return AMBIGUOUS.\n\n"
            f"Farmer Item: name={farmer.product_name!r}, category={farmer.category!r}, "
            f"pack_size={farmer.pack_size} {farmer.unit}, sale_price={farmer.sale_price}, mrp={farmer.mrp}\n\n"
            "Candidate Catalog SKUs:\n" + "\n".join(cand_lines) + "\n\n"
            'Return strict JSON only: {"decision":"MATCH|AMBIGUOUS|NO_MATCH",'
            '"selected_product_id":"string or null","confidence":0.0,"reason":"concise explanation"}'
        )

        try:
            if use_provider == "gemini":
                import google.generativeai as genai

                genai.configure(api_key=gemini_key)
                model = genai.GenerativeModel(
                    self.llm_cfg.get("gemini_model", "gemini-2.5-flash"),
                    generation_config={"response_mime_type": "application/json"},
                )
                resp = model.generate_content(prompt)
                raw = resp.text
            else:
                from openai import OpenAI

                client = OpenAI(api_key=openai_key)
                resp = client.chat.completions.create(
                    model=self.llm_cfg.get("openai_model", "gpt-4o-mini"),
                    response_format={"type": "json_object"},
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0.0,
                )
                raw = resp.choices[0].message.content or "{}"

            match = re.search(r"\{.*\}", raw, re.DOTALL)
            return json.loads(match.group(0) if match else raw)
        except Exception:
            return None

    def match_all(self, farmer_items: list[FarmerItem]) -> list[MatchResult]:
        """Match every FarmerItem against the catalog and apply optional LLM escalation."""
        escalate_statuses = set(self.llm_cfg.get("escalate_statuses", ["AMBIGUOUS_REVIEW"]))
        results: list[MatchResult] = []

        for farmer in farmer_items:
            candidates = self.score_candidates(farmer)
            res = self._triage_candidates(farmer, candidates)

            if self.llm_cfg.get("enabled", False) and res.decision in escalate_statuses:
                llm_out = self._call_llm_selector(farmer, candidates)
                if llm_out:
                    llm_decision = str(llm_out.get("decision", "")).upper()
                    llm_reason = str(llm_out.get("reason", "")).strip()
                    sel_id = llm_out.get("selected_product_id")

                    if llm_decision == "NO_MATCH":
                        res.decision = "UNMATCHED"
                        res.matched_item = None
                        res.match_method = "llm_cascade"
                        res.reason = f"LLM Cascade confirmed unmatched: {llm_reason}"
                    elif llm_decision == "MATCH" and sel_id:
                        chosen = next(
                            (c for c in candidates if c.catalog_item.product_id == str(sel_id)),
                            None,
                        )
                        if chosen and chosen.category_compatible and chosen.pack_compatibility in {
                            "exact",
                            "approx",
                            "unit_equiv",
                            "unknown",
                        }:
                            res.decision = "AUTO_MATCHED"
                            res.matched_item = chosen.catalog_item
                            res.confidence = float(llm_out.get("confidence", res.confidence))
                            res.match_method = "llm_cascade"
                            res.reason = f"LLM Cascade matched '{chosen.catalog_item.display_label}': {llm_reason}"
                            (
                                res.new_price,
                                res.new_mrp,
                                res.stock_delta,
                                res.new_stock,
                                res.warnings,
                            ) = self._compute_updates(farmer, chosen.catalog_item)
                        else:
                            res.match_method = "llm_cascade"
                            res.reason += f" | LLM note: {llm_reason}"
                    else:
                        res.match_method = "llm_cascade"
                        res.reason += f" | LLM confirmed review: {llm_reason}"

            results.append(res)
        return results
