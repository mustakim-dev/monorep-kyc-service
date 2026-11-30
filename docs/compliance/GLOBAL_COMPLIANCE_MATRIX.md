# FEONK — Global Compliance & Jurisdiction Readiness Matrix

**Audit Date:** 2026-11-30  
**Principle:** One global KYC workflow does **not** satisfy all jurisdictions. Each tenant/jurisdiction requires explicit policy configuration (`policy_version`, OVD rules, sanctions lists, data residency, and retention).

---

## 1. Jurisdiction Applicability Matrix

| Domain | India (RBI / PMLA / DPDP) | United States (FinCEN / BSA / OFAC) | United Kingdom (FCA / MLR 2017 / UK GDPR) | European Union (AMLD6 / AMLR / GDPR / AI Act) | Singapore (MAS / PDPA) | UAE (CBUAE / ADGM / DIFC / PDPL) |
|---|---|---|---|---|---|---|
| **KYC / CIP** | OVD + PAN/Form 60 + V-CIP / Aadhaar | CIP (Name, DOB, Address, SSN/TIN/Passport) | CDD under MLR 2017 (Govt ID + Address) | eIDAS / National ID + AMLR harmonized CDD | MAS Notice 626 (MyInfo / Singpass + ID) | Emirates ID / Passport + UAE Pass |
| **AML / Sanctions** | UAPA + UNSC + FIU-IND STR/CTR | OFAC SDN + FinCEN SAR/CTR | OFSI UK Sanctions + NCA SAR | EU Consolidated Sanctions + FIU STR | MAS Targeted Financial Sanctions + STRO STR | UAE Executive Office (IECN) + goAML STR |
| **Beneficial Ownership** | >10% shares/capital/profits (PML Rules) | FinCEN BOI / CDD Rule (>=25% + control) | PSC Register (>25% shares/voting) | >=25% ownership/control (lowered for high risk) | >=25% or effective control (MAS 626) | >=25% ownership/control (Cabinet Res. 58) |
| **Privacy & Consent** | DPDP Act 2023 (itemized notice, withdrawal) | GLBA + State laws (CCPA/CPRA) | UK GDPR + DPA 2018 | EU GDPR (Art. 6 lawful basis — legal obligation vs consent) | PDPA (NRIC advisory restrictions) | Federal PDPL / DIFC / ADGM Data Protection |
| **Data Localization** | RBI Payment Data Localization; CERT-In 180-day logs in India | No general localization; federal agency rules vary | Adequacy / UK IDTA / SCCs | GDPR Chapter V (SCCs / Adequacy) | Cross-border transfer requires comparable protection | Sectoral localization (CBUAE/health) + adequacy |
| **Record Retention** | 5 yrs post-relationship end (PMLA Sec 12) | 5 yrs (BSA) | 5 yrs post-relationship (MLR 2017) | 5 yrs (extendable to 10 yrs under AMLR) | 5 yrs post-termination (MAS 626) | 5 yrs post-termination (CBUAE AML) |
| **AI Governance** | MeitY AI advisories; RBI FREE-AI committee principles | SR 11-7 Model Risk Management; ECOA fair lending | FCA Consumer Duty + AI principles | **EU AI Act** (High-risk credit/AML/biometric transparency & human oversight) | MAS FEAT principles (Fairness, Ethics, Accountability, Transparency) | UAE AI Charter / DIFC Reg 10 |

---

## 2. Recommended Jurisdiction Policy Configuration Schema

FEONK's `applications.policy_version` and `periodic_kyc_reviews.policy_version` should resolve to a structured per-tenant policy config:
- `jurisdiction_code`: `IN | US | GB | EU | SG | AE`
- `data_residency_region`: e.g. `ap-south-1` (India), `eu-central-1` (EU)
- `bo_ownership_threshold_pct`: `10.0` (IN) vs `25.0` (US/UK/EU/SG/AE)
- `mandatory_sanctions_lists`: `["UAPA", "UNSC"]` (IN), `["OFAC_SDN"]` (US), `["OFSI"]` (UK), `["EU_CONSOLIDATED"]` (EU)
- `retention_years_post_closure`: `5` (standard) or `10` (EU extended)
- `human_review_required_for_ai_high_risk`: `true` (mandatory across all jurisdictions)
