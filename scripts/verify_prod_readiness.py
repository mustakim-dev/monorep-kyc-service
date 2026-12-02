"""
FEONK Production Readiness Verification Script.
Validates an environment file without printing sensitive secret values.
"""
import argparse
from pathlib import Path
from typing import Dict


def _parse_env(path: Path) -> Dict[str, str]:
    env: Dict[str, str] = {}
    if not path.exists():
        return env
    for line in path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        env[k.strip()] = v.strip()
    return env


def verify_env(env_path: Path, secrets_path: Path) -> int:
    env = _parse_env(env_path)
    sec = _parse_env(secrets_path)
    merged = {**env, **sec}

    checks = []
    # 1. Self-generated crypto keys
    for key, min_len in (("JWT_SECRET", 32), ("PII_MASTER_KEY", 32), ("AUDIT_HMAC_KEY", 32)):
        val = merged.get(key, "")
        ok = bool(val) and len(val) >= min_len and not val.startswith("<") and "dev_secret" not in val and "1234" not in val
        checks.append((f"Self-Generated Key: {key}", ok, "configured" if ok else "missing or placeholder/dev default"))

    # 2. Infra variables
    for key in ("POSTGRES_URL", "REDIS_URL", "KAFKA_BOOTSTRAP_SERVERS", "MINIO_BUCKET"):
        val = merged.get(key, "")
        ok = bool(val) and "<" not in val and "localhost" not in val
        checks.append((f"Infra Config: {key}", ok, "configured" if ok else "missing/placeholder/localhost"))

    # 3. External vendor variables
    for key in ("CASHFREE_APP_ID", "CASHFREE_SECRET_KEY", "DIGILOCKER_CLIENT_ID", "DIGILOCKER_CLIENT_SECRET", "AML_PROVIDER_API_KEY", "FACE_MATCH_API_KEY"):
        val = merged.get(key, "")
        ok = bool(val) and "<" not in val
        checks.append((f"External Vendor: {key}", ok, "configured" if ok else "pending vendor onboarding"))

    # 4. ML artifact presence
    artifacts_dir = Path("ml/artifacts")
    model_ok = artifacts_dir.exists() and (any(artifacts_dir.rglob("*.joblib")) or any(artifacts_dir.rglob("*.pkl")))
    checks.append(("ML Fraud Model Artifact", model_ok, "present" if model_ok else "missing"))

    passed = sum(1 for _, ok, _ in checks if ok)
    for label, ok, msg in checks:
        print(f"[{'PASS' if ok else 'PENDING'}] {label:<40} -> {msg}")
    print(f"\nSummary: {passed}/{len(checks)} checks satisfied.")
    return 0 if passed == len(checks) else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--env", default=".env.production")
    parser.add_argument("--secrets", default=".env.production")
    args = parser.parse_args()
    raise SystemExit(verify_env(Path(args.env), Path(args.secrets)))
