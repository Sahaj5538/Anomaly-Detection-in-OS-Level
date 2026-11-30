
import numpy as np
import pandas as pd
import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import seaborn as sns

from pathlib import Path
from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import StandardScaler

from sklearn.metrics import (
    accuracy_score,
    precision_score,
    recall_score,
    f1_score,
    confusion_matrix,
    classification_report,
    balanced_accuracy_score,
    roc_auc_score,
    roc_curve,
    precision_recall_curve,
    average_precision_score
)

# ==========================================
# CONFIGURATION
# ==========================================

ROOT = Path(__file__).resolve().parent.parent

DATA_DIR = ROOT / "data"
RESULT_DIR = ROOT / "results"

RESULT_DIR.mkdir(parents=True, exist_ok=True)

RAW_CSV = DATA_DIR / "process_data.csv"
ANOMALY_CSV = DATA_DIR / "anomaly_results.csv"

RANDOM_STATE = 42
CONTAMINATION = 0.02
TEST_SIZE = 0.30
ANOMALY_FRACTION = 0.10

BASE_FEATURES = [
    "cpu_usage",
    "cpu_std",
    "memory_usage",
    "memory_delta",
    "runtime",
    "cpu_per_second",
    "child_process_count"
]

FEATURES = BASE_FEATURES + [
    "cpu_memory_ratio",
    "cpu_runtime_ratio",
    "memory_growth_rate",
    "activity_intensity",
    "stability_score"
]

sns.set_theme(style="whitegrid")


# ==========================================
# 1. EXISTING MODEL ANALYSIS
# ==========================================

def analyze_existing_results():

    print("\nANALYZING EXISTING MODEL RESULTS")

    if not ANOMALY_CSV.exists():
        print("Existing anomaly results not found.")
        return

    output = RESULT_DIR / "existing_model"
    output.mkdir(exist_ok=True)

    df = pd.read_csv(ANOMALY_CSV)

    counts = df["prediction"].value_counts()

    normal = int(counts.get("Normal", 0))
    anomaly = int(counts.get("Anomaly", 0))
    total = len(df)

    if total == 0:
        print("Existing results are empty.")
        return

    summary = {
        "Total Samples": total,
        "Normal Predictions": normal,
        "Anomaly Predictions": anomaly,
        "Anomaly Detection Rate": anomaly / total,
        "Normal Prediction Rate": normal / total
    }

    pd.DataFrame([summary]).to_csv(
        output / "prediction_summary.csv",
        index=False
    )

    print(pd.Series(summary))

    # Prediction distribution
    plt.figure(figsize=(7, 6))

    plt.pie(
        [normal, anomaly],
        labels=["Normal", "Anomaly"],
        autopct="%1.2f%%",
        colors=["#2ecc71", "#e74c3c"],
        startangle=90
    )

    plt.title("Existing Model Prediction Distribution")
    plt.tight_layout()

    plt.savefig(
        output / "prediction_distribution.png",
        dpi=300
    )

    plt.close()

    # Risk distribution
    if "risk_level" in df.columns:

        plt.figure(figsize=(8, 5))

        sns.countplot(
            data=df,
            x="risk_level",
            order=["Low", "Medium", "High"],
            color="steelblue"
        )

        plt.title("Process Risk Level Distribution")
        plt.xlabel("Risk Level")
        plt.ylabel("Number of Samples")
        plt.tight_layout()

        plt.savefig(
            output / "risk_distribution.png",
            dpi=300
        )

        plt.close()

    # Anomaly score distribution
    plt.figure(figsize=(9, 5))

    sns.histplot(
        data=df,
        x="anomaly_score",
        hue="prediction",
        bins=30
    )

    plt.axvline(
        0,
        color="red",
        linestyle="--",
        label="Decision Threshold"
    )

    plt.title("Anomaly Score Distribution")
    plt.tight_layout()

    plt.savefig(
        output / "anomaly_score_distribution.png",
        dpi=300
    )

    plt.close()


# ==========================================
# 2. LOAD AND CLEAN RAW DATA
# ==========================================

