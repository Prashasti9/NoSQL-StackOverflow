"""Interactive natural-language shell.

    python -m nlq.cli                      # interactive
    python -m nlq.cli "which tags appear most with python?"
"""

from __future__ import annotations

import sys

from .clients import build_engine


def show(answer: dict) -> None:
    tag = " (cached)" if answer["cached"] else ""
    print(f"\n→ {answer['database']}{tag}: {answer['route_reason']}")
    if answer["query"]:
        print(f"\nQuery:\n  {answer['query']}")
    if answer["error"]:
        print(f"\nError: {answer['error']}")
    print(f"\nRows: {len(answer['rows'])}")
    for row in answer["rows"][:5]:
        print(f"  {row}")
    print(f"\nInsight: {answer['insight']}\n")


def main() -> None:
    engine = build_engine()
    if len(sys.argv) > 1:
        show(engine.ask(" ".join(sys.argv[1:])))
        return

    print("Ask about the Stack Overflow data (2008-2016). Empty line or 'quit' to exit.")
    while True:
        try:
            q = input("\n? ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not q or q.lower() in {"quit", "exit"}:
            break
        show(engine.ask(q))


if __name__ == "__main__":
    main()
