"""F's local data loading, dense baseline and public API evaluation entry points."""

from pathlib import Path
from typing import Protocol, Sequence, TypedDict


class VersionLabel(TypedDict):
    doc_id: str
    version: int


class EvaluationCase(TypedDict):
    case_id: str
    question: str
    as_of_revision: int | None
    expected_status: str
    gold_answers: list[str]
    gold_versions: list[VersionLabel]


class Prediction(TypedDict):
    status: str
    answer: str | None
    cited_versions: list[VersionLabel]


class Predictor(Protocol):
    def predict(self, case: EvaluationCase) -> Prediction: ...


def load_cases(path: Path) -> Sequence[EvaluationCase]:
    from experiments.evaluation.dataset_loader import load_cases as load
    return load(path)


def evaluate(cases: Sequence[EvaluationCase], predictor: Predictor) -> dict:
    from experiments.evaluation.metrics import summarize
    rows = []
    for case in cases:
        try:
            prediction = predictor.predict(case)
        except Exception as exc:
            prediction = {"status": "ERROR", "answer": None, "cited_versions": [],
                          "error": type(exc).__name__}
        rows.append({"case": case, "prediction": prediction})
    return summarize(rows)
