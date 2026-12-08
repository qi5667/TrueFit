import json
import os
import traceback
from flask import Flask, Response, jsonify, request, send_from_directory, stream_with_context
from core.llm_client import get_config, LLMError
from core.parsers import extract_resume_file, normalize_image_for_vlm
from core.pipeline import (
    parse_jd_from_image,
    parse_jd_from_text,
    diagnose_and_generate_demo,
    analyze_fast_text,
    interview_next_step,
    grounded_rewrite_and_verify,
    chat_edit_resume,
    generate_interview_prep,
    interview_coach_chat,
    interview_coach_chat_stream,
)
from core.telemetry import log_event, get_metrics_summary

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, 'static')

app = Flask(__name__, static_folder=STATIC_DIR, static_url_path='/static')
app.config['MAX_CONTENT_LENGTH'] = 12 * 1024 * 1024  # 12MB upload cap


@app.route('/')
def index():
    return send_from_directory(STATIC_DIR, 'index.html')


@app.route('/api/health', methods=['GET'])
def health():
    cfg = get_config()
    return jsonify({
        'ok': True,
        'configured': bool(cfg['api_key']),
        'text_model': cfg['text_model'],
        'vision_model': cfg['vision_model'],
    })


@app.route('/api/sample-preset', methods=['GET'])
def sample_preset():
    return jsonify({
        'resume_text': (
            '林同学｜联系电话：13800138000｜邮箱：lin@example.com\n'
            '教育背景\n'
            '2025.09-至今 某985高校 硕士 计算机科学与技术（GPA 3.7/4.0）\n'
            '2021.09-2025.06 某985高校 本科 数据科学与大数据技术（GPA 3.6/4.0）\n'
            '实习经历\n'
            '2026.07-2026.10 某车企研究院｜自动驾驶算法实习生\n'
            '- 参与自动驾驶论文分类，梳理Sparse4D/SparseDrive时序感知与预测接口，从开源完整度和适配成本比较候选方案，输出HTML技术谱系。\n'
            '- 完成DiffusionDrive双卡训练，在6019条验证样本上获得开环L2 Avg=0.634m、碰撞率0.112%；补充他车预测与GT匹配分析，生成18张场景对照图。\n'
            '- 参与座舱多任务感知模型训练，针对跨车型视场差异做Safe Region Crop裁剪增强，使用mAP与F1评估效果。\n'
            '项目经历\n'
            '2025.07-2026.01 作物叶部虫害识别系统｜核心算法成员\n'
            '- 清洗增强IP102数据，构建ResNet预筛与改进YOLOv8n双阶段模型，消融实验mAP50达90.9%；基于Flask开发Web识别系统，获软著。\n'
            '个人技能\n'
            '熟悉Python、Linux、Excel；使用Codex、Claude等AI工具；CET-6。'
        ),
        'jd_text': (
            '岗位：AI产品经理实习生（Agent与评测方向）\n'
            '岗位职责：\n'
            '1. 参与AI-Native产品/Agent平台的功能调研、方案设计与效果评测，推动模型能力在真实业务场景落地。\n'
            '2. 负责构建评测数据集与效果评估指标体系，深入开展Badcase归因分析，协同算法与研发团队迭代优化。\n'
            '3. 理解大模型与多模态能力边界，收集用户反馈并转化为清晰的产品需求文档与原型方案。\n'
            '任职要求：\n'
            '1. 计算机、人工智能或相关专业优先，熟练使用Python及主流AI Coding工具（如Cursor/Claude/Codex）。\n'
            '2. 具备良好的逻辑思维、结构化表达能力与数据敏感度；有模型评测或AI项目落地经验者优先。'
        ),
    })


