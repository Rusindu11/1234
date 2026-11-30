"""Initialize a mode-0600 deployment file; never print keys or overwrite a setup."""

import argparse
import base64
import os
import secrets
from pathlib import Path

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument(
    "--output", type=Path, default=root / ".env", help="private config file to create"
)
output = parser.parse_args().output
text = (root / ".env.example").read_text()
for name, value in {
    "POSTGRES_PASSWORD": secrets.token_urlsafe(36),
    "APP_DB_PASSWORD": secrets.token_urlsafe(36),
    "ADMIN_ENCRYPTION_KEY": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
}.items():
    text = text.replace("\n" + name + "=\n", "\n" + name + "=" + value + "\n")
try:
    with os.fdopen(
        os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w"
    ) as f:
        f.write(text)
except FileExistsError:
    raise SystemExit(f"Not overwriting {output}.")
print(f"Created private configuration: {output}")
