"""Deterministic hashing primitives for the report snapshot.

The integrity hash is the canonical SHA-256 of the snapshot payload with a
named set of dynamic fields stripped (see ``HASH_EXCLUDED_INTEGRITY_FIELDS``)
so re-composing the same source data always produces the same hash.

The run fingerprint folds in the underlying source set (model version,
sessions + statuses, every (node, response, derived) triple) and is purely
informational — the hash above is what guarantees content immutability.
"""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ._bundle import _SourceBundle


# Fields on the integrity block whose values must NOT contribute to the
# content hash. Add to this list (and update test_composer_hash) when a new
# render-time / placeholder field lands.
HASH_EXCLUDED_INTEGRITY_FIELDS: frozenset[str] = frozenset(
    {
        # Filled in after the hash is computed.
        "integrity_hash",
        # Resolved at render time from governance — not part of content.
        "template_version_id",
        # Wall-clock for when *this composition* ran; same source data
        # re-composed at a different time must yield the same hash.
        "snapshot_generated_at",
    }
)


def sha256_canonical(payload: dict[str, Any]) -> str:
    """Hash ``payload`` deterministically, ignoring transient integrity fields."""
    cleaned = json.loads(json.dumps(payload))
    for block in cleaned.get("blocks", []):
        if block.get("id") != "integrity":
            continue
        data = block.get("data") or {}
        for field_name in HASH_EXCLUDED_INTEGRITY_FIELDS:
            data.pop(field_name, None)
    canonical = json.dumps(cleaned, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def run_fingerprint(bundle: "_SourceBundle") -> str:
    """A short, deterministic fingerprint of the exact source set composed.

    v1.1.0: each response is identified by ``node_id : response_value : score``;
    every clinical-model migration produces fresh fingerprints by design.
    """
    parts: list[str] = [str(bundle.model_version_id)]
    for s in bundle.sessions:
        parts.append(str(s.id))
        parts.append(s.assessment_code)
        parts.append(s.status)
    for sid, resps in sorted(
        bundle.responses_by_session.items(), key=lambda kv: str(kv[0])
    ):
        parts.append(str(sid))
        for r in resps:
            parts.append(
                f"{r.node_id}:{r.response_value or ''}:{int(r.score or 0)}"
            )
    raw = "|".join(parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


__all__ = [
    "HASH_EXCLUDED_INTEGRITY_FIELDS",
    "sha256_canonical",
    "run_fingerprint",
]
