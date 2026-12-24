"""Compare direct results with a second turn using the annotated intent."""
import json
from collections import Counter

from evaluate_transfer import answers, load


def evaluate():
    dataset = load()
    report = {}
    for simulate, name in [(False, "direct"), (True, "simulated_intent_selection")]:
        rows = answers(*dataset, simulate_confirmation=simulate)["rows"]
        report[name] = {
            "outcomes": Counter(row["outcome"] for row in rows),
            "selections": Counter(row["kind"] for row in rows if row["confirmed"]),
            "questions": len(rows),
        }
    return report


if __name__ == "__main__":
    print(json.dumps(evaluate()))
