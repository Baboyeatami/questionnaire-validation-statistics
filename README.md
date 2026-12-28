# Questionnaire Validation and Statistical Reporting

One Agent Skill for **OpenCode** and **Codex**. It reviews research proposals and questionnaires, links objectives and items to dataset columns, runs jamovi analyses from the command line, and generates Word reports with editable tables, informative statistical figures, and interpretations by research objective. When the installed jamovi libraries cannot perform a required analysis, the skill uses Python in a cleanly executed Jupyter notebook, reviews the computation and outputs, records the evidence, and labels the source in the report. It also computes content validity indices from expert ratings and checks the reliability of pilot scales when the available data support those analyses.

## Use

Clone this repository and open it as a workspace in either agent, or copy the entire `.agents/skills/questionnaire-validation-statistics` directory into the `.agents/skills/` directory of an existing study workspace. To make it available across your local projects, place the directory under `~/.agents/skills/` instead.

| Host | How to use it |
| --- | --- |
| OpenCode | Ask for `@questionnaire-validation-statistics` and name the input files. |
| Codex CLI or IDE | Select `$questionnaire-validation-statistics` and name the input files. |

Example:

> Use questionnaire-validation-statistics to review `Proposal.docx` and `Questionnaire.docx`, check `Pilot.csv` against `Codebook.xlsx`, and produce the Word reports supported by these files.

The same skill covers proposal-only or blank-questionnaire reviews, expert content-validity ratings, pilot response files, and full statistical analyses. Draft reports use the supplied layout and credit **Engr. Jamie Eduardo Rosal, MSCpE — Statistician and Questionnaire Validator**.

If the separate `humanize-like-jamie` skill is installed in your agent, the reporting skill invokes it for the narrative without changing the statistics, tables, or figures. Otherwise the reports use a formal research tone. The companion skill and its writing samples are not bundled.

## Requirements

- Python 3 with `python-docx` for the Word reports.
- jamovi Desktop on macOS, or R with `jmv` and `jsonlite` for the data computations. The skill's `jamovi-cli` launcher runs jamovi's own `jmv` analysis package; it is not a command shipped with the desktop app. CSV is built in; Excel and native jamovi imports require `readxl` and `jmvReadWrite`, respectively.
- Jupyter and a Python kernel only when an analysis is unavailable in `jmv`; install in that kernel any statistical packages the notebook uses (for example `numpy`, `pandas`, `scipy`, `statsmodels`, or `matplotlib`). Supported jamovi analyses stay in jamovi.

See [the CLI and report reference](.agents/skills/questionnaire-validation-statistics/references/workflow.md) for analysis and figure options, Python fallback evidence requirements, input formats, and example report content. Run `python3 tests/smoke.py` to check jamovi calculations, plot export, notebook execution and evidence, and Word embedding using synthetic data.

The included Word template contains layout elements only. Keep actual proposals, questionnaires, study datasets, and generated reports in your study workspace.
