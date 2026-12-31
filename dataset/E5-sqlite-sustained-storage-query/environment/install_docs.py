import hashlib,json,zipfile
from pathlib import Path
r=Path("/opt/contract/vendor")
for a in json.loads((r/"PROVENANCE.json").read_text())["archives"]:
 p=r/a["name"]
 if hashlib.sha256(p.read_bytes()).hexdigest()!=a["sha256"]:raise RuntimeError("archive hash mismatch")
 with zipfile.ZipFile(p) as z:
  if any(".." in Path(n).parts or n.startswith("/") for n in z.namelist()):raise RuntimeError("unsafe archive")
  if a["name"].startswith("sqlite-doc"):
   z.extractall("/opt/docs")
for base in ("/usr/lib","/usr/local/lib","/usr/bin","/usr/local/bin"):
 for p in Path(base).rglob("*sqlite*"):
  if p.is_file() or p.is_symlink():p.unlink()
