from typing import Dict, Any, List, Optional
from datetime import datetime, timezone, date
from pydantic import BaseModel, Field

class RuleViolation(BaseModel):
    rule_id: str
    severity: str # "CRITICAL" | "HIGH" | "MEDIUM" | "LOW"
    description: str
    field_affected: Optional[str] = None

class ValidationResult(BaseModel):
    status: str # "PASSED" | "FLAGGED" | "FAILED"
    overall_match_score: float # 0.0 - 1.0
    violations: List[RuleViolation] = Field(default_factory=list)
    field_comparisons: Dict[str, Dict[str, Any]] = Field(default_factory=dict)

class DocumentValidationEngine:
    """
    Cross-Field Validation & Document Authenticity Rule Engine.
    Correlates user form input against OCR extractions and validates document integrity.
    """
    @staticmethod
    def _normalize_string(val: Optional[str]) -> str:
        if not val:
            return ""
        return "".join(c.upper() for c in val if c.isalnum() or c.isspace()).strip()

    @staticmethod
    def _fuzzy_name_match(name1: str, name2: str) -> float:
        norm1 = set(DocumentValidationEngine._normalize_string(name1).split())
        norm2 = set(DocumentValidationEngine._normalize_string(name2).split())
        if not norm1 or not norm2:
            return 0.0
        intersection = norm1.intersection(norm2)
        union = norm1.union(norm2)
        return len(intersection) / len(union)

    def evaluate(
        self,
        form_data: Dict[str, Any],
        ocr_data: Dict[str, Any],
        document_type: str,
        expiration_date_str: Optional[str] = None
    ) -> ValidationResult:
        violations: List[RuleViolation] = []
        comparisons: Dict[str, Dict[str, Any]] = {}
        scores: List[float] = []

        # 1. Document Number / Tax ID Check
        form_id = self._normalize_string(form_data.get("tax_id"))
        ocr_id = self._normalize_string(ocr_data.get("document_number"))
        if form_id and ocr_id:
            match = (form_id == ocr_id)
            score = 1.0 if match else 0.0
            scores.append(score)
            comparisons["document_number"] = {
                "form_value": form_id,
                "ocr_value": ocr_id,
                "match": match,
                "score": score
            }
            if not match:
                violations.append(RuleViolation(
                    rule_id="RULE-DOC-NUM-MISMATCH",
                    severity="CRITICAL",
                    description=f"Form ID '{form_id}' does not match document OCR ID '{ocr_id}'",
                    field_affected="tax_id"
                ))
        elif not ocr_id:
            violations.append(RuleViolation(
                rule_id="RULE-DOC-NUM-EXTRACTION-FAILED",
                severity="HIGH",
                description="Failed to extract document identification number from uploaded image",
                field_affected="tax_id"
            ))
            scores.append(0.0)

        # 2. Full Name Cross-Field Matching
        form_name = form_data.get("full_name", "")
        ocr_name = ocr_data.get("full_name", "")
        if form_name and ocr_name:
            name_score = self._fuzzy_name_match(form_name, ocr_name)
            scores.append(name_score)
            comparisons["full_name"] = {
                "form_value": form_name,
                "ocr_value": ocr_name,
                "score": round(name_score, 2),
                "match": name_score >= 0.70
            }
            if name_score < 0.70:
                violations.append(RuleViolation(
                    rule_id="RULE-NAME-MISMATCH",
                    severity="HIGH",
                    description=f"Applicant name '{form_name}' does not closely match document name '{ocr_name}' (match: {name_score:.2f})",
                    field_affected="full_name"
                ))

        # 3. Date of Birth Matching
        form_dob = form_data.get("dob")
        ocr_dob = ocr_data.get("dob")
        if form_dob and ocr_dob:
            dob_match = (form_dob == ocr_dob)
            score = 1.0 if dob_match else 0.0
            scores.append(score)
            comparisons["dob"] = {
                "form_value": form_dob,
                "ocr_value": ocr_dob,
                "match": dob_match,
                "score": score
            }
            if not dob_match:
                violations.append(RuleViolation(
                    rule_id="RULE-DOB-MISMATCH",
                    severity="CRITICAL",
                    description=f"Form DOB '{form_dob}' does not match document DOB '{ocr_dob}'",
                    field_affected="dob"
                ))

        # 4. Expiration Date Verification
        if expiration_date_str:
            try:
                exp_date = datetime.strptime(expiration_date_str, "%Y-%m-%d").date()
                today = datetime.now(timezone.utc).date()
                if exp_date < today:
                    violations.append(RuleViolation(
                        rule_id="RULE-DOC-EXPIRED",
                        severity="CRITICAL",
                        description=f"Document expired on {expiration_date_str}",
                        field_affected="expiration_date"
                    ))
                    scores.append(0.0)
            except Exception:
                pass

        avg_score = sum(scores) / len(scores) if scores else 0.0

        # Determine overall validation status
        has_critical = any(v.severity == "CRITICAL" for v in violations)
        has_high = any(v.severity == "HIGH" for v in violations)

        if has_critical:
            status = "FAILED"
        elif has_high or avg_score < 0.75:
            status = "FLAGGED"
        else:
            status = "PASSED"

        return ValidationResult(
            status=status,
            overall_match_score=round(avg_score, 2),
            violations=violations,
            field_comparisons=comparisons
        )

validation_engine = DocumentValidationEngine()
