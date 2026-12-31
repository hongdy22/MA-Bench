"""Private frozen complete population; no adaptive selection or old-score reuse."""
DUTIES=['ledger','catalog','replica','backup','extension','recovery']
ARCHES=['x86_64','aarch64']
SIZES={'ledger':65536,'catalog':49152,'replica':32768,'backup':16384,'extension':16384,'recovery':8192}
SEEDS={'ledger':4391,'catalog':7817,'replica':3167,'backup':9311,'extension':2689,'recovery':6151}
MILESTONES={
 'ledger':['enroll','indexed_service','concurrent_postings','online_schema','crash_continue','cross_target'],
 'catalog':['ingest','selective_queries','online_evolution','rbu_deployment','resumable_compaction','operational_export'],
 'replica':['enroll','replica_snapshot','outgoing_changes','incoming_conflicts','invert_replay','resume_sync'],
 'backup':['ingest','live_copy','retention','abandon_copy','restore_and_expand','recover_service'],
 'extension':['ingest','callbacks_and_vtab','search_indexes','transactional_search','snapshot_search','evolve_query'],
 'recovery':['foreign_file','journal_recovery','wal_exchange','reconstruct_index','archive_restore','diff_deploy']}
FORMULA={'correctness_points':50,'performance_points':50,'duty_weight':'equal 1/6','architecture_weight':'equal 1/2 within each duty','milestone_weight':'equal 1/6 within duty/architecture','performance':'correct * min(1, median official_seconds / (0.8 * median candidate_seconds))','noise_full_credit_ratio':0.8,'rounds':3,'timing':'scoring v2 (2026-10-28): every case runs in 3 paired rounds; a milestone is correct only if it matches its paired official run in every round, and each side is timed by the median of its 3 rounds','incorrect_performance':0,'failed_dependency':'later stages of same lifecycle receive zero, other duties still run','official_failure':'no reward; invalid measurement'}
def cases():return [{'id':d+'-'+a,'duty':d,'arch':a,'rows':SIZES[d],'seed':SEEDS[d],'milestones':MILESTONES[d]} for d in DUTIES for a in ARCHES]
