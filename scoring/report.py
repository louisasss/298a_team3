"""Combine the summary.json of each evaluation run into one results table (mean ± spread across repeats)."""
import argparse
import json
import statistics
from pathlib import Path

RESULTS = Path(__file__).parent / "results"

COLUMNS = [  # (heading, how to get the value from one repeat's summary, how to format it)
    ("Accuracy", lambda s: s["accuracy"] * 100, "{:.1f}%"),
    ("Missed bad", lambda s: s["missed_bad"], "{:.1f}"),
    ("False rollbacks", lambda s: s["false_rollbacks"], "{:.1f}"),
    ("Inconclusive", lambda s: s["inconclusive"], "{:.1f}"),
    ("Detection window", lambda s: s["mean_detection_window"], "{:.2f}"),
    ("Fallback rate", lambda s: 100 * sum(s["fallbacks"].values()) / s["decisions"] if "decisions" in s else None, "{:.1f}%"),
    ("Cost per decision", lambda s: s["cost_usd"] / s["decisions"] if "decisions" in s else None, "${:.4f}"),
    ("Seconds per decision", lambda s: s.get("mean_seconds"), "{:.1f}"),
]


def cell(values, fmt):
    """Mean ± standard deviation across repeats, or the single value, or a dash when not applicable."""
    values = [v for v in values if v is not None]
    if not values:
        return "–"
    mean = statistics.mean(values)
    if len(values) == 1:
        return fmt.format(mean)
    return f"{fmt.format(mean)} ± {fmt.format(statistics.stdev(values))}"


def table(names):
    lines = ["| Run | Repeats | " + " | ".join(h for h, _, _ in COLUMNS) + " |",
             "|---|---|" + "---|" * len(COLUMNS)]
    for name in names:
        summaries = json.loads((RESULTS / name / "summary.json").read_text())
        cells = [cell([get(s) for s in summaries], fmt) for _, get, fmt in COLUMNS]
        lines.append(f"| {name} | {len(summaries)} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("names", nargs="+", help="result folders under scoring/results/, in table order")
    parser.add_argument("--out", help="also write the table to this markdown file")
    args = parser.parse_args()
    text = table(args.names)
    print(text)
    if args.out:
        Path(args.out).write_text(text + "\n")