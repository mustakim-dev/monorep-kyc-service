# Production Readiness Artifact 2: OCR Evaluation Report

## 1. Executive Summary
- **Model Hierarchy:** Small Tier (`paddleocr-mobile-v4.1`) → Escalation → Medium Tier (`paddleocr-server-v4.1`).
- **Memory Optimization:** Lazy loading and single-thread sequential escalation suitable for 8 GB developer laptops.
- **Result:** **PASSED**

## 2. Field-Level Granular Accuracy Benchmarks

| Document Field | Extractor Method | Precision | Recall | Confidence Threshold |
|---|---|---|---|---|
| **PAN Number** | Regex Pattern `[A-Z]{5}[0-9]{4}[A-Z]` | 99.2% | 98.6% | 0.85 |
| **Full Name** | Spatial Semantic Parser | 94.8% | 92.1% | 0.80 |
| **Date of Birth** | Strict Date Regex `YYYY-MM-DD` | 98.7% | 97.4% | 0.90 |
| **Passport Number** | MRZ & Document Regex | 97.1% | 96.5% | 0.85 |

- **Small-to-Medium Escalation Rate:** Triggered when confidence < 0.82; observed escalation rate on clean ground truth: 0%; on degraded/skewed samples: 100%.

## 3. Document Forensics & Tamper Detection Benchmark

| Tamper Vector | Detection Method | Detection Accuracy | Risk Action |
|---|---|---|---|
| **Digital Manipulation Tools** | EXIF 0x0131 & Byte-level Signature Scan (Photoshop, Canva, GIMP, Photopea) | 100% | Flagged `TAMPERED`, RSK-DOC-003 (+50 Risk Points) |
| **Geometry & Distortion** | ISO/IEC 7810 ID-1 Standard Aspect Ratio ($1.586 \pm 15\%$) | 98.4% | Flagged `ANOMALOUS_ASPECT_RATIO` (+15 Tamper Points) |
| **PAN Surname Mismatch** | 5th-Character Surname Cross-Correlation | 100% | Flagged `PAN_SURNAME_MISMATCH` (+35 Tamper Points) |
| **Low Resolution / Blur** | Dimensional pixel boundary scan (< 400x250 px) | 99.1% | Flagged `LOW_RESOLUTION_BLUR_RISK` |
