"""Small, independent log/metadata guard for sequential micro numbering."""
from pathlib import Path
import sys

sys.path.append(str(Path(__file__).resolve().parents[3]))
from training_log import resolve_training, TRAINING_ARGUMENT as ARGUMENT


def micro_configuration(profiling, ranks, log_dir=None, training=None):
    training = training or resolve_training(ranks, log_dir or Path(profiling).parent / 'run_log')
    summary = training['summary']
    result = {'expected_mbn': summary['MBN'], 'warnings': training['warnings'],
              'sources': [source for source in training['sources'] if source['type'] in ('run_log_argument','trace_micro_pairs','verified_training_source')]}
    if summary['MBN'] is not None:
        result.update(GBS=summary['GBS'], MBS=summary['MBS'], DP=summary['DP'], formula='GBS/(DP*MBS)')
        if any(source['type']=='trace_micro_pairs' for source in result['sources']):
            result['formula']='逐卡每步成对的 forward/backward 显式编号或非交错调度调用'
    return result
