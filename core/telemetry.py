import json
import os
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.getenv('VERCEL') or os.getenv('AWS_LAMBDA_FUNCTION_NAME'):
    LOG_DIR = '/tmp/truefit_logs'
else:
    LOG_DIR = os.path.join(BASE_DIR, 'logs')
LOG_FILE = os.path.join(LOG_DIR, 'events.jsonl')


def log_event(event_type: str, session_id: str = '', payload: dict = None):
    record = {
        'ts': datetime.now().isoformat(timespec='seconds'),
        'event': event_type,
        'session_id': session_id,
        'payload': payload or {},
    }
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        with open(LOG_FILE, 'a', encoding='utf-8') as f:
            f.write(json.dumps(record, ensure_ascii=False) + '\n')
    except OSError:
        pass
    return record


def get_metrics_summary():
    if not os.path.exists(LOG_FILE):
        return {
            'total_sessions': 0,
            'jd_parsed': 0,
            'demo_generated': 0,
            'interview_turns': 0,
            'skips': 0,
            'rewrites_done': 0,
            'flags_triggered': 0,
            'copies_or_exports': 0,
            'adoption_rate': 0.0,
            'feedback_count': 0,
            'avg_rating': 0.0,
            'recent_feedbacks': [],
        }
    sessions = set()
    counts = {
        'jd_parsed': 0,
        'demo_generated': 0,
        'interview_turns': 0,
        'skips': 0,
        'rewrites_done': 0,
        'flags_triggered': 0,
        'copies_or_exports': 0,
    }
    adopted_sessions = set()
    rewrite_sessions = set()
    ratings = []
    recent_feedbacks = []
    with open(LOG_FILE, 'r', encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except Exception:
                continue
            sid = rec.get('session_id')
            if sid:
                sessions.add(sid)
            ev = rec.get('event', '')
            pl = rec.get('payload') or {}
            if ev == 'parse_jd':
                counts['jd_parsed'] += 1
            elif ev == 'generate_demo':
                counts['demo_generated'] += 1
            elif ev == 'interview_turn':
                counts['interview_turns'] += 1
                if pl.get('skipped'):
                    counts['skips'] += 1
            elif ev == 'grounded_rewrite':
                counts['rewrites_done'] += 1
                if sid:
                    rewrite_sessions.add(sid)
                counts['flags_triggered'] += int(pl.get('flag_count', 0))
            elif ev in ('copy_rewrite', 'export_pdf', 'copy_demo'):
                counts['copies_or_exports'] += 1
                if sid:
                    adopted_sessions.add(sid)
            elif ev == 'user_feedback':
                rt = pl.get('rating')
                if isinstance(rt, (int, float)) and 1 <= rt <= 5:
                    ratings.append(float(rt))
                recent_feedbacks.append({
                    'ts': rec.get('ts', ''),
                    'rating': rt,
                    'tags': pl.get('tags') or [],
                    'comment': str(pl.get('comment') or '').strip(),
                })

    denom = max(len(rewrite_sessions), counts['demo_generated'], 1)
    adoption = round(len(adopted_sessions) / denom * 100, 1) if adopted_sessions else 0.0
    avg_rating = round(sum(ratings) / len(ratings), 2) if ratings else 0.0
    return {
        'total_sessions': len(sessions),
        **counts,
        'adoption_rate': adoption,
        'feedback_count': len(recent_feedbacks),
        'avg_rating': avg_rating,
        'recent_feedbacks': recent_feedbacks[-5:][::-1],
    }
