"""Shows eval runs in Langfuse: the 40 requests as a dataset, and each run as an experiment that can be compared.

evals.py does this by itself after a run when the Langfuse keys are set. To add runs that were saved earlier, without
asking the model anything again:

    python -m scripts.langfuse_evals evals/2026-12-26_1054.json evals/2026-12-26_1211.json

With --share, each request also gets a public page in Langfuse, listed in a .md file next to the run. Anyone with the
link can read it, so share only runs made with test users, as evals.py does.
"""

import json
import sys
from pathlib import Path

from langfuse import Evaluation

from app.config import settings
from app.tracing import langfuse

DATASET = "chakh-sample-requests"
INTENTS = json.loads((Path(__file__).parent.parent / "data/intents.json").read_text(encoding="utf-8"))


def is_on() -> bool:
    return bool(settings.langfuse_public_key and settings.langfuse_secret_key)


def sync_dataset() -> None:
    """Safe to repeat: an item with the same id is updated, not added again."""
    langfuse.create_dataset(
        name=DATASET, description="The brief's sample requests, each with its user and what is right"
    )
    for i in INTENTS:
        langfuse.create_dataset_item(
            dataset_name=DATASET,
            id=f"chakh-request-{i['id']}",
            input={"message": i["text"], "user": i["profile"]},
            expected_output=i["expect"],
            metadata={"request": i["id"]},
        )


def scores(result: dict) -> list[Evaluation]:
    """The same numbers as the report. They come from checks in evals.py, not from an AI judge."""
    turns = result["turns"]
    why = "; ".join(result["problems"] + result["violations"])
    return [
        Evaluation(name="task_success", value=float(result["passed"]), data_type="BOOLEAN", comment=why or None),
        Evaluation(name="violations", value=len(result["violations"])),
        Evaluation(name="tool_calls", value=sum(len(t["tools"]) for t in turns)),
        Evaluation(name="slowest_reply_seconds", value=max((t["seconds"] for t in turns), default=0)),
        Evaluation(
            name="tokens", value=sum(t["usage"].get(k, 0) for t in turns for k in ("input_tokens", "output_tokens"))
        ),
    ]


def run_scores(*, item_results, **_) -> list[Evaluation]:
    found = [e for r in item_results for e in r.evaluations]
    passed = [e.value for e in found if e.name == "task_success"]
    return [
        Evaluation(name="success_rate", value=sum(passed) / max(1, len(passed))),
        Evaluation(name="total_violations", value=sum(e.value for e in found if e.name == "violations")),
    ]


def upload(name: str, results: list[dict], items: list, links: dict[int, str] | None = None) -> str | None:
    """Records one finished run. Nothing is asked again: each `task` only hands back the saved conversation.

    If `links` is given, every request is made public and its address is put there.
    """
    by_id = {r["id"]: r for r in results}

    def result_of(metadata) -> dict:
        return by_id[int(metadata["request"])]

    def task(*, item, **_) -> list[dict]:
        metadata = item["metadata"] if isinstance(item, dict) else item.metadata
        if links is not None:
            langfuse.set_current_trace_as_public()
            links[int(metadata["request"])] = langfuse.get_trace_url() or ""
        return [
            {"user": t["user"], "genie": t["reply"] or t["error"], "tools": [c["name"] for c in t["tools"]]}
            for t in result_of(metadata)["turns"]
        ]

    done = langfuse.run_experiment(
        name=f"{'Claude' if 'claude' in name else 'Genie'} on the sample requests",
        run_name=name,
        description="Recorded from a finished run of scripts/evals.py",
        data=items,
        task=task,
        evaluators=[lambda *, metadata, **_: scores(result_of(metadata))],
        run_evaluators=[run_scores],
        max_concurrency=5,
    )
    langfuse.flush()
    return done.experiment_url


def links_page(name: str, results: list[dict], links: dict[int, str]) -> str:
    rows = [
        f"| {r['id']} | [{r['text']}]({links[r['id']]}) "
        f"| {'yes' if r['passed'] else 'no: ' + '; '.join(r['problems'])} "
        f"| {len(r['violations'])} | {sum(len(t['tools']) for t in r['turns'])} |"
        for r in results
    ]
    head = [
        f"# Run {name} on Langfuse",
        "",
        f"{sum(r['passed'] for r in results)} of {len(results)} passed. Each link opens the conversation and its scores"
        " in Langfuse, with no sign-in. The scores come from the checks in `scripts/evals.py`, not from an AI judge.",
        "",
        "| # | Request | Passed | Rules broken | Tool calls |",
        "| --- | --- | --- | --- | --- |",
    ]
    return "\n".join(head + rows) + "\n"


def send_run(name: str, results: list[dict], links: dict[int, str] | None = None) -> None:
    sync_dataset()
    wanted = {r["id"] for r in results}
    items = [i for i in langfuse.get_dataset(DATASET).items if i.metadata["request"] in wanted]
    print(f"Langfuse: {name}, {len(items)} requests. {upload(name, results, items, links) or ''}")


def main() -> None:
    if not is_on():
        sys.exit("Add LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY to backend/.env first.")
    if not langfuse.auth_check():
        sys.exit("Langfuse refused these keys. Check them, and that LANGFUSE_BASE_URL is your project's region.")
    share = "--share" in sys.argv
    paths = [Path(a) for a in sys.argv[1:] if a != "--share"]
    if not paths:
        sys.exit("Say which saved runs to send, such as evals/2026-12-26_1054.json")
    for path in paths:
        results, links = json.loads(path.read_text(encoding="utf-8")), {} if share else None
        send_run(path.stem, results, links)
        if links:
            page = path.with_name(f"{path.stem}_langfuse.md")
            page.write_text(links_page(path.stem, results, links), encoding="utf-8")
            print(f"Public links are in {page}")


if __name__ == "__main__":
    main()