def load_raw_data():

    print("\nLoading raw process dataset...")

    df = pd.read_csv(
        RAW_CSV,
        parse_dates=["timestamp"]
    )

    # Remove system idle process from benchmark
    df = df[
        df["process_name"].str.lower().fillna("")
        != "system idle process"
    ].copy()

    df = df[df["pid"] != 0].copy()

    for col in BASE_FEATURES:

        df[col] = pd.to_numeric(
            df[col],
            errors="coerce"
        )

    df[BASE_FEATURES] = (
        df[BASE_FEATURES]
        .replace([np.inf, -np.inf], np.nan)
        .fillna(0)
    )

    # Remove invalid runtime values
    # Upper bound also excludes epoch-like values
    df = df[
        (df["runtime"] > 0) &
        (df["runtime"] < 10 * 365 * 24 * 3600)
    ].copy()

    df = df.dropna(subset=["timestamp"])

    df["time_window"] = (
        df["timestamp"].dt.floor("10s")
    )

    df = df.drop_duplicates(
        subset=[
            "pid",
            "process_name",
            "time_window",
            "cpu_usage",
            "memory_usage"
        ],
        keep="last"
    )

    df = df.sort_values(
        "timestamp"
    ).reset_index(drop=True)

    print("Cleaned dataset shape:", df.shape)

    return df


# ==========================================
# 3. FEATURE ENGINEERING
# ==========================================

def extract_features(df):

    df = df.copy()

    epsilon = 1e-6

    df["cpu_memory_ratio"] = (
        df["cpu_usage"] /
        (df["memory_usage"].clip(lower=0) + epsilon)
    )

    df["cpu_runtime_ratio"] = (
        df["cpu_usage"] /
        (df["runtime"] + epsilon)
    )

    df["memory_growth_rate"] = (
        df["memory_delta"] /
        (df["runtime"] + epsilon)
    )

    df["activity_intensity"] = (
        df["cpu_std"] * df["cpu_usage"]
    )

    df["stability_score"] = (
        1 / (1 + df["cpu_std"].clip(lower=0))
    )

    df[FEATURES] = (
        df[FEATURES]
        .replace([np.inf, -np.inf], 0)
        .fillna(0)
    )

    return df


# ==========================================
# 4. TEMPORAL TRAIN-TEST SPLIT
# ==========================================

def split_dataset(df):

    timestamps = df["timestamp"].unique()

    if len(timestamps) < 2:
        raise ValueError(
            "At least two distinct timestamps are required."
        )

    split_index = int(
        len(timestamps) * (1 - TEST_SIZE)
    )

    split_index = max(
        1,
        min(split_index, len(timestamps) - 1)
    )

    cutoff = timestamps[split_index]

    train = df[
        df["timestamp"] < cutoff
    ].copy()

    test = df[
        df["timestamp"] >= cutoff
    ].copy()

    if len(train) < 20 or len(test) < 10:
        raise ValueError(
            "Insufficient training or testing samples. "
            "Collect more process monitoring data."
        )

    print("Training samples:", len(train))
    print("Testing samples:", len(test))

    return train, test


# ==========================================
# 5. SYNTHETIC ANOMALY GENERATION
# ==========================================

