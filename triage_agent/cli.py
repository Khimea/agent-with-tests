"""Command line: `triage-agent run` evaluates the agent; `triage-agent gate` compares a run to a baseline."""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Sequence

from llm_eval.report import to_markdown as harness_markdown
from rag_eval.chunker import load_corpus
from rag_eval.retrievers import BM25Retriever

from triage_agent.cases import load_cases
from triage_agent.evaluate import evaluate_agent
from triage_agent.fakes import LazyClient, OracleClient
from triage_agent.fixtures import Fixtures
from triage_agent.gate import check_gate
from triage_agent.tools import ToolBox
from triage_agent.tracing import make_tracer, otlp_exporter_from_env


def build_client(spec: str, cases, fixtures):
    """'fake' (oracle) | 'fake-lazy' | 'anthropic:<model>'."""
    kind, _, arg = spec.partition(":")
    if kind == "fake" and not arg:
        return OracleClient(cases, fixtures)
    if spec == "fake-lazy":
        return LazyClient()
    if kind == "anthropic" and arg:
        from triage_agent.anthropic_client import AnthropicClient
        return AnthropicClient(arg)
    raise ValueError(f"Unknown model spec {spec!r}. Use fake, fake-lazy or anthropic:<model>.")


def trajectory_markdown(summary: dict) -> str:
    t = summary["trajectory"]
    total = summary["total"]
    lines = ["", "## Behaviour", "", "| Metric | Value |", "|---|---|",
             f"| Strict pass (answer and every check) | {round(t['strict_pass_rate'] * total)}/{total} ({t['strict_pass_rate']:.1%}) |",
             f"| Steps mean / max | {t['steps_mean']:.2f} / {t['steps_max']} |",
             f"| Runs without a verdict | {t['no_verdict']} |", "",
             "| Check | Applicable | Passed | Rate |", "|---|---|---|---|"]
    lines += [f"| {name} | {c['n']} | {c['passed']} | {c['rate']:.1%} |" for name, c in t["checks"].items()]
    lines += ["", "| Group | Cases | Accuracy | Strict pass |", "|---|---|---|---|"]
    lines += [f"| {g} | {v['n']} | {v['accuracy']:.1%} | {v['strict_pass_rate']:.1%} |" for g, v in t["by_group"].items()]
    return "\n".join(lines)


def _write_json(path: str, data: dict) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _cmd_run(args: argparse.Namespace) -> int:
    fixtures = Fixtures(Path(args.data) / "fixtures")
    cases = load_cases(Path(args.data) / "cases.jsonl", fixtures)
    chunks = load_corpus(args.docs)
    toolbox = ToolBox(fixtures, chunks, BM25Retriever(chunks))
    try:
        client = build_client(args.model, cases, fixtures)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    tracer = None
    if args.trace:
        try:
            exporter = otlp_exporter_from_env()
        except RuntimeError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        if exporter is None:
            print("--trace needs OTEL_EXPORTER_OTLP_ENDPOINT (for example http://localhost:6006 for Phoenix)", file=sys.stderr)
            return 2
        tracer = make_tracer(exporter)
    summary = asyncio.run(evaluate_agent(client, toolbox, cases, max_steps=args.max_steps,
                                         price_in=args.price_in, price_out=args.price_out, tracer=tracer))
    print(harness_markdown(summary))
    print(trajectory_markdown(summary))
    if args.out:
        _write_json(args.out, summary)
    return 0


def _cmd_gate(args: argparse.Namespace) -> int:
    current = json.loads(Path(args.current).read_text(encoding="utf-8"))
    baseline = json.loads(Path(args.baseline).read_text(encoding="utf-8"))
    try:
        problems = check_gate(current, baseline, args.max_drop)
    except ValueError as exc:
        print(f"FAIL: {exc}")
        return 1
    for problem in problems:
        print(problem)
    if not problems:
        print(f"OK: pass rate {current['pass_rate']:.1%} (baseline {baseline['pass_rate']:.1%}), "
              f"strict pass {current['trajectory']['strict_pass_rate']:.1%} "
              f"(baseline {baseline['trajectory']['strict_pass_rate']:.1%})")
    return 1 if problems else 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="triage-agent")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run the triage agent over the cases")
    run.add_argument("--model", required=True, help="fake | fake-lazy | anthropic:<id>")
    run.add_argument("--data", default="data")
    run.add_argument("--docs", default="docs_corpus")
    run.add_argument("--max-steps", type=int, default=8)
    run.add_argument("--price-in", type=float, default=0.0, help="USD per 1M input tokens")
    run.add_argument("--price-out", type=float, default=0.0, help="USD per 1M output tokens")
    run.add_argument("--trace", action="store_true", help="export OpenTelemetry traces to OTEL_EXPORTER_OTLP_ENDPOINT")
    run.add_argument("--out")
    run.set_defaults(func=_cmd_run)
    gate = sub.add_parser("gate", help="fail (exit 1) if a run is worse than a stored baseline")
    gate.add_argument("--current", required=True, help="`run --out` JSON of the new run")
    gate.add_argument("--baseline", required=True, help="`run --out` JSON to compare against")
    gate.add_argument("--max-drop", type=float, default=0.02)
    gate.set_defaults(func=_cmd_gate)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
