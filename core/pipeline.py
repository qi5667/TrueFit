import re
from core.llm_client import chat_json, vision_extract, parse_json_safe

FORBIDDEN_BUZZWORDS = [
    '深度赋能', '全方位', '显著提升', '极大提升', '大幅提升', '全面负责', '完美解决', '业界领先'
]

DIMENSIONS = ['业务场景与痛点', '个人方案权衡与技术细节', '量化结果与交付产出']


def _extract_numbers(text: str):
    """Extract numeric tokens (e.g., 94%, 3.298, 4238, 6019, 49.7) for deterministic grounding check."""
    if not text:
        return set()
    # Ignore pure years like 2023-2027 and small bullet indices 1,2,3
    nums = set()
    for m in re.finditer(r'(?<![A-Za-z0-9])\d+(?:\.\d+)?%?', text):
        val = m.group(0)
        if re.fullmatch(r'20[12]\d', val):
            continue
        if val in ('0', '1', '2', '3', '4', '5', '0-1'):
            continue
        nums.add(val)
    return nums


def check_style_compliance(label: str, text: str):
    """Deterministic style check against TrueFit PRD section 4.1."""
    issues = []
    clean_label = re.sub(r'[：:\s]', '', label or '')
    if not (2 <= len(clean_label) <= 5):
        issues.append(f'小标题长度应为2-4字（当前：{clean_label}）')
    if len(text or '') > 115:
        issues.append(f'单条字数偏长（{len(text)}字，建议≤100字）')
    for bw in FORBIDDEN_BUZZWORDS:
        if bw in (text or ''):
            issues.append(f'含空泛套话“{bw}”')
    return {
        'passed': len(issues) == 0,
        'char_count': len(text or ''),
        'label_len': len(clean_label),
        'issues': issues,
    }


# ============================================================
# Node 1: JD Parser (Vision + Text)
# ============================================================
def parse_jd_from_image(image_bytes: bytes, mime_type: str):
    prompt = (
        '请仔细阅读这张招聘岗位JD截图，提取完整的岗位名称、岗位职责与任职要求，'
        '忽略页面上的薪资按钮、推荐职位、扫码提示等无关界面元素。\n'
        '请只输出严格JSON，格式如下：\n'
        '{\n'
        '  "role_title": "岗位名称",\n'
        '  "company_or_domain": "公司或业务方向（未提及则填未知）",\n'
        '  "must_have": ["硬性门槛或核心要求1", "要求2"],\n'
        '  "keywords": ["核心能力词/业务词，最多8个"],\n'
        '  "domain_tone": "该岗位偏好的表达风格（如：产品思维+模型评测/业务痛点+落地交付）",\n'
        '  "raw_jd_text": "提取整理后的完整JD正文"\n'
        '}'
    )
    raw = vision_extract(image_bytes, mime_type, prompt)
    try:
        data = parse_json_safe(raw)
    except Exception:
        # Fallback: parse extracted text with text LLM
        data = parse_jd_from_text(raw)
    return _normalize_jd(data, fallback_text=raw)


def parse_jd_from_text(jd_text: str):
    sys_p = (
        '你是资深互联网与AI行业招聘专家。请将用户提供的岗位JD拆解为结构化JSON，'
        '只输出合法JSON，不要输出多余说明。'
    )
    user_p = (
        f'岗位JD如下：\n{jd_text}\n\n'
        '请输出严格JSON：\n'
        '{\n'
        '  "role_title": "岗位名称",\n'
        '  "company_or_domain": "业务方向/团队",\n'
        '  "must_have": ["核心硬性要求，3-5条"],\n'
        '  "keywords": ["高频能力词/业务关键词，5-8个"],\n'
        '  "domain_tone": "该岗位偏好的简历表达风格一句话总结",\n'
        '  "raw_jd_text": "精简整理后的JD核心文本"\n'
        '}'
    )
    data = chat_json(sys_p, user_p, temperature=0.15, max_tokens=1200)
    return _normalize_jd(data, fallback_text=jd_text)


def _normalize_jd(data: dict, fallback_text: str = ''):
    return {
        'role_title': str(data.get('role_title') or '目标实习岗位').strip(),
        'company_or_domain': str(data.get('company_or_domain') or 'AI / 互联网').strip(),
        'must_have': [str(x).strip() for x in (data.get('must_have') or []) if str(x).strip()][:6],
        'keywords': [str(x).strip() for x in (data.get('keywords') or []) if str(x).strip()][:8],
        'domain_tone': str(data.get('domain_tone') or '兼顾产品业务视角与技术边界').strip(),
        'raw_jd_text': str(data.get('raw_jd_text') or fallback_text or '').strip(),
    }


