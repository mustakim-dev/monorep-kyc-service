import html
from typing import Dict, List, Any
from fastapi import APIRouter
from fastapi.responses import HTMLResponse
from sqlalchemy.schema import CreateTable
from sqlalchemy.dialects import postgresql

from services.api.src.core.database import Base
import services.api.src.models.entities  # noqa: F401 - ensure all 17 tables are registered

router = APIRouter(tags=["Database Documentation"])

DOMAIN_MAP = {
    "applications": ("Core KYC & Evidence", "PMLA >= 5 Years (AES-256-GCM PII)"),
    "documents": ("Core KYC & Evidence", "PMLA >= 5 Years (Encrypted S3 + SHA-256)"),
    "verifications": ("Core KYC & Evidence", "PMLA >= 5 Years (Provider Provenance)"),
    "reviews": ("Core KYC & Evidence", "PMLA >= 5 Years (Immutable Decisions)"),
    "legal_entities": ("Business KYB & BO", "PMLA >= 5 Years (Encrypted Entity IDs)"),
    "entity_authorised_persons": ("Business KYB & BO", "PMLA >= 5 Years"),
    "beneficial_owners": ("Business KYB & BO", "PMLA >= 5 Years (RBI BO Thresholds)"),
    "entity_ownership_links": ("Business KYB & BO", "PMLA >= 5 Years (Ownership Graph)"),
    "customer_addresses": ("Individual, DPDP & V-CIP", "PMLA >= 5 Years"),
    "customer_consents": ("Individual, DPDP & V-CIP", "DPDP Consent Audit Trail"),
    "v_cip_sessions": ("Individual, DPDP & V-CIP", "RBI V-CIP Evidence"),
    "screening_cases": ("AML & Periodic Reviews", "PMLA >= 5 Years (Restricted RBAC)"),
    "screening_matches": ("AML & Periodic Reviews", "PMLA >= 5 Years (Anti-Tipping-Off)"),
    "periodic_kyc_reviews": ("AML & Periodic Reviews", "RBI 2/8/10-Year Intervals"),
    "fraud_assessments": ("AI Transaction Fraud", "Real-Time ML Scoring Audit"),
    "fraud_rules": ("AI Transaction Fraud", "Configurable Velocity/Geo/Device Rules"),
    "compliance_alerts": ("AI Transaction Fraud", "Auto-Flagged High-Risk Alert Queue"),
    "transaction_events": ("AI Transaction Fraud", "Deduplicated Transaction Event Ledger"),
    "fraud_idempotency_records": ("AI Transaction Fraud", "Request-Hash Idempotency Store"),
    "customer_behavior_profiles": ("AI Transaction Fraud", "Customer Rolling Velocity & Amount Source"),
    "device_profiles": ("AI Transaction Fraud", "Device Fingerprint Risk & Blocklist"),
    "transaction_features": ("AI Transaction Fraud", "Point-in-Time Feature Snapshots"),
    "fraud_decision_reasons": ("AI Transaction Fraud", "Normalized ML & Rule Decision Reasons"),
    "fraud_rule_versions": ("AI Transaction Fraud", "Immutable Rule Version History"),
    "fraud_policy_versions": ("AI Transaction Fraud", "Tenant Fraud Threshold Policies"),
    "fraud_cases": ("AI Transaction Fraud", "Fraud Investigation Case Lifecycle"),
    "fraud_feedback": ("AI Transaction Fraud", "Verified Fraud & Legit Labels"),
    "fraud_model_deployments": ("AI Transaction Fraud", "Champion / Shadow / Candidate Deployments"),
    "fraud_model_evaluations": ("AI Transaction Fraud", "Holdout Precision/Recall/PR-AUC Metrics"),
    "fraud_outbox_events": ("Immutable Logs & Outbox", "Fraud Domain Transactional Outbox"),
    "fraud_audit_logs": ("Immutable Logs & Outbox", "Fraud Domain Immutable Audit Events"),
    "audit_logs": ("Immutable Logs & Outbox", "Append-Only HMAC-SHA256 Hash Chain"),
    "outbox_messages": ("Immutable Logs & Outbox", "Transactional Outbox + .dlq"),
    "api_keys": ("Security & Access Control", "Hashed Tenant Service Keys"),
    "tenants": ("Security & Access Control", "Multi-Tenant Policy & Jurisdiction Registry"),
    "webhook_endpoints": ("Webhooks & Retention", "Tenant Outbound Webhook Subscriptions"),
    "webhook_deliveries": ("Webhooks & Retention", "HMAC-Signed Delivery & Retry Ledger"),
    "data_retention_policies": ("Webhooks & Retention", "PMLA 5-Yr / DPDP Retention Rules"),
}


