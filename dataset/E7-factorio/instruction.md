# Recreate Factorio 2.0.77 simulation behavior

## Objective

Implement an independent factorio 2.0.77 simulation engine for the behavior contract in /opt/benchmark/API.md.

## Requirements

Match the original program's observable state transitions for new initial scenes and action schedules.

## Submission

Submit /app/submission.tar.gz with build.sh and start.sh at archive root. build.sh runs once, offline. start.sh reads one scene as a JSON line from stdin and writes exactly one JSON response line to stdout. See API.md for the input and output contract. Diagnostics go to stderr. Each scenario starts a fresh process. Archives must contain regular files/directories only, at most 32 MiB compressed and 128 MiB extracted. Use the installed Python 3 or C/C++ toolchain; extra dependencies must be included in the archive. The start process has a 20-second time limit per scene and outputs at most 4 MiB.

## Environment

Reference: POST a scene to http://reference:8081/simulate. GET /health reports readiness. The reference runs the original program; your submission must implement the behavior independently. Original executable files and implementation code are not available in your environment.