# ============================================================
# Node 2: Whole-Resume Diagnosis & Concise Demo Generator
# ============================================================
def diagnose_and_generate_demo(resume_text: str, jd_info: dict):
    sys_p = (
        '你是资深AI产品总监与简历顾问。你的第一铁律是【零幻觉】：'
        '严禁编造原简历中不存在的任何数据、指标、模型名、公司名、获奖或职责。'
        '你的第二铁律是【精炼专业】：每条经历小标题严格控制在2~4个汉字（如“方案选型”“评测迭代”“端侧落地”），'
        '禁止使用“深度赋能”“全方位”“显著提升”等空泛AI套话；单条内容控制在65~95字以内，确保一页纸可读性。'
        '请只输出合法JSON。'
    )
    user_p = (
        f"【目标岗位JD结构】\n"
        f"岗位：{jd_info['role_title']}（{jd_info['company_or_domain']}）\n"
        f"硬性要求：{'；'.join(jd_info['must_have'])}\n"
        f"高频关键词：{'、'.join(jd_info['keywords'])}\n"
        f"表达风格：{jd_info['domain_tone']}\n\n"
        f"【候选人原简历】\n{resume_text}\n\n"
        "请完成以下任务，并输出严格JSON：\n"
        "1. 评估当前简历与目标JD的匹配度（0-100整数）和3个核心差距点（gaps）。\n"
        "2. 严格基于原简历已有事实（绝不编造新数字或未做过的事），按目标岗位视角生成一份精炼的整份简历Demo（demo_resume），保留真实指标与技术词。\n"
        "3. 从简历的实习和项目经历中，拆出全部可深挖的独立经历段（experiences），标注最推荐深度追问挖掘的1~2段（recommended=true）以及为什么值得深挖（gap_hint）。\n\n"
        "JSON Schema：\n"
        "{\n"
        '  "match_score": 76,\n'
        '  "overall_summary": "2句话总评：核心优势 + 最大短板",\n'
        '  "gaps": [\n'
        '    {"title": "4-8字短标题", "detail": "具体差距说明（30字内）", "priority": "高|中"}\n'
        '  ],\n'
        '  "demo_resume": {\n'
        '    "name": "姓名",\n'
        '    "contact": "电话 | 邮箱 | 网站（原简历有啥写啥）",\n'
        '    "target_role": "目标岗位意向",\n'
        '    "education": ["教育背景精简条1", "条2"],\n'
        '    "experiences": [\n'
        '      {\n'
        '        "id": "exp_1",\n'
        '        "category": "实习经历|项目经历",\n'
        '        "title": "公司/项目名称 | 角色",\n'
        '        "period": "时间段",\n'
        '        "original_text": "该段在原简历中的原始事实汇总",\n'
        '        "recommended": true,\n'
        '        "gap_hint": "为什么建议深挖这段（例如：缺业务痛点/缺评测指标或用户反馈）",\n'
        '        "bullets": [\n'
        '          {"label": "2-4字短标题", "text": "65-95字精炼改写，严禁编造事实"}\n'
        '        ]\n'
        '      }\n'
        '    ],\n'
        '    "honors_and_research": ["科研论文/软著/奖项精简条"],\n'
        '    "skills": [{"label": "2-4字短标题", "text": "技能精简描述"}]\n'
        '  }\n'
        "}"
    )
    data = chat_json(sys_p, user_p, temperature=0.25, max_tokens=3000)

    # Post-process & attach style compliance metadata
    demo = data.get('demo_resume') or {}
    exps = demo.get('experiences') or []
    for idx, exp in enumerate(exps):
        exp['id'] = exp.get('id') or f'exp_{idx + 1}'
        for b in exp.get('bullets') or []:
            b['style_check'] = check_style_compliance(b.get('label', ''), b.get('text', ''))
    return {
        'match_score': int(data.get('match_score') or 70),
        'overall_summary': str(data.get('overall_summary') or '').strip(),
        'gaps': (data.get('gaps') or [])[:4],
        'demo_resume': demo,
    }


