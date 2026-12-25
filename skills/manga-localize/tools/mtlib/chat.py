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
import contextlib
import fcntl
import json
import os
import subprocess
import tempfile
import time
import urllib.error
import urllib.request

from . import way
from .model import endpoint

ATTEMPTS = 4
RETRY_HTTP = (400, 429, 500, 502, 503)
STAND_IN = {"gpt-6.1-sol": "gpt-6.2-sol", "gpt-6.2-sol": "gpt-6-sol"}
_BUSY: set = set()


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


def _ask_one(model: str, prompt: str, jpeg: bytes, timeout: int, kind: str, max_tokens: int = 6000) -> tuple[dict, float]:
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


SWITCH = "MT_READER_SWITCH"               # the environment variable that names the file; without it every reader is the one asked for
CLAUDE_AT_ONCE = max(1, int(os.environ.get("MT_CLAUDE_READERS", "14")))


def keeps_own_reader(limit: float = 96.0) -> bool:
    """A group made to use up what is left of the first reader's allowance keeps that reader in spite of SWITCH.
    MT_READER_WEEK names a file {"used": percent, "at": time} that somebody keeps fresh; a full or an old one says no."""
    f = os.environ.get("MT_READER_WEEK")
    if not f:
        return False
    try:
        with open(f) as fh:
            w = json.load(fh)
        return float(w["used"]) < limit and time.time() - float(w["at"]) < 1800
    except (OSError, ValueError, KeyError, TypeError):
        return False


def switched(model: str) -> str:
    """The reader to use now. The file named by MT_READER_SWITCH holds {"gpt-6.2-sol": "claude:claude-opus-5-6:low"} while the first
    one's allowance is to be spared. It is read on every call, so a run changes readers without being started again."""
    try:
        if keeps_own_reader():
            return model
        with open(os.environ[SWITCH]) as fh:
            return str(json.load(fh).get(model) or model)
    except (OSError, ValueError, AttributeError, KeyError):
        return model


@contextlib.contextmanager
def _turn():
    """One of CLAUDE_AT_ONCE places on this machine: each call is a program of its own and takes memory."""
    d = os.path.join(tempfile.gettempdir(), "mt-claude-readers")
    os.makedirs(d, exist_ok=True)
    while True:
        for i in range(CLAUDE_AT_ONCE):
            fh = open(os.path.join(d, str(i)), "w")
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                fh.close()
                continue
            try:
                yield
            finally:
                fh.close()
            return
        time.sleep(0.3)


def _ask_claude(name: str, prompt: str, jpeg: bytes, timeout: int, kind: str) -> tuple[dict, float]:
    """The same question through the `claude` command line (its own login and allowance). `name` is claude:MODEL:EFFORT.
    No tools, no session kept. The answer comes back in the endpoint's shape."""
    _, model, effort = (name.split(":") + ["low"])[:3]
    msg = {"type": "user", "message": {"role": "user", "content": [
        {"type": "text", "text": prompt},
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(jpeg).decode()}}]}}
    cmd = ["claude", "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", "--model", model, "--effort", effort,
           "--system-prompt", "You check pictures of comic pages closely and answer in exactly the form asked for.",
           "--tools", "", "--strict-mcp-config", "--disable-slash-commands", "--setting-sources", "local", "--no-session-persistence"]
    why = ""
    for attempt in range(3):
        with _turn():
            t0 = time.time()
            try:
                r = subprocess.run(cmd, input=json.dumps(msg) + "\n", capture_output=True, text=True, timeout=max(timeout, 180), cwd=tempfile.gettempdir(),
                                   env={**os.environ, "DISABLE_PROMPT_CACHING": "1"})
            except subprocess.TimeoutExpired:
                why = f"no answer in {max(timeout, 180)} s"
                log_call(kind, model, round(time.time() - t0, 1), answered=False, why=why)
                continue
        seconds, end = round(time.time() - t0, 1), None
        for line in r.stdout.splitlines():
            with contextlib.suppress(ValueError):
                d = json.loads(line)
                if isinstance(d, dict) and d.get("type") == "result":
                    end = d
        if end and not end.get("is_error") and end.get("result"):
            u = end.get("usage") or {}
            usage = {"prompt_tokens": sum(u.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")),
                     "completion_tokens": u.get("output_tokens") or 0, "usd": end.get("total_cost_usd")}
            log_call(kind, model, seconds, usage)
            return {"choices": [{"message": {"content": end["result"]}}], "usage": usage}, seconds
        why = str((end or {}).get("result") or r.stderr or "no answer")[:300].replace("\n", " ")
        time.sleep(4 * (attempt + 1))
    raise ChatError(f"{model}: {why}")


def ask(model: str, prompt: str, jpeg: bytes, timeout: int, kind: str, max_tokens: int = 6000) -> tuple[dict, float]:
    """`_ask_one`, with the sibling model when the asked one is overloaded or no longer served (HTTP 503). One
    model has answered nothing for an hour while its sibling, on the same login, took a second."""
    prompt = way.words(prompt)
    model = switched(model)
    if model.startswith("claude:"):
        return _ask_claude(model, prompt, jpeg, timeout, kind)
    use = STAND_IN[model] if model in _BUSY else model
    try:
        return _ask_one(use, prompt, jpeg, timeout, kind, max_tokens)
    except ChatError as e:
        if use != model or model not in STAND_IN or not str(e).startswith("HTTP 503"):
            raise
        _BUSY.add(model)                                    # for the rest of this command
        print(f"  {model} is not answering: {STAND_IN[model]} reads instead")
        return _ask_one(STAND_IN[model], prompt, jpeg, timeout, kind, max_tokens)


def text_of(reply: dict) -> str:
    """The text of an answer; empty for one that has none (an unreadable body, a refusal with no content)."""
    try:
        text = reply["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        return ""
    if isinstance(text, list):
        text = "".join(p.get("text", "") for p in text if isinstance(p, dict))
    return text if isinstance(text, str) else ""
