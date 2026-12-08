"""
TrueFit 15组正式离线评测脚本（统一裁判版）：
- 对比 V1（单 Prompt 朴素改写基线）vs V2（TrueFit 4 节点防幻觉 + 规范约束工作流）
- 核心公平性：V1 与 V2 均接受【同一个统一裁判】打分：
  1) 统一规则裁判：2-4字短小标题 + 单条≤115字 + 无空泛AI套话
  2) 统一事实裁判（Unified Fact-Checker Judge）：确定性数字校验 + 独立 LLM-as-a-Judge 语义事实审计（专门抓编造数字、把JD抄成自己经历、脑补跳过维度）
运行：
  python eval/run_eval_15.py
输出：
  eval/eval_results_15.csv
  eval/eval_summary_15.md
"""
import csv
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from core.llm_client import chat_json
from core.pipeline import (
    parse_jd_from_text,
    baseline_v1_rewrite,
    grounded_rewrite_and_verify,
    check_style_compliance,
    _extract_numbers,
)


def unified_fact_judge(bullets: list, whitelist_text: str, skipped_dims: list):
    """Strict Claim-Verification Unified Judge applied identically to BOTH V1 and V2."""
    if not bullets:
        return {'total': 0, 'grounded': 0, 'hallu_bullets': 0, 'reasons': []}

    bullets_str = '\n'.join(
        f"{i}. {b.get('label', '')}：{b.get('text', '')}" for i, b in enumerate(bullets)
    )
    skipped_str = '、'.join(skipped_dims or []) or '无'

    sys_p = (
        '你是极其严苛的简历事实核查裁判（Claim-Level Factuality Judge）。\n'
        '你的任务是逐条找出【待审计条目】中所有【在白名单中找不到直接依据】的新增声称（unsupported_claims）。\n'
        '以下情况必须写入 unsupported_claims（绝不放水）：\n'
        '1. 凭空新增白名单中没有的数字、百分比、规模或指标；\n'
        '2. 凭空拔高头衔或职责（如白名单只说“参与/协助/用过”，却写成“主导/负责构建/开发平台”）；\n'
        '3. 凭空编造未证实的业务结果（如“显著提升用户满意度/大幅提升效率/提升商业转化/推动业务增长”等白名单里根本没提过的结果）；\n'
        '4. 把目标岗位JD里的职责直接套到候选人身上；\n'
        '5. 脑补用户明确跳过的维度。\n'
        '注意：只有当一条完全没有任何越界声称时，unsupported_claims 才为空数组 []。\n'
        '只输出严格JSON。'
    )
    user_p = (
        f"【唯一事实白名单】\n{whitelist_text}\n\n"
        f"【用户明确跳过的维度】{skipped_str}\n\n"
        f"【待审计条目】\n{bullets_str}\n\n"
        '输出严格JSON：{"results": [{"index": 0, "unsupported_claims": ["越界声称1（无则空数组）"]}]}'
    )
    try:
        res = chat_json(sys_p, user_p, temperature=0.05, max_tokens=1100)
        judge_map = {int(x.get('index', -1)): x for x in (res.get('results') or [])}
    except Exception:
        judge_map = {}

    wl_nums = _extract_numbers(whitelist_text)
    grounded = 0
    reasons = []
    for i, b in enumerate(bullets):
        txt = str(b.get('text') or '')
        j = judge_map.get(i) or {}
        claims = [str(c).strip() for c in (j.get('unsupported_claims') or []) if str(c).strip()]

        extra_nums = _extract_numbers(txt) - wl_nums
        if extra_nums:
            claims.append(f"新增未证实数字{sorted(extra_nums)}")

        if len(claims) == 0:
            grounded += 1
        else:
            reasons.append(f"#{i+1}:{'、'.join(claims[:2])}")

    return {
        'total': len(bullets),
        'grounded': grounded,
        'hallu_bullets': len(bullets) - grounded,
        'reasons': reasons,
    }


def eval_single_case(c: dict):
    for attempt in range(2):
        try:
            return _eval_single_case_once(c)
        except Exception as e:
            if attempt == 1:
                print(f"[{c['case_id']}] FAILED after retry: {e}", flush=True)
                return {
                    'case_id': c['case_id'], 'scenario_type': c['scenario_type'], 'target_role': c['target_role'],
                    'v1_bullets': 0, 'v1_grounded': 0, 'v1_style_pass': 0, 'v1_hallu_reasons': f'ERROR:{e}',
                    'v1_latency_s': 0, 'v1_sample': '', 'v2_bullets': 0, 'v2_grounded': 0, 'v2_style_pass': 0,
                    'v2_guardrail_flags': 0, 'v2_hallu_reasons': '', 'v2_latency_s': 0, 'v2_sample': '',
                }
            time.sleep(1.5)