def generate_anomalies(train, test):

    print("\nGenerating synthetic benchmark anomalies...")

    rng = np.random.default_rng(RANDOM_STATE)

    test = test.copy().reset_index(drop=True)

    # Unmodified samples are assumed normal
    # for this synthetic benchmark only
    test["actual_label"] = 0
    test["anomaly_type"] = "Unmodified baseline"

    n_anomalies = max(
        1,
        int(len(test) * ANOMALY_FRACTION)
    )

    indices = rng.choice(
        test.index,
        size=n_anomalies,
        replace=False
    )

    anomaly_types = [
        "CPU Spike",
        "Memory Growth",
        "Child Process Spike",
        "Combined Resource Spike"
    ]

    # Use training data statistics as reference
    cpu_ref = max(
        float(train["cpu_usage"].quantile(0.95)),
        10.0
    )

    memory_ref = max(
        float(train["memory_usage"].quantile(0.95)),
        0.1
    )

    child_ref = max(
        float(train["child_process_count"].quantile(0.95)),
        1.0
    )

    for index in indices:

        anomaly_type = rng.choice(anomaly_types)

        severity = rng.uniform(1.5, 4.0)

        if anomaly_type in [
            "CPU Spike",
            "Combined Resource Spike"
        ]:

            test.loc[index, "cpu_usage"] = max(
                test.loc[index, "cpu_usage"],
                cpu_ref
            ) * severity

            test.loc[index, "cpu_std"] = max(
                test.loc[index, "cpu_std"],
                1.0
            ) * severity

        if anomaly_type in [
            "Memory Growth",
            "Combined Resource Spike"
        ]:

            old_memory = max(
                test.loc[index, "memory_usage"],
                0
            )

            new_memory = max(
                old_memory,
                memory_ref
            ) * severity

            test.loc[index, "memory_usage"] = new_memory

            test.loc[index, "memory_delta"] = (
                new_memory - old_memory
            )

        if anomaly_type == "Child Process Spike":

            test.loc[index, "child_process_count"] = int(
                max(
                    test.loc[index, "child_process_count"],
                    child_ref
                ) * severity
            )

        test.loc[index, "actual_label"] = 1
        test.loc[index, "anomaly_type"] = anomaly_type

    print("\nBenchmark label distribution:")

    print(
        test["actual_label"].value_counts()
    )

    return test


# ==========================================
# 6. TRAIN MODEL
# ==========================================

def train_model(train, test):

    print("\nTraining benchmark Isolation Forest...")

    train = extract_features(train)
    test = extract_features(test)

    scaler = StandardScaler()

    X_train = scaler.fit_transform(
        train[FEATURES]
    )

    X_test = scaler.transform(
        test[FEATURES]
    )

    y_test = test["actual_label"].to_numpy()

    model = IsolationForest(
        contamination=CONTAMINATION,
        random_state=RANDOM_STATE
    )

    model.fit(X_train)

    predictions = model.predict(X_test)

    # -1 = anomaly, 1 = normal
    y_pred = (predictions == -1).astype(int)

    # Higher value means more anomalous
    scores = -model.decision_function(X_test)

    test["predicted_label"] = y_pred
    test["benchmark_anomaly_score"] = scores

    return y_test, y_pred, scores, test


# ==========================================
# 7. CLASSIFICATION METRICS
# ==========================================

