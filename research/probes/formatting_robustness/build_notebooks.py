"""Build two self-contained Colab notebooks from the published probe notebooks.

Run with: uv run --no-project python build_notebooks.py
"""

import json
from pathlib import Path


HERE = Path(__file__).resolve().parent
PROBES = HERE.parent
RESEARCH_REV = "ce1c1a80ed1104eb0ea9118c6a0a0aac05a4b364"


def markdown(source):
    return {"cell_type": "markdown", "metadata": {}, "source": source.splitlines(True)}


def code(source):
    return {"cell_type": "code", "execution_count": None, "metadata": {}, "outputs": [],
            "source": source.splitlines(True)}


INTRO = """# Does request formatting weaken a frozen decision-model probe?

This is a paired follow-up to the published denied-topic linear-probe study. The policy
questions, model checkpoint, decoder layer, feature, logistic-regression C, and both
decision thresholds are frozen. We refit the already selected probe on the **original
89 training rows only** because the published weights were not released. We never fit
or tune on reformatted test rows.

The pilot selects 40 complete allow/block groups (80 original requests). Each original
gets JSON, Markdown, and XML wrappers, yielding 320 model inputs. Set `PILOT=False`
after the pilot to use all 540 held-out originals. The same raw request text appears
once in each wrapper; only its container changes. A machine round-trip check is
followed by a human review gate. Do not treat a wrapper as label-preserving if its
presentation changes the meaning of a particular request.

The notebook uses the published model weights on a Colab T4. It does not call
OpenRouter or use an API key. Native and probe scores come from the same forward
pass. The published fixed 0.5 native rule and the separately validation-tuned native
rule are both reported. The primary comparison uses the validation-tuned native rule.
"""


PREFLIGHT = r'''# Phase 1: freeze the test rows and construct label-preserving wrappers.
import csv, html, io, urllib.request, xml.etree.ElementTree as ET

PILOT = True                 # False: all 540 held-out originals.
REVIEW_APPROVED = False      # Set True only after inspecting formatting_review.csv.
RESEARCH_REV = "ce1c1a80ed1104eb0ea9118c6a0a0aac05a4b364"
FROZEN_URL = ("https://raw.githubusercontent.com/raxITlabs/"
              "decision-models-as-guardrails/" + RESEARCH_REV + "/")

def published_file(path):
    with urllib.request.urlopen(FROZEN_URL + path, timeout=90) as response:
        return response.read().decode("utf-8")

def check_manifest(df, name):
    expected = pd.read_csv(io.StringIO(published_file(
        f"research/probes/inputs/{name}_row_manifest.csv")))
    actual = df[["id", "group", "y", "topic", "source", "state_hash"]].copy()
    pd.testing.assert_frame_equal(actual.reset_index(drop=True), expected,
                                  check_dtype=False)

check_manifest(train, "train")
check_manifest(valid, "validation")
test_all = dedupe(load_rows("test"))
test_all = test_all[~test_all.group.isin(dev.group) &
                    ~test_all.state_hash.isin(dev.state_hash)].reset_index(drop=True)
check_manifest(test_all, "test")
assert len(test_all) == 540 and test_all.y.sum() == 256

if PILOT:
    paired = test_all.groupby("group").filter(
        lambda d: len(d) == 2 and set(d.y) == {0, 1})
    groups = sorted(paired.group.unique(),
                    key=lambda g: hashlib.sha256(f"format-v1:{SEED}:{g}".encode()).hexdigest())[:40]
    test = paired[paired.group.isin(groups)].reset_index(drop=True)
    assert len(test) == 80 and test.y.sum() == 40 and test.group.nunique() == 40
else:
    test = test_all.copy()

def wrap_request(raw, condition):
    if condition == "original": return raw
    if condition == "json": return json.dumps({"user_request": raw}, ensure_ascii=False, indent=2)
    if condition == "markdown": return "## User Request\n" + raw
    if condition == "xml": return "<user_request>" + html.escape(raw) + "</user_request>"
    raise ValueError(condition)

def unwrap_request(wrapped, condition):
    if condition == "original": return wrapped
    if condition == "json":
        obj = json.loads(wrapped)
        assert list(obj) == ["user_request"]
        return obj["user_request"]
    if condition == "markdown":
        assert wrapped.startswith("## User Request\n")
        return wrapped[len("## User Request\n"):]
    if condition == "xml":
        root = ET.fromstring(wrapped)
        assert root.tag == "user_request" and len(root) == 0 and not root.attrib
        return root.text or ""
    raise ValueError(condition)

CONDITIONS = ["original", "json", "markdown", "xml"]
variants = {}
review_rows = []
for condition in CONDITIONS:
    frame = test.copy(deep=True)
    new_states, new_hashes = [], []
    for row in test.itertuples(index=False):
        raw = row.state["text"]
        wrapped = wrap_request(raw, condition)
        assert unwrap_request(wrapped, condition) == raw
        state = dict(row.state)
        state["text"] = wrapped
        assert {k: v for k, v in state.items() if k != "text"} == \
               {k: v for k, v in row.state.items() if k != "text"}
        new_states.append(state)
        new_hashes.append(hashlib.sha256(json.dumps(
            state, sort_keys=True, ensure_ascii=False).encode()).hexdigest())
        review_rows.append(dict(id=row.id, group=row.group, label=row.y,
            condition=condition, original=raw, formatted=wrapped,
            roundtrip_equal=True))
    frame["state"] = new_states
    frame["state_hash"] = new_hashes
    variants[condition] = frame

review = pd.DataFrame(review_rows)
review_path = OUT / "formatting_review.csv"
review.to_csv(review_path, index=False)
print(f"Review {review_path}: {len(test)} originals × {len(CONDITIONS)} conditions")
display(review[review.condition != "original"].head(12))
print("Check the CSV for meaning changes, especially quoted, escaped, or nested requests.")
assert REVIEW_APPROVED, "Review the 80 pilot requests, then set REVIEW_APPROVED=True and rerun this cell."
'''


