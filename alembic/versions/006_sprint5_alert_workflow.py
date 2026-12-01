"""006_sprint5_alert_workflow

Revision ID: 006_sprint5_alert_workflow
Revises: 005_scrum_rules_and_compliance_alerts
Create Date: 2026-12-01 20:35:00.000000

"""
from alembic import op
import sqlalchemy as sa

revision = '006_sprint5_alert_workflow'
down_revision = '005_scrum_rules_and_compliance_alerts'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('compliance_alerts') as batch_op:
        batch_op.add_column(sa.Column('assigned_to', sa.String(length=64), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('compliance_alerts') as batch_op:
        batch_op.drop_column('assigned_to')
