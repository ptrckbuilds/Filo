"""python -m scripts.evaluate [questions.json]   Ask every test question and mark the answers."""

import json
import sys
import time
from pathlib import Path

from app.answering.answer import NOT_FOUND, answer_question
from app.search.store import Store


def mark(case: dict, result: dict) -> list[str]:
    """Return what is wrong with an answer. An empty list means it passed."""
    refused = result["answer"] == NOT_FOUND
    if case.get("refuse"):
        return [] if refused else ["should refuse"]
    if refused:
        return ["refused"]
    text = result["answer"].lower().replace(",", "")
    problems = [f"missing '{word}'" for word in case["has"] if word not in text]
    problems += [f"contains '{word}'" for word in case.get("not", []) if word in text]
    # A Word file saved as a Google Doc loses its ending, so names are compared without it.
    if Path(case["source"]).stem not in {Path(name).stem for name in result["sources"]}:
        problems.append(f"source {case['source']} not shown")
    return problems


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "tests/questions.json"
    with open(path, encoding="utf-8") as f:
        cases = json.load(f)
    store, passed, start = Store(), 0, time.time()
    for case in cases:
        result = answer_question(store, case["q"])
        problems = mark(case, result)
        passed += not problems
        print(f"{'PASS' if not problems else 'FAIL'}  {case['q']}")
        print(f"      {result['answer']}  {result['sources']}  {'; '.join(problems)}")
    print(f"\n{passed}/{len(cases)} passed, {(time.time() - start) / len(cases):.0f} s per question")


if __name__ == "__main__":
    main()