@app.route('/api/instant-demo', methods=['GET'])
def instant_demo():
    """Pre-warmed zero-wait demo payload so first-time visitors experience the full workspace in <0.3s."""
    preset = sample_preset().get_json()
    return jsonify({
        'ok': True,
        'resume_text': preset['resume_text'],
        'jd_text': preset['jd_text'],
        'jd_info': {
            'role_title': 'AI 产品经理实习生（Agent与评测方向）',
            'company_or_domain': 'AI-Native / Agent 平台',
            'must_have': ['AI产品功能调研与方案设计', '模型评测数据集与指标体系', '熟练使用Python及AI Coding工具'],
            'keywords': ['AI产品', 'Agent评测', 'Badcase归因', '模型边界', 'Python', 'AI Coding'],
            'domain_tone': '产品业务视角 + 扎实模型评测边界',
            'raw_jd_text': preset['jd_text'],
        },
        'match_score': 78,
        'overall_summary': '你的技术底座、车企评测与系统落地经验非常扎实；只需把“算法复现”转译为“选型决策与产品闭环”，并补足业务痛点视角即可明显提分。',
        'gaps': [
            {'title': '产品视角偏弱', 'detail': '实习描述偏重训练复现，建议前置选型决策与例会迭代价值', 'priority': '高'},
            {'title': '缺用户痛点叙事', 'detail': '项目经历可补充“为什么做”的真实使用场景与权衡逻辑', 'priority': '中'},
        ],
        'demo_resume': {
            'name': '林同学',
            'contact': '13800138000 | lin@example.com',
            'target_role': 'AI 产品经理实习生',
            'education': [
                '2025.09 - 至今  某985高校｜计算机科学与技术 硕士（GPA 3.7/4.0）',
                '2021.09 - 2025.06  某985高校｜数据科学与大数据技术 本科（GPA 3.6/4.0）',
            ],
            'experiences': [
                {
                    'id': 'exp_1',
                    'category': '实习经历',
                    'title': '某车企研究院｜自动驾驶算法实习生',
                    'period': '2026.07 - 2026.10',
                    'original_text': '参与自动驾驶论文分类，梳理Sparse4D/SparseDrive时序感知与预测接口，从开源完整度和适配成本比较候选方案，输出HTML技术谱系。完成DiffusionDrive双卡训练，在6019条验证样本上获得开环L2 Avg=0.634m、碰撞率0.112%；补充他车预测与GT匹配分析，生成18张场景对照图。参与座舱多任务感知模型训练，针对跨车型视场差异做Safe Region Crop裁剪增强，使用mAP与F1评估效果。',
                    'recommended': True,
                    'gap_hint': '可深挖：调研决策如何影响团队选型、例会反馈迭代细节',
                    'bullets': [
                        {'label': '方案选型', 'text': '面向预测模块选型，梳理Sparse4D/SparseDrive感知与预测接口，从开源完整度与适配成本对比候选方案，并输出HTML技术谱系支撑团队调研决策。'},
                        {'label': '评测迭代', 'text': '完成DiffusionDrive双卡训练，在6019条样本上测得开环L2 Avg=0.634m、碰撞率0.112%；补充他车预测与GT匹配分析，输出18张场景对照图辅助定位问题。'},
                        {'label': '座舱适配', 'text': '参与车内多任务感知训练，针对跨车型视场差异推进Safe Region Crop裁剪增强，结合mAP与F1评估泛化效果。'},
                    ],
                },
                {
                    'id': 'exp_2',
                    'category': '项目经历',
                    'title': '作物叶部虫害智能识别系统｜核心算法与系统实现',
                    'period': '2025.07 - 2026.01',
                    'original_text': '清洗增强IP102数据，构建ResNet预筛与改进YOLOv8n双阶段模型，消融实验mAP50达90.9%；基于Flask开发Web识别系统，获软著。',
                    'recommended': False,
                    'gap_hint': '可深挖：田间误检痛点与双阶段方案权衡',
                    'bullets': [
                        {'label': '系统落地', 'text': '针对田间复杂背景误检痛点，清洗增强IP102数据，构建ResNet预筛与改进YOLOv8n双阶段模型，消融实验mAP50达90.9%；基于Flask封装Web识别系统并获软件著作权。'},
                    ],
                },
            ],
            'honors_and_research': ['软件著作权《作物叶部虫害识别系统V1.0》'],
            'skills': [
                {'label': 'AI与评测', 'text': '理解视觉与多任务模型评测方法及部署约束；熟练使用Codex、Claude等AI Coding工具提效。'},
                {'label': '技术与语言', 'text': '熟悉Python、Linux、Excel；CET-6。'},
            ],
        },
    })


