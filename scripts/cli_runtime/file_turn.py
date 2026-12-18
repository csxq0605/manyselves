"""The decision maker's side of ``jobshop_agents.py --agent file``.

    python file_turn.py next   --dir EXCHANGE            # print the next unanswered prompt
    python file_turn.py answer --dir EXCHANGE --n 3 --text '... {"action": "m1:j2o3<>j4o3"}'

``answer`` writes the reply and then waits for and prints the next prompt, so one
command per decision is enough. Output starts with ``PROMPT <n>`` followed by the
prompt text, or is ``DONE`` once the runner has finished.
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path


def _number(path: Path) -> int:
    match = re.fullmatch(r"prompt_(\d+)\.txt", path.name)
    return int(match.group(1)) if match else -1


def pending(exchange: Path) -> int | None:
    numbers = sorted(_number(p) for p in exchange.glob("prompt_*.txt"))
    for n in numbers:
        if n > 0 and not (exchange / f"reply_{n}.txt").exists():
            return n
    return None


def wait_next(exchange: Path, wait: float) -> str:
    started = time.monotonic()
    while True:
        n = pending(exchange)
        if n is not None:
            return f"PROMPT {n}\n" + (exchange / f"prompt_{n}.txt").read_text(encoding="utf-8")
        if (exchange / "DONE").exists():
            return "DONE"
        if time.monotonic() - started > wait:
            return "WAITING (no prompt yet; run next again)"
        time.sleep(0.3)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["next", "answer"])
    parser.add_argument("--dir", required=True)
    parser.add_argument("--n", type=int)
    parser.add_argument("--text", help="the reply; read from standard input when omitted")
    parser.add_argument("--wait", type=float, default=300.0)
    args = parser.parse_args(argv)
    exchange = Path(args.dir)
    if args.command == "answer":
        if args.n is None:
            parser.error("answer needs --n")
        if not (exchange / f"prompt_{args.n}.txt").exists():
            parser.error(f"there is no prompt {args.n}")
        reply = exchange / f"reply_{args.n}.txt"
        if reply.exists():
            parser.error(f"prompt {args.n} is already answered")
        text = args.text if args.text is not None else sys.stdin.read()
        tmp = reply.with_name(reply.name + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(reply)
    print(wait_next(exchange, args.wait))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
