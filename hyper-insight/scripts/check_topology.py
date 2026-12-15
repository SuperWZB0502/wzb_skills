"""Offline topology regression checks; optionally verify fresh, unannotated reports."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys
import tempfile

from training_log import resolve_training, SUMMARY_KEYS

sys.path.insert(0, str(Path(__file__).parent / 'features/parallel/script'))
from mindspeed_domains import construction_schedule
from parallel_domains import resolve_topology, corroborated_pipeline
from run_analysis import check_consistency


def exercise(root, dimensions):
    world = dimensions['PP'] * dimensions['TP'] * dimensions['DP'] * dimensions['CP']
    summary = dict(dimensions, profiling_ranks=world, GBS=8 * dimensions['DP'], MBS=2)
    lines = [f'  {field} .... {summary[key]}' for key, field in SUMMARY_KEYS.items()]
    lines.append('  use_tp_pp_dp_mapping .... False')
    log = root / 'worker_0.log'
    log.write_text('\n'.join(lines))
    rows = [{'rank':rank, 'metadata':{'parallel_group_info':{}}} for rank in range(world)]
    schedule, _ = construction_schedule(dict(dimensions, post_groups_possible=True))
    for alias, entry in schedule.items():
        for rank in entry['members']:
            rows[rank]['metadata']['parallel_group_info']['comm-'+alias] = {
                'group_name':alias, 'global_ranks':entry['members']}
    for row in rows:
        row['metadata']['parallel_group_info']['world'] = {
            'group_name':'hccl_world_group', 'global_ranks':list(range(world))}
    training = resolve_training(rows, root)
    assert training['summary'] == dict(summary, MBN=4)
    _, topology = resolve_topology(root / 'profiling', rows, training, root)
    assert topology['initialization']['status'] == 'verified'
    assert topology['roles']['world'] == 'GLOBAL'
    assert sum(role == 'TP' for role in topology['roles'].values()) == world // dimensions['TP']
    assert sum(role == 'PP' for role in topology['roles'].values()) == world // dimensions['PP']
    assert all('distributed_args' not in row['metadata'] for row in rows)
    if dimensions['PP'] > 1:
        members = list(range(0, world, world // dimensions['PP']))
        assert corroborated_pipeline(members, summary, ['hcom_batchSendRecv__0'])
        assert not corroborated_pipeline(members[::-1], summary, ['hcom_batchSendRecv__0'])
        assert not corroborated_pipeline(members, summary, ['hcom_allreduce__0'])
        target = next(alias for alias, group in schedule.items() if group['family'] == 'pp')
        detail = rows[schedule[target]['members'][0]]['metadata']['parallel_group_info']['comm-'+target]
        detail['global_ranks'] = detail['global_ranks'][::-1]
        altered = resolve_topology(root / 'profiling', rows, training, root)[1]
        assert altered['initialization']['status'] == 'unavailable'
        assert altered['roles']['comm-'+target] == 'unresolved'
        detail['global_ranks'] = detail['global_ranks'][::-1]
    partial = resolve_training(rows[:1], root)
    assert partial['summary']['profiling_ranks'] == world
    rows[0]['metadata']['parallel_group_info']['world']['global_ranks'] = [0]
    assert resolve_topology(root / 'profiling', rows[:1], partial, root)[1]['roles']['world'] == 'unresolved'
    rows[0]['metadata']['distributed_args'] = {'world_size': world + 1}
    conflict = resolve_training(rows, root)
    assert conflict['summary']['profiling_ranks'] is None
    assert resolve_topology(root / 'profiling', rows, conflict, root)[1]['initialization']['status'] == 'unavailable'
    rows[0]['metadata'].pop('distributed_args')
    log.write_text('\n'.join(lines + ['  rampup_batch_size .... [8, 16, 64]']))
    assert resolve_training(rows, root)['summary']['MBN'] is None
    log.write_text('')
    unknown = resolve_training(rows, root)
    assert not any(unknown['summary'].values())
    assert set(resolve_topology(root / 'profiling', rows, unknown, root)[1]['roles'].values()) == {'unresolved'}
    print('PASS synthetic', dimensions)


def verify_report(root):
    def read(name):
        return json.loads((root / name).read_text(encoding='utf-8'))
    assert not check_consistency(root)
    assert read('overview/validation.json')['passed'] and read('parallel/validation.json')['passed']
    audit = read('parallel/domains/audit.json')
    assert not audit['overrides'] and not read('overview/configuration.json')['communication_group_roles']
    assert not audit['assigned_event_counts'].get('unresolved')
    pp = read('parallel/report.json')
    summary = pp['training_configuration']['summary']
    assert all(summary.values())
    stages = read('parallel/domains/TP/report.json')['rank_stages']
    assert set(stages.values()) == set(range(summary['PP']))
    assert len(stages) == summary['profiling_ranks']
    assert {region['micro'] for region in pp['compute_regions']} == set(range(1, summary['MBN'] + 1))
    assert read('parallel/domains/initialization_evidence.json')['status'] == 'verified'
    assert sum(audit['assigned_event_counts'].values()) == len(audit['events'])
    print('PASS', root.name, 'stages', dict(Counter(stages.values())), 'events', len(audit['events']), pp['flow_stats'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('outputs', nargs='*', type=Path, help='Full, all-stage MindSpeed regression outputs')
    args = parser.parse_args()
    for config in [dict(TP=2, CP=1, EP=1, DP=2, PP=1), dict(TP=1, CP=2, EP=2, DP=2, PP=2),
                   dict(TP=2, CP=1, EP=2, DP=2, PP=4)]:
        with tempfile.TemporaryDirectory() as folder:
            exercise(Path(folder), config)
    for output in args.outputs:
        verify_report(output)
