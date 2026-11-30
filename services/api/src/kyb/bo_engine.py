from typing import List, Dict, Set, Any
from pydantic import BaseModel, Field
from services.api.src.kyb.enums import EntityConstitution, ControlType

# RBI Master Direction Beneficial Ownership thresholds (%)
RBI_BO_THRESHOLDS: Dict[EntityConstitution, float] = {
    EntityConstitution.PRIVATE_LIMITED: 10.0,
    EntityConstitution.PUBLIC_LIMITED: 10.0,
    EntityConstitution.SECTION_8_COMPANY: 10.0,
    EntityConstitution.PARTNERSHIP: 10.0,
    EntityConstitution.LLP: 10.0,
    EntityConstitution.TRUST: 10.0,
    EntityConstitution.ASSOCIATION_OF_PERSONS: 15.0,
    EntityConstitution.BODY_OF_INDIVIDUALS: 15.0,
    EntityConstitution.SOCIETY: 15.0,
    EntityConstitution.SOLE_PROPRIETORSHIP: 0.0,
    EntityConstitution.HUF: 0.0,
    EntityConstitution.OTHER_JURIDICAL_PERSON: 10.0,
}


class OwnershipEdge(BaseModel):
    owner_id: str = Field(..., min_length=1)
    owner_name: str = Field(..., min_length=1)
    owner_is_natural_person: bool
    target_id: str = Field(..., min_length=1)
    ownership_percentage: float = Field(..., ge=0.0, le=100.0)


class BeneficialOwnerEvaluationResult(BaseModel):
    entity_id: str
    constitution_type: EntityConstitution
    threshold_percentage: float
    circular_ownership_detected: bool
    circular_paths: List[List[str]] = Field(default_factory=list)
    identified_natural_person_bos: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    requires_manual_review: bool
    determination_reasons: List[str] = Field(default_factory=list)


class BeneficialOwnershipEngine:
    """
    Evaluates multi-layer corporate ownership graphs against RBI Beneficial Ownership rules:
    1. Detects circular ownership cycles (flag & escalate).
    2. Aggregates direct + indirect ownership percentages along directed paths.
    3. Applies constitution-specific RBI thresholds (>10% or >15%, >=10% for Trust).
    4. Enforces Senior Managing Official (SMO) / control fallback when no natural person meets threshold.
    """
    @classmethod
    def get_threshold(cls, constitution: EntityConstitution) -> float:
        return RBI_BO_THRESHOLDS.get(constitution, 10.0)

    @classmethod
    def evaluate_ownership_graph(
        cls,
        entity_id: str,
        constitution: EntityConstitution,
        edges: List[OwnershipEdge],
        has_control_or_smo: bool = False,
    ) -> BeneficialOwnerEvaluationResult:
        threshold = cls.get_threshold(constitution)
        reasons: List[str] = []

        # Build reverse adjacency list: target_id -> list of incoming OwnershipEdge
        parents_of: Dict[str, List[OwnershipEdge]] = {}
        for edge in edges:
            parents_of.setdefault(edge.target_id, []).append(edge)

        # 1. Detect circular ownership via DFS from entity_id upwards
        circular_paths: List[List[str]] = []
        natural_person_totals: Dict[str, Dict[str, Any]] = {}

        def dfs(current_node: str, cumulative_fraction: float, path: List[str], visited_in_path: Set[str]):
            for edge in parents_of.get(current_node, []):
                if edge.owner_id in visited_in_path:
                    cycle = path + [edge.owner_id]
                    circular_paths.append(cycle)
                    continue

                effective_fraction = cumulative_fraction * (edge.ownership_percentage / 100.0)
                if edge.owner_is_natural_person:
                    pct = round(effective_fraction * 100.0, 4)
                    if edge.owner_id not in natural_person_totals:
                        natural_person_totals[edge.owner_id] = {
                            "owner_name": edge.owner_name,
                            "effective_ownership_pct": 0.0,
                            "paths": [],
                        }
                    natural_person_totals[edge.owner_id]["effective_ownership_pct"] = round(
                        natural_person_totals[edge.owner_id]["effective_ownership_pct"] + pct, 4
                    )
                    natural_person_totals[edge.owner_id]["paths"].append(path + [edge.owner_id])
                else:
                    dfs(
                        edge.owner_id,
                        effective_fraction,
                        path + [edge.owner_id],
                        visited_in_path | {edge.owner_id},
                    )

        dfs(entity_id, 1.0, [entity_id], {entity_id})

        circular_detected = len(circular_paths) > 0
        if circular_detected:
            reasons.append("CIRCULAR_OWNERSHIP_DETECTED: Escalated for manual compliance investigation.")

        # 2. Filter natural persons meeting RBI threshold
        qualified_bos: Dict[str, Dict[str, Any]] = {}
        for person_id, info in natural_person_totals.items():
            eff_pct = info["effective_ownership_pct"]
            meets_threshold = (eff_pct >= threshold) if constitution == EntityConstitution.TRUST else (eff_pct > threshold)
            if meets_threshold:
                qualified_bos[person_id] = {
                    **info,
                    "qualifies_as_bo": True,
                    "control_type": ControlType.OWNERSHIP.value,
                }

        requires_manual_review = circular_detected
        if not qualified_bos and not has_control_or_smo:
            requires_manual_review = True
            reasons.append(
                f"NO_BO_IDENTIFIED: No natural person exceeds {threshold}% threshold and no Senior Managing Official "
                "or control-by-other-means recorded. Hold for compliance resolution."
            )
        elif qualified_bos:
            reasons.append(
                f"Identified {len(qualified_bos)} natural person BO(s) meeting RBI >{threshold}% threshold."
            )
        else:
            reasons.append(
                "No ownership BO above threshold; Senior Managing Official / Control fallback documented."
            )

        return BeneficialOwnerEvaluationResult(
            entity_id=entity_id,
            constitution_type=constitution,
            threshold_percentage=threshold,
            circular_ownership_detected=circular_detected,
            circular_paths=circular_paths,
            identified_natural_person_bos=qualified_bos,
            requires_manual_review=requires_manual_review,
            determination_reasons=reasons,
        )
