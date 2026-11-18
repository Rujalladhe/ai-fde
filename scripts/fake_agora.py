"""Send an Agora-shaped chat completion to our LLM endpoint and print the streamed reply.

Usage: backend/.venv/bin/python scripts/fake_agora.py <session_id> "what the customer says"
"""
import json
import sys

import httpx
from pymongo import MongoClient

sid, text = sys.argv[1], sys.argv[2]
secret = MongoClient("mongodb://localhost:27017")["implementai"].sessions.find_one({"_id": sid})["llm_secret"]
body = {"model": "x", "stream": True, "turn_id": 1, "timestamp": 0,
        "messages": [{"role": "system", "content": "ignored"}, {"role": "user", "content": text}]}
with httpx.stream("POST", f"http://localhost:8000/llm/{sid}/chat/completions", json=body,
                  headers={"Authorization": f"Bearer {secret}"}, timeout=60) as r:
    print("HTTP", r.status_code)
    for line in r.iter_lines():
        if line.startswith("data: ") and line != "data: [DONE]":
            print(json.loads(line[6:])["choices"][0]["delta"].get("content", ""), end="", flush=True)
print()