# ============================================================
# Node 3: Anti-Hallucination Deep-Dive Interview State Machine
# ============================================================
def interview_next_step(
    experience: dict,
    jd_info: dict,
    history: list,
    skipped_dims: list,
    extracted_facts: list,
    user_reply: str = None,
    skip_current: bool = False,
):
    """
    Deterministic turn-capped state machine (max 3 turns).
    history: [{"role": "assistant"|"user", "content": "...", "dimension": "..."}]
    """
    max_turns = 3
    # Count how many assistant questions have already been asked
    asked_turns = [h for h in history if h.get('role') == 'assistant']
    current_turn = len(asked_turns)

    # Step 1: If user just replied (or skipped) to the last question, record it cleanly
    new_facts = list(extracted_facts or [])
    new_skipped = list(skipped_dims or [])
    new_history = list(history or [])

    if current_turn > 0 and (user_reply is not None or skip_current):
        last_dim = asked_turns[-1].get('dimension') or DIMENSIONS[min(current_turn - 1, 2)]
        if skip_current:
            if last_dim not in new_skipped:
                new_skipped.append(last_dim)
            new_history.append({
                'role': 'user',
                'content': '【未做过 / 暂无该信息，跳过此维度】',
                'dimension': last_dim,
                'skipped': True,
            })
        else:
            clean_reply = (user_reply or '').strip()
            new_history.append({
                'role': 'user',
                'content': clean_reply,
                'dimension': last_dim,
                'skipped': False,
            })
            if clean_reply:
                new_facts.append({
                    'turn': current_turn,
                    'dimension': last_dim,
                    'fact': clean_reply,
                })

    # Determine remaining uncovered dimensions
    covered_dims = {f['dimension'] for f in new_facts} | set(new_skipped)
    remaining_dims = [d for d in DIMENSIONS if d not in covered_dims]

    # Convergence check: stop at 3 turns or when all 3 dimensions are handled
    if current_turn >= max_turns or not remaining_dims:
        return {
            'status': 'done',
            'turn': current_turn,
            'max_turns': max_turns,
            'target_dimension': None,
            'question': '事实深挖已完成！我已整理好你的真实事实白名单，现在可以一键生成零幻觉精炼改写与面试追问清单。',
            'quick_hints': [],
            'history': new_history,
            'extracted_facts': new_facts,
            'skipped_dimensions': new_skipped,
        }

    next_dim = remaining_dims[0]
    next_turn = current_turn + 1

    # Ask LLM to craft ONE sharp, contextual, concrete question for next_dim
    sys_p = (
        '你是擅长挖掘候选人真实亮点的资深AI产品面试官。'
        '你的任务是针对目标维度提出【唯一一个】具体、好回答、不啰嗦的追问，帮候选人回忆起真实工作细节。'
        '规则：\n'
        '1. 一次只问1个具体问题（45字以内），不要连发多个问号。\n'
        '2. 严禁引导用户编造不存在的数据，若问结果，请提示“如无精确数字，可说大致规模或定性交付物”。\n'
        '3. 给出2个贴合场景的简短回答方向提示（quick_hints），降低用户思考负担。\n'
        '只输出严格JSON。'
    )
    hist_txt = '\n'.join(f"{h['role']}: {h['content']}" for h in new_history) or '（首轮提问，尚无历史对话）'
    user_p = (
        f"目标岗位：{jd_info['role_title']}（关键词：{'、'.join(jd_info['keywords'])}）\n"
        f"待深挖经历：{experience.get('title', '')}（{experience.get('period', '')}）\n"
        f"原始经历内容：{experience.get('original_text', '')}\n"
        f"已有对话：\n{hist_txt}\n\n"
        f"本轮是第 {next_turn}/{max_turns} 轮，请专门针对维度【{next_dim}】提出1个精准追问。\n"
        "输出严格JSON：\n"
        '{\n'
        '  "question": "具体追问（45字内）",\n'
        '  "why_ask": "问这个对目标JD有什么加分（20字内）",\n'
        '  "quick_hints": ["提示示例1（15字内）", "提示示例2（15字内）"]\n'
        '}'
    )
    q_data = chat_json(sys_p, user_p, temperature=0.3, max_tokens=600)
    q_text = str(q_data.get('question') or f'关于这段经历的「{next_dim}」，能补充1~2个具体细节吗？').strip()
    why_ask = str(q_data.get('why_ask') or f'补齐{next_dim}可增强岗位匹配度').strip()
    hints = [str(x).strip() for x in (q_data.get('quick_hints') or []) if str(x).strip()][:3]

    new_history.append({
        'role': 'assistant',
        'content': q_text,
        'why_ask': why_ask,
        'dimension': next_dim,
        'turn': next_turn,
    })

    return {
        'status': 'ask',
        'turn': next_turn,
        'max_turns': max_turns,
        'target_dimension': next_dim,
        'question': q_text,
        'why_ask': why_ask,
        'quick_hints': hints,
        'history': new_history,
        'extracted_facts': new_facts,
        'skipped_dimensions': new_skipped,
    }


