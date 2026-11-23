/**
 * FEONK KYC — End-to-End Integration Flow Example
 * Demonstrates a complete KYC onboarding lifecycle using the Frontend Integration Kit.
 */

import { FeonkKycClient } from '../src/client';

async function runFullKycLifecycle() {
  console.log('=== Starting FEONK KYC Lifecycle Integration Example ===\n');

  // Initialize client with Tenant Context
  const client = new FeonkKycClient({
    baseUrl: 'http://localhost:8000',
    tenantId: 'tenant-enterprise-fintech',
    apiKey: 'feonk_sandbox_tenant-enterprise-fintech_sec123'
  });

  // 1. Health & Capability Check
  console.log('1. Checking backend status and capabilities...');
  const health = await client.getHealth();
  console.log(`   Service: ${health.service} (${health.version}) [Profile: ${health.profile}]`);
  console.log(`   Capabilities: Outbox=${health.capabilities.lite_mode_reliable_outbox}, AES-GCM=${health.capabilities.field_encryption_active}`);

  // 2. Create KYC Application
  console.log('\n2. Creating new KYC Application for Rahul Sharma...');
  const application = await client.createApplication({
    customer_type: 'INDIVIDUAL',
    full_name: 'RAHUL KUMAR SHARMA',
    dob: '1990-08-15',
    tax_id: 'ABCDE1234F',
    policy_version: 'v1.0'
  }, 'idempotency-req-app-001');
  console.log(`   Application Created: ID=${application.id}, Status=${application.status}, Version=${application.version}`);

  // 3. Request Presigned Upload URL for PAN Card
  console.log('\n3. Requesting tenant-isolated Presigned Upload URL for PAN Card...');
  const uploadPresigned = await client.requestPresignedUpload(application.id, {
    filename: 'pan_card.jpg',
    document_type: 'PAN'
  });
  console.log(`   Upload URL Generated: ${uploadPresigned.upload_url.substring(0, 60)}...`);
  console.log(`   Object Storage Path: ${uploadPresigned.storage_path}`);

  // 4. Confirm Upload with Cryptographic Hash & Virus Scan
  console.log('\n4. Confirming document upload with SHA-256 hash...');
  const doc = await client.confirmDocumentUpload(application.id, uploadPresigned.document_id, {
    file_sha256: 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
    file_size_bytes: 250000,
    mime_type: 'image/jpeg'
  });
  console.log(`   Document Status: ${doc.ocr_status} (Queued in Transactional Outbox)`);

  // 5. Submit Application (DRAFT -> SUBMITTED)
  console.log('\n5. Submitting Application for Verification...');
  const submittedApp = await client.submitApplication(application.id, application.version);
  console.log(`   Application Status Transitioned: ${submittedApp.status}, Version=${submittedApp.version}`);

  // 6. Trigger External Authority Verification
  console.log('\n6. Triggering External PAN Authority Verification (NSDL Sandbox)...');
  const verif = await client.triggerVerification(application.id, 'PAN');
  console.log(`   Provider: ${verif.provider_id} [Mode: ${verif.execution_mode}] -> Status: ${verif.status}`);
  console.log(`   Tx Ref: ${verif.provider_transaction_ref}`);

  // 7. Assess Risk Profile
  console.log('\n7. Running Explainable Risk Engine...');
  const risk = await client.assessRisk(application.id);
  console.log(`   Total Risk Score: ${risk.total_risk_score}/100 [Tier: ${risk.risk_tier}]`);
  console.log(`   Recommendation: ${risk.recommendation}`);

  // 8. Submit Final Decision (APPROVED)
  console.log('\n8. Reviewer submitting final approval decision...');
  const decision = await client.submitDecision(application.id, {
    decision: 'APPROVED',
    reason: 'Document and NSDL registry matched cleanly with zero risk flags.',
    reviewer_id: 'compliance-officer-99',
    version: submittedApp.version
  }, 'idempotency-decision-001');
  console.log(`   Decision Finalized: ${decision.decision}, New Status: ${decision.new_status}, Version: ${decision.version}`);

  console.log('\n=== KYC Lifecycle Completed Successfully with Complete Provenance ===');
}

export { runFullKycLifecycle };
