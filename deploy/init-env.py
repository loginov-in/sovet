"""Generate initial Coolify settings locally; never overwrite existing secrets."""
import base64
import os
import re
import secrets
import sys
from pathlib import Path

def main():
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python3 deploy/init-env.py sovet.example.org")
    domain = sys.argv[1].lower().rstrip(".")
    if len(domain) > 253 or not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", domain):
        raise SystemExit("Enter a valid DNS hostname without https:// or port.")
    path = Path(".env.production")
    password = secrets.token_hex(24)
    values = {
        "POSTGRES_PASSWORD": password,
        "SECRET_KEY": secrets.token_hex(32),
        "DATABASE_URL": f"postgresql+psycopg://sovet:{password}@db:5432/sovet",
        "TRUSTED_HOSTS": domain,
        "PASSKEY_ORIGIN": f"https://{domain}",
        "PASSKEY_RP_ID": domain,
        "MFA_ENCRYPTION_KEY": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii"),
    }
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise SystemExit("Existing .env.production preserved. Reuse its settings; do not rotate secrets.")
    with os.fdopen(fd, "w") as stream:
        stream.write("".join(f"{key}={value}\n" for key, value in values.items()))
    print("Created .env.production (0600). Import into Coolify Environment Variables privately.")
    print("Do not commit, share or regenerate these values on redeploy.")

if __name__ == "__main__":
    main()
