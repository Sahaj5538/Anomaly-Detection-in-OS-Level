import pandas as pd
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"

for file in DATA_DIR.glob("*.csv"):

    df = pd.read_csv(file)

    print("\n" + "=" * 70)
    print("FILE:", file.name)
    print("=" * 70)

    print("\nDataset Shape:")
    print(df.shape)

    print("\nColumns:")
    print(df.columns.tolist())

    print("\nFirst 5 Rows:")
    print(df.head().to_string())

    print("\nPossible Label Columns:")

    for col in df.columns:
        if any(keyword in col.lower() for keyword in [
            "label", "anomaly", "prediction",
            "actual", "target", "class", "ground_truth"
        ]):
            print(f"\nColumn: {col}")
            print(df[col].value_counts(dropna=False))