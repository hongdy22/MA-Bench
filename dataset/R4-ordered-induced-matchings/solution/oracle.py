"""Submit only the preserved, measured author witness; not a frontier claim."""
import json
from pathlib import Path
import sys
value = json.loads(Path(__file__).with_name('reference.json').read_text())
target = Path(sys.argv[1] if len(sys.argv)>1 else '/app/submission.json')
target.write_text(json.dumps(value) + '\n')
