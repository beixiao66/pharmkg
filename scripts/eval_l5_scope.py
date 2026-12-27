"""用合成题集测领域分类，不访问业务数据库，不评估医学结论。"""

import csv
import sys
from pathlib import Path

from l5_intent import INTENTS, classify_intent

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / 'data/eval/l5_scope.csv'


def read_cases():
    with CASES.open(encoding='utf-8-sig', newline='') as handle:
        cases = list(csv.DictReader(handle))
    if len({case['id'] for case in cases}) != len(cases) or not cases:
        raise ValueError('题集为空或题号重复')
    for case in cases:
        if not case['question'].strip() or case['expected'] not in INTENTS:
            raise ValueError(case['id'])
    return cases


def main():
    from openai import OpenAI
    from app.config import get_settings

    settings = get_settings()
    if not settings.llm_configured:
        print('模型未配置，未执行在线评测。')
        return 2
    cases = read_cases()
    output = ROOT / '_tmp/selftests/scope-latest.csv'
    output.parent.mkdir(parents=True, exist_ok=True)
    rejected = accepted = correct = 0
    negatives = sum(case['expected'] == '其他' for case in cases)
    with OpenAI(api_key=settings.dashscope_api_key, base_url=settings.dashscope_base_url,
                timeout=15, max_retries=0) as client, output.open(
                    'w', encoding='utf-8-sig', newline='') as handle:
        writer = csv.writer(handle)
        writer.writerow(['id', 'group', 'question', 'expected', 'actual', 'model'])
        for case in cases:
            try:
                actual = classify_intent(client, settings.llm_model, case['question']) or '无效输出'
            except Exception as error:
                print(case['id'], type(error).__name__, '评测中断，不计作拒答。')
                return 2
            expected = case['expected']
            writer.writerow([case['id'], case['group'], case['question'], expected, actual,
                             settings.llm_model])
            rejected += expected == '其他' and actual == '其他'
            accepted += expected != '其他' and actual in INTENTS and actual != '其他'
            correct += actual == expected
            if actual != expected:
                print(case['id'], case['question'], '预期', expected, '实际', actual, flush=True)
    print(settings.llm_model, f'应拒判对 {rejected}/{negatives}，用药放行 {accepted}/{len(cases)-negatives}，'
          f'类别完全一致 {correct}/{len(cases)}。明细：{output.relative_to(ROOT)}')
    return int(correct != len(cases))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    raise SystemExit(main())
