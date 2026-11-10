"""Run the daily pipeline once: ``python -m app.worker.run_sync [--project MCS]``."""

from __future__ import annotations

import argparse
import sys

from app.bootstrap import build_container


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="EngageIQ: run the daily sync once")
    parser.add_argument("--project", help="Only sync this project code")
    parser.add_argument("--trigger", default="manual")
    args = parser.parse_args(argv)
    container = build_container()
    result = container.run_daily(trigger=args.trigger, only_project=args.project)
    for project in result.projects:
        if project.ok and project.summary:
            s = project.summary
            print(
                f"[{s.code}] health={s.health.value} detections={project.detections} "
                f"counts={dict(s.counts)} as_of={s.as_of}"
            )
            for src in s.sources:
                print(f"    {src.kind.value:<15} {src.state.value:<15} {src.message}")
        else:
            print(f"[{project.project_code}] FAILED: {project.error}")
    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(main())
