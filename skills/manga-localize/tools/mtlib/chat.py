"""One call to the reader model: a prompt and one picture to the endpoint's /chat/completions.

`secondread`, `readback` and the translation check each had this loop written out, and all three retried a
call that had timed out at once, and logged only the attempt that was answered. A call that times out has been
sent: the model may have done the work, and the endpoint may charge for it. So the loop lives here once.

  - Up to four attempts. The gateway serves the reader from more than one backend, and one of them refuses
    "max_tokens" ("use max_completion_tokens instead") while another takes it, so the two names take turns.
  - Between attempts it waits: a short, growing pause after a call that got no answer, a longer one after a
    rate limit or a busy server. A refused parameter (HTTP 400) is retried at once under the other name.
  - Every attempt that may have been charged is one line in the usage log ($MT_USAGE_LOG, else
    work/image-calls.jsonl): the one that was answered, and every one that was sent in full and got no answer
    (a timeout while waiting, a connection dropped). An attempt the endpoint answered with an error, or that
    never reached it, is not logged: nothing was done for it.
  - An answer is returned as it came, readable or not. It was paid for, so it is never asked for again here;
    the caller says what was wrong with it.
"""
from __future__ import annotations

import base64
import json
import os
import time
import urllib.error
import urllib.request

from .model import endpoint

ATTEMPTS = 4
RETRY_HTTP = (400, 429, 500, 502, 503)


class ChatError(RuntimeError):
    """No attempt was answered. The message is the last reason."""


def log_call(kind: str, model: str, seconds: float, usage=None, **more) -> None:
    """One line per call that may have been charged, so a run's cost can be added up. Never fatal."""
    try:
        path = os.environ.get("MT_USAGE_LOG") or os.path.join("work", "image-calls.jsonl")
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "a") as fh:
            fh.write(json.dumps({"t": int(time.time()), "kind": kind, "model": model, "seconds": seconds, "usage": usage, **more}) + "\n")
    except Exception:  # noqa: BLE001
        pass


def ask(model: str, prompt: str, jpeg: bytes, timeout: int, kind: str, max_tokens: int = 6000) -> tuple[dict, float]:
    """The endpoint's whole answer and the seconds it took. An answer that is not a JSON object comes back as
    {"unreadable_body": text}. Raises ChatError when no attempt was answered."""
    base, key = endpoint()
    body = {"model": model, "max_tokens": max_tokens,
            "messages": [{"role": "user", "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()}}]}]}
    why = ""
    for attempt in range(ATTEMPTS):
        b = dict(body)
        if attempt % 2:
            b["max_completion_tokens"] = b.pop("max_tokens")
        req = urllib.request.Request(base + "/chat/completions", data=json.dumps(b).encode(),
                                     headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        t0, wait = time.time(), 0.0
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:                 # answered, with an error: nothing was done for it
            why = f"HTTP {e.code}: " + e.read().decode("utf-8", "replace")[:300].replace("\n", " ")
            if e.code not in RETRY_HTTP:
                break
            wait = 0.0 if e.code == 400 else 5.0 * (attempt + 1)    # a rate limit or a busy server: do not hammer it
        except urllib.error.URLError as e:                  # it never got there (refused, no such host, no route)
            why = f"{type(e.reason).__name__ if isinstance(e.reason, BaseException) else 'URLError'}: {e.reason}"
            wait = 2.0 * 2 ** attempt
        except Exception as e:  # noqa: BLE001              # sent in full and not answered: it may have been charged
            seconds = round(time.time() - t0, 1)
            why = f"{type(e).__name__}: {e}" + (f" (after {seconds:g} s; the limit is --timeout {timeout})" if isinstance(e, TimeoutError) else "")
            log_call(kind, model, seconds, answered=False, why=why[:200])
            wait = 2.0 * 2 ** attempt
        else:
            seconds = round(time.time() - t0, 1)
            try:
                reply = json.loads(raw)
            except ValueError:
                reply = None
            if not isinstance(reply, dict):                 # the call was made and may have been charged: keep what came back
                reply = {"unreadable_body": raw.decode("utf-8", "replace")}
            log_call(kind, model, seconds, reply.get("usage"))
            return reply, seconds
        if wait and attempt < ATTEMPTS - 1:
            time.sleep(wait)
    raise ChatError(why or "no reply")


def text_of(reply: dict) -> str:
    """The text of an answer; empty for one that has none (an unreadable body, a refusal with no content)."""
    try:
        text = reply["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        return ""
    if isinstance(text, list):
        text = "".join(p.get("text", "") for p in text if isinstance(p, dict))
    return text if isinstance(text, str) else ""
