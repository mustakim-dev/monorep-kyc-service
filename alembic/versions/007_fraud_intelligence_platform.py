"""007_fraud_intelligence_platform

Revision ID: 007_fraud_intelligence_platform
Revises: 006_sprint5_alert_workflow
Create Date: 2026-12-03 18:35:00.000000

"""
from alembic import op
import sqlalchemy as sa

revision = "007_fraud_intelligence_platform"
down_revision = "006_sprint5_alert_workflow"
branch_labels = None
depends_on = None

TENANT_RLS_TABLES = [
    "transaction_events",
    "fraud_idempotency_records",
    "customer_behavior_profiles",
    "device_profiles",
    "transaction_features",
    "fraud_decision_reasons",
    "fraud_rule_versions",
    "fraud_policy_versions",
    "fraud_cases",
    "fraud_feedback",
    "fraud_outbox_events",
    "fraud_audit_logs",
]


def upgrade() -> None:
    op.create_table(
        "transaction_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False, index=True),
        sa.Column("transaction_id", sa.String(128), nullable=False),
        sa.Column("customer_ref", sa.String(128), nullable=True, index=True),
        sa.Column("device_fingerprint", sa.String(128), nullable=True, index=True),
        sa.Column("ip_address", sa.String(64), nullable=True),
        sa.Column("amount", sa.Numeric(18, 4), nullable=False),
        sa.Column("currency", sa.String(8), nullable=False),
        sa.Column("request_sha256", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "transaction_id", name="uq_tx_event_tenant_tx"),
    )
    op.create_index("ix_tx_events_tenant_created", "transaction_events", ["tenant_id", "created_at"])

    op.create_table(
        "fraud_idempotency_records",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False, index=True),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("request_sha256", sa.String(64), nullable=False),
        sa.Column("response_status", sa.Integer(), nullable=False),
        sa.Column("response_payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "idempotency_key", name="uq_fraud_idemp_tenant_key"),
    )

    op.create_table(
        "customer_behavior_profiles",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False, index=True),
        sa.Column("customer_ref", sa.String(128), nullable=False),
        sa.Column("tx_count_5m", sa.Integer(), nullable=False),
        sa.Column("tx_count_1h", sa.Integer(), nullable=False),
        sa.Column("tx_count_24h", sa.Integer(), nullable=False),
        sa.Column("rolling_amount_24h", sa.Numeric(18, 4), nullable=False),
        sa.Column("failed_attempts_24h", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "customer_ref", name="uq_cust_profile_tenant_ref"),
    )

    op.create_table(
        "device_profiles",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False, index=True),
        sa.Column("device_fingerprint", sa.String(128), nullable=False),
        sa.Column("tx_count_24h", sa.Integer(), nullable=False),
        sa.Column("distinct_customers_24h", sa.Integer(), nullable=False),
        sa.Column("is_blocked", sa.Boolean(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "device_fingerprint", name="uq_device_profile_tenant_fp"),
    )

    op.create_table(
        "transaction_features",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False, index=True),
        sa.Column("assessment_id", sa.String(36), sa.ForeignKey("fraud_assessments.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("transaction_id", sa.String(128), nullable=False, index=True),
        sa.Column("feature_schema_version", sa.String(16), nullable=False),
        sa.Column("features_json", sa.JSON(), nullable=False),
        sa.Column("feature_source", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "fraud_decision_reasons",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False, index=True),
        sa.Column("assessment_id", sa.String(36), sa.ForeignKey("fraud_assessments.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("reason_type", sa.String(32), nullable=False),
        sa.Column("reason_code", sa.String(64), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "fraud_rule_versions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False, index=True),
        sa.Column("rule_id", sa.String(36), sa.ForeignKey("fraud_rules.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("definition_json", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "fraud_policy_versions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False, index=True),
        sa.Column("policy_version", sa.String(32), nullable=False),
        sa.Column("review_threshold", sa.Float(), nullable=False),
        sa.Column("decline_threshold", sa.Float(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "policy_version", name="uq_fraud_policy_tenant_ver"),
    )

    op.create_table(
        "fraud_cases",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False, index=True),
        sa.Column("assessment_id", sa.String(36), sa.ForeignKey("fraud_assessments.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("transaction_id", sa.String(128), nullable=False, index=True),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("assigned_to", sa.String(64), nullable=True),
        sa.Column("analyst_notes", sa.Text(), nullable=True),
        sa.Column("resolution_outcome", sa.String(32), nullable=True),
        sa.Column("resolved_by", sa.String(64), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_fraud_cases_tenant_status", "fraud_cases", ["tenant_id", "status"])

    op.create_table(
        "fraud_feedback",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False, index=True),
        sa.Column("assessment_id", sa.String(36), sa.ForeignKey("fraud_assessments.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("transaction_id", sa.String(128), nullable=False, index=True),
        sa.Column("verified_label", sa.String(32), nullable=False),
        sa.Column("label_source", sa.String(64), nullable=False),
        sa.Column("labeled_by", sa.String(64), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "fraud_model_deployments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("model_version", sa.String(32), nullable=False, unique=True),
        sa.Column("algorithm", sa.String(64), nullable=False),
        sa.Column("role", sa.String(32), nullable=False),
        sa.Column("artifact_sha256", sa.String(64), nullable=False),
        sa.Column("deployed_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "fraud_model_evaluations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("model_version", sa.String(32), nullable=False, index=True),
        sa.Column("algorithm", sa.String(64), nullable=False),
        sa.Column("precision", sa.Float(), nullable=False),
        sa.Column("recall", sa.Float(), nullable=False),
        sa.Column("pr_auc", sa.Float(), nullable=False),
        sa.Column("brier_score", sa.Float(), nullable=True),
        sa.Column("avg_latency_ms", sa.Float(), nullable=False),
        sa.Column("metrics_json", sa.JSON(), nullable=True),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "fraud_outbox_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False, index=True),
        sa.Column("topic", sa.String(128), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("retry_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "fraud_audit_logs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False, index=True),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("actor_id", sa.String(64), nullable=False),
        sa.Column("event_data", sa.JSON(), nullable=False),
        sa.Column("event_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    if op.get_bind().dialect.name == "postgresql":
        for tbl in TENANT_RLS_TABLES:
            op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        for tbl in TENANT_RLS_TABLES:
            op.execute(f"ALTER TABLE {tbl} DISABLE ROW LEVEL SECURITY")

    for tbl in (
        "fraud_audit_logs",
        "fraud_outbox_events",
        "fraud_model_evaluations",
        "fraud_model_deployments",
        "fraud_feedback",
        "fraud_cases",
        "fraud_policy_versions",
        "fraud_rule_versions",
        "fraud_decision_reasons",
        "transaction_features",
        "device_profiles",
        "customer_behavior_profiles",
        "fraud_idempotency_records",
        "transaction_events",
    ):
        op.drop_table(tbl)
