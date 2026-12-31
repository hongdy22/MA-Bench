# R3 Source and License Notice

The elliptic-curve task pool and calibration datasets in `environment/pool.json`,
`tests/source_pool.json`, `environment/calibration.json`, and
`tests/calibration_input.json` derive from public queries of the LMFDB
`ec_nfcurves` and `nf_fields` tables (queried October 2026).

## License & Attribution

The LMFDB database is licensed under the
[Creative Commons Attribution-ShareAlike 4.0 International License (CC BY-SA 4.0)](https://creativecommons.org/licenses/by-sa/4.0/)
(see the [LMFDB license page](https://www.lmfdb.org/license) and
[citation page](https://www.lmfdb.org/citation)).

Attribution: **The LMFDB Collaboration, *The L-functions and modular forms database*, <https://www.lmfdb.org>.**

Accordingly, the database-derived curve coefficients and metadata in
`environment/pool.json`, `tests/source_pool.json`, `environment/calibration.json`,
and `tests/calibration_input.json` are made available under **CC BY-SA 4.0**.

## Transformations

Transformations applied to construct the benchmark task include filtering out
base changes, grouping at the isogeny-class level, deterministic representative
selection, extracting explicit defining-polynomial and curve inputs, and
supplying independent exact verification code.

Only mathematical defining-polynomial conventions are referenced from
`JohnCremona/ecnf-data` (commit `10b28418e80392032b106ea00e6c5aa109d28e7b`); no
source files or code from that repository are redistributed.
