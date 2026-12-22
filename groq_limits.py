import os, httpx
from dotenv import load_dotenv
load_dotenv()
h = {"Authorization": "Bearer " + os.environ["Groq_Api_Key"]}
base = "https://api.groq.com/openai/v1"
ids = [m["id"] for m in httpx.get(f"{base}/models", headers=h).json()["data"]
       if not any(s in m["id"] for s in ("whisper", "orpheus", "guard", "tts"))]
for i in ids:
    r = httpx.post(f"{base}/chat/completions", headers=h, timeout=30,
                   json={"model": i, "messages": [{"role": "user", "content": "hi"}], "max_tokens": 5})
    print(i, r.status_code, "tokens/min:", r.headers.get("x-ratelimit-limit-tokens"),
          "requests:", r.headers.get("x-ratelimit-limit-requests"))