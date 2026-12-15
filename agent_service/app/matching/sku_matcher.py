"""Three-layer SKU matcher: (1) Exact code/model/spec rules -> (2) Alias Memory -> (3) Fuzzy Top-3 ranking."""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any

from ..storage import AgentStore, normalize_alias_text

SPEC_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:M\d+(?:[xX×*]\d+)?|\d+(?:\.\d+)?\s*mm|DIN\d+|CRV-[A-Z0-9-]+|M35-[A-Z0-9-]+|HW-[A-Z0-9-]+)(?![A-Za-z0-9])",
    re.IGNORECASE,
)


def _extract_spec_tokens(text: str) -> set[str]:
    tokens = set()
    for m in SPEC_TOKEN_RE.findall(text or ""):
        norm = re.sub(r"\s+", "", m.lower()).replace("×", "x").replace("*", "x")
        tokens.add(norm)
    return tokens


def _tokenize(text: str) -> set[str]:
    norm = normalize_alias_text(text)
    if not norm:
        return set()
    parts = set(norm.split())
    # Add 2-char Chinese n-grams for better Chinese phrase recall
    zh_only = "".join(re.findall(r"[\u4e00-\u9fff]+", norm))
    for idx in range(max(0, len(zh_only) - 1)):
        parts.add(zh_only[idx : idx + 2])
    return parts


def match_inquiry_item(
    *,
    raw_text: str,
    customer_id: str,
    products: list[dict[str, Any]],
    store: AgentStore,
) -> dict[str, Any]:
    """Match a raw inquiry item description to inventory SKUs with confidence & Top-3 candidates."""
    cleaned = (raw_text or "").strip()
    norm_raw = normalize_alias_text(cleaned)
    raw_specs = _extract_spec_tokens(cleaned)
    raw_tokens = _tokenize(cleaned)

    # Layer 1: Exact code or exact model match
    for prod in products:
        pid = (prod.get("id") or "").strip().lower()
        model = (prod.get("model") or "").strip().lower()
        if (pid and pid in cleaned.lower()) or (model and model in cleaned.lower()):
            cand = {
                "productId": prod["id"],
                "productName": prod["label"],
                "englishName": prod.get("englishName", ""),
                "confidence": 0.98,
                "source": "rule_exact",
                "reason": f"编号/型号精确命中（{prod['id']} / {prod.get('model', '')}）",
            }
            return {
                "matched": True,
                "unmatched": False,
                "needsReview": False,
                "selected": cand,
                "candidates": [cand],
                "suggestedUom": "",
            }

    # Layer 2: Alias Memory Flywheel (customer-specific -> global)
    alias = store.find_sku_alias(cleaned, customer_id=customer_id)
    if alias:
        prod = next((p for p in products if p["id"] == alias["productId"]), None)
        if prod:
            scope_label = "客户专属别名库" if alias["customerId"] == customer_id and customer_id else "全局别名库"
            cand = {
                "productId": prod["id"],
                "productName": prod["label"],
                "englishName": prod.get("englishName", ""),
                "confidence": 0.95,
                "source": "alias_memory",
                "reason": f"{scope_label}命中（已人工确认 {alias['confirmCount']} 次）",
            }
            return {
                "matched": True,
                "unmatched": False,
                "needsReview": False,
                "selected": cand,
                "candidates": [cand],
                "suggestedUom": alias.get("uom") or "",
            }

    # Layer 3: Spec + Keyword + Fuzzy Similarity Ranking -> Top 3
    scored: list[dict[str, Any]] = []
    for prod in products:
        haystack = " ".join(
            [
                prod.get("id", ""),
                prod.get("label", ""),
                prod.get("englishName", ""),
                prod.get("specification", ""),
                prod.get("model", ""),
                " ".join(prod.get("keywords") or []),
            ]
        )
        prod_specs = _extract_spec_tokens(haystack)
        prod_tokens = _tokenize(haystack)

        spec_hits = raw_specs & prod_specs
        # Penalize explicit spec mismatch (e.g. customer asked M12 when item is M8)
        spec_conflict = bool(raw_specs and prod_specs and not spec_hits)

        kw_hits = [
            kw for kw in (prod.get("keywords") or []) if kw and kw.strip().lower() in cleaned.lower()
        ]
        token_overlap = len(raw_tokens & prod_tokens) / max(len(raw_tokens), 1)
        seq_ratio = SequenceMatcher(None, norm_raw, normalize_alias_text(f"{prod['label']} {prod.get('englishName', '')}")).ratio()

        score = 0.0
        reasons: list[str] = []
        if spec_hits:
            score += 0.42
            reasons.append(f"规格命中({','.join(sorted(spec_hits))})")
        if kw_hits:
            score += min(0.38, 0.22 + 0.08 * len(kw_hits))
            reasons.append(f"关键词({','.join(kw_hits[:2])})")
        score += 0.25 * token_overlap + 0.15 * seq_ratio
        if spec_conflict:
            score *= 0.35
            reasons.append("规格存在差异，需人工核对")

        score = round(min(score, 0.92), 2)
        if score >= 0.20:
            scored.append(
                {
                    "productId": prod["id"],
                    "productName": prod["label"],
                    "englishName": prod.get("englishName", ""),
                    "confidence": score,
                    "source": "fuzzy_semantic",
                    "reason": "；".join(reasons) if reasons else "名称语义相似",
                }
            )

    scored.sort(key=lambda item: item["confidence"], reverse=True)
    top3 = scored[:3]
    if not top3 or top3[0]["confidence"] < 0.35:
        return {
            "matched": False,
            "unmatched": True,
            "needsReview": True,
            "selected": None,
            "candidates": top3,
            "suggestedUom": "",
        }

    best = top3[0]
    return {
        "matched": True,
        "unmatched": False,
        "needsReview": best["confidence"] < 0.75,
        "selected": best,
        "candidates": top3,
        "suggestedUom": "",
    }
