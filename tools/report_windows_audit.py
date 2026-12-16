"""Deduplicate explicit Windows audit cases while retaining historical failures."""
import json
from pathlib import Path


def main():
    root = Path(__file__).resolve().parents[1]/'artifacts/windows-update'
    latest = {}
    batches = []
    collection_errors = []
    successful_collections = {}
    for path in sorted(root.glob('*/results.json')):
        plan = path.with_name('plan.json')
        hashes = path.with_name('source-hashes.json')
        if not (plan.exists() and hashes.exists()):
            continue
        records = json.loads(path.read_text(encoding='utf-8'))
        planned = json.loads(plan.read_text(encoding='utf-8'))
        rank = hashes.stat().st_mtime
        batches.append({'name':path.parent.name,'completed_modules':len(records),'planned_modules':len(planned),
            'nonzero_modules':[{'module':r['module'],'exit':r['exit']} for r in records if r['exit']],
            'remaining_modules':[p for p in planned if p not in {r['module'] for r in records}]})
        for result in records:
            module = result['module'].split('::')[0]
            if result['exit'] == 0:
                successful_collections[module] = max(rank, successful_collections.get(module, 0))
            for case in result['cases']:
                if case['id'].startswith('::'):
                    collection_errors.append(dict(case, module=module,
                        batch=path.parent.name, source_snapshot_time=rank))
                    continue
                previous = latest.get(case['id'])
                if previous is None or rank > previous['source_snapshot_time']:
                    latest[case['id']] = dict(case,batch=path.parent.name,source_snapshot_time=rank)
    counts = {key:sum(c['status']==key for c in latest.values()) for key in ('passed','failure','error','skipped')}
    for error in collection_errors:
        error['resolved_by_later_successful_collection'] = successful_collections.get(error['module'], 0) > error['source_snapshot_time']
    payload = {'unique_latest_snapshot_cases':counts,'batches':batches,'latest_cases':list(latest.values()),
               'historical_collection_errors':collection_errors}
    (root/'audit-rollup.json').write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(counts))
    for case in latest.values():
        if case['status'] in ('failure','error'):
            print(case['batch'],case['id'],case['detail'].splitlines()[-1][:250])
    for batch in batches:
        if batch['remaining_modules']: print('INCOMPLETE',batch['name'],len(batch['remaining_modules']))


if __name__ == '__main__': main()
