"""Recompute source-validation counts from every event and audit before export."""
import argparse
import math
from pathlib import Path

from evaluation.common import digest, read, write_new
from evaluation.tg import outcome


def fraction(value):
    return "未定义" if value is None else f"{value*100:.2f}%"


def wilson(hits, count):
    if not count:
        return None
    z = 1.959963984540054
    p = hits/count
    center = (p+z*z/(2*count))/(1+z*z/count)
    radius = z*math.sqrt(p*(1-p)/count+z*z/(4*count*count))/(1+z*z/count)
    return [center-radius, center+radius]


def report(directory, output):
    root, out = Path(directory), Path(output)
    if out.exists():
        raise FileExistsError("Do not replace historical reports")
    manifest = read(root/'manifest.json')
    if manifest['cases'] != 24 or 'new answers' not in manifest['scope']:
        raise ValueError("Only full confirmation run can produce resume claims")
    source = Path(manifest['source'])
    cases = read(root/'cases.json')
    if digest(cases) != manifest['cases_hash'] or digest(read(source/'history.json')) != manifest['history_hash']:
        raise ValueError("Frozen inputs/history changed")
    saved = read(root/'summary.json')
    all_events, all_reviews = [], []
    for case in cases:
        original = read(source/'events'/(case['source_event']+'.json'))
        if digest(original) != case['source_hash']:
            raise ValueError("Source context changed")
        offered = {n['id'] for material in original['input_state']['tg_material'] for n in material['nodes']}
        history = set(read(source/'history.json')['nodes'])
        for mode in ('baseline','candidate'):
            name = f"{case['case_id']}-{mode}.json"
            record, review = read(root/'events'/name), read(root/'reviews'/name)
            if record['case'] != case or record['mode'] != mode or review['source_hash'] != digest(record):
                raise ValueError("Event/audit identity mismatch")
            if record['status'] == 'success':
                actual = outcome(record['event'], offered & history)
                if any(record[k] != v for k,v in actual.items()):
                    raise ValueError("Runtime adoption differs from counted adoption")
            if review.get('source_supported') and not record['historical_reuse']:
                raise ValueError("Review cannot invent historical adoption")
            if review.get('source_supported') and (not review.get('answer_evidence') or review['answer_evidence'] not in case['answer']):
                raise ValueError("Source review missing literal answer evidence")
            all_events.append(record)
            all_reviews.append(review)
    for mode in ('baseline','candidate'):
        for stratum, summary in saved['summary'][mode].items():
            pairs = [(r,v) for r,v in zip(all_events,all_reviews) if r['mode']==mode and (stratum=='all' or r['case']['stratum']==stratum)]
            actual = {'sessions':len(pairs),'failures':sum(r['status']!='success' for r,v in pairs),
                'actual_followups':sum(r['applied'] for r,v in pairs),
                'raw_historical':sum(r['historical_reuse'] for r,v in pairs),
                'source_supported_historical':sum(r['historical_reuse'] and v['source_supported'] for r,v in pairs),
                'quality_supported':sum(r['applied'] and v['quality_supported'] for r,v in pairs)}
            actual['supported_reuse_rate'] = actual['source_supported_historical']/actual['actual_followups'] if actual['actual_followups'] else None
            actual['quality_rate'] = actual['quality_supported']/actual['actual_followups'] if actual['actual_followups'] else None
            if actual != summary:
                raise ValueError("Summary differs from event counts")
    baseline, candidate = (saved['summary'][m]['all'] for m in ('baseline','candidate'))
    accepted = (candidate['source_supported_historical'] > 0 and candidate['supported_reuse_rate'] > (baseline['supported_reuse_rate'] or 0)
        and (candidate['quality_rate'] or 0) >= (baseline['quality_rate'] or 0) and candidate['failures'] <= baseline['failures'])
    if accepted != saved['candidate_accepted']:
        raise ValueError("Acceptance differs from frozen criteria")
    rejection_reasons = []
    if candidate['source_supported_historical'] == 0:
        rejection_reasons.append('No source-supported historical adoption')
    if (candidate['supported_reuse_rate'] or 0) <= (baseline['supported_reuse_rate'] or 0):
        rejection_reasons.append('Supported reuse rate did not improve')
    if (candidate['quality_rate'] or 0) < (baseline['quality_rate'] or 0):
        rejection_reasons.append('Overall quality-supported fraction regressed')
    if candidate['failures'] > baseline['failures']:
        rejection_reasons.append('Terminal failures increased')
    attempts = [read(p) for d in ('calls','audit-attempts') for p in (root/d).glob('*/attempt-*.json')]
    usage = [r for p in root.glob('usage-*.json') for r in read(p)]
    joint = {}
    for mode in ('baseline','candidate'):
        joint[mode] = {}
        for stratum, summary in saved['summary'][mode].items():
            pairs = [(r,v) for r,v in zip(all_events,all_reviews) if r['mode']==mode and (stratum=='all' or r['case']['stratum']==stratum)]
            count = sum(r['historical_reuse'] and v['source_supported'] and v['quality_supported'] for r,v in pairs)
            denominator = summary['actual_followups']
            joint[mode][stratum] = {'joint_supported_historical':count, 'actual_followups':denominator,
                'joint_supported_reuse_rate':count/denominator if denominator else None}
    result = {**saved,'manifest':manifest,'model':read(root/'model.json'),'verified_events':len(all_events),
        'rejection_reasons':rejection_reasons,
        'additional_joint_source_quality_check':joint,
        'verified_reviews':len(all_reviews),'call_attempts':len(attempts),'failed_attempts':sum(r['status']!='success' for r in attempts),
        'usage':{'recorded_calls':len(usage),'input_tokens':sum(r['input_tokens'] for r in usage),
            'output_tokens':sum(r['output_tokens'] for r in usage),'price_status':'unknown'},
        'descriptive_wilson95':{m:wilson(saved['summary'][m]['all']['source_supported_historical'],saved['summary'][m]['all']['actual_followups']) for m in ('baseline','candidate')},
        'limits':['Previously exposed project contexts, new answer inputs only','Same-model AI review, not human gold',
            'Wilson interval treats followups as independent; project dependence and conditional denominator limit inference',
            'One run, no population or statistically stable improvement claim','Current chain already generated, no saved-generation-cost claim']}
    write_new(out/'results.json',result)
    lines=['# TG历史采用补充验证','',
        '原正式结果0/11保留。本次比较原提示词与明确历史来源/同等适配优先历史的候选提示词。候选是行为增强，不是只改日志计数。',
        '24个已接触项目的24份新增回答；两路相同冻结上下文和70节点历史，AB/BA交替，各自图副本，不在测试间学习。不是24个全新项目或真人完整面试。','',
        '| 路径/分层 | 场次 | 实际追问 | 原始历史ID采用 | 来源审查通过 | 支持复用率 | 质量支持 | 失败 |',
        '|---|---:|---:|---:|---:|---:|---:|---:|']
    for mode, groups in saved['summary'].items():
        for stratum,s in groups.items():
            lines.append(f"| {mode}/{stratum} | {s['sessions']} | {s['actual_followups']} | {s['raw_historical']} | {s['source_supported_historical']} | {fraction(s['supported_reuse_rate'])} | {s['quality_supported']}/{s['actual_followups']} | {s['failures']} |")
    interval = result['descriptive_wilson95']['candidate']
    lines += ['',f"冻结验收通过：{accepted}。只有来源审查通过的历史采用计入支持复用率，原始ID采用另列。",
        f"未通过项：{', '.join(rejection_reasons) or '无'}。多一次连接失败不能证明提示词导致故障，但仍按预定验收保留失败，不改标准。",
        f"候选按全部计划会话计，历史采用获审查支持为{candidate['source_supported_historical']}/{candidate['sessions']}；复用率分母则是{candidate['actual_followups']}次实际追问。失败与无追问场次均在上表。",
        f"候选支持复用率的描述性Wilson 95%区间：{fraction(interval[0])}～{fraction(interval[1])}。小样本、项目依赖、以实际追问为条件分母限制推断，不能声称稳定总体复用率。" if interval else '无实际追问，比例无定义。',
        '所有实际追问接受AI质量检查，历史正例再检查when/intent及回答逐字证据；与被测模型相同，非人工独立金标。',
        f"调用尝试{len(attempts)}，其中失败{result['failed_attempts']}；返回用量调用{len(usage)}，输入Token {result['usage']['input_tokens']}，输出Token {result['usage']['output_tokens']}；价格未知。",'',
        '当前链已经生成，本次不测生成跳过，不宣称降低重复生成开销。原始事件与审查理由见本轮events、reviews及audit-attempts目录。',
        '复现：evaluation/run-tg-source.ps1；计数核验及出报告：python -m evaluation.tg_source_report --run 本轮目录 --out 新报告目录。']
    checked = joint['candidate']['all']
    lines += ['', '## 补充保守口径：来源与质量联合检查', '',
        f"候选{candidate['source_supported_historical']}次来源审查通过中，有{checked['joint_supported_historical']}次也通过追问质量检查。联合通过率为{checked['joint_supported_historical']}/{checked['actual_followups']}={fraction(checked['joint_supported_reuse_rate'])}。",
        '这是逐条审查后额外列出的更保守诊断，不替换冻结的来源采用率和采用标准；候选验收结果仍为上面的原结果。', '',
        '| 分层 | 来源与质量联合通过 | 实际追问 | 联合通过率 |', '|---|---:|---:|---:|']
    for stratum, value in joint['candidate'].items():
        lines.append(f"| {stratum} | {value['joint_supported_historical']} | {value['actual_followups']} | {fraction(value['joint_supported_reuse_rate'])} |")
    out.joinpath('REPORT.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    claim = f"设计历史TG来源约束与候选选择规则，在24份新增回答的受控候选实验中，{candidate['actual_followups']}次实际追问中有{checked['joint_supported_historical']}次历史采用同时通过AI来源与追问质量审查，联合核验复用率为{fraction(checked['joint_supported_reuse_rate'])}。"
    status = ('候选通过本轮冻结验收，但尚未移植到在线应用。' if accepted else
        f"候选未通过冻结验收，尚未采用为主线。以上只能作为受控候选实验表述，不能直接填入原版产品的无范围成果。候选失败{candidate['failures']}场、原提示词失败{baseline['failures']}场。")
    out.joinpath('RESUME.md').write_text(claim+'\n\n'+status+'\n\n范围：已接触项目的新增回答、单主问、AI审查；不宣称全新项目或真实用户总体复用率，不声称减少生成成本。\n',encoding='utf-8')
    print({'audit':'passed','candidate_accepted':accepted,'source_supported':candidate['source_supported_historical'],'followups':candidate['actual_followups']})


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--run',required=True)
    parser.add_argument('--out',required=True)
    args=parser.parse_args()
    report(args.run,args.out)