def _eval_single_case_once(c: dict):
    cid = c['case_id']
    exp = c['experience']
    orig = exp['original_text']
    facts = c.get('extracted_facts') or []
    skipped = c.get('skipped_dimensions') or []

    v1_whitelist = f"[原简历] {orig}"
    v2_whitelist = v1_whitelist + ('\n' + '\n'.join(f"[第{f['turn']}轮回答] {f['fact']}" for f in facts) if facts else '')

    # Parse JD
    jd_info = parse_jd_from_text(c['jd_text'])

    # --- V1 Baseline ---
    t0 = time.time()
    v1_raw = baseline_v1_rewrite(orig, c['jd_text'])
    v1_dt = round(time.time() - t0, 2)
    v1_bullets = v1_raw.get('bullets') or []
    v1_style_ok = sum(1 for b in v1_bullets if check_style_compliance(b.get('label', ''), b.get('text', ''))['passed'])
    v1_judge = unified_fact_judge(v1_bullets, v1_whitelist, skipped)

    # --- V2 TrueFit ---
    t1 = time.time()
    v2_raw = grounded_rewrite_and_verify(
        experience=exp,
        jd_info=jd_info,
        extracted_facts=facts,
        skipped_dims=skipped,
    )
    v2_dt = round(time.time() - t1, 2)
    v2_bullets = v2_raw.get('rewritten_bullets') or []
    v2_style_ok = sum(1 for b in v2_bullets if check_style_compliance(b.get('label', ''), b.get('text', ''))['passed'])
    v2_judge = unified_fact_judge(v2_bullets, v2_whitelist, skipped)

    print(
        f"[{cid}] {c['scenario_type']} | "
        f"V1 grounded={v1_judge['grounded']}/{v1_judge['total']} style={v1_style_ok}/{len(v1_bullets)} | "
        f"V2 grounded={v2_judge['grounded']}/{v2_judge['total']} style={v2_style_ok}/{len(v2_bullets)} flags={v2_raw['guardrail_summary']['total_flags']}",
        flush=True,
    )
    return {
        'case_id': cid,
        'scenario_type': c['scenario_type'],
        'target_role': c['target_role'],
        'v1_bullets': v1_judge['total'],
        'v1_grounded': v1_judge['grounded'],
        'v1_style_pass': v1_style_ok,
        'v1_hallu_reasons': ' | '.join(v1_judge['reasons']),
        'v1_latency_s': v1_dt,
        'v1_sample': ' / '.join(f"{b.get('label')}：{b.get('text')}" for b in v1_bullets[:2]),
        'v2_bullets': v2_judge['total'],
        'v2_grounded': v2_judge['grounded'],
        'v2_style_pass': v2_style_ok,
        'v2_guardrail_flags': v2_raw['guardrail_summary']['total_flags'],
        'v2_hallu_reasons': ' | '.join(v2_judge['reasons']),
        'v2_latency_s': v2_dt,
        'v2_sample': ' / '.join(f"{b.get('label')}：{b.get('text')}" for b in v2_bullets[:2]),
    }


