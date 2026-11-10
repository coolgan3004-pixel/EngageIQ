from __future__ import annotations

from collections.abc import Iterable
from datetime import date

from app.application.interfaces import IProblemRepository
from app.domain.problem import Detection, Problem


class ProblemReconciler:
    """Turns today's detections into tracked problems without creating duplicates.

    * Known fingerprint -> facts refreshed; manager's status kept (resolved ones reopen).
    * New fingerprint -> new OPEN problem.
    * Previously open but not detected by a fully-evaluated rule -> auto-resolved.
    """

    def __init__(self, problems: IProblemRepository) -> None:
        self._problems = problems

    def reconcile(
        self,
        project_code: str,
        detections: Iterable[Detection],
        fully_evaluated_rule_ids: frozenset[str],
        today: date,
    ) -> list[Problem]:
        detections = list(detections)
        by_fingerprint = {d.fingerprint: d for d in detections}
        known = self._problems.get_by_fingerprints(by_fingerprint)
        touched: list[Problem] = []
        for fingerprint, detection in by_fingerprint.items():
            problem = known.get(fingerprint)
            if problem is None:
                problem = Problem.from_detection(detection, today)
            else:
                problem.apply_detection(detection, today)
            touched.append(self._problems.save(problem))
        for problem in self._problems.list_unresolved(project_code):
            if problem.fingerprint in by_fingerprint:
                continue
            if problem.rule_id in fully_evaluated_rule_ids:
                problem.auto_resolve(today)
                self._problems.save(problem)
        return touched
