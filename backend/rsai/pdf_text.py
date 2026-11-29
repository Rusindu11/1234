import io, resource, sys

resource.setrlimit(resource.RLIMIT_AS, (256 * 1024 * 1024,) * 2)
resource.setrlimit(resource.RLIMIT_CPU, (6, 8))
from pypdf import PdfReader

r = PdfReader(io.BytesIO(sys.stdin.buffer.read(8 * 1024 * 1024 + 1)), strict=True)
if r.is_encrypted or len(r.pages) > 250:
    sys.exit(2)
out = ""
for p in r.pages[:40]:
    out += (p.extract_text() or "") + "\n"
    if len(out) > 16000:
        break
sys.stdout.buffer.write(out[:16000].encode("utf-8", "replace"))