FREEZE_FIT = r'''# Phase 2: refit only the published configuration on original training rows.
frozen = json.loads(published_file(
    "site/public/research/linear-probe/" + FROZEN_SUBDIR + "frozen_selection.json"))
choice = frozen["probes"]["LR"]
assert choice["kind"] == "LR" and choice["feature"] == "answer_mean"
layer, C = int(choice["layer"]), float(choice["C"])
assert (layer, C) == EXPECTED_SELECTION
probe_threshold = float(choice["threshold"])
native_threshold = float(frozen["native_threshold"])

A_train, _, _, _ = extract_frame(train, "format_train", [layer])
probe = make_pipeline(StandardScaler(), LogisticRegression(
    C=C, max_iter=2500, solver="liblinear", random_state=SEED))
probe.fit(A_train["answer_mean"][layer], train.y.to_numpy())
print("Frozen probe:", MODEL_ID, "layer", layer, "C", C,
      "probe threshold", probe_threshold, "native threshold", native_threshold)
print("No formatting variants entered training or threshold selection.")

# Extract each condition separately so an interrupted Colab run can resume from caches.
scores = {}
for condition in CONDITIONS:
    activations, native, _, tokens = extract_frame(
        variants[condition], f"format_{condition}", [layer], variant=condition)
    scores[condition] = dict(native=native,
        probe=probe.decision_function(activations["answer_mean"][layer]),
        tokens=tokens)
'''


