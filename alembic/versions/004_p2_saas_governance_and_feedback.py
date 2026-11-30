"""004_p2_saas_governance_and_feedback

Revision ID: 004_p2_saas_governance_and_feedback
Revises: 003_security_api_keys_and_constraints
Create Date: 2026-11-30 23:00:00.000000

"""
from alembic import op
import sqlalchemy as sa

revision = '004_p2_saas_governance_and_feedback'
down_revision = '003_security_api_keys_and_constraints'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('fraud_assessments') as batch_op:
        batch_op.add_column(sa.Column('analyst_label', sa.String(length=32), nullable=True))
        batch_op.add_column(sa.Column('analyst_feedback_notes', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('feedback_by', sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column('feedback_at', sa.DateTime(timezone=True), nullable=True))

    op.create_table(
        'tenants',
        sa.Column('id', sa.String(length=64), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('jurisdiction_code', sa.String(length=8), nullable=False),
        sa.Column('policy_version', sa.String(length=32), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )

    op.create_table(
        'webhook_endpoints',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('tenant_id', sa.String(length=64), nullable=False),
        sa.Column('url', sa.String(length=500), nullable=False),
        sa.Column('event_types', sa.JSON(), nullable=False),
        sa.Column('encrypted_signing_secret', sa.Text(), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_webhook_endpoints_tenant_id', 'webhook_endpoints', ['tenant_id'])

    op.create_table(
        'webhook_deliveries',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('tenant_id', sa.String(length=64), nullable=False),
        sa.Column('endpoint_id', sa.String(length=36), nullable=False),
        sa.Column('event_type', sa.String(length=64), nullable=False),
        sa.Column('payload', sa.JSON(), nullable=False),
        sa.Column('status', sa.String(length=32), nullable=False),
        sa.Column('http_status', sa.Integer(), nullable=True),
        sa.Column('attempt_count', sa.Integer(), nullable=False),
        sa.Column('last_error', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('delivered_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['endpoint_id'], ['webhook_endpoints.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_webhook_deliveries_tenant_id', 'webhook_deliveries', ['tenant_id'])
    op.create_index('ix_webhook_deliveries_endpoint_id', 'webhook_deliveries', ['endpoint_id'])

    op.create_table(
        'data_retention_policies',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('tenant_id', sa.String(length=64), nullable=False),
        sa.Column('jurisdiction_code', sa.String(length=8), nullable=False),
        sa.Column('record_category', sa.String(length=64), nullable=False),
        sa.Column('retention_days', sa.Integer(), nullable=False),
        sa.Column('legal_hold_enabled', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_data_retention_policies_tenant_id', 'data_retention_policies', ['tenant_id'])


def downgrade() -> None:
    op.drop_index('ix_data_retention_policies_tenant_id', table_name='data_retention_policies')
    op.drop_table('data_retention_policies')
    op.drop_index('ix_webhook_deliveries_endpoint_id', table_name='webhook_deliveries')
    op.drop_index('ix_webhook_deliveries_tenant_id', table_name='webhook_deliveries')
    op.drop_table('webhook_deliveries')
    op.drop_index('ix_webhook_endpoints_tenant_id', table_name='webhook_endpoints')
    op.drop_table('webhook_endpoints')
    op.drop_table('tenants')
    with op.batch_alter_table('fraud_assessments') as batch_op:
        batch_op.drop_column('feedback_at')
        batch_op.drop_column('feedback_by')
        batch_op.drop_column('analyst_feedback_notes')
        batch_op.drop_column('analyst_label')