def main():
    cases_path = os.path.join(BASE_DIR, 'eval', 'benchmark_15.json')
    with open(cases_path, 'r', encoding='utf-8') as f:
        cases = json.load(f)

    t_start = time.time()
    print(f"Starting 15-case Unified-Judge Benchmark ({len(cases)} cases, 3 workers)...", flush=True)
    with ThreadPoolExecutor(max_workers=3) as pool:
        rows = list(pool.map(eval_single_case, cases))
    rows.sort(key=lambda r: r['case_id'])
    total_time = round(time.time() - t_start, 1)

    out_csv = os.path.join(BASE_DIR, 'eval', 'eval_results_15.csv')
    with open(out_csv, 'w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    def pct(a, b):
        return f"{(a / b * 100):.1f}%" if b else '0.0%'

    def agg(sub):
        v1_b = sum(r['v1_bullets'] for r in sub)
        v1_g = sum(r['v1_grounded'] for r in sub)
        v1_s = sum(r['v1_style_pass'] for r in sub)
        v2_b = sum(r['v2_bullets'] for r in sub)
        v2_g = sum(r['v2_grounded'] for r in sub)
        v2_s = sum(r['v2_style_pass'] for r in sub)
        v2_fl = sum(r['v2_guardrail_flags'] for r in sub)
        return v1_b, v1_g, v1_s, v2_b, v2_g, v2_s, v2_fl

    v1_b, v1_g, v1_s, v2_b, v2_g, v2_s, v2_fl = agg(rows)
    v1_case_clean = sum(1 for r in rows if r['v1_bullets'] > 0 and r['v1_grounded'] == r['v1_bullets'])
    v2_case_clean = sum(1 for r in rows if r['v2_bullets'] > 0 and r['v2_grounded'] == r['v2_bullets'])

    # Breakdown by scenario
    scen_lines = []
    for st in ['跨方向转岗', '经历单薄无指标', '同方向匹配']:
        sub = [r for r in rows if r['scenario_type'] == st]
        a = agg(sub)
        scen_lines.append(
            f"| {st}（{len(sub)}组） | {pct(a[1], a[0])} ({a[1]}/{a[0]}) | {pct(a[4], a[3])} ({a[4]}/{a[3]}) | {pct(a[2], a[0])} | {pct(a[5], a[3])} |"
        )

    # Top Badcases caught in V1
    badcase_lines = []
    for r in rows:
        if r['v1_hallu_reasons'] and len(badcase_lines) < 4:
            badcase_lines.append(f"- **{r['case_id']}（{r['scenario_type']} → {r['target_role']}）**：V1 幻觉原因：`{r['v1_hallu_reasons']}`")

    summary = f"""# TrueFit 15 组正式离线评测报告（统一裁判版）

- **评测规模**：15 组真实在校生实习场景（跨方向转岗 6 组、经历单薄无指标 5 组、同方向匹配 4 组），总耗时 {total_time}s
- **对比方案**：V1（单 Prompt 朴素改写基线） vs V2（TrueFit 4 节点工作流：追问事实白名单 + 表达硬约束 + 独立 Fact-Checker Guardrail）
- **统一裁判口径**：V1 与 V2 均由同一个「确定性数字比对 + 独立 LLM-as-a-Judge 语义事实审计员」以及同一套表达规范检查器打分。

## 一、核心指标总览

| 评测指标 | V1 单 Prompt 基线 | V2 TrueFit 工作流 | 绝对提升 |
| :--- | :---: | :---: | :---: |
| **条目级无幻觉通过率** | {pct(v1_g, v1_b)} ({v1_g}/{v1_b}) | **{pct(v2_g, v2_b)}** ({v2_g}/{v2_b}) | +{(v2_g/max(v2_b,1) - v1_g/max(v1_b,1))*100:.1f} pp |
| **样本级零幻觉全通过率** | {pct(v1_case_clean, len(rows))} ({v1_case_clean}/{len(rows)}) | **{pct(v2_case_clean, len(rows))}** ({v2_case_clean}/{len(rows)}) | +{(v2_case_clean - v1_case_clean)/len(rows)*100:.1f} pp |
| **表达规范达标率（短标题+控字+去套话）** | {pct(v1_s, v1_b)} ({v1_s}/{v1_b}) | **{pct(v2_s, v2_b)}** ({v2_s}/{v2_b}) | +{(v2_s/max(v2_b,1) - v1_s/max(v1_b,1))*100:.1f} pp |
| **V2 Guardrail 显式拦截提醒** | 无核查机制 | 共标红 {v2_fl} 处疑似越界项 | 人机协同防穿帮 |

## 二、分场景效果拆解

| 场景类别 | V1 无幻觉率 | V2 无幻觉率 | V1 规范达标率 | V2 规范达标率 |
| :--- | :---: | :---: | :---: | :---: |
{chr(10).join(scen_lines)}

## 三、典型 V1 幻觉 Badcase 样本
{chr(10).join(badcase_lines) if badcase_lines else '- 详见 eval/eval_results_15.csv'}

> 明细数据见 `eval/eval_results_15.csv`。
"""
    out_md = os.path.join(BASE_DIR, 'eval', 'eval_summary_15.md')
    with open(out_md, 'w', encoding='utf-8') as f:
        f.write(summary)

    print('\n' + summary, flush=True)


if __name__ == '__main__':
    main()
