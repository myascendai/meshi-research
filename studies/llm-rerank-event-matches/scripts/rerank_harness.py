"""Standalone listwise LLM rerank, as run in the study (cleaned port of the original Deno scripts).

  python3 -I scripts/rerank_harness.py data/synthetic_sample.json --dry-run          # print the prompt, no call
  GEMINI_API_KEY=... python3 -I scripts/rerank_harness.py data/synthetic_sample.json \
      --model gemini-3.8-flash --thinking low --n 15 --trials 5

Input: one goal plus its candidate cards (see data/synthetic_sample.json and data/SCHEMA.md).
Output (stdout, JSON): {"order": [cand_id, ...], "latency_ms": [...], "usage": [...], "usd": [...]}.
The final order is the model's top n, then every remaining candidate in input order.

Two-step rerank: order the candidates with any first-stage ranker, pass them in that order and use
--window 15 so the LLM reorders only the first-stage top 15. The study's first stage was a hosted
small ranking model (jev-1.13.0, one yes/no-probability question per candidate); any fast scorer fits.

Thinking settings used in the study: gemini-3.8-flash "low" (it rejects "minimal");
gemini-3.5-flash-lite "minimal"; gemini-3.1-flash-lite thinking budget 0 (--thinking none).
"""
import argparse, json, os, re, sys, time, urllib.request
from pathlib import Path

TEMPLATE = (Path(__file__).resolve().parent.parent / "prompts/rerank_prompt.txt").read_text()
PRICE = {"gemini-3.8-flash": (0.75, 3.75), "gemini-3.5-flash-lite": (0.30, 2.50), "gemini-3.1-flash-lite": (0.25, 1.50)}
clean = lambda s: re.sub(r"\s+", " ", s or "").strip()


def card(c):
    goals = " / ".join(g[:120] for g in (c.get("goals") or [])[:2])
    return f"{c.get('title') or 'unknown role'} at {c.get('org') or 'unknown org'}. {clean(c.get('brief'))[:350]} Goals: {goals}"


def prompt(member, cands, n):
    short = [f"c{i + 1}" for i in range(len(cands))]
    return (TEMPLATE.replace("{{title}}", member.get("title") or "unknown")
            .replace("{{org}}", member.get("org") or "unknown")
            .replace("{{goal}}", member["goal"])
            .replace("{{brief}}", clean(member.get("brief"))[:1200])
            .replace("{{cards}}", "\n".join(f"{s}: {card(c)}" for s, c in zip(short, cands)))
            .replace("{{n}}", str(n))), short


def call(model, text, thinking, key):
    cfg = {"responseMimeType": "application/json", "temperature": 0}
    if thinking == "none":
        cfg["thinkingConfig"] = {"thinkingBudget": 0}
    elif thinking != "default":
        cfg["thinkingConfig"] = {"thinkingLevel": thinking}
    body = json.dumps({"contents": [{"role": "user", "parts": [{"text": text}]}], "generationConfig": cfg}).encode()
    req = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        data=body, headers={"content-type": "application/json", "x-goog-api-key": key})
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=120) as r:
        j = json.load(r)
    return j, (time.perf_counter() - t0) * 1000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("--model", default="gemini-3.8-flash")
    ap.add_argument("--thinking", default="low", help="default | none | minimal | low | ...")
    ap.add_argument("--n", type=int, default=15, help="ids the model returns")
    ap.add_argument("--window", type=int, default=0, help="rerank only the first W candidates (0 = all)")
    ap.add_argument("--trials", type=int, default=1, help="latency trials; the first trial's order is kept")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    data = json.loads(Path(a.input).read_text())
    cands = data["candidates"]
    head = cands[: a.window] if a.window else cands
    n = min(a.n, len(head))
    text, short = prompt(data["goal"]["member"], head, n)
    if a.dry_run:
        print(text)
        return
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        sys.exit("set GEMINI_API_KEY")
    out = {"order": None, "latency_ms": [], "usage": [], "usd": []}
    for t in range(a.trials):
        j, ms = call(a.model, text, a.thinking, key)
        u = j.get("usageMetadata", {})
        tin, tout = u.get("promptTokenCount", 0), u.get("candidatesTokenCount", 0) + u.get("thoughtsTokenCount", 0)
        pi, po = PRICE.get(a.model, (0, 0))
        out["latency_ms"].append(round(ms, 1))
        out["usage"].append({"input_tokens": tin, "output_tokens": tout})
        out["usd"].append((tin * pi + tout * po) / 1e6)
        if t == 0:
            txt = "".join(p.get("text", "") for p in j["candidates"][0]["content"]["parts"])
            top = [s for s in json.loads(txt)["top"] if s in short]
            picked = list(dict.fromkeys(head[short.index(s)]["cand_id"] for s in top))
            out["order"] = picked + [c["cand_id"] for c in cands if c["cand_id"] not in picked]
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
