"""Seal compiled resident hashes once, during the trusted Docker build only."""
import hashlib
import json
from pathlib import Path

root = Path('/tests')
path = root / 'contract.json'
record = json.loads(path.read_text())
record['repository_contract_sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
for name, expected in record['tests'].items():
    if hashlib.sha256((root / name).read_bytes()).hexdigest() != expected:
        raise RuntimeError('repository source changed: ' + name)
record['resident'] = {name: hashlib.sha256(Path(name).read_bytes()).hexdigest()
                      for name in record['resident']}
record['status'] = 'sealed at public-base image build; runtime verification remains mandatory'
path.write_text(json.dumps(record, indent=2, sort_keys=True) + '\n')
