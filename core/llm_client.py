import base64
import json
import os
import re
import time
import httpx
from dotenv import load_dotenv

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
load_dotenv(os.path.join(BASE_DIR, '.env'))


class LLMError(RuntimeError):
    pass


def get_config():
    return {
        'api_key': os.getenv('ZHIPU_API_KEY', '').strip(),
        'base_url': os.getenv('ZHIPU_BASE_URL', 'https://open.bigmodel.cn/api/paas/v4').rstrip('/'),
        'text_model': os.getenv('TEXT_MODEL', 'glm-4-flash').strip(),
        'vision_model': os.getenv('VISION_MODEL', 'glm-4v-flash').strip(),
    }


def _extract_json_str(text: str) -> str:
    if not text:
        return '{}'
    text = text.strip()
    # Strip markdown code blocks
    m = re.search(r'```(?:json)?\s*([\s\S]*?)```', text)
    if m:
        text = m.group(1).strip()
    # Locate outermost JSON object or array
    start_obj = text.find('{')
    start_arr = text.find('[')
    starts = [s for s in (start_obj, start_arr) if s != -1]
    if not starts:
        return text
    start = min(starts)
    end_char = '}' if text[start] == '{' else ']'
    end = text.rfind(end_char)
    if end != -1 and end > start:
        return text[start:end + 1]
    return text[start:]


def parse_json_safe(text: str):
    raw = _extract_json_str(text)
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        # Remove common trailing commas before } or ]
        cleaned = re.sub(r',\s*([}\]])', r'\1', raw)
        # Fix common glm-4-flash quirk: unescaped ["原简历", ...] appended inside "text" value
        cleaned = re.sub(r'\["[^"\]]+"(?:,\s*"[^"\]]+")*\]\s*"(\s*,)', r'"\1', cleaned)
        return json.loads(cleaned)


def chat_completion(messages, model=None, temperature=0.3, max_tokens=2048, timeout=60):
    cfg = get_config()
    if not cfg['api_key']:
        raise LLMError('未配置 ZHIPU_API_KEY，请检查 TrueFit/.env 文件')

    use_model = model or cfg['text_model']
    url = f"{cfg['base_url']}/chat/completions"
    headers = {
        'Authorization': f"Bearer {cfg['api_key']}",
        'Content-Type': 'application/json',
    }
    payload = {
        'model': use_model,
        'messages': messages,
        'temperature': temperature,
        'max_tokens': max_tokens,
    }

    last_err = None
    for attempt in range(2):
        try:
            with httpx.Client(timeout=timeout) as client:
                resp = client.post(url, headers=headers, json=payload)
            if resp.status_code == 200:
                data = resp.json()
                return data['choices'][0]['message']['content']
            last_err = f"HTTP {resp.status_code}: {resp.text[:300]}"
            if resp.status_code in (429, 500, 502, 503, 504):
                time.sleep(1.5 * (attempt + 1))
                continue
            break
        except Exception as e:
            last_err = str(e)
            time.sleep(1.0)
    raise LLMError(f'模型调用失败 ({use_model}): {last_err}')


def chat_json(system_prompt: str, user_prompt: str, temperature=0.25, max_tokens=2400):
    messages = [
        {'role': 'system', 'content': system_prompt},
        {'role': 'user', 'content': user_prompt},
    ]
    last_raw = ''
    for attempt in range(2):
        raw = chat_completion(messages, temperature=temperature, max_tokens=max_tokens)
        last_raw = raw
        try:
            return parse_json_safe(raw)
        except Exception:
            # Retry with explicit JSON repair instruction
            messages.append({'role': 'assistant', 'content': raw})
            messages.append({
                'role': 'user',
                'content': '上面输出不是合法的严格 JSON。请只输出纯 JSON 对象，不要包含任何解释文字或注释。'
            })
    raise LLMError(f'JSON 解析失败，原始返回：{last_raw[:400]}')


def chat_completion_stream(messages, model=None, temperature=0.35, max_tokens=550, timeout=60):
    """Yield incremental text deltas via OpenAI-compatible SSE streaming (TTFT ~1s)."""
    cfg = get_config()
    if not cfg['api_key']:
        raise LLMError('未配置 ZHIPU_API_KEY，请检查 TrueFit/.env 文件')

    use_model = model or cfg['text_model']
    url = f"{cfg['base_url']}/chat/completions"
    headers = {
        'Authorization': f"Bearer {cfg['api_key']}",
        'Content-Type': 'application/json',
    }
    payload = {
        'model': use_model,
        'messages': messages,
        'temperature': temperature,
        'max_tokens': max_tokens,
        'stream': True,
    }
    with httpx.Client(timeout=timeout) as client:
        with client.stream('POST', url, headers=headers, json=payload) as resp:
            if resp.status_code != 200:
                body = resp.read().decode('utf-8', errors='ignore')[:300]
                raise LLMError(f'流式调用失败 ({use_model}): HTTP {resp.status_code} {body}')
            for line in resp.iter_lines():
                if not line:
                    continue
                if line.startswith('data:'):
                    data_str = line[5:].strip()
                    if data_str == '[DONE]':
                        break
                    try:
                        chunk = json.loads(data_str)
                        delta = (chunk.get('choices') or [{}])[0].get('delta', {}).get('content')
                        if delta:
                            yield delta
                    except Exception:
                        continue


def vision_extract(image_bytes: bytes, mime_type: str, prompt: str):
    cfg = get_config()
    b64 = base64.b64encode(image_bytes).decode('utf-8')
    data_uri = f'data:{mime_type};base64,{b64}'
    messages = [
        {
            'role': 'user',
            'content': [
                {'type': 'image_url', 'image_url': {'url': data_uri}},
                {'type': 'text', 'text': prompt},
            ],
        }
    ]
    return chat_completion(messages, model=cfg['vision_model'], temperature=0.1, max_tokens=1024, timeout=75)
