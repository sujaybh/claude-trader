import json
with open("journal/logs/trades_2026-06-03.jsonl") as f:
    for line in f:
        d = json.loads(line.strip())
        if d.get("event") in ("order_placed", "order_skipped"):
            print(json.dumps(d, indent=2)[:500])
            print("---")