def _build_schema_metadata() -> List[Dict[str, Any]]:
    tables_info = []
    pg_dialect = postgresql.dialect()
    for table_name, table in Base.metadata.tables.items():
        domain, retention = DOMAIN_MAP.get(table_name, ("Platform Core", "Standard Retention"))
        try:
            ddl = str(CreateTable(table).compile(dialect=pg_dialect)).strip()
        except Exception:
            ddl = f"-- CREATE TABLE {table_name} (...)"

        columns = []
        for col in table.columns:
            fks = [f"{fk.column.table.name}.{fk.column.name}" for fk in col.foreign_keys]
            is_encrypted = col.name.startswith("encrypted_")
            columns.append({
                "name": col.name,
                "type": str(col.type),
                "nullable": col.nullable,
                "primary_key": col.primary_key,
                "foreign_keys": fks,
                "encrypted": is_encrypted,
            })

        indexes = [
            {
                "name": idx.name,
                "columns": [c.name for c in idx.columns],
                "unique": idx.unique,
            }
            for idx in table.indexes
        ]

        tables_info.append({
            "name": table_name,
            "domain": domain,
            "retention": retention,
            "columns": columns,
            "indexes": indexes,
            "ddl": ddl,
        })
    return tables_info


def _render_db_docs_html() -> str:
    tables = _build_schema_metadata()
    domains: Dict[str, List[Dict[str, Any]]] = {}
    for t in tables:
        domains.setdefault(t["domain"], []).append(t)

    sidebar_html = ""
    for domain, items in domains.items():
        sidebar_html += f'<div class="nav-group"><div class="nav-group-title">{html.escape(domain)}</div>'
        for item in items:
            sidebar_html += f'<a class="nav-link" href="#table-{item["name"]}">{html.escape(item["name"])}</a>'
        sidebar_html += "</div>"

    sections_html = ""
    for t in tables:
        cols_rows = ""
        for c in t["columns"]:
            badges = []
            if c["primary_key"]:
                badges.append('<span class="badge pk">PK</span>')
            if c["foreign_keys"]:
                badges.append(f'<span class="badge fk">FK &rarr; {html.escape(", ".join(c["foreign_keys"]))}</span>')
            if c["encrypted"]:
                badges.append('<span class="badge enc">AES-256-GCM</span>')
            req_badge = '<span class="req">required</span>' if not c["nullable"] else '<span class="opt">nullable</span>'
            cols_rows += f"""
            <tr>
              <td><code>{html.escape(c['name'])}</code> {' '.join(badges)}</td>
              <td><span class="type-pill">{html.escape(c['type'])}</span></td>
              <td>{req_badge}</td>
            </tr>
            """

        idx_html = ""
        if t["indexes"]:
            idx_items = "".join(
                f"<li><code>{html.escape(i['name'] or 'idx')}</code> ({', '.join(i['columns'])}) {'[UNIQUE]' if i['unique'] else ''}</li>"
                for i in t["indexes"]
            )
            idx_html = f'<div class="idx-box"><strong>Indexes:</strong><ul>{idx_items}</ul></div>'

        sections_html += f"""
        <section class="table-section" id="table-{t['name']}">
          <div class="doc-col">
            <div class="domain-tag">{html.escape(t['domain'])}</div>
            <h2>{html.escape(t['name'])}</h2>
            <p class="retention-note"><strong>Retention &amp; Control:</strong> {html.escape(t['retention'])}</p>
            <table>
              <thead>
                <tr><th>Column &amp; Constraints</th><th>PostgreSQL Type</th><th>Nullability</th></tr>
              </thead>
              <tbody>{cols_rows}</tbody>
            </table>
            {idx_html}
          </div>
          <div class="code-col">
            <div class="code-header">PostgreSQL DDL — {html.escape(t['name'])}</div>
            <pre><code>{html.escape(t['ddl'])}</code></pre>
          </div>
        </section>
        """

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>FEONK KYC & Fraud — PostgreSQL Schema Reference</title>
  <style>
    * {{ box-sizing: border-box; }}
    body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; color: #1e293b; background: #fff; }}
    .layout {{ display: grid; grid-template-columns: 270px 1fr; min-height: 100vh; }}
    .sidebar {{ position: sticky; top: 0; height: 100vh; overflow-y: auto; background: #f8fafc; border-right: 1px solid #e2e8f0; padding: 20px 16px; }}
    .brand {{ font-size: 16px; font-weight: 800; color: #0f172a; margin-bottom: 4px; }}
    .brand-sub {{ font-size: 12px; color: #64748b; margin-bottom: 16px; }}
    .top-links {{ display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 18px; }}
    .top-links a {{ font-size: 11px; padding: 4px 8px; border-radius: 4px; background: #e2e8f0; color: #0f172a; text-decoration: none; font-weight: 600; }}
    .top-links a:hover {{ background: #cbd5e1; }}
    .nav-group {{ margin-bottom: 16px; }}
    .nav-group-title {{ font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; color: #475569; margin-bottom: 6px; }}
    .nav-link {{ display: block; padding: 5px 8px; font-size: 13px; color: #334155; text-decoration: none; border-radius: 4px; font-family: ui-monospace, SFMono-Regular, monospace; }}
    .nav-link:hover {{ background: #e0e7ff; color: #1d4ed8; }}
    .main {{ min-width: 0; }}
    .hero {{ padding: 32px 40px; border-bottom: 1px solid #e2e8f0; background: #ffffff; }}
    .hero h1 {{ margin: 0 0 8px; font-size: 26px; color: #0f172a; }}
    .hero p {{ margin: 0; color: #475569; font-size: 14px; line-height: 1.6; max-width: 820px; }}
    .table-section {{ display: grid; grid-template-columns: 1.25fr 1fr; border-bottom: 1px solid #e2e8f0; }}
    .doc-col {{ padding: 28px 36px; background: #fff; }}
    .code-col {{ padding: 28px 28px; background: #1e293b; color: #e2e8f0; overflow-x: auto; }}
    .domain-tag {{ font-size: 11px; font-weight: 700; color: #2563eb; text-transform: uppercase; letter-spacing: 0.05em; margin-bottom: 4px; }}
    .doc-col h2 {{ margin: 0 0 8px; font-size: 20px; font-family: ui-monospace, SFMono-Regular, monospace; color: #0f172a; }}
    .retention-note {{ font-size: 13px; color: #475569; margin: 0 0 16px; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
    th {{ text-align: left; padding: 8px 10px; border-bottom: 2px solid #e2e8f0; color: #475569; font-size: 11px; text-transform: uppercase; }}
    td {{ padding: 8px 10px; border-bottom: 1px solid #f1f5f9; vertical-align: top; }}
    .badge {{ display: inline-block; font-size: 10px; font-weight: 700; padding: 2px 5px; border-radius: 3px; margin-left: 4px; }}
    .pk {{ background: #fef3c7; color: #92400e; }}
    .fk {{ background: #e0e7ff; color: #1e40af; }}
    .enc {{ background: #dcfce7; color: #166534; }}
    .type-pill {{ font-family: ui-monospace, SFMono-Regular, monospace; font-size: 12px; color: #0369a1; }}
    .req {{ color: #dc2626; font-size: 11px; font-weight: 600; }}
    .opt {{ color: #64748b; font-size: 11px; }}
    .idx-box {{ margin-top: 14px; font-size: 12px; color: #334155; background: #f8fafc; padding: 10px 12px; border-radius: 6px; border: 1px solid #e2e8f0; }}
    .idx-box ul {{ margin: 6px 0 0 18px; padding: 0; }}
    .code-header {{ font-size: 11px; text-transform: uppercase; letter-spacing: 0.05em; color: #94a3b8; margin-bottom: 10px; font-weight: 700; }}
    pre {{ margin: 0; font-size: 12px; line-height: 1.55; font-family: ui-monospace, SFMono-Regular, monospace; white-space: pre-wrap; }}
    @media (max-width: 1024px) {{
      .layout {{ grid-template-columns: 1fr; }}
      .sidebar {{ position: relative; height: auto; }}
      .table-section {{ grid-template-columns: 1fr; }}
    }}
  </style>
</head>
<body>
  <div class="layout">
    <aside class="sidebar">
      <div class="brand">FEONK DB Schema</div>
      <div class="brand-sub">PostgreSQL 16 &bull; {len(tables)} Tables</div>
      <div class="top-links">
        <a href="/redoc">ReDoc API</a>
        <a href="/docs">Swagger UI</a>
        <a href="/console">Console</a>
      </div>
      {sidebar_html}
    </aside>
    <main class="main">
      <div class="hero">
        <h1>FEONK PostgreSQL Database Design &amp; Data Dictionary</h1>
        <p>
          Live auto-introspected schema across all <strong>{len(tables)} SQLAlchemy ORM tables</strong>
          (Core KYC, Business KYB &amp; Beneficial Ownership, Individual DPDP Consent &amp; V-CIP,
          AML Screening &amp; Periodic Reviews, AI Fraud Assessments, and Immutable Audit/Outbox Logs).
        </p>
      </div>
      {sections_html}
    </main>
  </div>
</body>
</html>"""


@router.get("/db-docs", response_class=HTMLResponse, summary="Interactive ReDoc-Style PostgreSQL Schema Docs")
async def get_database_docs():
    """
    Renders an interactive three-panel ReDoc-style PostgreSQL Database Design
    and Data Dictionary directly from the live SQLAlchemy ORM metadata.
    """
    return HTMLResponse(content=_render_db_docs_html())
