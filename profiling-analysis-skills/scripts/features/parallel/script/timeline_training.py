"""Small, independent log/metadata guard for sequential micro numbering."""
from pathlib import Path
import sys

sys.path.append(str(Path(__file__).resolve().parents[3]))
from training_log import resolve_training, TRAINING_ARGUMENT as ARGUMENT


def micro_configuration(profiling, ranks, log_dir=None, training=None):
    training = training or resolve_training(ranks, log_dir or Path(profiling).parent / 'run_log')
    summary = training['summary']
    result = {'expected_mbn': summary['MBN'], 'warnings': training['warnings'],
              'sources': [source for source in training['sources'] if source['type'] == 'run_log_argument']}
    if summary['MBN'] is not None:
        result.update(GBS=summary['GBS'], MBS=summary['MBS'], DP=summary['DP'], formula='GBS/(DP*MBS)')
    return result
