"""Re-render a trusted timeline, checking annotations against its own device events."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import sys

from assemble_report import SECTIONS, with_assistant

sys.path.insert(0, str(Path(__file__).resolve().parent / 'features/parallel/script'))
from timeline_payload import decode_report


def digest(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def safe_text(value):
    if not isinstance(value, str) or len(value) > 16000 or re.search(
            r'(?i)(?:/(?:home|root|mnt|users|tmp)/|[a-z]:\\|\bbearer\s|\bsk-[\w-]{8}|'
            r'(?:cookie|authorization|api[-_ ]?key|password|access[_-]?token)\s*[:=]|-----BEGIN .*PRIVATE KEY)', value):
        raise ValueError('存在未脱敏或超长的文本')
    return value


def payload(html, name):
    marker = f'<script type="application/json" id="{name}">'
    if html.count(marker) != 1:
        raise ValueError(f'缺少或重复的数据段：{name}')
    start = html.index(marker) + len(marker)
    return html[start:html.index('</script>', start)]


def embed(html, info):
    original = payload(html, 'pp-analysis-data')
    encoded = json.dumps(info, ensure_ascii=False, separators=(',', ':'), allow_nan=False).replace('<', '\\u003c')
    marker = 'id="pp-analysis-data">'
    return html.replace(marker + original + '</script>', marker + encoded + '</script>', 1)


def checked(report, review):
    events = {str(event['event_id']): event for event in report['events']}
    if len(events) != len(report['events']):
        raise ValueError('时间线事件 ID 重复')
    groups = {str(group['group_id']): group for group in report.get('groups', [])}
    seen = set()
    result = []
    for record in review['instances']:
        case, identity = record['case'], record['id']
        if not re.fullmatch(r'S[1-6]|M[13]|M2\.(?:DP|TP|CP|EP|PP)', case):
            raise ValueError('未知优化方向')
        if not re.fullmatch(r'[\w.-]{1,96}', identity) or identity in seen or not record['boxes']:
            raise ValueError('无效实例或缺少框')
        seen.add(identity)
        if record['source'] not in ('manual', 'rule', 'ai') or not safe_text(record['evidence']).strip():
            raise ValueError('请提供标注来源和证据')
        domain = case.partition('.')[2]
        for refs in record['boxes']:
            if not isinstance(refs, list) or not refs or len(set(refs)) != len(refs):
                raise ValueError('无效事件列表')
            selected = [events[str(ref)] for ref in refs]
            first = selected[0]
            rank, kind = int(first['rank']), first['kind']
            if any((str(item['step']), int(item['rank']), item['kind']) != (str(record['step']), rank, kind)
                   for item in selected):
                raise ValueError('每个框必须属于同一步、同卡和同类泳道')
            start = min(float(item['start_us']) for item in selected)
            end = max(float(item['end_us']) for item in selected)
            if not math.isfinite(end - start) or end <= start:
                raise ValueError('时间边界无效')
            group = record.get('group_id')
            if group is not None:
                catalog = groups[str(group)]
                if rank not in map(int, catalog.get('members', [])) or (domain and domain not in (
                        catalog.get('domain', catalog.get('kind')), *catalog.get('domain_aliases', []))):
                    raise ValueError('通信组不匹配')
            if kind == 'communication' and any(
                    (group is not None and str(item.get('group_id')) != str(group)) or
                    (domain and domain not in (item.get('domain') or groups.get(str(item.get('group_id')), {}).get('domain'),
                                               *item.get('domain_aliases', []))) for item in selected):
                raise ValueError('通信事件归属不匹配')
            result.append(dict(direction=case.split('.')[0], domain=domain, id=identity,
                               step=str(record['step']), rank=rank, kind=kind, group=group,
                               start=start, end=end, refs=list(map(str, refs)), source=record['source'],
                               reviewed=record.get('reviewed') is True, evidence=record['evidence'],
                               conclusion=safe_text(record.get('conclusion', '')),
                               advice=safe_text(record.get('advice', '')), pair=safe_text(record.get('pair', '')),
                               control=review.get('mode') == 'B' and not record.get('residual', False)))
    return result


def upgrade(html, review=None):
    from render_parallel import timeline_section
    encoded = payload(html, 'pp-schedule-data')
    info = {'report': digest(encoded), 'boxes': []}
    if review is not None:
        if review['sha256'] != digest(html):
            raise ValueError('标注与报告版本不一致')
        info['boxes'] = checked(decode_report(encoded), review)
    elif 'id="pp-analysis-data"' in html:
        previous = json.loads(payload(html, 'pp-analysis-data'))
        if previous.get('report') == info['report']:
            info = previous
    section = timeline_section(encoded, payload(html, 'parallel-presentation-data'),
                               payload(html, 'operator-details-data'), json.loads(payload(html, 'parallel-layer-data')))
    start, end = SECTIONS['parallel']
    if html.count(start) != 1 or html.count(end) != 1:
        raise ValueError('仅支持带统一时间轴的正式报告')
    return embed(with_assistant(html[:html.index(start) + len(start)] + section + html[html.index(end):]), info)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('html', type=Path)
    parser.add_argument('--index', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        review = json.loads(args.index.read_text(encoding='utf-8')) if args.index else None
        result = upgrade(args.html.read_text(encoding='utf-8'), review)
        with args.output.open('x', encoding='utf-8', newline='\n') as stream:
            stream.write(result)
        print('已导入标注框：', len(json.loads(payload(result, 'pp-analysis-data'))['boxes']))
    except (ValueError, KeyError, TypeError, OSError, IndexError) as error:
        parser.error(str(error) if isinstance(error, ValueError) else '请检查输入文件、事件引用及目标文件是否已存在')


if __name__ == '__main__':
    main()