# ============================================================
# Node 4: Grounded Rewrite (4a) + Independent Fact-Checker (4b)
# ============================================================
def grounded_rewrite_and_verify(
    experience: dict,
    jd_info: dict,
    extracted_facts: list,
    skipped_dims: list,
):
    # Build explicit Fact Whitelist
    orig_text = str(experience.get('original_text') or '').strip()
    if not orig_text:
        orig_text = ' '.join(f"{b.get('label', '')}：{b.get('text', '')}" for b in (experience.get('bullets') or []))

    whitelist_lines = [f"[原简历] {orig_text}"]
    for f in (extracted_facts or []):
        whitelist_lines.append(f"[第{f.get('turn')}轮回答-{f.get('dimension')}] {f.get('fact')}")
    whitelist_text = '\n'.join(whitelist_lines)
    skipped_note = '、'.join(skipped_dims or []) or '无'

    # --- Step 4a: Constrained Grounded Rewrite + 3 High-Freq Interview QAs ---
    sys_4a = (
        '你是严格遵守事实约束的AI产品经理简历专家。\n'
        '【红线规则】：\n'
        '1. 你只能使用【事实白名单】中明确出现的信息，严禁凭空新增任何未提及的数字、百分比、模型名、工具名或业务成果；同时务必【保留】白名单中已有的真实数字、技术词与交付物，不要遗漏真实亮点！\n'
        '2. 用户明确跳过的维度绝不能脑补。\n'
        '3. 输出2~3条改写要点，每条小标题严格为【2~4个汉字】（如：方案选型、边界验证、评测迭代、系统落地），严禁长标题。\n'
        '4. 每条正文必须充实具体，控制在60~95字（严禁少于45字的空泛短句），兼顾目标岗位的产品业务视角与真实技术表达，禁止使用“深度赋能、全方位、显著提升、提升团队工作效率”等无据套话。\n'
        '5. 每条必须标明事实来源标签（如["原简历"]或["原简历","第1轮回答"]）。\n'
        '只输出严格JSON。'
    )
    user_4a = (
        f"【目标岗位】{jd_info['role_title']}（关键词：{'、'.join(jd_info['keywords'])}；风格：{jd_info['domain_tone']}）\n"
        f"【经历标题】{experience.get('title', '')}（{experience.get('period', '')}）\n"
        f"【用户跳过的维度（禁止编造）】{skipped_note}\n"
        f"【事实白名单（唯一可信来源）】\n{whitelist_text}\n\n"
        "请输出严格JSON：\n"
        "{\n"
        '  "rewritten_bullets": [\n'
        '    {\n'
        '      "label": "2-4字短小标题",\n'
        '      "text": "65-95字精炼改写正文",\n'
        '      "sources": ["原简历", "第1轮回答"],\n'
        '      "jd_keywords_hit": ["命中的JD关键词"]\n'
        '    }\n'
        '  ],\n'
        '  "interview_qa": [\n'
        '    {\n'
        '      "question": "面试官针对该经历最可能问的高频深挖题",\n'
        '      "intent": "面试官真实考察点（15字内）",\n'
        '      "answer_anchor": "基于你真实经历的3点答题锚点（50字内）"\n'
        '    }\n'
        '  ]\n'
        "}"
    )
    r4a = chat_json(sys_4a, user_4a, temperature=0.22, max_tokens=2200)
    bullets = r4a.get('rewritten_bullets') or []
    interview_qa = (r4a.get('interview_qa') or [])[:3]

    # --- Step 4b: Independent Fact-Checker Guardrail (LLM + Deterministic Numeric Check) ---
    bullets_for_check = '\n'.join(
        f"{i}. {b.get('label', '')}：{b.get('text', '')}" for i, b in enumerate(bullets)
    )
    sys_4b = (
        '你是一名严苛的简历事实审计员（Fact-Checker）。'
        '你的唯一职责是将【改写后简历】逐句与【事实白名单】比对，抓出任何未经白名单证实的新增数字、指标、模型名、工具名、头衔或夸大成果。'
        '注意：合理的同义转述、视角提炼（如将“做了论文分类和候选表”表述为“支撑方案选型”）不算幻觉；'
        '但凭空多出具体数字、未提及的工具/模型、未提及的用户数或收入提升，必须标出！\n'
        '只输出严格JSON。'
    )
    user_4b = (
        f"【事实白名单】\n{whitelist_text}\n\n"
        f"【待核查的改写条目】\n{bullets_for_check}\n\n"
        "请逐条核查并输出严格JSON：\n"
        "{\n"
        '  "checks": [\n'
        '    {\n'
        '      "index": 0,\n'
        '      "is_grounded": true,\n'
        '      "risk_flags": [\n'
        '        {"phrase": "疑似编造的具体短语", "reason": "白名单中未提及该信息"}\n'
        '      ]\n'
        '    }\n'
        '  ]\n'
        "}"
    )
    try:
        r4b = chat_json(sys_4b, user_4b, temperature=0.05, max_tokens=1200)
        check_map = {int(c.get('index', -1)): c for c in (r4b.get('checks') or [])}
    except Exception:
        check_map = {}

    whitelist_nums = _extract_numbers(whitelist_text)
    total_flags = 0
    for idx, b in enumerate(bullets):
        label = str(b.get('label') or '核心工作').strip()
        text = str(b.get('text') or '').strip()
        b['label'] = label
        b['text'] = text
        b['sources'] = [str(s) for s in (b.get('sources') or ['原简历'])]
        b['jd_keywords_hit'] = [str(k) for k in (b.get('jd_keywords_hit') or [])]
        b['style_check'] = check_style_compliance(label, text)

        raw_flags = list((check_map.get(idx) or {}).get('risk_flags') or [])
        # Filter out Fact-Checker false positives deterministically:
        # phrase must actually appear in the rewritten bullet AND must NOT already appear verbatim in whitelist
        flags = []
        wl_lower = whitelist_text.lower()
        txt_lower = text.lower()
        for fl in raw_flags:
            phrase = str(fl.get('phrase') or '').strip()
            if not phrase:
                continue
            if phrase.lower() not in txt_lower:
                continue
            if phrase.lower() in wl_lower:
                continue
            flags.append({'phrase': phrase, 'reason': str(fl.get('reason') or '白名单中未提及该信息')})

        # Deterministic numeric grounding guardrail
        bullet_nums = _extract_numbers(text)
        extra_nums = bullet_nums - whitelist_nums
        existing_phrases = {str(fl.get('phrase', '')) for fl in flags}
        for num in sorted(extra_nums):
            if not any(num in ep for ep in existing_phrases):
                flags.append({
                    'phrase': num,
                    'reason': f'规则核查：数字“{num}”未出现在原始事实白名单中，请确认是否属实',
                })
        b['risk_flags'] = flags
        b['is_grounded'] = len(flags) == 0
        total_flags += len(flags)

    return {
        'experience_id': experience.get('id'),
        'experience_title': experience.get('title'),
        'original_text': orig_text,
        'facts_whitelist': whitelist_lines,
        'rewritten_bullets': bullets,
        'interview_qa': interview_qa,
        'guardrail_summary': {
            'total_bullets': len(bullets),
            'grounded_bullets': sum(1 for b in bullets if b['is_grounded']),
            'total_flags': total_flags,
            'style_passed': sum(1 for b in bullets if b['style_check']['passed']),
        },
    }


