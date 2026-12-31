#!/bin/bash
# Oracle for E4: installs a small honest Modelica front end + simulator as /app/submission.
#
# Minimal Modelica front end + simulator (~2,750 lines of Python) for end-to-end oracle
# verification (parser, instantiation, flattening, LSODA evaluator, basic when-events).
# Uses only resources available to the agent container.
set -euo pipefail
mkdir -p /app/submission
cp /solution/submission/simulate /solution/submission/moparse.py /solution/submission/moinst.py \
   /solution/submission/moflat.py /solution/submission/mosim.py /app/submission/
chmod 755 /app/submission/simulate
# smoke test: one model through the format checker
python3 /opt/e4/check_result.py Modelica.Electrical.Analog.Examples.ChuaCircuit
