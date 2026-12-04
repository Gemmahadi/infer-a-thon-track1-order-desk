"""Catalog matching with SIE embeddings + rerank.

For each item mention the agent embeds the mention and every catalog item
(text = name + pack + aliases), takes the top-5 by cosine, reranks them
with the SIE cross-encoder, and accepts the top hit only when the evidence
is clear. Otherwise it says it does not know (never guesses).

Thresholds (recorded; see README):
- COSINE_MIN = 0.30 (same "don't know" bar as Track 2's vague-alert test)
- RERANK_MARGIN = 1.0 (top rerank score must beat the runner-up by this)
- An exact alias hit (see agent/parse.py) counts as strong evidence and
  only needs cosine >= 0.20 to confirm.
- Alias resolution: when the parser found an exact alias, the alias SKU
  wins if it is competitive on the SIE evidence (cosine >= 0.20 and
  within 0.15 of the top hit, or reranked #1/#2) -- the exact string
  breaks ties between near-duplicates of the same brand that the
  embedding alone confuses ("Parle-G" vs "Parle-G Gold").
"""
import numpy as np

from sie_client import cosine

COSINE_MIN = 0.30
COSINE_MIN_ALIAS = 0.20
RERANK_MARGIN = 1.0
TOP_K = 5


def catalog_text(sku):
    return f"{sku['name']} {sku['pack']} {sku['aliases']}"


class CatalogMatcher:
    def __init__(self, sie, skus):
        self.sie = sie
        self.skus = skus
        self._vectors = None

    def _ensure_vectors(self):
        if self._vectors is None:
            texts = [catalog_text(s) for s in self.skus]
            self._vectors = [self.sie.encode(t) for t in texts]
        return self._vectors

    def match(self, mention, alias_sku=None):
        """Match one mention to the catalog.

        Returns dict: {sku, cosine, rerank_score, rerank_margin, method,
        confident: bool, candidates: [...]}. `sku` is None when not confident.
        """
        vecs = self._ensure_vectors()
        q = self.sie.encode(mention)
        scored = sorted(
            ((cosine(q, v), s) for v, s in zip(vecs, self.skus)),
            key=lambda t: t[0], reverse=True)
        top = scored[:TOP_K]
        reranked = []
        try:
            docs = [catalog_text(s) for _, s in top]
            scores = self.sie.rerank(mention, docs)
            by_id = {s["item_id"]: s["score"] for s in scores}
            reranked = sorted(
                ((by_id.get(f"item-{i}", 0.0), s)
                 for i, (_, s) in enumerate(top)),
                key=lambda t: t[0], reverse=True)
        except Exception:  # noqa: BLE001 - rerank is supporting evidence
            reranked = []
        best_cos, best_sku = top[0]
        if reranked:
            best_rerank, rerank_sku = reranked[0]
            second_rerank = reranked[1][0] if len(reranked) > 1 else -99.0
            margin = best_rerank - second_rerank
            agree = rerank_sku["code"] == best_sku["code"]
        else:
            best_rerank, margin, agree = 0.0, 0.0, True
            rerank_sku = best_sku
        # --- exact-alias resolution -------------------------------------
        # The parser's alias is an EXACT catalog string match (the buyer
        # said "Parle-G", which is literally an alias of PARLEG-200G).
        # The embedding alone confuses near-duplicates of the same brand
        # ("Parle-G" vs "Parle-G Gold", "Tata Salt" vs "Tata Salt Lite",
        # "Surf Excel" vs "Surf Excel Bar") -- the top hit is often the
        # wrong variant with a small rerank margin. When the alias SKU is
        # competitive on the SIE evidence (cosine >= 0.20 and either the
        # top hit, within 0.15 of it, or ranked #1/#2 by the reranker),
        # the exact alias breaks the tie. The SIE scores are still
        # recorded as supporting evidence; the alias only decides WHICH
        # of the close candidates the buyer meant.
        if alias_sku is not None:
            alias_cos = next((c for c, s in scored
                              if s["code"] == alias_sku), None)
            alias_rerank = next((sc for sc, s in reranked
                                 if s["code"] == alias_sku), None)
            alias_rank = next((i for i, (_sc, s) in enumerate(reranked)
                               if s["code"] == alias_sku), None)
            if alias_cos is not None and alias_cos >= COSINE_MIN_ALIAS:
                competitive = (
                    alias_cos >= best_cos - 0.15
                    or (alias_rank is not None and alias_rank <= 1))
                if competitive:
                    alias_entry = next(s for _c, s in scored
                                       if s["code"] == alias_sku)
                    others = [sc for sc, s in reranked
                              if s["code"] != alias_sku]
                    alias_margin = ((alias_rerank or 0.0)
                                    - (max(others) if others else -99.0))
                    return {
                        "sku": alias_entry,
                        "best_code": alias_entry["code"],
                        "cosine": round(float(alias_cos), 4),
                        "rerank_score": round(float(alias_rerank or 0.0), 3),
                        "rerank_margin": round(float(alias_margin), 3),
                        "rerank_agrees": True,
                        "alias_hit": True,
                        "method": "alias+sie-confirm",
                        "confident": True,
                        "candidates": [
                            {"code": s["code"],
                             "cosine": round(float(c), 4)}
                            for c, s in top[:3]
                        ],
                    }
        is_alias = alias_sku is not None and alias_sku == best_sku["code"]
        cos_min = COSINE_MIN_ALIAS if is_alias else COSINE_MIN
        confident = bool(best_cos >= cos_min and (not reranked or agree)
                         and (not reranked or margin >= RERANK_MARGIN
                              or is_alias))
        return {
            "sku": best_sku if confident else None,
            "best_code": best_sku["code"],
            "cosine": round(float(best_cos), 4),
            "rerank_score": round(float(best_rerank), 3),
            "rerank_margin": round(float(margin), 3),
            "rerank_agrees": agree,
            "alias_hit": bool(is_alias),
            "method": "sie-embed+rerank" if reranked else "sie-embed-only",
            "confident": confident,
            "candidates": [
                {"code": s["code"], "cosine": round(float(c), 4)}
                for c, s in top[:3]
            ],
        }