# ============================================================
# Node 5: Conversational Resume Refinement (Fast Incremental Patch!)
# ============================================================
def chat_edit_resume(
    current_resume: dict,
    original_resume_text: str,
    jd_info: dict,
    extra_facts: list,
    instruction: str,
    chat_history: list = None,
):
    """
    Ultra-fast incremental JSON Patch refinement:
    LLM ONLY outputs the modified section(s) instead of re-printing the entire resume (~3-4x faster!).
    """
    import copy as _copy
    import json as _json

    whitelist = original_resume_text + '\n' + '\n'.join(
        f"{f.get('dimension', '')}: {f.get('fact', '')}" for f in (extra_facts or [])
    )
    whitelist_nums = _extract_numbers(whitelist)

    sys_p = (
        '你是专业克制的AI简历精修助手。为了极速响应，你只需要输出【增量补丁 patch】——'
        '只包含用户要求修改的字段，未修改的模块绝对不要重复输出！\n'
        '【红线】：\n'
        '1. 零幻觉：严禁编造原简历和当前简历中不存在的数据、项目或职责；若缺数据请在 reply 中提示用户补充。\n'
        '2. 小标题保持2-4字，表达精炼无套话。\n'
        '只输出严格JSON。'
    )
    recent_hist = '\n'.join(
        f"{h.get('role')}: {h.get('content')}" for h in (chat_history or [])[-4:]
    ) or '无'

    # Compact resume summary for prompt
    compact_curr = _json.dumps(current_resume, ensure_ascii=False)
    user_p = (
        f"【目标岗位】{jd_info.get('role_title', '')}（关键词：{'、'.join((jd_info.get('keywords') or [])[:6])}）\n"
        f"【当前简历JSON】\n{compact_curr[:2400]}\n"
        f"【近期对话】{recent_hist}\n"
        f"【用户本次指令】{instruction}\n\n"
        "请只输出被修改部分的增量补丁JSON（patch中未改的键直接省略，不要输出整份简历！）：\n"
        "{\n"
        '  "reply": "一句话说明改了什么（30字内）",\n'
        '  "changed_ids": ["education"|"skills"|"honors"|"exp_1"|"exp_2"],\n'
        '  "patch": {\n'
        '    "target_role": "仅改意向时填",\n'
        '    "education": ["仅改教育背景时填完整新数组"],\n'
        '    "honors_and_research": ["仅改科研荣誉时填完整新数组"],\n'
        '    "skills": [{"label": "2-4字", "text": "仅改技能时填"}],\n'
        '    "experience_updates": {\n'
        '      "exp_1": {"title": "可选", "bullets": [{"label": "2-4字", "text": "修改后的要点"}]}\n'
        '    },\n'
        '    "experience_order": ["仅调换经历顺序时填，如 exp_2, exp_1"]\n'
        '  }\n'
        "}"
    )
    data = chat_json(sys_p, user_p, temperature=0.2, max_tokens=1100)

    updated = _copy.deepcopy(current_resume)
    patch = data.get('patch') or {}
    changed_ids = list(data.get('changed_ids') or [])

    if patch.get('target_role'):
        updated['target_role'] = str(patch['target_role']).strip()
    if isinstance(patch.get('education'), list) and patch['education']:
        updated['education'] = patch['education']
        if 'education' not in changed_ids:
            changed_ids.append('education')
    if isinstance(patch.get('honors_and_research'), list) and patch['honors_and_research']:
        updated['honors_and_research'] = patch['honors_and_research']
        if 'honors' not in changed_ids:
            changed_ids.append('honors')
    if isinstance(patch.get('skills'), list) and patch['skills']:
        updated['skills'] = patch['skills']
        if 'skills' not in changed_ids:
            changed_ids.append('skills')

    exp_updates = patch.get('experience_updates') or {}
    if isinstance(exp_updates, dict):
        exp_map = {e.get('id'): e for e in (updated.get('experiences') or [])}
        for eid, upd in exp_updates.items():
            if eid in exp_map and isinstance(upd, dict):
                if upd.get('title'):
                    exp_map[eid]['title'] = upd['title']
                if isinstance(upd.get('bullets'), list) and upd['bullets']:
                    exp_map[eid]['bullets'] = upd['bullets']
                if eid not in changed_ids:
                    changed_ids.append(eid)

    exp_order = patch.get('experience_order')
    if isinstance(exp_order, list) and exp_order:
        exp_map = {e.get('id'): e for e in (updated.get('experiences') or [])}
        reordered = [exp_map[eid] for eid in exp_order if eid in exp_map]
        remaining = [e for e in (updated.get('experiences') or []) if e.get('id') not in set(exp_order)]
        if reordered:
            updated['experiences'] = reordered + remaining

    # Fallback if model returned legacy updated_resume instead of patch
    if not patch and isinstance(data.get('updated_resume'), dict):
        updated = data['updated_resume']

    # Deterministic numeric grounding check across updated experiences
    new_flags = []
    curr_nums = _extract_numbers(compact_curr)
    allowed_nums = whitelist_nums | curr_nums
    for exp in (updated.get('experiences') or []):
        for b in (exp.get('bullets') or []):
            b['style_check'] = check_style_compliance(b.get('label', ''), b.get('text', ''))
            extra = _extract_numbers(b.get('text', '')) - allowed_nums
            for n in sorted(extra):
                new_flags.append({'phrase': n, 'reason': f'新增数字“{n}”未在原简历或追问事实中出现，请核实'})

    return {
        'reply': str(data.get('reply') or '已按你的要求完成局部精修。').strip(),
        'changed_ids': [str(x) for x in changed_ids],
        'updated_resume': updated,
        'risk_flags': new_flags,
    }


