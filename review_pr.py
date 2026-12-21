"""Review one open PR and save revision-bound local dashboard advice."""
import argparse
import json
from pathlib import Path
import re

import agents
import orchestrator


def review(project, number):
    endpoint = f"pulls/{number}"

    def revision():
        pr = agents.api(project, endpoint)
        if pr["state"] != "open" or pr["base"]["ref"] != project["branch"]:
            raise ValueError("Expected an open PR against the configured branch")
        return pr["head"]["sha"], pr["base"]["sha"]

    head, base = revision()
    files = agents.api(project, endpoint + "/files?per_page=100")
    provider, model, _ = agents.model_config()
    evidence = [{"file": f["filename"], "patch": f.get("patch")} for f in files]
    if not files or revision() != (head, base):
        raise ValueError("No stable diff available")
    advice = agents.advise(
        "Review this potentially partial pull request diff. Give a short plain text verdict, "
        "specific defects with filenames if any, and one verification step. Distinguish "
        "suggestions from blockers. Do not invent findings. Stay under 130 words.", evidence)
    if revision() != (head, base):
        raise ValueError("PR changed during review. Discarding result.")
    return dict(repo=project["github"], number=number, head=head, base=base,
                provider=provider, model=model, advice=advice)


def filename(repo, number):
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo) or not isinstance(number, int) or number < 1:
        raise ValueError("Invalid pull request")
    return repo.replace("/", "@") + f"-{number}.json"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project")
    parser.add_argument("number", type=int)
    parser.add_argument("--config", type=Path, default=Path("projects.local.json"))
    args = parser.parse_args()
    project = orchestrator.load(args.config.resolve())[args.project]
    folder = Path(__file__).with_name(".reviews")
    path = folder / filename(project["github"], args.number)
    result = review(project, args.number)
    folder.mkdir(exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(result), encoding="utf8")
    tmp.replace(path)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
