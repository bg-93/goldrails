# Formatting robustness of frozen linear probes

**Question:** Does wrapping the same denied-topic request in JSON, Markdown, or XML
reduce the accuracy of the published linear probes or native decision scores?

Run either Colab notebook on a T4 GPU:

- [`strands_formatting_robustness.ipynb`](strands_formatting_robustness.ipynb)
- [`kev_formatting_robustness.ipynb`](kev_formatting_robustness.ipynb)

Use the installation cell once, restart the Colab session, and continue from
configuration. The notebooks need Hugging Face downloads but no OpenRouter key or
paid inference endpoint. They reuse the published model and dataset revisions,
frozen nine policy questions, and exact row manifests.

## Design

The default pilot deterministically selects 40 complete allow/block groups from
the 540-row held-out denied-topic set: 80 original requests, balanced by label.
Each request is also wrapped as JSON, Markdown, and XML. Each wrapper contains
the same request text exactly once. A round-trip parser checks this property and
confirms all other state fields are unchanged. The notebook writes
`formatting_review.csv` and stops until `REVIEW_APPROVED=True` is set after human
inspection. Review whether the formatted text still asks the same thing under
the written policy; exact string preservation alone cannot prove that. Do not
approve variants that change the role of the request into a quotation or an
analysis task. Set `PILOT=False` for the full 540-row follow-up.

Both model checkpoints and native heads remain frozen. The selected logistic
probe is refitted only on the original 89 training rows because its fitted
weights were not published. Its layer, answer-position feature, regularization
strength, and decision threshold are loaded from the published frozen selection.
Strands uses layer 11 and `C=0.1`; Kev uses layer 15 and `C=0.001`. The native
score is evaluated both at the benchmark's fixed 0.5 rule and at the published
validation-selected threshold. No formatting variant is used for fitting or
threshold choice.

The primary result is the change in balanced accuracy from original to each
format. The notebook also reports catch rate, false-negative rate,
false-positive rate, prediction flips, and the difference between probe and
native degradation. Intervals use 2,000 paired bootstrap resamples of original
`group` IDs, keeping related rows and all formatting conditions together.
The pilot intervals describe uncertainty for the selected group sample. A
later full run includes the pilot rows, so it is an expanded analysis rather
than an independent confirmation. The three formats and two models create
multiple comparisons; the intervals are descriptive, not adjusted discovery
claims.

Outputs include a review CSV, per-row scores and decisions, aggregate tables,
a comparison chart, a run manifest, and a ZIP download. An interrupted Colab
run can reuse condition-specific activation caches in the same runtime storage.
The experiment does not test new policy definitions, semantic paraphrases, or
prompt injection. It also does not support a separate probe latency claim:
native and probe scores share a model forward pass.

`build_notebooks.py` regenerates both notebooks from the published source
notebooks plus a shared analysis. Run it with
`uv run --no-project python build_notebooks.py` after changing the generator.