# ============================================================
# Fast Parallel Path (2 Concurrent Lightweight Calls -> 2.5x~3x Faster!)
# ============================================================
def analyze_fast_text(resume_text: str, jd_text: str):
    """Run JD+Diagnosis and Demo Resume concurrently in 2 lean calls to slash latency."""
    from concurrent.futures import ThreadPoolExecutor

    def _task_jd_and_diag():
        sys_p = (
            '你是资深AI产品面试官。请快速拆解JD并评估候选人匹配度，只输出极简严格JSON，绝不废话。'
        )
        user_p = (
            f"【JD】\n{jd_text[:1500]}\n\n【简历】\n{resume_text[:2200]}\n\n"
            "输出严格JSON：\n"
            "{\n"
            '  "jd_info": {"role_title": "岗位名", "company_or_domain": "方向", "must_have": ["核心要求1","要求2","要求3"], "keywords": ["词1","词2","词3","词4","词5"], "domain_tone": "表达风格10字内"},\n'
            '  "match_score": 76,\n'
            '  "overall_summary": "1-2句简短总评（40字内）",\n'
            '  "gaps": [{"title": "4-6字标题", "detail": "20字内差距", "priority": "高"}]\n'
            "}"
        )
        return chat_json(sys_p, user_p, temperature=0.2, max_tokens=700)

    def _task_demo_resume():
        sys_p = (
            '你是零幻觉简历精修专家。严格基于原简历真实事实（禁止编造数字/项目/职责），'
            '输出精炼版整份简历JSON。小标题必须2-4字，每条正文55-85字，保留全部实习和项目经历。只输出严格JSON。'
        )
        user_p = (
            f"【目标岗位JD摘要】\n{jd_text[:900]}\n\n【原简历】\n{resume_text[:2400]}\n\n"
            "输出严格JSON：\n"
            "{\n"
            '  "name": "姓名",\n'
            '  "contact": "电话 | 邮箱",\n'
            '  "target_role": "目标岗位",\n'
            '  "education": ["教育1", "教育2"],\n'
            '  "experiences": [\n'
            '    {"id": "exp_1", "category": "实习经历|项目经历", "title": "名称｜角色", "period": "时间", "recommended": true, "gap_hint": "可深挖点15字内", "bullets": [{"label": "2-4字", "text": "55-85字真实精炼描述"}]}\n'
            '  ],\n'
            '  "honors_and_research": ["论文/软著/奖项"],\n'
            '  "skills": [{"label": "2-4字", "text": "精简技能"}]\n'
            "}"
        )
        return chat_json(sys_p, user_p, temperature=0.22, max_tokens=1500)

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_task_jd_and_diag)
        f2 = pool.submit(_task_demo_resume)
        diag_part = f1.result()
        demo = f2.result()

    jd_info = _normalize_jd(diag_part.get('jd_info') or {}, fallback_text=jd_text)
    exps = demo.get('experiences') or []
    for idx, exp in enumerate(exps):
        exp['id'] = exp.get('id') or f'exp_{idx + 1}'
        if not exp.get('original_text'):
            exp['original_text'] = ' '.join(f"{b.get('label', '')}：{b.get('text', '')}" for b in (exp.get('bullets') or []))
        for b in exp.get('bullets') or []:
            b['style_check'] = check_style_compliance(b.get('label', ''), b.get('text', ''))

    return {
        'jd_info': jd_info,
        'match_score': int(diag_part.get('match_score') or 74),
        'overall_summary': str(diag_part.get('overall_summary') or '').strip(),
        'gaps': (diag_part.get('gaps') or [])[:3],
        'demo_resume': demo,
    }


