"""No test may reach a real model: every address and login the tools could use is taken away before the first test.
A test that needs an answer starts a stand-in server and names it itself. (tests/test_paid_smoke.py asks for the real one by its own switch.)"""
import os

for name in ("MT_READER_SWITCH", "MT_READER_WEEK", "LLM_BASE_URL", "LLM_API_KEY", "OPENAI_BASE_URL", "OPENAI_API_KEY"):
    os.environ.pop(name, None)
