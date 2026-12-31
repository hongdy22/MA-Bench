"""Preserve real guest result words, with one independent outcome per program."""
import re
def reference_valid(kind,row):
 pattern=r'W [0-9a-f]{16}\nRC 0000000000000001\n' if kind=='scalar' else r'[0-9a-f]{16} [0-9a-f]{16} \nRC 0000000000000001\n'
 return row.get('complete',False) and bool(re.fullmatch(pattern,row.get('stdout','')))
def agrees(kind,reference,candidate):
 if not reference_valid(kind,reference):raise ValueError('official execution result invalid')
 return candidate.get('complete',False) and candidate.get('stdout')==reference['stdout']
