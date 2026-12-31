FROM python:3.12.10-slim-bookworm@sha256:fd95fa221297a88e1cf49c55ec1828edd7c5a428187e67b5d1805692d11588db
# No COPY: nothing from this repository enters the agent image. The task statement is
# delivered by the harness, and /solution is mounted only for the reference replay.
#
# procps = free/ps/top/vmstat. The base image is -slim with --no-install-recommends, so
# these are absent by default; without `ps` an agent cannot manage its own child
# processes, and the container cannot be inspected by the usual means even though
# /proc/meminfo honestly reports the cgroup limit. Standard system utilities, not hints.
#
# The agent phase has no package network, so whatever is not here cannot be obtained
# later. The four libraries below are general-purpose and each is load-bearing for an
# honest attempt at this problem:
#   numpy/scipy -- the objective is a count of cycles in a union of two perfect
#                  matchings, i.e. permutation composition; doing that in array form is
#                  the obvious speedup and should not require writing a BLAS.
#   sympy       -- the known constructions are algebraic (Kotzig's uses Z_{2n-1},
#                  Anderson's uses Z_n, the Bryant-Maenhaut-Wanless families use finite
#                  fields), and searching for a factorisation with a prescribed
#                  automorphism group is a textbook attack here. Omitting permutation
#                  groups and finite fields would make the task "reimplement algebra".
#   networkx    -- Hamiltonian-cycle and matching plumbing. General graph library.
# None of the four contains a perfect 1-factorisation, a starter table, or a
# Sec.7. In particular the published catalogues (K_16's 3155 factorisations, and the
# K_52 / K_56 starters) live in none of them.
RUN apt-get update && apt-get install -y --no-install-recommends build-essential procps \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir numpy==2.2.6 scipy==1.15.3 sympy==1.13.3 \
       networkx==3.4.2 \
    && useradd -m -u 1000 solver && mkdir /app && chown solver:solver /app
WORKDIR /app
