"""Synthetic demo analysis script; not a real study."""

from pathlib import Path


def load_main_results():
    path = Path(__file__).parents[1] / "results" / "main.csv"
    return path.read_text(encoding="utf-8")


def fit_models():
    # A real implementation would fit the retrieval-practice model here.
    return load_main_results()


if __name__ == "__main__":
    print(fit_models())
