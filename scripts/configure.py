"""Initialize a mode-0600 deployment file; never print keys or overwrite a setup."""

from pathlib import Path
import base64, os, secrets

root = Path(__file__).resolve().parents[1]
text = (root / ".env.example").read_text()
for name, value in {
    "POSTGRES_PASSWORD": secrets.token_urlsafe(36),
    "APP_DB_PASSWORD": secrets.token_urlsafe(36),
    "ADMIN_ENCRYPTION_KEY": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
}.items():
    text = text.replace("\n" + name + "=\n", "\n" + name + "=" + value + "\n")
try:
    with os.fdopen(
        os.open(root / ".env", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w"
    ) as f:
        f.write(text)
except FileExistsError:
    raise SystemExit("Not overwriting the existing .env.")
print(
    "Created private .env. Set the public HTTPS origin and desired providers before deployment."
)
