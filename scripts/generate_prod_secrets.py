"""
Generate cryptographically strong self-managed secrets for FEONK production.
Writes output to .env.production.secrets (gitignored, chmod 0600) without
committing secrets to Git or printing raw values to logs.
"""
import argparse
import os
import secrets
from pathlib import Path


def generate_secrets(out_path: Path) -> None:
    pii_key_v1 = secrets.token_hex(16)  # 32 ASCII chars (256-bit hex) for FieldEncryptor
    generated = {
        "JWT_SECRET": secrets.token_hex(64),
        "PII_MASTER_KEY": pii_key_v1,
        "PII_ACTIVE_KEY_VERSION": "v1",
        "PII_KEY_RING": f"v1:{pii_key_v1}",
        "AUDIT_HMAC_KEY": secrets.token_hex(64),
        "POSTGRES_PASSWORD": secrets.token_hex(32),
        "REDIS_PASSWORD": secrets.token_hex(32),
        "GRAFANA_ADMIN_PASSWORD": secrets.token_urlsafe(24),
        "KAFKA_UI_PASSWORD": secrets.token_urlsafe(24),
    }

    lines = [
        "# Auto-generated FEONK production secrets (DO NOT COMMIT TO GIT)",
        *[f"{k}={v}" for k, v in generated.items()],
        "",
    ]
    out_path.write_text("\n".join(lines), encoding="utf-8")
    os.chmod(out_path, 0o600)
    print(f"Generated {len(generated)} cryptographic secrets -> {out_path} (mode 0600, gitignored)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=".env.production.secrets")
    args = parser.parse_args()
    generate_secrets(Path(args.out))