@app.route('/api/parse-resume', methods=['POST'])
def api_parse_resume():
    try:
        if 'file' not in request.files:
            return jsonify({'error': '未检测到上传文件'}), 400
        f = request.files['file']
        raw = f.read()
        text = extract_resume_file(f.filename, raw)
        if not text.strip():
            return jsonify({'error': '文件内容为空或未能提取文本，请尝试直接粘贴简历文本'}), 400
        return jsonify({
            'ok': True,
            'filename': f.filename,
            'resume_text': text.strip(),
            'char_count': len(text.strip()),
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 400


@app.route('/api/parse-jd', methods=['POST'])
def api_parse_jd():
    try:
        session_id = request.form.get('session_id') or (request.get_json(silent=True) or {}).get('session_id', '')
        if 'file' in request.files and request.files['file'].filename:
            f = request.files['file']
            img_bytes, mime = normalize_image_for_vlm(f.read())
            jd_info = parse_jd_from_image(img_bytes, mime)
            log_event('parse_jd', session_id, {'mode': 'image', 'role': jd_info['role_title']})
            return jsonify({'ok': True, 'mode': 'image', 'jd_info': jd_info})

        body = request.get_json(silent=True) or {}
        jd_text = (body.get('jd_text') or request.form.get('jd_text') or '').strip()
        if not jd_text:
            return jsonify({'error': '请上传 JD 截图或输入 JD 文本'}), 400
        jd_info = parse_jd_from_text(jd_text)
        log_event('parse_jd', session_id, {'mode': 'text', 'role': jd_info['role_title']})
        return jsonify({'ok': True, 'mode': 'text', 'jd_info': jd_info})
    except LLMError as e:
        return jsonify({'error': str(e)}), 502
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': f'JD解析失败：{e}'}), 500


@app.route('/api/analyze-fast', methods=['POST'])
def api_analyze_fast():
    """Fast single-LLM-call endpoint for text JD + resume (cuts wait time by ~50%)."""
    try:
        body = request.get_json(force=True)
        session_id = body.get('session_id', '')
        resume_text = (body.get('resume_text') or '').strip()
        jd_text = (body.get('jd_text') or '').strip()
        if not resume_text or not jd_text:
            return jsonify({'error': '缺少简历内容或 JD 文本'}), 400
        res = analyze_fast_text(resume_text, jd_text)
        log_event('generate_demo', session_id, {
            'mode': 'fast_text',
            'role': res['jd_info'].get('role_title'),
            'match_score': res['match_score'],
        })
        return jsonify({'ok': True, **res})
    except LLMError as e:
        return jsonify({'error': str(e)}), 502
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': f'快速诊断失败：{e}'}), 500


@app.route('/api/diagnose-demo', methods=['POST'])
def api_diagnose_demo():
    try:
        body = request.get_json(force=True)
        session_id = body.get('session_id', '')
        resume_text = (body.get('resume_text') or '').strip()
        jd_info = body.get('jd_info') or {}
        if not resume_text or not jd_info:
            return jsonify({'error': '缺少简历内容或 JD 信息'}), 400

        result = diagnose_and_generate_demo(resume_text, jd_info)
        log_event('generate_demo', session_id, {
            'role': jd_info.get('role_title'),
            'match_score': result['match_score'],
            'exp_count': len((result.get('demo_resume') or {}).get('experiences') or []),
        })
        return jsonify({'ok': True, **result})
    except LLMError as e:
        return jsonify({'error': str(e)}), 502
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': f'诊断与初稿生成失败：{e}'}), 500


@app.route('/api/interview/step', methods=['POST'])
def api_interview_step():
    try:
        body = request.get_json(force=True)
        session_id = body.get('session_id', '')
        experience = body.get('experience') or {}
        jd_info = body.get('jd_info') or {}
        history = body.get('history') or []
        skipped_dims = body.get('skipped_dimensions') or []
        extracted_facts = body.get('extracted_facts') or []
        user_reply = body.get('user_reply')
        skip_current = bool(body.get('skip_current', False))

        res = interview_next_step(
            experience=experience,
            jd_info=jd_info,
            history=history,
            skipped_dims=skipped_dims,
            extracted_facts=extracted_facts,
            user_reply=user_reply,
            skip_current=skip_current,
        )
        log_event('interview_turn', session_id, {
            'turn': res['turn'],
            'status': res['status'],
            'skipped': skip_current,
            'exp_id': experience.get('id'),
        })
        return jsonify({'ok': True, **res})
    except LLMError as e:
        return jsonify({'error': str(e)}), 502
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': f'追问流程出错：{e}'}), 500


@app.route('/api/rewrite', methods=['POST'])
def api_rewrite():
    try:
        body = request.get_json(force=True)
        session_id = body.get('session_id', '')
        experience = body.get('experience') or {}
        jd_info = body.get('jd_info') or {}
        extracted_facts = body.get('extracted_facts') or []
        skipped_dims = body.get('skipped_dimensions') or []

        res = grounded_rewrite_and_verify(
            experience=experience,
            jd_info=jd_info,
            extracted_facts=extracted_facts,
            skipped_dims=skipped_dims,
        )
        log_event('grounded_rewrite', session_id, {
            'exp_id': experience.get('id'),
            'bullet_count': res['guardrail_summary']['total_bullets'],
            'flag_count': res['guardrail_summary']['total_flags'],
        })
        return jsonify({'ok': True, **res})
    except LLMError as e:
        return jsonify({'error': str(e)}), 502
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': f'事实溯源改写失败：{e}'}), 500


@app.route('/api/chat-edit', methods=['POST'])
def api_chat_edit():
    try:
        body = request.get_json(force=True)
        session_id = body.get('session_id', '')
        current_resume = body.get('current_resume') or {}
        original_resume_text = body.get('original_resume_text') or ''
        jd_info = body.get('jd_info') or {}
        extra_facts = body.get('extra_facts') or []
        instruction = (body.get('instruction') or '').strip()
        chat_history = body.get('chat_history') or []
        if not instruction:
            return jsonify({'error': '请输入你想如何修改简历'}), 400

        res = chat_edit_resume(
            current_resume=current_resume,
            original_resume_text=original_resume_text,
            jd_info=jd_info,
            extra_facts=extra_facts,
            instruction=instruction,
            chat_history=chat_history,
        )
        log_event('chat_edit', session_id, {
            'instruction_len': len(instruction),
            'changed': res['changed_ids'],
            'flag_count': len(res['risk_flags']),
        })
        return jsonify({'ok': True, **res})
    except LLMError as e:
        return jsonify({'error': str(e)}), 502
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': f'对话改简历失败：{e}'}), 500


@app.route('/api/interview-prep', methods=['POST'])
def api_interview_prep():
    try:
        body = request.get_json(force=True)
        session_id = body.get('session_id', '')
        final_resume = body.get('final_resume') or {}
        jd_info = body.get('jd_info') or {}
        res = generate_interview_prep(final_resume, jd_info)
        log_event('interview_prep', session_id, {'q_count': len(res['questions'])})
        return jsonify({'ok': True, **res})
    except LLMError as e:
        return jsonify({'error': str(e)}), 502
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': f'面试题生成失败：{e}'}), 500


@app.route('/api/interview-chat', methods=['POST'])
def api_interview_chat():
    try:
        body = request.get_json(force=True)
        session_id = body.get('session_id', '')
        user_msg = (body.get('message') or '').strip()
        if not user_msg:
            return jsonify({'error': '请输入你的提问'}), 400
        res = interview_coach_chat(
            final_resume=body.get('final_resume') or {},
            jd_info=body.get('jd_info') or {},
            questions=body.get('questions') or [],
            history=body.get('history') or [],
            user_msg=user_msg,
        )
        log_event('interview_chat', session_id, {'msg_len': len(user_msg)})
        return jsonify({'ok': True, **res})
    except LLMError as e:
        return jsonify({'error': str(e)}), 502
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': f'面试教练对话失败：{e}'}), 500


@app.route('/api/interview-chat-stream', methods=['POST'])
def api_interview_chat_stream():
    body = request.get_json(force=True)
    session_id = body.get('session_id', '')
    user_msg = (body.get('message') or '').strip()
    if not user_msg:
        return jsonify({'error': '请输入你的提问'}), 400

    log_event('interview_chat', session_id, {'msg_len': len(user_msg), 'stream': True})

    def generate():
        try:
            for chunk in interview_coach_chat_stream(
                final_resume=body.get('final_resume') or {},
                jd_info=body.get('jd_info') or {},
                questions=body.get('questions') or [],
                history=body.get('history') or [],
                user_msg=user_msg,
            ):
                yield f"data: {json.dumps({'delta': chunk}, ensure_ascii=False)}\n\n"
            yield "data: [DONE]\n\n"
        except Exception as e:
            yield f"data: {json.dumps({'error': str(e)}, ensure_ascii=False)}\n\n"

    return Response(stream_with_context(generate()), mimetype='text/event-stream')


@app.route('/api/feedback', methods=['POST'])
def api_feedback():
    body = request.get_json(silent=True) or {}
    rating = body.get('rating')
    comment = str(body.get('comment') or '').strip()
    tags = [str(t).strip() for t in (body.get('tags') or []) if str(t).strip()][:5]
    if rating is None and not comment:
        return jsonify({'error': '请至少选择评分或写一句反馈'}), 400
    log_event(
        event_type='user_feedback',
        session_id=str(body.get('session_id') or ''),
        payload={'rating': rating, 'tags': tags, 'comment': comment},
    )
    return jsonify({'ok': True})


@app.route('/api/telemetry', methods=['POST'])
def api_telemetry():
    body = request.get_json(silent=True) or {}
    log_event(
        event_type=str(body.get('event') or 'custom'),
        session_id=str(body.get('session_id') or ''),
        payload=body.get('payload') or {},
    )
    return jsonify({'ok': True})


@app.route('/api/metrics', methods=['GET'])
def api_metrics():
    return jsonify({'ok': True, 'metrics': get_metrics_summary()})


if __name__ == '__main__':
    port = int(os.getenv('PORT', 5050))
    print(f'TrueFit MVP running at http://127.0.0.1:{port}')
    app.run(host='127.0.0.1', port=port, debug=False)
