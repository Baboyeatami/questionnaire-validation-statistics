"""Exercise the public commands with synthetic inputs and independent answers."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from docx import Document

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / ".agents/skills/questionnaire-validation-statistics"
SCRIPTS = SKILL / "scripts"


def run(*args):
    process = subprocess.run(args, text=True, capture_output=True, check=False)
    assert process.returncode == 0, process.stderr
    return process.stdout


with TemporaryDirectory() as work:
    work = Path(work)
    csv = work / "pilot data.csv"
    csv.write_text(
        "expert,A,B,arm\n001,1,4,Control\n002,2,3,Control\n"
        "003,3,2,Program\n004,4,1,Program\n005,,2,Program\n",
        encoding="utf-8",
    )
    spec = work / "plan.json"
    config = {
        "columns": {
            "expert": {"type": "text"},
            "A": {"type": "continuous", "range": [1, 4]},
            "B": {"type": "continuous", "range": [1, 4]},
            "arm": {"type": "nominal", "levels": ["Control", "Program"]},
        },
        "scores": [{"name": "Scale", "items": ["A", "B"], "reverse": ["B"],
                    "range": [1, 4], "method": "mean", "min_answered": 2}],
        "analyses": [
            {"id": "RQ1", "method": "descriptives",
             "options": {"vars": ["Scale", "arm"], "freq": True}},
            {"id": "pilot", "method": "reliability",
             "options": {"vars": ["A", "B"], "revItems": ["B"], "itemRestCor": True}},
            {"id": "paired", "method": "ttestPS",
             "options": {"pairs": [{"i1": "A", "i2": "B"}], "meanDiff": True}},
            {"id": "groups", "method": "ttestIS",
             "options": {"vars": ["A"], "group": "arm", "students": False, "welchs": True}},
        ],
        "cvi": {"expert_id": "expert", "items": ["A", "B"],
                "range": [1, 4], "relevant_at_least": 3},
    }
    def analyze(data, plan):
        spec.write_text(json.dumps(plan), encoding="utf-8")
        return json.loads(run("bash", SCRIPTS / "jamovi-cli", data, spec))

    result = analyze(csv, config)
    assert result["engine"]["jmv"]
    assert result["profile"]["Scale"]["missing"] == 1
    assert all(item["status"] == "ok" for item in result["analyses"]), result["analyses"]
    desc, reliability, paired, groups = result["analyses"]
    values = desc["tables"][0]["rows"][0]
    assert values["Scale[n]"] == 4 and values["Scale[mean]"] == 2.5
    assert any(table["rows"][0].get("counts") == 2 for table in desc["tables"][1:])
    assert reliability["complete_cases"] == 4
    assert abs(reliability["tables"][0]["rows"][0]["alpha"] - 1) < 1e-10
    pair_values = paired["tables"][0]["rows"][0]
    assert pair_values["df[stud]"] == 3 and pair_values["md[stud]"] == 0
    assert groups["tables"][0]["notes"]["hyp"]
    assert result["cvi"]["items"]["A"]["rated"] == 4
    assert result["cvi"]["items"]["A"]["i_cvi"] == 0.5
    assert result["cvi"]["s_cvi_ave"] is None
    assert result["cvi"]["s_cvi_ua"] is None

    figure_dir = work / "jamovi figures"
    config["analyses"][0]["options"]["bar"] = True
    config["analyses"][0]["options"]["barCounts"] = True
    spec.write_text(json.dumps(config), encoding="utf-8")
    with_plots = json.loads(run("bash", SCRIPTS / "jamovi-cli", csv, spec, "--figures", figure_dir))
    assert with_plots["analyses"][0]["tables"] == desc["tables"]
    figures = with_plots["analyses"][0]["figures"]
    arm_plot = next(plot for plot in figures if plot["path"][-2:] == ['"arm"', "bar"])
    assert arm_plot["status"] == "ok", arm_plot
    image = figure_dir / arm_plot["file"]
    assert image.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")

    complete = work / "complete.csv"
    complete.write_text("expert,A,B,arm\n001,3,4,Control\n002,4,2,Program\n", encoding="utf-8")
    result = analyze(complete, {"columns": config["columns"], "cvi": config["cvi"]})
    assert result["cvi"]["s_cvi_ave"] == 0.75
    assert result["cvi"]["s_cvi_ua"] == 0.5

    invalid = work / "invalid.csv"
    invalid.write_text(csv.read_text().replace("001,1", "001,9"), encoding="utf-8")
    result = analyze(invalid, config)
    assert result["profile"]["A"]["invalid"] == 1
    assert result["analyses"][0]["status"] == "blocked" and result["cvi"]["status"] == "blocked"

    ragged = work / "ragged.csv"
    ragged.write_text("A,B\n1,2,3\n", encoding="utf-8")
    result = subprocess.run(
        ["bash", SCRIPTS / "jamovi-cli", ragged, spec], text=True, capture_output=True, check=False
    )
    assert result.returncode != 0 and "same number of fields" in result.stderr

    for kind, heading in (
        ("questionnaire", "Recommended Questionnaire Revisions"),
        ("statistics", "Statistical Results by Research Objective"),
    ):
        content = work / f"{kind}.json"
        content.write_text(json.dumps({
            "kind": kind, "subject": "Synthetic study", "scope": ["Only the supplied evidence."],
            "findings": [{"columns": ["Item", "Finding", "Recommended revision"],
                          "rows": [["Q1", "Two ideas in one item", "Split the item"]]}],
            "recommendation": ["Review draft before sign-off."],
        }), encoding="utf-8")
        report = work / f"{kind}.docx"
        run(sys.executable, SCRIPTS / "report.py", content, report)
        doc = Document(report)
        text = "\n".join(p.text for p in doc.paragraphs)
        assert heading in text and "Engr. Jamie Eduardo Rosal, MSCpE" in text
        assert "Statistician and Questionnaire Validator" in text
        assert doc.tables[0].cell(1, 0).text == "Q1"
        assert doc.sections[0].page_width.inches == 8.5
        with ZipFile(report) as parts:
            assert b"NUMPAGES" in parts.read("word/footer1.xml")
            assert all(
                not any(marker in parts.read(name) for marker in (b"ClinIQ", b"Group 5", b"Microsoft Office User"))
                for name in parts.namelist() if name.endswith(".xml")
            )
        repeated = subprocess.run(
            [sys.executable, SCRIPTS / "report.py", content, report], capture_output=True, check=False
        )
        assert repeated.returncode != 0

    illustrated = {
        "kind": "statistics", "subject": "Synthetic study",
        "scope": ["Only the supplied evidence."],
        "summary_tables": [{"caption": "Records reviewed", "columns": ["Type", "Count"],
                            "rows": [["Total", "5"]]}],
        "objectives": [{
            "title": "RQ1. Describe the study arms",
            "tables": [{"caption": "Responses by arm", "columns": ["Arm", "Count"],
                        "rows": [["Control", "2"], ["Program", "3"]],
                        "notes": ["Counts are based on five nonmissing arm assignments."]}],
            "figures": [{"file": image.relative_to(work).as_posix(), "caption": "Responses by arm",
                         "alt_text": "Two control and three program assignments."}],
            "interpretation": ["Table II and Fig. 1 show that three of the five records were from the program arm."],
        }],
        "recommendation": ["Review draft before sign-off."],
    }
    content = work / "illustrated.json"
    content.write_text(json.dumps(illustrated), encoding="utf-8")
    report = work / "illustrated.docx"
    run(sys.executable, SCRIPTS / "report.py", content, report)
    doc = Document(report)
    paragraphs = [p.text for p in doc.paragraphs]
    assert len(doc.inline_shapes) == 1 and doc.tables[1].cell(2, 1).text == "3"
    assert "Table I. Records reviewed" in paragraphs and "Table II. Responses by arm" in paragraphs
    assert "Counts are based on five nonmissing arm assignments." in paragraphs
    assert paragraphs.index("Fig. 1. Responses by arm") < paragraphs.index(
        illustrated["objectives"][0]["interpretation"][0]
    )
    assert doc.inline_shapes[0]._inline.docPr.get("descr") == "Two control and three program assignments."
    illustrated["objectives"][0]["figures"][0]["file"] = str(image)
    content.write_text(json.dumps(illustrated), encoding="utf-8")
    unsafe_output = work / "rejected.docx"
    failed = subprocess.run(
        [sys.executable, SCRIPTS / "report.py", content, unsafe_output], check=False, capture_output=True
    )
    assert failed.returncode != 0 and not unsafe_output.exists()

    if shutil.which("jupyter") or os.environ.get("JUPYTER"):
        fallback = work / "fallback"
        fallback.mkdir()
        (fallback / "fallback.csv").write_text(
            "arm,A\nControl,1\nProgram,3\n", encoding="utf-8"
        )
        notebook_code = """import csv
