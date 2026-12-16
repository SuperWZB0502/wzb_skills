"""Read process counts, mesh degrees and batch parameters from training log headers."""
from collections import defaultdict
import ast
from pathlib import Path
import re

INIT = re.compile(r'^\[RANK \d+/(\d+)\].*Initializing parallel state\.\.\.\s+(.*)$')
DEGREE = re.compile(r'(?:^|,\s*)([a-z_]+_size)\s+(\d+)')
ARGUMENT = re.compile(r'^\s+(global_batch_size|micro_batch_size|expert_parallel_size|'
                      r'context_parallel_size|pipeline_parallel_size|tensor_parallel_size):\s*(\d+)\s*$')
INIT_KEYS = {'dp_size':'data_parallel_size', 'pp_size':'pipeline_model_parallel_size',
             'cp_size':'context_parallel_size', 'tp_size':'tensor_model_parallel_size'}
PARAMETER_KEYS = {'pipeline_parallel_size':'pipeline_model_parallel_size',
                  'tensor_parallel_size':'tensor_model_parallel_size',
                  'expert_parallel_size':'expert_model_parallel_size'}

SUMMARY_KEYS = {
    'profiling_ranks': 'world_size', 'GBS': 'global_batch_size',
    'TP': 'tensor_model_parallel_size', 'CP': 'context_parallel_size',
    'EP': 'expert_model_parallel_size', 'DP': 'data_parallel_size',
    'PP': 'pipeline_model_parallel_size', 'MBS': 'micro_batch_size',
}
TRAINING_ARGUMENT = re.compile(r'^\s+(\w+)\s+\.{2,}\s+(.*?)\s*$')


def resolve_training(rows, log_dir, logs=None):
    from hyper_evidence import current
    evidence = current()
    records = mesh_training_arguments(log_dir)
    for label, field in SUMMARY_KEYS.items():
        value = evidence.get('external', {}).get(label)
        if value is not None:
            records[field].append((value, {'type':'verified_training_source','key':field,'value':value,'line':None,'file':None}))
    warnings, conflicts = [], []
    sources: list[dict] = []
    keys = set(SUMMARY_KEYS.values()) | {'rampup_batch_size'}
    for rank in sorted({0, *(int(row['rank']) for row in rows)}):
        path = Path(log_dir) / f'worker_{rank}.log'
        if not path.is_file():
            continue
        lines = logs.get(path, []) if logs is not None else path.read_text(errors='replace').splitlines()
        for number, line in enumerate(lines, 1):
            match = TRAINING_ARGUMENT.match(line)
            if match and match[1] in keys:
                key, raw = match.groups()
                try:
                    value = ast.literal_eval(raw)
                except (SyntaxError, ValueError):
                    value = raw
                records[key].append((value, {'file': str(path), 'line': number, 'key': key,
                                             'type': 'run_log_argument', 'value': raw}))
    for row in rows:
        args = row['metadata'].get('distributed_args') or {}
        if args.get('rank', row['rank']) != row['rank']:
            warnings.append(f"卡号 {row['rank']} 与元数据不一致，忽略该卡配置")
            continue
        for key in keys.intersection(args):
            if args[key] is not None:
                records[key].append((args[key], {'type':'profiler_metadata', 'rank':row['rank'],
                    'file':row.get('metadata_path'), 'line':None, 'key':'distributed_args.'+key, 'value':args[key]}))
    summary: dict[str, int | None] = dict.fromkeys([*SUMMARY_KEYS, 'MBN'])
    for label, field in SUMMARY_KEYS.items():
        entries = records.get(field, [])
        if not entries:
            continue
        sources.extend(source for _, source in entries)
        value = entries[0][0]
        if any(type(item) is not int or item <= 0 or item != value for item, _ in entries):
            conflicts.append(label)
            warnings.append(f'{label} 配置冲突或不是有效正整数，保留未知')
        else:
            summary[label] = value
    dimensions = ('TP', 'CP', 'DP', 'PP', 'profiling_ranks')
    tensor, context, data, pipeline, world = (summary[key] for key in dimensions)
    if tensor and context and data and pipeline and world:
        if tensor * context * data * pipeline != world:
            conflicts.extend(dimensions)
            warnings.append('world_size 与 TP×CP×DP×PP 不一致，禁用配置推导')
            for key in dimensions:
                summary[key] = None
    global_batch, data, micro_batch = summary['GBS'], summary['DP'], summary['MBS']
    rampup = records.get('rampup_batch_size', [])
    sources.extend(source for _, source in rampup)
    if any(value is not None for value, _ in rampup):
        warnings.append('启用了 batch size rampup，不使用静态 GBS 推断 MBN')
    elif global_batch and data and micro_batch:
        count, remainder = divmod(global_batch, data * micro_batch)
        if remainder:
            warnings.append('GBS / (DP × MBS) 不是整数，MBN 保留为空')
        else:
            summary['MBN'] = count
            sources.append({'type':'derived','file':None,'line':None,'key':'MBN','formula':'GBS / (DP * MBS)'})
    for label, kind, source in [('MBN','profile','trace_micro_pairs'),('MBN','external','verified_training_source')]:
        observed = evidence.get(kind, {}).get(label)
        if observed is None or label in conflicts:
            continue
        if summary[label] not in (None, observed):
            warnings.append(f'{label} 与补充证据冲突，保留未知')
            summary[label] = None
            conflicts.append(label)
        elif not conflicts and (kind == 'profile' or not any(value is not None for value, _ in rampup)):
            summary[label] = observed
            sources.append({'type':source, 'file':None, 'line':None, 'key':label, 'value':observed})
    return {'summary':summary, 'sources':sources, 'warnings':warnings, 'conflicts':conflicts}


def training_log_paths(log_dir):
    return sorted(Path(log_dir).glob('*.log'))


def mesh_training_arguments(log_dir):
    """Return values with line provenance only for logs with a mesh initialization record."""
    arguments=defaultdict(list)
    for file in training_log_paths(log_dir):
        initialization=[]
        parameters=[]
        with file.open(encoding='utf-8',errors='replace') as stream:
            for line_number,line in enumerate(stream,1):
                init=INIT.match(line)
                if init:
                    fields=dict(DEGREE.findall(init[2]))
                    if {'dp_size','dp_shard_size','dp_replicate_size'}<=fields.keys():
                        initialization.append(('world_size',int(init[1]),line_number))
                        initialization.extend((key,int(fields[field]),line_number)
                                              for field,key in INIT_KEYS.items() if field in fields)
                elif parameter:=ARGUMENT.match(line):
                    key=PARAMETER_KEYS.get(parameter[1],parameter[1])
                    parameters.append((key,int(parameter[2]),line_number))
        if initialization:
            for key,value,line_number in (*initialization,*parameters):
                if value>0:
                    arguments[key].append((value,{'file':str(file),'line':line_number,
                                                 'type':'mesh_training_log','key':key,'value':value}))
    return arguments
