"""Read profiler trace records without shifting original event ordinals."""
from collections import Counter
from decimal import Decimal, InvalidOperation
import sys

import ijson


def _timestamp(value):
    if isinstance(value, Decimal):
        return value.is_finite() and value >= 0
    if type(value) is int:
        return value >= 0
    if isinstance(value, str):
        try:
            return _timestamp(Decimal(value))
        except InvalidOperation:
            return False
    return False


def iter_trace(path, warnings=None):
    counts = Counter()
    with path.open('rb') as stream:
        first = b''
        while not first:
            chunk = stream.read(4096)
            if not chunk:
                raise ValueError(f'{path} 是空 trace')
            first = chunk.lstrip()
        if first[:1] not in (b'[', b'{'):
            raise ValueError(f'{path} 不是 JSON trace')
        stream.seek(0)
        prefix = 'item' if first.startswith(b'[') else 'traceEvents.item'
        try:
            for event in ijson.items(stream, prefix):
                if not isinstance(event, dict):
                    counts['非对象事件'] += 1
                    yield {}
                    continue
                phase = event.get('ph')
                if phase == 'X' and not (_timestamp(event.get('ts')) and _timestamp(event.get('dur', 0))):
                    counts['起始时间或时长无效'] += 1
                    yield {}
                    continue
                if phase == 'X' and 'dur' not in event:
                    # Chrome Trace readers already treat omitted durations as zero.
                    event['dur'] = 0
                if phase in ('s', 't', 'f') and (not _timestamp(event.get('ts')) or 'pid' not in event or 'tid' not in event):
                    counts['flow 端点信息无效'] += 1
                    yield {}
                    continue
                if event.get('args') is not None and not isinstance(event['args'], dict):
                    counts['args 格式无效，忽略该字段'] += 1
                    event['args'] = {}
                for key in ('cat', 'name'):
                    if key in event and not isinstance(event[key], str):
                        counts[f'{key} 格式无效，忽略该字段'] += 1
                        event[key] = ''
                yield event
        except (ValueError, ijson.JSONError) as error:
            raise ValueError(f'{path} trace 解析失败或文件不完整：{error}') from error
        finally:
            for reason, count in counts.items():
                message = f'{path.parent.parent.name}/{path.name}：{count} 条 {reason}'
                print(f'WARNING {message}', file=sys.stderr)
                if warnings is not None:
                    warnings.append(message)