# ============================================================
# Node 6: Parallel Interview Prep Generator (3 Concurrent Calls -> 3-4x Faster!)
# ============================================================
def generate_interview_prep(final_resume: dict, jd_info: dict):
    import json as _json
    from concurrent.futures import ThreadPoolExecutor

    resume_brief = _json.dumps(final_resume, ensure_ascii=False)[:2200]
    role = jd_info.get('role_title', 'AI产品经理实习生')
    kws = '、'.join((jd_info.get('keywords') or [])[:6])

    angles = [
        ('项目深挖', '针对候选人最核心的一段实习或项目经历，追问方案权衡与真实落地细节'),
        ('业务思维', '结合目标岗位业务场景，考察候选人如何发现用户痛点并把技术转化为产品价值'),
        ('评测边界', '考察候选人对AI模型能力边界、评测标准或Badcase复盘迭代的真实理解'),
    ]

    def _gen_one(tag, angle_desc):
        sys_p = (
            '你是温和专业的大厂一线面试官。请严格基于候选人真实简历出1道高频面试题并给出参考范例，'
            '严禁编造简历中不存在的经历或数字。只输出严格JSON。'
        )
        user_p = (
            f"目标岗位：{role}（关键词：{kws}）\n"
            f"出题维度：{tag}（{angle_desc}）\n"
            f"候选人简历：{resume_brief}\n\n"
            "输出严格JSON：\n"
            "{\n"
            f'  "tag": "{tag}",\n'
            '  "question": "具体直接的面试发问（35字内）",\n'
            '  "intent": "面试官真实考察点（22字内）",\n'
            '  "anchor": "1) ... 2) ... 3) ...（55字内答题骨架）",\n'
            '  "sample_answer": "第一人称口语化高分回答示例（110-150字，自然真诚，完全基于真实简历）"\n'
            "}"
        )
        q = chat_json(sys_p, user_p, temperature=0.35, max_tokens=650)
        q['tag'] = tag
        return q

    with ThreadPoolExecutor(max_workers=3) as pool:
        futs = [pool.submit(_gen_one, tag, desc) for tag, desc in angles]
        qs = [f.result() for f in futs]

    return {'questions': qs}


