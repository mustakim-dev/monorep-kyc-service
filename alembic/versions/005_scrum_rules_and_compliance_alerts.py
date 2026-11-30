"""005_scrum_rules_and_compliance_alerts

Revision ID: 005_scrum_rules_and_compliance_alerts
Revises: 004_p2_saas_governance_and_feedback
Create Date: 2026-11-30 23:10:00.000000

"""
from alembic import op
import sqlalchemy as sa

revision = '005_scrum_rules_and_compliance_alerts'
down_revision = '004_p2_saas_governance_and_feedback'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'fraud_rules',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('tenant_id', sa.String(length=64), nullable=False),
        sa.Column('rule_code', sa.String(length=64), nullable=False),
        sa.Column('name', sa.String(length=150), nullable=False),
        sa.Column('rule_type', sa.String(length=32), nullable=False),
        sa.Column('threshold_config', sa.JSON(), nullable=False),
        sa.Column('risk_points', sa.Integer(), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('tenant_id', 'rule_code', name='uq_tenant_fraud_rule_code'),
    )
    op.create_index('ix_fraud_rules_tenant_id', 'fraud_rules', ['tenant_id'])
    op.create_index('ix_fraud_rules_tenant_type', 'fraud_rules', ['tenant_id', 'rule_type'])

    op.create_table(
        'compliance_alerts',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('tenant_id', sa.String(length=64), nullable=False),
        sa.Column('assessment_id', sa.String(length=36), nullable=False),
        sa.Column('transaction_id', sa.String(length=128), nullable=False),
        sa.Column('severity', sa.String(length=16), nullable=False),
        sa.Column('fraud_score', sa.Float(), nullable=False),
        sa.Column('triggered_rules', sa.JSON(), nullable=True),
        sa.Column('notification_status', sa.String(length=32), nullable=False),
        sa.Column('notification_channels', sa.JSON(), nullable=True),
        sa.Column('status', sa.String(length=32), nullable=False),
        sa.Column('acknowledged_by', sa.String(length=64), nullable=True),
        sa.Column('acknowledged_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('resolution_notes', sa.Text(), nullable=True),
        sa.Column('resolved_by', sa.String(length=64), nullable=True),
        sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['assessment_id'], ['fraud_assessments.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_compliance_alerts_tenant_id', 'compliance_alerts', ['tenant_id'])
    op.create_index('ix_compliance_alerts_assessment_id', 'compliance_alerts', ['assessment_id'])
    op.create_index('ix_compliance_alerts_transaction_id', 'compliance_alerts', ['transaction_id'])
    op.create_index('ix_compliance_alerts_tenant_status', 'compliance_alerts', ['tenant_id', 'status'])


def downgrade() -> None:
    op.drop_index('ix_compliance_alerts_tenant_status', table_name='compliance_alerts')
    op.drop_index('ix_compliance_alerts_transaction_id', table_name='compliance_alerts')
    op.drop_index('ix_compliance_alerts_assessment_id', table_name='compliance_alerts')
    op.drop_index('ix_compliance_alerts_tenant_id', table_name='compliance_alerts')
    op.drop_table('compliance_alerts')
    op.drop_index('ix_fraud_rules_tenant_type', table_name='fraud_rules')
    op.drop_index('ix_fraud_rules_tenant_id', table_name='fraud_rules')
    op.drop_table('fraud_rules')