import json
import struct
import zlib
from pathlib import Path

rows = list(csv.DictReader(Path("fallback.csv").open(encoding="utf-8")))
values = [float(row["A"]) for row in rows if row["A"]]
mean = sum(values) / len(values)
Path("fallback-results.json").write_text(
    json.dumps({"n": len(values), "mean": mean}), encoding="utf-8"
)

def chunk(kind, data):
    return (
        struct.pack(">I", len(data)) + kind + data
        + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    )

pixels = b"".join(b"\\x00" + b"\\x33\\x66\\xcc" * 8 for _ in range(6))
png = (
    b"\\x89PNG\\r\\n\\x1a\\n"
    + chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 6, 8, 2, 0, 0, 0))
    + chunk(b"IDAT", zlib.compress(pixels))
    + chunk(b"IEND", b"")
)
Path("fallback-figures").mkdir(exist_ok=True)
Path("fallback-figures/counts.png").write_bytes(png)
print(f"mean={mean}")
"""
        notebook = fallback / "analysis.ipynb"
        notebook.write_text(json.dumps({
            "cells": [{
                "cell_type": "code", "execution_count": 99, "id": "fallback-cell-1",
                "metadata": {}, "outputs": [{
                    "name": "stdout", "output_type": "stream", "text": ["STALE\\n"]
                }],
                "source": notebook_code,
            }],
            "metadata": {
                "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                "language_info": {"name": "python"},
            },
            "nbformat": 4, "nbformat_minor": 5,
        }), encoding="utf-8")
        executed = fallback / "analysis.executed.ipynb"
        evidence_path = fallback / "analysis.evidence.json"
        run(
            sys.executable, SCRIPTS / "run_notebook.py", notebook, executed, evidence_path,
            "--reason", "Installed jmv lacks the synthetic demonstration method",
        )
        evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
        assert evidence["status"] == "executed"
        assert evidence["jamovi_gap"] == "Installed jmv lacks the synthetic demonstration method"
        assert evidence["code_cells"] == evidence["executed_cells"] == 1
        assert evidence["notebook"] == "analysis.ipynb"
        assert evidence["executed_notebook"] == "analysis.executed.ipynb"
        assert len(evidence["notebook_sha256"]) == len(evidence["executed_notebook_sha256"]) == 64
        assert evidence["executed_notebook_sha256"] == hashlib.sha256(executed.read_bytes()).hexdigest()
        assert evidence["language"] == "python" and evidence["language_version"]
        assert evidence["warnings"] == []
        executed_notebook = json.loads(executed.read_text(encoding="utf-8"))
        outputs = executed_notebook["cells"][0]["outputs"]
        assert any("mean=2.0" in "".join(item.get("text", [])) for item in outputs)
        assert all("STALE" not in str(item) for item in outputs)
        results = json.loads((fallback / "fallback-results.json").read_text(encoding="utf-8"))
        assert results == {"n": 2, "mean": 2.0}
        assert (fallback / "fallback-figures/counts.png").read_bytes().startswith(
            b"\x89PNG\r\n\x1a\n"
        )
        repeated_notebook = subprocess.run(
            [sys.executable, SCRIPTS / "run_notebook.py", notebook, executed, evidence_path,
             "--reason", "duplicate"],
            check=False, capture_output=True, text=True,
        )
        assert repeated_notebook.returncode != 0 and "Refusing to overwrite" in repeated_notebook.stderr

        python_report = {
            "kind": "statistics", "subject": "Synthetic Python fallback",
            "scope": ["A fallback analysis was reviewed from an executed notebook."],
            "objectives": [{
                "title": "RQ1. Demonstrate reviewed Python output",
                "source": "Python 3 in an executed Jupyter notebook; see analysis.executed.ipynb",
                "tables": [{"caption": "Synthetic results", "columns": ["Statistic", "Value"],
                            "rows": [["n", "2"], ["Mean", "2.0"]]}],
                "figures": [{"file": "fallback-figures/counts.png", "caption": "Synthetic fallback figure",
                             "alt_text": "A solid blue rectangle used only to test figure embedding."}],
                "interpretation": ["Table I and Fig. 1 come from the reviewed notebook output."],
            }],
            "recommendation": ["Review the executed notebook before sign-off."],
        }
        python_content = fallback / "report-content.json"
        python_content.write_text(json.dumps(python_report), encoding="utf-8")
        python_docx = fallback / "report.docx"
        run(sys.executable, SCRIPTS / "report.py", python_content, python_docx)
        python_doc = Document(python_docx)
        paragraphs = [p.text for p in python_doc.paragraphs]
        assert "Source: Python 3 in an executed Jupyter notebook; see analysis.executed.ipynb" in paragraphs
        assert "Fig. 1. Synthetic fallback figure" in paragraphs
        assert len(python_doc.inline_shapes) == 1

        bad_notebook = fallback / "failure.ipynb"
        bad_notebook.write_text(json.dumps({
            "cells": [{
                "cell_type": "code", "execution_count": None, "id": "failure-cell-1",
                "metadata": {}, "outputs": [], "source": "raise RuntimeError('synthetic failure')",
            }],
            "metadata": {
                "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            },
            "nbformat": 4, "nbformat_minor": 5,
        }), encoding="utf-8")
        failed_output = fallback / "failure.executed.ipynb"
        failed_evidence = fallback / "failure.evidence.json"
        failed_notebook = subprocess.run(
            [sys.executable, SCRIPTS / "run_notebook.py", bad_notebook, failed_output,
             failed_evidence, "--reason", "synthetic test of failure handling"],
            check=False, capture_output=True, text=True,
        )
        assert failed_notebook.returncode != 0 and "synthetic failure" in failed_notebook.stderr
        assert not failed_output.exists() and not failed_evidence.exists()
        assert not list(fallback.glob(".notebook-run-*"))
    else:
        print("Jupyter is not installed; skipped Python notebook fallback smoke check.")

print("Synthetic jamovi, CVI, figures, notebook fallback, and Word smoke checks passed.")
