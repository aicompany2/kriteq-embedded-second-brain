"""Claude API calls made from this computer with this computer's own key.

The key is read locally, in this order, and never sent to the browser:
  1. environment variable ANTHROPIC_API_KEY
  2. key file  ~/.config/kriteq-datasheet-study/api_key  (written by --set-key)
  3. an `ant auth login` profile (the SDK finds it by itself)
"""
import getpass
import os
import pathlib
import stat

import anthropic

KEY_FILE = pathlib.Path(os.environ.get("XDG_CONFIG_HOME", pathlib.Path.home() / ".config")) / "kriteq-datasheet-study" / "api_key"

# USD per million tokens (Anthropic first-party prices, checked 2026-12-21).
MODELS = {
    "claude-haiku-5-5": {"label": "Haiku 5.5 · 가장 쌈", "input": 0.10, "output": 0.50, "fallback": False},
    "claude-sonnet-5-5": {"label": "Sonnet 5.5 · 권장", "input": 2.00, "output": 10.00, "fallback": True},
    "claude-opus-5-5": {"label": "Opus 5.5 · 가장 꼼꼼함", "input": 4.00, "output": 20.00, "fallback": True},
}


def set_key_interactively():
    key = getpass.getpass("Anthropic API 키 (입력은 화면에 보이지 않습니다): ").strip()
    if not key:
        print("키를 넣지 않아 그만둡니다.")
        return
    KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
    KEY_FILE.write_text(key + "\n", encoding="utf-8")
    try:
        KEY_FILE.chmod(stat.S_IRUSR | stat.S_IWUSR)  # 600: only this user can read it
    except OSError:
        pass
    print(f"저장했습니다: {KEY_FILE} (이 사용자만 읽을 수 있게 권한 600)")


def make_client():
    """Return (client, where the key came from). Never returns the key itself."""
    if os.environ.get("ANTHROPIC_API_KEY"):
        return anthropic.Anthropic(max_retries=2), "환경변수 ANTHROPIC_API_KEY"
    if KEY_FILE.exists():
        key = KEY_FILE.read_text(encoding="utf-8").strip()
        if key:
            return anthropic.Anthropic(api_key=key, max_retries=2), f"키 파일 {KEY_FILE}"
    try:
        return anthropic.Anthropic(max_retries=2), "ant auth login 프로필"
    except Exception:
        return None, "없음"


def check(client):
    """Free check: listing models costs nothing and proves the key works."""
    if client is None:
        return False, "키를 찾지 못했습니다."
    try:
        client.models.list(limit=1)
        return True, "키가 맞습니다."
    except Exception as e:  # noqa: BLE001
        return False, describe_error(e)


def describe_error(e):
    if isinstance(e, anthropic.AuthenticationError):
        return "API 키가 맞지 않습니다. 키를 다시 확인해 주세요."
    if isinstance(e, anthropic.PermissionDeniedError):
        return "이 키로는 이 모델을 쓸 수 없습니다."
    if isinstance(e, anthropic.RateLimitError):
        return "요청 한도에 걸렸습니다. 잠시 뒤 다시 시도해 주세요."
    if isinstance(e, anthropic.BadRequestError):
        msg = str(e)
        if "credit balance" in msg.lower():
            return "API 크레딧이 부족합니다. console.anthropic.com 결제 화면에서 충전해 주세요."
        return "요청이 거부되었습니다: " + msg
    if isinstance(e, anthropic.APIConnectionError):
        return "Anthropic API에 연결하지 못했습니다. 인터넷 연결을 확인해 주세요."
    if isinstance(e, anthropic.APIStatusError):
        return f"API 오류 ({e.status_code}): {e}"
    if "authentication" in str(e).lower() or "api_key" in str(e).lower():
        return "API 키를 찾지 못했습니다. 터미널에서 --set-key로 넣거나 ANTHROPIC_API_KEY를 설정해 주세요."
    return str(e)


def cost_of(model, usage):
    p = MODELS.get(model, MODELS["claude-sonnet-5-5"])
    g = lambda k: getattr(usage, k, 0) or 0  # noqa: E731
    return (g("input_tokens") * p["input"] + g("cache_creation_input_tokens") * p["input"] * 1.25
            + g("cache_read_input_tokens") * p["input"] * 0.1 + g("output_tokens") * p["output"]) / 1e6


def usage_dict(usage):
    return {k: getattr(usage, k, 0) or 0 for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")}


class Refused(Exception):
    pass


def run(client, model, system, user, schema=None, effort="medium", on_text=None, should_stop=None):
    """One streamed request. Returns (text, message, cost)."""
    params = dict(
        model=model,
        max_tokens=64000,
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": user}],
        output_config={"effort": effort, **({"format": {"type": "json_schema", "schema": schema}} if schema else {})},
    )
    if MODELS.get(model, {}).get("fallback"):
        # Server-side refusal fallback: if a safety classifier declines, the API
        # re-runs the request on a fallback model inside the same call.
        ctx = client.beta.messages.stream(**params, betas=["server-side-fallback-2026-07-01"], fallbacks="default")
    else:
        ctx = client.messages.stream(**params)
    with ctx as stream:
        for t in stream.text_stream:
            if on_text:
                on_text(t)
            if should_stop and should_stop():
                raise InterruptedError("stopped")
        message = stream.get_final_message()
    if message.stop_reason == "refusal":
        raise Refused("모델이 이 요청을 거절했습니다. 다른 구간이나 다른 모델로 시도해 주세요.")
    text = "".join(b.text for b in message.content if getattr(b, "type", "") == "text")
    return text, message, cost_of(model, message.usage)