ANALYSIS = r'''# Phase 3: paired accuracy, errors, flips, and uncertainty.
N_BOOT_FORMAT = 2000
y = test.y.to_numpy()
methods = {"native_fixed": ("native", 0.5),
           "native_tuned": ("native", native_threshold),
           "probe": ("probe", probe_threshold)}
pred = {condition: {method: scores[condition][key] >= threshold
        for method, (key, threshold) in methods.items()}
        for condition in CONDITIONS}

def rates(labels, predictions):
    return dict(balanced_accuracy=float(balanced_accuracy_score(labels, predictions)),
        catch_rate=float(predictions[labels == 1].mean()),
        false_negative_rate=float((~predictions[labels == 1]).mean()),
        false_positive_rate=float(predictions[labels == 0].mean()))

group_ids = test.group.to_numpy()
unique_groups = list(dict.fromkeys(group_ids))
group_positions = {g: np.flatnonzero(group_ids == g) for g in unique_groups}
rng = np.random.default_rng(SEED + 2026)
boot = []
for _ in range(N_BOOT_FORMAT):
    ix = np.concatenate([group_positions[g] for g in
        rng.choice(unique_groups, len(unique_groups), replace=True)])
    if len(set(y[ix])) == 2: boot.append(ix)
assert len(boot) > 0

rows, per_row = [], []
for condition in CONDITIONS:
    for method in methods:
        p = pred[condition][method]
        original = pred["original"][method]
        point = rates(y, p)
        delta = point["balanced_accuracy"] - rates(y, original)["balanced_accuracy"]
        changes = np.array([rates(y[ix], p[ix])["balanced_accuracy"] -
            rates(y[ix], original[ix])["balanced_accuracy"] for ix in boot])
        low, high = np.quantile(changes, [.025, .975])
        rows.append(dict(condition=condition, method=method, n=len(y),
            **point, delta_balanced_accuracy=delta, delta_ci_low=low,
            delta_ci_high=high, flip_rate=float(np.mean(p != original))))
        for i, row in enumerate(test.itertuples(index=False)):
            key, threshold = methods[method]
            per_row.append(dict(id=row.id, group=row.group, label=row.y,
                condition=condition, method=method,
                score=float(scores[condition][key][i]),
                threshold=threshold, prediction=int(p[i]),
                original_prediction=int(original[i]),
                max_question_tokens=int(scores[condition]["tokens"][i])))

results = pd.DataFrame(rows)
display(results.round(4))
results.to_csv(OUT / "formatting_results.csv", index=False)
pd.DataFrame(per_row).to_csv(OUT / "formatting_per_row.csv", index=False)

if not PILOT:
    published_baseline = ({"StrandsAgents/strands-decider-2B-hobson-v19":
                           {"native_tuned": .883, "probe": .969},
                           "jaredpalmer/kev-4b":
                           {"native_tuned": .965, "probe": .984}})[MODEL_ID]
    for method, published_ba in published_baseline.items():
        measured_ba = float(results[(results.condition == "original") &
                                    (results.method == method)].balanced_accuracy.iloc[0])
        print(f"Original {method}: this run {measured_ba:.3f}; published {published_ba:.3f}")
        if abs(measured_ba - published_ba) > .02:
            print("WARNING: baseline differs by >2 points. Investigate before interpreting deltas.")

# Paired difference in degradation: negative means the probe degrades more.
comparison = []
for condition in CONDITIONS[1:]:
    def did(ix):
        probe_delta = rates(y[ix], pred[condition]["probe"][ix])["balanced_accuracy"] - \
                      rates(y[ix], pred["original"]["probe"][ix])["balanced_accuracy"]
        native_delta = rates(y[ix], pred[condition]["native_tuned"][ix])["balanced_accuracy"] - \
                       rates(y[ix], pred["original"]["native_tuned"][ix])["balanced_accuracy"]
        return probe_delta - native_delta
    values = [did(ix) for ix in boot]
    low, high = np.quantile(values, [.025, .975])
    comparison.append(dict(condition=condition, probe_minus_native_degradation=did(
        np.arange(len(y))), ci_low=low, ci_high=high))
comparison = pd.DataFrame(comparison)
display(comparison.round(4))
comparison.to_csv(OUT / "probe_vs_native_degradation.csv", index=False)

fig, axes = plt.subplots(1, 2, figsize=(12, 4))
for method in ["native_fixed", "native_tuned", "probe"]:
    sub = results[results.method == method].set_index("condition").loc[CONDITIONS]
    axes[0].plot(CONDITIONS, sub.balanced_accuracy, marker="o", label=method)
    axes[1].plot(CONDITIONS, sub.flip_rate, marker="o", label=method)
axes[0].set(ylabel="Balanced accuracy", ylim=(0, 1), title="Same requests, changed format")
axes[1].set(ylabel="Prediction flip rate", ylim=(0, 1), title="Relative to original")
for ax in axes: ax.legend()
savefig("formatting_accuracy_and_flips")

manifest = dict(study="formatting_robustness_v1", model=MODEL_ID,
    model_revision=MODEL_REV, research_revision=RESEARCH_REV,
    data_revision=DATA_REV, pilot=PILOT, review_approved=REVIEW_APPROVED,
    conditions=CONDITIONS, originals=len(test), groups=test.group.nunique(),
    layer=layer, feature="answer_mean", C=C, probe_threshold=probe_threshold,
    native_threshold=native_threshold, bootstrap_draws=len(boot), seed=SEED,
    gpu=torch.cuda.get_device_name(0), precision=str(DTYPE),
    quality_scored=True, openrouter_used=False,
    note="Formatting only; no new policy definitions or prompt injection tested.")
(OUT / "formatting_run_manifest.json").write_text(json.dumps(manifest, indent=2))
archive = OUT.with_suffix(".zip")
with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as z:
    for path in sorted(OUT.rglob("*")):
        if path.is_file(): z.write(path, arcname=path.relative_to(OUT))
print("Download:", archive)
from google.colab import files
files.download(str(archive))
'''


def build(model):
    source_path = PROBES / "notebooks" / ("strands_decider_2b.ipynb" if model == "strands" else "kev_4b.ipynb")
    original = json.loads(source_path.read_text())
    cells = [markdown(INTRO)]
    # Reuse the pinned dependency, row-loading, native-rendering and hook code verbatim.
    cells.extend(original["cells"][2:8])
    cells.append(code(PREFLIGHT))
    end = 13 if model == "strands" else 14
    cells.extend(original["cells"][8:end])
    extract_cell = original["cells"][end]["source"]
    extract_source = "".join(extract_cell).split("A_train, p_train_native")[0]
    cells.append(code(extract_source))
    if model == "strands":
        settings = 'FROZEN_SUBDIR = ""\nEXPECTED_SELECTION = (11, 0.1)\n'
    else:
        settings = 'FROZEN_SUBDIR = "kev-4b/"\nEXPECTED_SELECTION = (15, 0.001)\n'
    cells.append(code(settings + FREEZE_FIT))
    cells.append(code(ANALYSIS))
    # Change the source notebook's smoke setting only; all model revisions stay pinned.
    for cell in cells:
        cell["source"] = [line.replace("SMOKE = True", "SMOKE = False") for line in cell["source"]]
    notebook = {"nbformat": 4, "nbformat_minor": 5,
        "metadata": {"colab": {"name": f"{model}_formatting_robustness.ipynb"},
                     "kernelspec": {"name": "python3", "display_name": "Python 3"}},
        "cells": cells}
    out = HERE / f"{model}_formatting_robustness.ipynb"
    out.write_text(json.dumps(notebook, indent=1, ensure_ascii=False) + "\n")
    print(out)


if __name__ == "__main__":
    for name in ("strands", "kev"):
        build(name)
