import json
import os
from urllib.request import Request, urlopen


def configured():
    return bool(os.environ.get('FROSTBYTE_LLM_BASE_URL') and os.environ.get('FROSTBYTE_LLM_MODEL'))


def chat(messages, timeout=5):
    """Return the model's reply text, or None when no model is set up or the request fails."""
    if not configured():
        return None
    headers = {'Content-Type': 'application/json'}
    key = os.environ.get('FROSTBYTE_LLM_API_KEY')
    if key:
        headers['Authorization'] = f'Bearer {key}'
    body = json.dumps({'model': os.environ['FROSTBYTE_LLM_MODEL'], 'messages': messages}).encode()
    url = os.environ['FROSTBYTE_LLM_BASE_URL'].rstrip('/') + '/chat/completions'
    try:
        with urlopen(Request(url, data=body, headers=headers, method='POST'), timeout=timeout) as response:
            message = json.load(response)['choices'][0]['message']['content']
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return None
    return message.strip() if isinstance(message, str) and message.strip() else None
