"""Independently check portable paired tables against the compact native case evidence."""
import argparse
from collections import Counter
import csv
import gzip
import hashlib
import json
from pathlib import Path
from report import control_directory


def rows(path):
    opener = gzip.open if path.suffix == '.gz' else open
    with opener(path, 'rt', encoding='utf-8', newline='') as source:
        return list(csv.DictReader(source))


def index(records, *keys):
    indexed = {tuple(r[k] for k in keys): r for r in records}
    assert len(records) == len(indexed)
    return indexed


def verify(checkpoint, control, tables, final=False):
    progress = json.loads((checkpoint/'progress.json').read_bytes())
    frozen = json.loads((checkpoint/'frozen.json').read_bytes())
    root = Path(__file__).resolve().parents[5]
    for source, expected in frozen['sources'].items():
        assert hashlib.sha256((root/source).read_bytes()).hexdigest() == expected, source
    pairs = index(rows(tables/'same_tape_pairs.csv'), 'flow', 'seed')
    common = index(rows(tables/'same_six.csv'), 'flow', 'seed', 'kind')
    entries = index(rows(tables/'paired_entry.csv'), 'flow', 'seed')
    logged = rows(tables/'all_receptions.csv.gz')
    pooled = Counter()
    if final:
        assert progress['status'] in ('complete', 'deadline')
        assert set(pairs) == {(str(c['flow']), str(c['seed'])) for c in progress['completed']}
        assert not any((checkpoint/'work').glob('*'))
    for (flow, seed), pair in pairs.items():
        key = f'f{flow}_s{seed}_geometry'
        base = control/'cases'/key
        cand = checkpoint/'cases'/(key+'_gap')
        a, b = [json.loads((p/'case.json').read_bytes()) for p in (base, cand)]
        va, vb = [index(rows(p/'vehicles.csv.gz'), 'id') for p in (base, cand)]
        assert a['hash'] == pair['hash'] == b['hash']
        assert va.keys() == vb.keys() and len(va) == a['requested'] == b['requested']
        for driver, baseline in va.items():
            for field in ('scheduled_s','requested_lane','request_index'):
                assert baseline[field] == vb[driver][field]
        ent = entries[flow, seed]
        paired = [k for k in va if va[k]['entered_s'] and vb[k]['entered_s']]
        assert len(paired) == int(ent['both_entered'])
        for field, table_field in [('entered_s','time_diff'),('actual_lane','lane_diff'),('actual_x','x_diff'),('actual_speed','speed_diff')]:
            assert sum(abs(float(va[k][field])-float(vb[k][field])) > 1e-6 for k in paired) == int(ent[table_field])
        for pfx, status, cars in [('geometry',a,va),('gap',b,vb)]:
            for field in ('entered','arrived','collision','teleports','left_in_road','not_entered'):
                assert status[field] == int(pair[pfx+'_'+field])
            physical = sum(sum(int(r[stage+'_crossings']) for stage in ('up','neck','out','after')) for r in cars.values())
            assert physical == status['all_crossings'] == int(pair[pfx+'_all_crossings'])
            for stage in ('neck','out'):
                assert sum(int(r[stage+'_crossings'])>=2 for r in cars.values()) == int(pair[pfx+'_'+stage+'_repeat_vehicles'])
        ca, cb = [rows(p/'cohorts.csv.gz') for p in (base, cand)]
        for kind in ('request','natural_upstream'):
            x, y = [{frozenset(r['ids'].split()): r['neck_stable'] == r['out_stable'] == '1' for r in group
                     if r['kind'] == kind and r['up_stable'] == '1'} for group in (ca, cb)]
            match = common[flow, seed, kind]
            same = x.keys() & y.keys()
            assert [len(x),len(y),len(same)] == [int(match[k]) for k in ('base_formed','candidate_formed','same_six_formed_both')]
            for flags, label in [((True,True),'retained_by_both'),((True,False),'retained_only_base'),
                                 ((False,True),'retained_only_candidate'),((False,False),'retained_by_neither')]:
                assert sum((x[k],y[k])==flags for k in same) == int(match[label])
        starts = rows(cand/'receptions.csv.gz')
        exported = [{k:v for k,v in e.items() if k not in ('seed','flow')} for e in logged if (e['flow'],e['seed']) == (flow,seed)]
        assert starts == exported
        counts = json.loads((cand/'trigger_counts.json').read_bytes())
        assert len(starts) == counts['calls'].get('gap_start', 0) == int(pair['starts'])
        assert Counter(e['outcome'] for e in starts) == counts['outcomes']
        for e in starts:
            assert e['r'] and (e['r'],) in vb and (not e['e'] or (e['e'],) in vb)
            assert 0 <= float(e['initial_dx']) <= 25 and .01 <= float(e['brake']) <= 1.5+1e-9
            cap = float(e['first_cap']) < min(float(e['prior_speed']),float(e['safety_speed'])) - 1e-9
            assert cap == (e['lowers_first_command'] == 'True')
            if e['strict'] == 'True':
                assert e['outcome'] == 'strict' and 0 < float(e['center'])-float(e['t']) <= 6.000001
                assert float(e['t']) <= float(e['motion']) < float(e['center'])
                assert e['all_clear'] == e['r_occupies'] == e['direct_throughout'] == e['ahead_at_center'] == 'True'
                assert float(e['min_rear']) >= 8.-1e-6 and (not e['min_other'] or float(e['min_other']) >= 8.-1e-6)
            pooled[e['outcome']] += 1
    print('Verified', len(pairs), 'matched demand tapes,', sum(pooled.values()), 'onsets, and', pooled['strict'], 'strict events.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ('checkpoint','control','tables'):
        parser.add_argument(arg, type=Path)
    parser.add_argument('--final', action='store_true')
    args = parser.parse_args()
    with control_directory(args.control) as controls:
        verify(args.checkpoint, controls, args.tables, args.final)
