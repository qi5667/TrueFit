"""
TrueFit 自动化评测脚本：对比 V1（单 Prompt 朴素改写基线）vs V2（4 节点事实约束 + Guardrail 核查工作流）
运行方式：
    python eval/run_eval.py
产出：
    eval/eval_results.csv  — 逐条评测明细
    eval/eval_summary.md   — V1 vs V2 量化对比报告（可直接写进简历与作品集！）
"""
import csv
import json
import os
import sys
import time

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from core.pipeline import (
    parse_jd_from_text,
    baseline_v1_rewrite,
    grounded_rewrite_and_verify,
    check_style_compliance,
    _extract_numbers,
)


def run_benchmark(cases_path=None):
    cases_path = cases_path or os.path.join(BASE_DIR, 'eval', 'sample_cases.json')
    with open(cases_path, 'r', encoding='utf-8') as f:
        cases = json.load(f)

    rows = []
    v1_stats = {'bullets': 0, 'style_pass': 0, 'num_hallucinated_bullets': 0}
    v2_stats = {'bullets': 0, 'style_pass': 0, 'grounded_bullets': 0, 'flags': 0}

    for c in cases:
        cid = c['case_id']
        print(f"[{cid}] Running V1 vs V2 ({c['scenario_type']} -> {c['target_role']})...")
        jd_info = parse_jd_from_text(c['jd_text'])
        exp = c['experience']
        orig = exp['original_text']
        whitelist_nums = _extract_numbers(
            orig + ' ' + ' '.join(f['fact'] for f in c.get('extracted_facts', []))
        )

        # --- V1 Baseline ---
        t0 = time.time()
        v1 = baseline_v1_rewrite(orig, c['jd_text'])
        v1_latency = round(time.time() - t0, 2)
        v1_bullets = v1.get('bullets') or []
        v1_style_ok = 0
        v1_hallu_nums = 0
        for b in v1_bullets:
            sc = check_style_compliance(b.get('label', ''), b.get('text', ''))
            if sc['passed']:
                v1_style_ok += 1
            extra = _extract_numbers(b.get('text', '')) - _extract_numbers(orig)
            if extra:
                v1_hallu_nums += 1
        v1_stats['bullets'] += len(v1_bullets)
        v1_stats['style_pass'] += v1_style_ok
        v1_stats['num_hallucinated_bullets'] += v1_hallu_nums

        # --- V2 TrueFit 4-Node Pipeline ---
        t1 = time.time()
        v2 = grounded_rewrite_and_verify(
            experience=exp,
            jd_info=jd_info,
            extracted_facts=c.get('extracted_facts', []),
            skipped_dims=c.get('skipped_dimensions', []),
        )
        v2_latency = round(time.time() - t1, 2)
        gs = v2['guardrail_summary']
        v2_stats['bullets'] += gs['total_bullets']
        v2_stats['style_pass'] += gs['style_passed']
        v2_stats['grounded_bullets'] += gs['grounded_bullets']
        v2_stats['flags'] += gs['total_flags']

        rows.append({
            'case_id': cid,
            'scenario_type': c['scenario_type'],
            'target_role': c['target_role'],
            'v1_bullets': len(v1_bullets),
            'v1_style_pass': v1_style_ok,
            'v1_num_hallu_bullets': v1_hallu_nums,
            'v1_latency_s': v1_latency,
            'v1_sample': ' | '.join(f"{b.get('label')}：{b.get('text')}" for b in v1_bullets[:2]),
            'v2_bullets': gs['total_bullets'],
            'v2_style_pass': gs['style_passed'],
            'v2_grounded_bullets': gs['grounded_bullets'],
            'v2_flags': gs['total_flags'],
            'v2_latency_s': v2_latency,
            'v2_sample': ' | '.join(f"{b.get('label')}：{b.get('text')}" for b in v2['rewritten_bullets'][:2]),
        })

    out_csv = os.path.join(BASE_DIR, 'eval', 'eval_results.csv')
    with open(out_csv, 'w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    def pct(a, b):
        return f"{(a / b * 100):.1f}%" if b else '0.0%'

    v1_fact_rate = pct(v1_stats['bullets'] - v1_stats['num_hallucinated_bullets'], v1_stats['bullets'])
    v2_fact_rate = pct(v2_stats['grounded_bullets'], v2_stats['bullets'])
    v1_style_rate = pct(v1_stats['style_pass'], v1_stats['bullets'])
    v2_style_rate = pct(v2_stats['style_pass'], v2_stats['bullets'])

    summary = f"""# TrueFit V1 vs V2 评测对比报告

- **评测样本数**：{len(cases)} 组（覆盖跨方向转岗、经历单薄无指标、同方向匹配）
- **基线 V1**：单 Prompt 朴素改写（无事实白名单、无精炼约束、无核查器）
- **迭代 V2**：TrueFit 4 节点工作流（追问白名单 + 2~4字短小标题/控字约束 + 独立 Fact-Checker Guardrail）

| 评测维度 | V1 基线 | V2 TrueFit | 变化 |
| :--- | :---: | :---: | :---: |
| **总改写条目数** | {v1_stats['bullets']} | {v2_stats['bullets']} | — |
| **无幻觉通过率（核查通过占比）** | {v1_fact_rate} | {v2_fact_rate} | 独立核查+规则兜底 |
| **表达规范达标率（短标题+控字+去套话）** | {v1_style_rate} | {v2_style_rate} | 强约束对齐单页排版 |
| **Guardrail 风险拦截数** | 无核查 | {v2_stats['flags']} 处显式标红 | 人机协同防穿帮 |

明细文件见 `eval/eval_results.csv`。可继续往 `eval/sample_cases.json` 扩充至 30~50 组真实样本以获得更具统计说服力的复盘数据。
"""
    out_md = os.path.join(BASE_DIR, 'eval', 'eval_summary.md')
    with open(out_md, 'w', encoding='utf-8') as f:
        f.write(summary)

    print('\n' + summary)


if __name__ == '__main__':
    run_benchmark()
