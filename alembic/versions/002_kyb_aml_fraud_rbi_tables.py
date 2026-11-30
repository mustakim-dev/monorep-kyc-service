"""002_kyb_aml_fraud_rbi_tables

Revision ID: 002_kyb_aml_fraud_rbi_tables
Revises: 001_initial_schema
Create Date: 2026-11-30 22:00:00.000000

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = '002_kyb_aml_fraud_rbi_tables'
down_revision = '001_initial_schema'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Expand applications table with governance & encrypted contact columns
    with op.batch_alter_table('applications') as batch_op:
        batch_op.add_column(sa.Column('submitter_id', sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column('submitted_at', sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column('encrypted_phone_number', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('encrypted_email', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('is_pep_or_sanctioned', sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.add_column(sa.Column('first_approver_id', sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column('first_approved_at', sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column('is_auto_approval_sample', sa.Boolean(), nullable=False, server_default=sa.false()))

    # 2. Fraud Assessments (ML Transaction Fraud Scoring)
    op.create_table(
        'fraud_assessments',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('tenant_id', sa.String(length=64), nullable=False),
        sa.Column('transaction_id', sa.String(length=128), nullable=False),
        sa.Column('fraud_score', sa.Float(), nullable=False),
        sa.Column('risk_level', sa.String(length=16), nullable=False),
        sa.Column('model_version', sa.String(length=32), nullable=False),
        sa.Column('status', sa.String(length=32), nullable=False),
        sa.Column('risk_factors', sa.JSON(), nullable=True),
        sa.Column('features_snapshot', sa.JSON(), nullable=True),
        sa.Column('latency_ms', sa.Float(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_fraud_assessments_tenant_id', 'fraud_assessments', ['tenant_id'])
    op.create_index('ix_fraud_assessments_transaction_id', 'fraud_assessments', ['transaction_id'])
    op.create_index('ix_fraud_assessments_risk_level', 'fraud_assessments', ['risk_level'])
    op.create_index('ix_fraud_tenant_txn', 'fraud_assessments', ['tenant_id', 'transaction_id'])

    # 3. Business KYB: Legal Entities
    op.create_table(
        'legal_entities',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('tenant_id', sa.String(length=64), nullable=False),
        sa.Column('application_id', sa.String(length=36), nullable=False),
        sa.Column('legal_name', sa.String(length=250), nullable=False),
        sa.Column('trade_name', sa.String(length=250), nullable=True),
        sa.Column('constitution_type', sa.String(length=50), nullable=False),
        sa.Column('encrypted_entity_pan', sa.Text(), nullable=True),
        sa.Column('encrypted_cin', sa.Text(), nullable=True),
        sa.Column('encrypted_llpin', sa.Text(), nullable=True),
        sa.Column('encrypted_gstin', sa.Text(), nullable=True),
        sa.Column('encrypted_udyam_number', sa.Text(), nullable=True),
        sa.Column('date_of_incorporation', sa.String(length=16), nullable=True),
        sa.Column('nature_of_business', sa.String(length=250), nullable=False),
        sa.Column('country_of_incorporation', sa.String(length=2), nullable=False),
        sa.Column('entity_status', sa.String(length=32), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('application_id'),
    )
    op.create_index('ix_legal_entities_tenant_id', 'legal_entities', ['tenant_id'])

    # 4. Business KYB: Authorised Persons
    op.create_table(
        'entity_authorised_persons',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('tenant_id', sa.String(length=64), nullable=False),
        sa.Column('entity_id', sa.String(length=36), nullable=False),
        sa.Column('full_name', sa.String(length=250), nullable=False),
        sa.Column('role', sa.String(length=40), nullable=False),
        sa.Column('encrypted_pan', sa.Text(), nullable=True),
        sa.Column('authority_document_ref', sa.String(length=128), nullable=True),
        sa.Column('verification_status', sa.String(length=32), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['entity_id'], ['legal_entities.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_entity_authorised_persons_tenant_id', 'entity_authorised_persons', ['tenant_id'])

    # 5. Business KYB: Beneficial Owners
    op.create_table(
        'beneficial_owners',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('tenant_id', sa.String(length=64), nullable=False),
        sa.Column('entity_id', sa.String(length=36), nullable=False),
        sa.Column('full_name', sa.String(length=250), nullable=False),
        sa.Column('ownership_percentage', sa.Float(), nullable=True),
        sa.Column('voting_right_percentage', sa.Float(), nullable=True),
        sa.Column('control_type', sa.String(length=40), nullable=False),
        sa.Column('is_direct_owner', sa.Boolean(), nullable=False),
        sa.Column('is_indirect_owner', sa.Boolean(), nullable=False),
        sa.Column('is_senior_managing_official', sa.Boolean(), nullable=False),
        sa.Column('ownership_chain', sa.JSON(), nullable=True),
        sa.Column('verification_status', sa.String(length=32), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['entity_id'], ['legal_entities.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_beneficial_owners_tenant_id', 'beneficial_owners', ['tenant_id'])
    op.create_index('ix_beneficial_owners_entity_id', 'beneficial_owners', ['entity_id'])

    # 6. Business KYB: Multi-layer Ownership Links
    op.create_table(
        'entity_ownership_links',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('tenant_id', sa.String(length=64), nullable=False),
        sa.Column('root_entity_id', sa.String(length=36), nullable=False),
        sa.Column('owner_id', sa.String(length=64), nullable=False),
        sa.Column('owner_name', sa.String(length=250), nullable=False),
        sa.Column('owner_is_natural_person', sa.Boolean(), nullable=False),
        sa.Column('target_id', sa.String(length=64), nullable=False),
        sa.Column('ownership_percentage', sa.Float(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['root_entity_id'], ['legal_entities.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_entity_ownership_links_tenant_id', 'entity_ownership_links', ['tenant_id'])
    op.create_index('ix_entity_ownership_links_root_entity_id', 'entity_ownership_links', ['root_entity_id'])

    # 7. Customer Addresses
    op.create_table(
        'customer_addresses',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('tenant_id', sa.String(length=64), nullable=False),
        sa.Column('application_id', sa.String(length=36), nullable=False),
        sa.Column('address_type', sa.String(length=30), nullable=False),
        sa.Column('address_line_1', sa.String(length=200), nullable=False),
        sa.Column('address_line_2', sa.String(length=200), nullable=True),
        sa.Column('landmark', sa.String(length=150), nullable=True),
        sa.Column('city', sa.String(length=100), nullable=False),
        sa.Column('district', sa.String(length=100), nullable=True),
        sa.Column('state_code', sa.String(length=10), nullable=False),
        sa.Column('postal_code', sa.String(length=10), nullable=False),
        sa.Column('country_code', sa.String(length=2), nullable=False),
        sa.Column('proof_document_id', sa.String(length=36), nullable=True),
        sa.Column('verification_status', sa.String(length=30), nullable=False),
        sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_customer_addresses_tenant_id', 'customer_addresses', ['tenant_id'])
    op.create_index('ix_customer_addresses_application_id', 'customer_addresses', ['application_id'])

    # 8. DPDP Customer Consents
    op.create_table(
        'customer_consents',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('tenant_id', sa.String(length=64), nullable=False),
        sa.Column('application_id', sa.String(length=36), nullable=False),
        sa.Column('purpose', sa.String(length=100), nullable=False),
        sa.Column('notice_version', sa.String(length=50), nullable=False),
        sa.Column('consent_status', sa.Boolean(), nullable=False),
        sa.Column('captured_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('withdrawn_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_customer_consents_tenant_id', 'customer_consents', ['tenant_id'])
    op.create_index('ix_customer_consents_application_id', 'customer_consents', ['application_id'])

    # 9. V-CIP Sessions
    op.create_table(
        'v_cip_sessions',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('tenant_id', sa.String(length=64), nullable=False),
        sa.Column('application_id', sa.String(length=36), nullable=False),
        sa.Column('officer_id', sa.String(length=64), nullable=False),
        sa.Column('liveness_passed', sa.Boolean(), nullable=True),
        sa.Column('geo_lat', sa.Float(), nullable=True),
        sa.Column('geo_lon', sa.Float(), nullable=True),
        sa.Column('in_india', sa.Boolean(), nullable=True),
        sa.Column('recording_reference', sa.String(length=255), nullable=True),
        sa.Column('status', sa.String(length=32), nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_v_cip_sessions_tenant_id', 'v_cip_sessions', ['tenant_id'])
    op.create_index('ix_v_cip_sessions_application_id', 'v_cip_sessions', ['application_id'])

    # 10. AML Screening Cases & Matches
    op.create_table(
        'screening_cases',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('tenant_id', sa.String(length=64), nullable=False),
        sa.Column('application_id', sa.String(length=36), nullable=False),
        sa.Column('screening_status', sa.String(length=32), nullable=False),
        sa.Column('list_version', sa.String(length=64), nullable=False),
        sa.Column('provider_name', sa.String(length=64), nullable=False),
        sa.Column('screened_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_screening_cases_tenant_id', 'screening_cases', ['tenant_id'])
    op.create_index('ix_screening_cases_application_id', 'screening_cases', ['application_id'])

    op.create_table(
        'screening_matches',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('tenant_id', sa.String(length=64), nullable=False),
        sa.Column('case_id', sa.String(length=36), nullable=False),
        sa.Column('list_source', sa.String(length=64), nullable=False),
        sa.Column('matched_name', sa.String(length=250), nullable=False),
        sa.Column('match_score', sa.Float(), nullable=False),
        sa.Column('disposition', sa.String(length=32), nullable=False),
        sa.Column('disposition_reason', sa.Text(), nullable=True),
        sa.Column('resolved_by', sa.String(length=64), nullable=True),
        sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['case_id'], ['screening_cases.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_screening_matches_tenant_id', 'screening_matches', ['tenant_id'])
    op.create_index('ix_screening_matches_case_id', 'screening_matches', ['case_id'])

    # 11. Periodic KYC Reviews
    op.create_table(
        'periodic_kyc_reviews',
        sa.Column('id', sa.String(length=36), nullable=False),
        sa.Column('tenant_id', sa.String(length=64), nullable=False),
        sa.Column('application_id', sa.String(length=36), nullable=False),
        sa.Column('risk_category', sa.String(length=16), nullable=False),
        sa.Column('interval_years', sa.Integer(), nullable=False),
        sa.Column('last_kyc_updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('next_kyc_due_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('review_status', sa.String(length=32), nullable=False),
        sa.Column('advance_notice_count', sa.Integer(), nullable=False),
        sa.Column('reminder_count', sa.Integer(), nullable=False),
        sa.Column('last_notice_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_reminder_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('review_completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('reviewed_by', sa.String(length=64), nullable=True),
        sa.Column('policy_version', sa.String(length=32), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['application_id'], ['applications.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_periodic_kyc_reviews_tenant_id', 'periodic_kyc_reviews', ['tenant_id'])
    op.create_index('ix_periodic_kyc_reviews_application_id', 'periodic_kyc_reviews', ['application_id'])


def downgrade() -> None:
    op.drop_table('periodic_kyc_reviews')
    op.drop_table('screening_matches')
    op.drop_table('screening_cases')
    op.drop_table('v_cip_sessions')
    op.drop_table('customer_consents')
    op.drop_table('customer_addresses')
    op.drop_table('entity_ownership_links')
    op.drop_table('beneficial_owners')
    op.drop_table('entity_authorised_persons')
    op.drop_table('legal_entities')
    op.drop_table('fraud_assessments')

    with op.batch_alter_table('applications') as batch_op:
        batch_op.drop_column('is_auto_approval_sample')
        batch_op.drop_column('first_approved_at')
        batch_op.drop_column('first_approver_id')
        batch_op.drop_column('is_pep_or_sanctioned')
        batch_op.drop_column('encrypted_email')
        batch_op.drop_column('encrypted_phone_number')
        batch_op.drop_column('submitted_at')
        batch_op.drop_column('submitter_id')
