from fastapi import APIRouter
from fastapi.responses import HTMLResponse

router = APIRouter(tags=["Developer Test Console"])

CONSOLE_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>FEONK KYC — Interactive Developer Testing Console</title>
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <style>
    :root {
      --bg: #0f172a;
      --card: #1e293b;
      --border: #334155;
      --primary: #38bdf8;
      --primary-hover: #0284c7;
      --text: #f8fafc;
      --text-muted: #94a3b8;
      --success: #22c55e;
      --danger: #ef4444;
      --warning: #f59e0b;
      --badge-bg: #334155;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; }
    body { background-color: var(--bg); color: var(--text); padding: 24px; }
    .container { max-width: 1200px; margin: 0 auto; }
    header { display: flex; justify-content: space-between; align-items: center; padding-bottom: 20px; border-bottom: 1px solid var(--border); margin-bottom: 24px; }
    .brand { display: flex; align-items: center; gap: 12px; }
    .logo-badge { background: #0284c7; color: #fff; padding: 6px 12px; border-radius: 6px; font-weight: 700; font-size: 14px; }
    .title { font-size: 20px; font-weight: 700; color: #fff; }
    .links a { color: var(--primary); text-decoration: none; margin-left: 16px; font-size: 14px; }
    .links a:hover { text-decoration: underline; }
    
    .actor-bar { background: var(--card); border: 1px solid var(--border); border-radius: 8px; padding: 14px 20px; display: flex; gap: 24px; align-items: center; margin-bottom: 24px; flex-wrap: wrap; }
    .actor-select { display: flex; align-items: center; gap: 8px; font-size: 14px; }
    select, input, textarea { background: #0f172a; border: 1px solid var(--border); color: #fff; padding: 8px 12px; border-radius: 6px; font-size: 14px; outline: none; }
    select:focus, input:focus, textarea:focus { border-color: var(--primary); }
    
    .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 24px; margin-bottom: 24px; }
    .card { background: var(--card); border: 1px solid var(--border); border-radius: 8px; padding: 20px; }
    .card-title { font-size: 16px; font-weight: 600; margin-bottom: 16px; color: var(--primary); display: flex; justify-content: space-between; align-items: center; }
    
    .form-group { margin-bottom: 14px; }
    label { display: block; font-size: 13px; color: var(--text-muted); margin-bottom: 6px; }
    input[type="text"], input[type="date"], select, textarea { width: 100%; }
    .checkbox-group { display: flex; align-items: center; gap: 8px; margin-top: 10px; }
    
    button { background: var(--primary); color: #0f172a; border: none; padding: 10px 16px; border-radius: 6px; font-weight: 600; cursor: pointer; transition: 0.15s; font-size: 13px; }
    button:hover { background: var(--primary-hover); color: #fff; }
    button.secondary { background: #334155; color: #f8fafc; }
    button.secondary:hover { background: #475569; }
    button.danger { background: var(--danger); color: #fff; }
    button.danger:hover { background: #dc2626; }
    .btn-group { display: flex; gap: 10px; margin-top: 14px; flex-wrap: wrap; }
    
    .status-badge { display: inline-block; padding: 4px 8px; border-radius: 4px; font-size: 12px; font-weight: 600; text-transform: uppercase; }
    .status-DRAFT { background: #475569; color: #fff; }
    .status-SUBMITTED { background: #0284c7; color: #fff; }
    .status-IN_REVIEW { background: #f59e0b; color: #0f172a; }
    .status-PENDING_SECOND_APPROVAL { background: #8b5cf6; color: #fff; }
    .status-REQUIRES_INFO { background: #ec4899; color: #fff; }
    .status-SENIOR_REVIEW { background: #6366f1; color: #fff; }
    .status-APPROVED { background: var(--success); color: #0f172a; }
    .status-REJECTED { background: var(--danger); color: #fff; }
    
    pre { background: #0b1120; border: 1px solid var(--border); border-radius: 6px; padding: 12px; font-size: 12px; color: #38bdf8; overflow-x: auto; max-height: 220px; font-family: monospace; }
    .alert { padding: 12px 16px; border-radius: 6px; font-size: 13px; margin-top: 14px; display: none; line-height: 1.4; }
    .alert-error { background: rgba(239, 68, 68, 0.2); border: 1px solid var(--danger); color: #fca5a5; }
    .alert-success { background: rgba(34, 197, 94, 0.2); border: 1px solid var(--success); color: #86efac; }
    .alert-warning { background: rgba(245, 158, 11, 0.2); border: 1px solid var(--warning); color: #fde68a; }
    
    .stat-row { display: flex; justify-content: space-between; padding: 8px 0; border-bottom: 1px solid var(--border); font-size: 13px; }
    .stat-label { color: var(--text-muted); }
    .stat-val { font-weight: 600; }
  </style>
</head>
<body>

<div class="container">
  <header>
    <div class="brand">
      <span class="logo-badge">FEONK KYC</span>
      <div class="title">Interactive Operational Testing Console</div>
    </div>
    <div class="links">
      <a href="/docs" target="_blank">Swagger UI (/docs)</a>
      <a href="/redoc" target="_blank">ReDoc API Spec</a>
      <a href="/health" target="_blank">Health Status</a>
    </div>
  </header>

  <div class="actor-bar">
    <div class="actor-select">
      <strong>Active Actor (Persona):</strong>
      <select id="activeActor" onchange="switchActor()">
        <option value="user-alice|API_CLIENT">Alice (Submitter / Customer)</option>
        <option value="reviewer-bob|REVIEWER">Bob (Compliance Reviewer 1)</option>
        <option value="reviewer-carol|REVIEWER">Carol (Senior Reviewer 2)</option>
      </select>
    </div>
    <div class="actor-select">
      <strong>Tenant ID:</strong>
      <input type="text" id="tenantId" value="tenant-demo-fintech" style="width: 180px;">
    </div>
    <div style="font-size: 13px; color: var(--text-muted);">
      Active Application ID: <strong id="currentAppIdText" style="color: var(--primary);">None</strong>
    </div>
  </div>

  <div class="grid">
    <!-- PANEL 1: Creation & Submission -->
    <div class="card">
      <div class="card-title">
        <span>1. Onboarding & Submission (Maker)</span>
        <span id="appStatusBadge" class="status-badge status-DRAFT" style="display:none;">DRAFT</span>
      </div>
      
      <div class="form-group">
        <label>Full Legal Name (Restricted-PII)</label>
        <input type="text" id="fullName" value="RAHUL KUMAR SHARMA">
      </div>
      <div class="form-group" style="display: grid; grid-template-columns: 1fr 1fr; gap: 10px;">
        <div>
          <label>Date of Birth</label>
          <input type="date" id="dob" value="1990-08-15">
        </div>
        <div>
          <label>Tax ID (PAN / SSN)</label>
          <input type="text" id="taxId" value="ABCDE1234F">
        </div>
      </div>
      <div class="checkbox-group">
        <input type="checkbox" id="pepFlag">
        <label for="pepFlag" style="margin:0; color:#fff;">Flag as Politically Exposed Person (PEP) or Sanctions Match</label>
      </div>

      <div class="btn-group">
        <button onclick="createApplication()">1. Create Application (AES-GCM)</button>
        <button class="secondary" onclick="simulateDocumentUpload()">2. Upload Document (S3)</button>
        <button class="secondary" onclick="submitApplication()">3. Submit Application</button>
      </div>

      <div id="createAlert" class="alert"></div>
    </div>

    <!-- PANEL 2: Risk & Verification -->
    <div class="card">
      <div class="card-title">
        <span>2. Risk & External Verification Engine</span>
      </div>
      
      <div class="stat-row">
        <span class="stat-label">Application Version:</span>
        <span id="statVersion" class="stat-val">1</span>
      </div>
      <div class="stat-row">
        <span class="stat-label">Submitter ID (Maker):</span>
        <span id="statSubmitter" class="stat-val">-</span>
      </div>
      <div class="stat-row">
        <span class="stat-label">System Risk Tier:</span>
        <span id="statRiskTier" class="stat-val">-</span>
      </div>
      <div class="stat-row">
        <span class="stat-label">Total Risk Score:</span>
        <span id="statRiskScore" class="stat-val">-</span>
      </div>

      <div class="btn-group">
        <button onclick="triggerVerification()">Run NSDL Verification (Sandbox)</button>
        <button class="secondary" onclick="assessRisk()">Run Explainable Risk Engine</button>
      </div>

      <div id="riskAlert" class="alert"></div>
      <div style="margin-top: 14px;">
        <label>Engine Evaluation JSON:</label>
        <pre id="riskJson">Waiting for verification...</pre>
      </div>
    </div>
  </div>

  <div class="grid">
    <!-- PANEL 3: Reviewer Operations & Governance -->
    <div class="card">
      <div class="card-title">
        <span>3. Compliance Review & Governance (Checker)</span>
      </div>

      <div class="form-group">
        <label>Review Action (5 Options)</label>
        <select id="reviewDecision">
          <option value="APPROVE">APPROVE (Finalize or trigger Four-Eyes)</option>
          <option value="REJECT">REJECT (Terminal state)</option>
          <option value="REQUEST_MORE_INFO">REQUEST_MORE_INFO (Ask applicant for proof)</option>
          <option value="ESCALATE">ESCALATE (Escalate to fraud queue)</option>
          <option value="SEND_TO_SENIOR">SEND_TO_SENIOR (Route to senior reviewer)</option>
        </select>
      </div>

      <div class="form-group">
        <label>Mandatory Written Reason (Min 10 characters)</label>
        <textarea id="decisionReason" rows="2" placeholder="e.g. Verified against government database and clean risk score.">Verified against government database and clean risk score.</textarea>
      </div>

      <div class="checkbox-group" style="margin-bottom: 12px;">
        <input type="checkbox" id="overrideToggle" onchange="toggleOverride()">
        <label for="overrideToggle" style="margin:0; color:#fff;">Override System Risk Tier (Discrepancy Logging)</label>
      </div>

      <div id="overrideBox" style="display:none; margin-bottom: 14px; background: rgba(245, 158, 11, 0.1); padding: 10px; border-radius: 6px;">
        <label>Reviewer Assigned Risk Tier:</label>
        <select id="revRiskTier">
          <option value="LOW">LOW</option>
          <option value="MEDIUM">MEDIUM</option>
          <option value="HIGH">HIGH</option>
        </select>
        <label style="margin-top: 8px;">Override Justification Reason:</label>
        <input type="text" id="overrideReason" placeholder="Justification for disagreeing with algorithm">
      </div>

      <div class="btn-group">
        <button class="secondary" onclick="claimLock()">Claim 15-min Reviewer Lock</button>
        <button onclick="submitDecision()">Submit Decision</button>
      </div>

      <div id="decisionAlert" class="alert"></div>
    </div>

    <!-- PANEL 4: Queue Health & PII Decryption -->
    <div class="card">
      <div class="card-title">
        <span>4. Queue Health & Audited PII View</span>
      </div>

      <div class="btn-group" style="margin-top:0; margin-bottom: 14px;">
        <button class="secondary" onclick="fetchQueueHealth()">Refresh SLA & Queue Health</button>
        <button onclick="decryptPii()">Audit Decrypted PII (HMAC Hash Chain)</button>
      </div>

      <div id="queueHealthJson">
        <div class="stat-row"><span class="stat-label">Pending Reviews:</span><span id="qhPending" class="stat-val">-</span></div>
        <div class="stat-row"><span class="stat-label">SLA Breaches (>24h):</span><span id="qhBreached" class="stat-val" style="color:var(--danger);">-</span></div>
        <div class="stat-row"><span class="stat-label">Oldest Case Wait:</span><span id="qhOldest" class="stat-val">-</span></div>
        <div class="stat-row"><span class="stat-label">Active Lock Leases:</span><span id="qhLocks" class="stat-val">-</span></div>
      </div>

      <div style="margin-top: 14px;">
        <label>Decrypted Identity & Audit Evidence:</label>
        <pre id="piiJson">Click 'Audit Decrypted PII' to view with cryptographic audit log entry...</pre>
      </div>
    </div>
  </div>
</div>

<script>
let currentAppId = null;
let currentVersion = 1;

function getHeaders() {
  const actorParts = document.getElementById('activeActor').value.split('|');
  const userId = actorParts[0];
  const role = actorParts[1];
  const tenantId = document.getElementById('tenantId').value;
  return {
    'Content-Type': 'application/json',
    'X-Tenant-ID': tenantId,
    'Authorization': 'Bearer test_token_' + userId
  };
}

function switchActor() {
  const actorParts = document.getElementById('activeActor').value.split('|');
  showAlert('createAlert', 'Switched active persona to: ' + actorParts[0] + ' (' + actorParts[1] + ')', 'warning');
}

function showAlert(id, msg, type) {
  const el = document.getElementById(id);
  el.className = 'alert alert-' + type;
  el.innerHTML = msg;
  el.style.display = 'block';
}

function updateBadge(status) {
  const badge = document.getElementById('appStatusBadge');
  badge.className = 'status-badge status-' + status;
  badge.innerText = status;
  badge.style.display = 'inline-block';
}

function toggleOverride() {
  const checked = document.getElementById('overrideToggle').checked;
  document.getElementById('overrideBox').style.display = checked ? 'block' : 'none';
}

async function createApplication() {
  const actorParts = document.getElementById('activeActor').value.split('|');
  const payload = {
    customer_type: 'INDIVIDUAL',
    full_name: document.getElementById('fullName').value,
    dob: document.getElementById('dob').value,
    tax_id: document.getElementById('taxId').value,
    is_pep_or_sanctioned: document.getElementById('pepFlag').checked
  };

  try {
    const res = await fetch('/api/v1/applications', {
      method: 'POST',
      headers: getHeaders(),
      body: JSON.stringify(payload)
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || JSON.stringify(data));
    
    currentAppId = data.id;
    currentVersion = data.version;
    document.getElementById('currentAppIdText').innerText = currentAppId;
    document.getElementById('statVersion').innerText = currentVersion;
    document.getElementById('statSubmitter').innerText = actorParts[0];
    updateBadge(data.status);
    showAlert('createAlert', 'Created Application ID: ' + currentAppId + ' (PII AES-GCM Encrypted)', 'success');
  } catch (err) {
    showAlert('createAlert', 'Error: ' + err.message, 'error');
  }
}

async function simulateDocumentUpload() {
  if (!currentAppId) return showAlert('createAlert', 'Please create an application first!', 'error');
  try {
    const presignRes = await fetch(`/api/v1/applications/${currentAppId}/documents/presigned-upload`, {
      method: 'POST',
      headers: getHeaders(),
      body: JSON.stringify({ filename: 'pan_card.jpg', document_type: 'PAN' })
    });
    const presignData = await presignRes.json();
    const docId = presignData.document_id;

    const confirmRes = await fetch(`/api/v1/applications/${currentAppId}/documents/${docId}/confirm`, {
      method: 'POST',
      headers: getHeaders(),
      body: JSON.stringify({
        file_sha256: 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
        file_size_bytes: 150000,
        mime_type: 'image/jpeg'
      })
    });
    const confirmData = await confirmRes.json();
    showAlert('createAlert', 'Document uploaded to S3 path: ' + confirmData.storage_path + ' (Clean scan, OCR queued)', 'success');
  } catch (err) {
    showAlert('createAlert', 'Upload Error: ' + err.message, 'error');
  }
}

async function submitApplication() {
  if (!currentAppId) return showAlert('createAlert', 'Please create an application first!', 'error');
  try {
    const res = await fetch(`/api/v1/applications/${currentAppId}/submit`, {
      method: 'POST',
      headers: getHeaders(),
      body: JSON.stringify({ version: currentVersion })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || JSON.stringify(data));
    currentVersion = data.version;
    document.getElementById('statVersion').innerText = currentVersion;
    updateBadge(data.status);
    showAlert('createAlert', 'Application Submitted successfully! Transitioned to: ' + data.status, 'success');
  } catch (err) {
    showAlert('createAlert', 'Submit Error: ' + err.message, 'error');
  }
}

async function triggerVerification() {
  if (!currentAppId) return showAlert('riskAlert', 'No active application!', 'error');
  try {
    const res = await fetch(`/api/v1/applications/${currentAppId}/verifications`, {
      method: 'POST',
      headers: getHeaders(),
      body: JSON.stringify({ document_type: 'PAN' })
    });
    const data = await res.json();
    document.getElementById('riskJson').innerText = JSON.stringify(data, null, 2);
    showAlert('riskAlert', 'NSDL Verification: ' + data.status + ' (Mode: ' + data.execution_mode + ')', 'success');
  } catch (err) {
    showAlert('riskAlert', 'Verification Error: ' + err.message, 'error');
  }
}

async function assessRisk() {
  if (!currentAppId) return showAlert('riskAlert', 'No active application!', 'error');
  try {
    const res = await fetch(`/api/v1/applications/${currentAppId}/risk-assessment`, {
      method: 'POST',
      headers: getHeaders()
    });
    const data = await res.json();
    document.getElementById('statRiskTier').innerText = data.risk_tier;
    document.getElementById('statRiskScore').innerText = data.total_risk_score + ' / 100';
    document.getElementById('riskJson').innerText = JSON.stringify(data, null, 2);
    showAlert('riskAlert', 'Risk Assessed: ' + data.risk_tier + ' (Score: ' + data.total_risk_score + ') Recommendation: ' + data.recommendation, 'success');
  } catch (err) {
    showAlert('riskAlert', 'Risk Assessment Error: ' + err.message, 'error');
  }
}

async function claimLock() {
  if (!currentAppId) return showAlert('decisionAlert', 'No active application!', 'error');
  try {
    const res = await fetch(`/api/v1/applications/${currentAppId}/lock`, {
      method: 'POST',
      headers: getHeaders()
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || JSON.stringify(data));
    showAlert('decisionAlert', 'Acquired exclusive 15-min lock for: ' + data.locked_by, 'success');
  } catch (err) {
    showAlert('decisionAlert', 'Lock Error: ' + err.message, 'error');
  }
}

async function submitDecision() {
  if (!currentAppId) return showAlert('decisionAlert', 'No active application!', 'error');
  const actorParts = document.getElementById('activeActor').value.split('|');
  const decision = document.getElementById('reviewDecision').value;
  const reason = document.getElementById('decisionReason').value;
  const isOverride = document.getElementById('overrideToggle').checked;

  const payload = {
    decision: decision,
    reason: reason,
    reviewer_id: actorParts[0],
    version: currentVersion
  };

  if (isOverride) {
    payload.reviewer_risk_tier = document.getElementById('revRiskTier').value;
    payload.override_reason = document.getElementById('overrideReason').value;
  }

  try {
    const res = await fetch(`/api/v1/applications/${currentAppId}/decisions`, {
      method: 'POST',
      headers: getHeaders(),
      body: JSON.stringify(payload)
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || JSON.stringify(data));

    currentVersion = data.version;
    document.getElementById('statVersion').innerText = currentVersion;
    updateBadge(data.new_status);

    if (data.awaiting_second_approval) {
      showAlert('decisionAlert', '⚠️ Four-Eyes Rule Triggered: Step 1 of Dual-Approval complete. Application is in PENDING_SECOND_APPROVAL. Switch to Carol to submit 2nd approval!', 'warning');
    } else {
      showAlert('decisionAlert', 'Decision submitted successfully! New status: ' + data.new_status, 'success');
    }
  } catch (err) {
    showAlert('decisionAlert', 'Decision Rejected: ' + err.message, 'error');
  }
}

async function fetchQueueHealth() {
  try {
    const res = await fetch('/api/v1/applications/queue/health', {
      headers: getHeaders()
    });
    const data = await res.json();
    document.getElementById('qhPending').innerText = data.total_pending_review;
    document.getElementById('qhBreached').innerText = data.sla_breached_count;
    document.getElementById('qhOldest').innerText = data.oldest_in_queue_age_seconds + 's';
    document.getElementById('qhLocks').innerText = data.active_locks_count + ' active (' + data.expired_locks_released + ' expired released)';
  } catch (err) {
    console.error(err);
  }
}

async function decryptPii() {
  if (!currentAppId) return;
  try {
    const res = await fetch(`/api/v1/applications/${currentAppId}/pii?purpose=REGULATORY_COMPLIANCE_AUDIT`, {
      headers: getHeaders()
    });
    const data = await res.json();
    document.getElementById('piiJson').innerText = JSON.stringify(data, null, 2);
  } catch (err) {
    document.getElementById('piiJson').innerText = 'Error: ' + err.message;
  }
}
</script>

</body>
</html>
"""

@router.get("/console", response_class=HTMLResponse)
async def get_test_console():
    """
    Renders the interactive Developer Testing Console for visually testing
    the full KYC lifecycle, Four-Eyes dual control, Separation of Duties,
    and SLA queue health.
    """
    return HTMLResponse(content=CONSOLE_HTML)