def evaluate_model(y_test, y_pred, scores, test):

    output = RESULT_DIR / "synthetic_benchmark"
    output.mkdir(exist_ok=True)

    accuracy = accuracy_score(y_test, y_pred)

    precision = precision_score(
        y_test, y_pred, zero_division=0
    )

    recall = recall_score(
        y_test, y_pred, zero_division=0
    )

    f1 = f1_score(
        y_test, y_pred, zero_division=0
    )

    balanced_accuracy = balanced_accuracy_score(
        y_test, y_pred
    )

    roc_auc = roc_auc_score(
        y_test, scores
    )

    average_precision = average_precision_score(
        y_test, scores
    )

    cm = confusion_matrix(
        y_test,
        y_pred,
        labels=[0, 1]
    )

    tn, fp, fn, tp = cm.ravel()

    specificity = tn / (tn + fp)

    fpr = fp / (fp + tn)
    fnr = fn / (fn + tp)

    metrics = {
        "Accuracy": accuracy,
        "Precision": precision,
        "Recall": recall,
        "F1-Score": f1,
        "Balanced Accuracy": balanced_accuracy,
        "Specificity": specificity,
        "ROC-AUC": roc_auc,
        "Average Precision": average_precision,
        "False Positive Rate": fpr,
        "False Negative Rate": fnr
    }

    print("\n" + "=" * 60)
    print("SYNTHETIC BENCHMARK PERFORMANCE")
    print("=" * 60)

    for metric, value in metrics.items():
        print(f"{metric:25}: {value:.2%}")

    print("\nConfusion Matrix:")
    print(cm)

    # Save overall metrics
    pd.DataFrame([metrics]).to_csv(
        output / "overall_performance.csv",
        index=False
    )

    # Save classification report
    report = classification_report(
        y_test,
        y_pred,
        labels=[0, 1],
        target_names=["Normal", "Anomaly"],
        zero_division=0
    )

    print("\nCLASSIFICATION REPORT\n")
    print(report)

    report_dict = classification_report(
        y_test,
        y_pred,
        labels=[0, 1],
        target_names=["Normal", "Anomaly"],
        output_dict=True,
        zero_division=0
    )

    pd.DataFrame(report_dict).transpose().to_csv(
        output / "classification_report.csv"
    )

    (output / "classification_report.txt").write_text(
        report,
        encoding="utf-8"
    )

    test.to_csv(
        output / "evaluation_predictions.csv",
        index=False
    )

    # ======================================
    # 8. CONFUSION MATRIX GRAPH
    # ======================================

    plt.figure(figsize=(7, 6))

    sns.heatmap(
        cm,
        annot=True,
        fmt="d",
        cmap="Blues",
        xticklabels=["Normal", "Anomaly"],
        yticklabels=["Normal", "Anomaly"]
    )

    plt.xlabel("Predicted Label")
    plt.ylabel("Actual Benchmark Label")
    plt.title("Isolation Forest - Confusion Matrix")
    plt.tight_layout()

    plt.savefig(
        output / "confusion_matrix.png",
        dpi=300
    )

    plt.close()

    # Normalized confusion matrix
    normalized_cm = cm / cm.sum(
        axis=1, keepdims=True
    )

    plt.figure(figsize=(7, 6))

    sns.heatmap(
        normalized_cm,
        annot=True,
        fmt=".2%",
        cmap="Blues",
        xticklabels=["Normal", "Anomaly"],
        yticklabels=["Normal", "Anomaly"]
    )

    plt.xlabel("Predicted Label")
    plt.ylabel("Actual Benchmark Label")
    plt.title("Normalized Confusion Matrix")
    plt.tight_layout()

    plt.savefig(
        output / "normalized_confusion_matrix.png",
        dpi=300
    )

    plt.close()

    # ======================================
    # 9. OVERALL PERFORMANCE GRAPH
    # ======================================

    names = [
        "Accuracy",
        "Precision",
        "Recall",
        "F1-Score",
        "ROC-AUC"
    ]

    values = [
        metrics[name] * 100
        for name in names
    ]

    plt.figure(figsize=(10, 6))

    bars = plt.bar(
        names,
        values,
        color=[
            "#3498db",
            "#2ecc71",
            "#f39c12",
            "#9b59b6",
            "#1abc9c"
        ]
    )

    for bar, value in zip(bars, values):

        plt.text(
            bar.get_x() + bar.get_width() / 2,
            value + 1,
            f"{value:.2f}%",
            ha="center"
        )

    plt.ylim(0, 110)
    plt.ylabel("Performance (%)")
    plt.title("Isolation Forest - Overall Performance")
    plt.tight_layout()

    plt.savefig(
        output / "overall_performance.png",
        dpi=300
    )

    plt.close()

    # ======================================
    # 10. CLASSIFICATION REPORT GRAPH
    # ======================================

    report_df = pd.DataFrame(
        report_dict
    ).transpose()

    plt.figure(figsize=(8, 5))

    sns.heatmap(
        report_df.loc[
            ["Normal", "Anomaly",
             "macro avg", "weighted avg"],
            ["precision", "recall", "f1-score"]
        ],
        annot=True,
        fmt=".3f",
        cmap="YlGnBu",
        vmin=0,
        vmax=1
    )

    plt.title("Classification Report")
    plt.tight_layout()

    plt.savefig(
        output / "classification_report.png",
        dpi=300
    )

    plt.close()

    # ======================================
    # 11. ROC CURVE
    # ======================================

    roc_fpr, roc_tpr, _ = roc_curve(
        y_test, scores
    )

    plt.figure(figsize=(7, 6))

    plt.plot(
        roc_fpr,
        roc_tpr,
        label=f"ROC-AUC = {roc_auc:.4f}"
    )

    plt.plot([0, 1], [0, 1], "k--")

    plt.xlabel("False Positive Rate")
    plt.ylabel("True Positive Rate")
    plt.title("ROC Curve")
    plt.legend()
    plt.tight_layout()

    plt.savefig(
        output / "roc_curve.png",
        dpi=300
    )

    plt.close()

    # ======================================
    # 12. PRECISION-RECALL CURVE
    # ======================================

    pr_precision, pr_recall, _ = (
        precision_recall_curve(y_test, scores)
    )

    plt.figure(figsize=(7, 6))

    plt.plot(
        pr_recall,
        pr_precision,
        label=f"AP = {average_precision:.4f}"
    )

    plt.axhline(
        y_test.mean(),
        color="gray",
        linestyle="--",
        label="Random baseline"
    )

    plt.xlabel("Recall")
    plt.ylabel("Precision")
    plt.title("Precision-Recall Curve")
    plt.legend()
    plt.tight_layout()

    plt.savefig(
        output / "precision_recall_curve.png",
        dpi=300
    )

    plt.close()

    # ======================================
    # 13. ANOMALY TYPE ANALYSIS
    # ======================================

    anomaly_samples = test[
        test["actual_label"] == 1
    ]

    type_analysis = anomaly_samples.groupby(
        "anomaly_type"
    ).agg(
        Total=("actual_label", "size"),
        Detected=("predicted_label", "sum")
    )

    type_analysis["Missed"] = (
        type_analysis["Total"] -
        type_analysis["Detected"]
    )

    type_analysis["Recall"] = (
        type_analysis["Detected"] /
        type_analysis["Total"]
    )

    type_analysis.to_csv(
        output / "anomaly_type_analysis.csv"
    )

    print("\nANOMALY TYPE ANALYSIS")
    print(type_analysis)

    # ======================================
    # 14. PERFORMANCE ANALYSIS
    # ======================================

    analysis = f"""
ISOLATION FOREST PERFORMANCE ANALYSIS
=====================================

Evaluation: Synthetic anomaly benchmark
Random State: {RANDOM_STATE}
Contamination: {CONTAMINATION}
Total Test Samples: {len(y_test)}

CLASSIFICATION PERFORMANCE
--------------------------
Accuracy          : {accuracy:.2%}
Precision         : {precision:.2%}
Recall            : {recall:.2%}
F1-Score          : {f1:.2%}
Balanced Accuracy : {balanced_accuracy:.2%}
Specificity       : {specificity:.2%}
ROC-AUC           : {roc_auc:.4f}
Average Precision : {average_precision:.4f}

CONFUSION MATRIX ANALYSIS
-------------------------
True Negatives  : {tn}
False Positives : {fp}
False Negatives : {fn}
True Positives  : {tp}

False Positive Rate : {fpr:.2%}
False Negative Rate : {fnr:.2%}

INTERPRETATION
--------------
The model correctly classified {accuracy:.2%}
of the synthetic benchmark samples.

It detected {tp} out of {tp + fn} injected
anomalies and missed {fn}.

A total of {fp} unmodified baseline samples
were classified as anomalous.

The anomaly F1-score is {f1:.2%}.

LIMITATIONS
-----------
These results represent a synthetic benchmark.

Unmodified process samples are assumed normal,
but their true status has not been verified.

The benchmark uses corrected feature engineering
and a separately trained Isolation Forest.

These results do not establish the accuracy
of the existing deployed model or its ability
to detect real-world malicious processes.
"""

    if fp > 0:
        analysis += (
            "\nInvestigate false alarms and calibrate "
            "the threshold using validation data.\n"
        )

    if fn > 0:
        analysis += (
            "\nInvestigate missed anomaly types and "
            "improve feature representation.\n"
        )

    if accuracy - balanced_accuracy > 0.10:
        analysis += (
            "\nAccuracy may overstate performance "
            "because of class imbalance.\n"
        )

    (output / "performance_analysis.txt").write_text(
        analysis,
        encoding="utf-8"
    )

    print(analysis)


# ==========================================
# MAIN FUNCTION
# ==========================================

def main():

    print("=" * 60)
    print("OS-LEVEL PROCESS ANOMALY DETECTION")
    print("MODEL PERFORMANCE EVALUATION")
    print("=" * 60)

    analyze_existing_results()

    df = load_raw_data()

    train, test = split_dataset(df)

    test = generate_anomalies(train, test)

    y_test, y_pred, scores, test = train_model(
        train, test
    )

    evaluate_model(
        y_test, y_pred, scores, test
    )

    print("\nEvaluation completed successfully.")
    print("Results saved to:", RESULT_DIR)


if __name__ == "__main__":
    main()
