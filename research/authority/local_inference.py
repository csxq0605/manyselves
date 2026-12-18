"""Translate one JSON request on stdin to an offline llama.cpp inference.

This is a model client, not a shell agent. It exposes no tools or workspace to
the model. The only destination is the local experimental inference process.
"""

import json
import sys
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener


def complete(payload, port):
    client = build_opener(ProxyHandler({}))
    req = Request(
        f"http://127.0.0.1:{int(port)}/v1/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode(),
        headers={"Content-Type": "application/json"},
    )
    with client.open(req, timeout=1500) as response:
        data = json.load(response)
    if data["model"] != payload["model"]:
        raise ValueError(f"model mismatch: {data['model']} != {payload['model']}")
    choice = data["choices"][0]
    usage = data["usage"]
    return {
        "model": data["model"],
        "text": choice["message"]["content"],
        "finish": choice["finish_reason"],
        "input_tokens": usage["prompt_tokens"],
        "cached_input_tokens": usage.get("prompt_tokens_details", {}).get("cached_tokens", 0),
        "output_tokens": usage["completion_tokens"],
        "timings": data.get("timings", {}),
    }


def main():
    reply = complete(json.load(sys.stdin), sys.argv[1])
    Path("reply.json").write_text(json.dumps(reply, ensure_ascii=False), encoding="utf-8")
    # CommandAdapter normalizes this event schema. No vendor CLI is involved.
    usage = {key: value for key, value in reply.items() if key.endswith("_tokens")}
    print(json.dumps({"type": "turn.completed", "backend": "llama.cpp", "usage": usage}))


if __name__ == "__main__":
    main()