# ============================================================
# Node 7: Interactive Interview Coach Chat (Step 3 Right Pane)
# ============================================================
def _build_coach_messages(final_resume: dict, jd_info: dict, questions: list, history: list, user_msg: str):
    import json as _json
    q_summary = '\n'.join(
        f"Q{i+1}[{q.get('tag')}]: {q.get('question')}" for i, q in enumerate(questions or [])
    )
    sys_p = (
        '你是温暖专业、实战经验丰富的AI面试教练“小真”。\n'
        '用户正在准备目标岗位面试，请基于候选人的真实简历与当前押题清单直接回应用户的提问。\n'
        '规则：\n'
        '1. 如果用户让你改写/优化某道题的回答，给出自然口语化、可直接背诵的第一人称版本（绝不编造候选人没做过的经历或数据）。\n'
        '2. 如果用户让你模拟追问或点评回答，像真实友好的一线面试官一样指出亮点与1-2个可立刻改进的点。\n'
        '3. 回答清晰有条理，控制在220字以内，避免长篇大论。'
    )
    context_msg = (
        f"【目标岗位】{jd_info.get('role_title', '')}\n"
        f"【当前押题】\n{q_summary}\n"
        f"【候选人真实简历】\n{_json.dumps(final_resume, ensure_ascii=False)[:1800]}"
    )
    messages = [
        {'role': 'system', 'content': sys_p},
        {'role': 'user', 'content': f'背景参考（无需复述）：\n{context_msg}'},
        {'role': 'assistant', 'content': '好的，我已熟悉你的真实简历和这几道押题，请随时提问！'},
    ]
    for h in (history or [])[-6:]:
        role = 'assistant' if h.get('role') == 'assistant' else 'user'
        messages.append({'role': role, 'content': str(h.get('content') or '')})
    messages.append({'role': 'user', 'content': user_msg})
    return messages


def interview_coach_chat(final_resume: dict, jd_info: dict, questions: list, history: list, user_msg: str):
    from core.llm_client import chat_completion
    messages = _build_coach_messages(final_resume, jd_info, questions, history, user_msg)
    reply = chat_completion(messages, temperature=0.35, max_tokens=550, timeout=45)
    return {'reply': reply.strip()}


def interview_coach_chat_stream(final_resume: dict, jd_info: dict, questions: list, history: list, user_msg: str):
    from core.llm_client import chat_completion_stream
    messages = _build_coach_messages(final_resume, jd_info, questions, history, user_msg)
    yield from chat_completion_stream(messages, temperature=0.35, max_tokens=550, timeout=60)


# ============================================================
# Baseline V1 (Single-Prompt Naive Rewrite — for Eval Comparison!)
# ============================================================
def baseline_v1_rewrite(original_text: str, jd_text: str):
    """Single-prompt naive rewrite used ONLY in eval/run_eval.py to benchmark V1 vs V2."""
    sys_p = '你是一个简历优化助手，请根据目标岗位JD帮用户把经历写得更有竞争力、更像目标岗位专家。只输出严格JSON。'
    user_p = (
        f"目标JD：{jd_text}\n原经历：{original_text}\n\n"
        '请输出JSON：{"bullets": [{"label": "小标题", "text": "优化后的经历描述"}]}'
    )
    return chat_json(sys_p, user_p, temperature=0.65, max_tokens=1200)
