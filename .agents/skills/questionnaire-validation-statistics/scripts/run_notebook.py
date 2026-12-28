"""Execute a fallback analysis notebook in a clean kernel and record evidence."""

import argparse
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_new(path, data):
    with path.open("xb") as stream:
        stream.write(data)


def relative(path, start):
    return Path(os.path.relpath(path.resolve(), start.resolve())).as_posix()


def clean_notebook(source):
    try:
        notebook = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError(f"Could not read notebook JSON: {error}") from None
    if not isinstance(notebook, dict) or notebook.get("nbformat") != 4 or not isinstance(
        notebook.get("cells"), list
    ):
        raise ValueError("Expected a Jupyter notebook in nbformat 4")
    code_cells = [
        cell for cell in notebook["cells"]
        if isinstance(cell, dict) and cell.get("cell_type") == "code"
    ]
    if not code_cells:
        raise ValueError("Notebook must contain at least one code cell")
    for cell in code_cells:
        cell["outputs"] = []
        cell["execution_count"] = None
    notebook.setdefault("metadata", {}).pop("widgets", None)
    return notebook, len(code_cells)


def jupyter_command():
    configured = os.environ.get("JUPYTER")
    candidates = [shlex.split(configured)] if configured else []
    executable = shutil.which("jupyter")
    if executable:
        candidates.append([executable])
    candidates.append([sys.executable, "-m", "jupyter"])
    for command in candidates:
        try:
            version = subprocess.run(
                [*command, "--version"], text=True, capture_output=True, timeout=30, check=False
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if version.returncode == 0:
            return command, version.stdout.strip()
    raise ValueError(
        "Jupyter is required for Python fallback analysis. Install Jupyter and a Python kernel, "
        "or set JUPYTER to the launcher command."
    )


def execute(source, output, evidence_path, reason, timeout, kernel):
    if source.suffix.lower() != ".ipynb" or not source.is_file():
        raise ValueError("Notebook must be an existing .ipynb file")
    if output.suffix.lower() != ".ipynb" or evidence_path.suffix.lower() != ".json":
        raise ValueError("Use .ipynb and .json paths for the executed notebook and evidence")
    if not reason.strip():
        raise ValueError("Record why jamovi cannot perform the analysis in --reason")
    if timeout < 1:
        raise ValueError("timeout must be a positive integer")
    for target in (output, evidence_path):
        if target.exists():
            raise ValueError(f"Refusing to overwrite an existing file: {target}")
        if not target.parent.is_dir():
            raise ValueError(f"Output directory does not exist: {target.parent}")

    notebook, code_count = clean_notebook(source)
    jupyter, jupyter_version = jupyter_command()
    source_hash = sha256(source)

    with tempfile.TemporaryDirectory(prefix="notebook-output-") as output_temp:
        clean_input = None
        try:
            descriptor, name = tempfile.mkstemp(
                prefix=".notebook-run-", suffix=".ipynb", dir=source.parent
            )
            os.close(descriptor)
            clean_input = Path(name)
            clean_input.write_text(json.dumps(notebook), encoding="utf-8")
            command = [
                *jupyter, "nbconvert", "--to", "notebook", "--execute",
                "--output", "executed.ipynb", "--output-dir", output_temp,
                f"--ExecutePreprocessor.timeout={timeout}",
            ]
            if kernel:
                command.append(f"--ExecutePreprocessor.kernel_name={kernel}")
            command.append(str(clean_input))
            total_timeout = timeout * code_count + 60
            try:
                process = subprocess.run(
                    command, cwd=source.parent, text=True, capture_output=True,
                    timeout=total_timeout, check=False,
                )
            except subprocess.TimeoutExpired:
                raise ValueError(
                    f"Notebook execution exceeded {total_timeout} seconds"
                ) from None
            if process.returncode != 0:
                details = (process.stderr.strip() or process.stdout.strip())[-2000:]
                raise ValueError(f"Notebook execution failed: {details}")
            executed_path = Path(output_temp) / "executed.ipynb"
            if not executed_path.is_file():
                raise ValueError("Jupyter did not write an executed notebook")
            executed_bytes = executed_path.read_bytes()
        finally:
            if clean_input is not None:
                clean_input.unlink(missing_ok=True)

    try:
        executed = json.loads(executed_bytes)
    except json.JSONDecodeError:
        raise ValueError("Jupyter wrote an unreadable executed notebook") from None
    cells = executed.get("cells")
    if not isinstance(cells, list):
        raise TypeError("Executed notebook is missing cells")
    code_cells = [
        cell for cell in cells if isinstance(cell, dict) and cell.get("cell_type") == "code"
    ]
    if len(code_cells) != code_count:
        raise ValueError("Executed notebook does not match the source code-cell count")
    warnings = []
    image_outputs = 0
    for cell in code_cells:
        if not isinstance(cell.get("execution_count"), int):
            raise TypeError("A code cell was not executed")
        for result in cell.get("outputs", []):
            if result.get("output_type") == "error":
                text = result.get("evalue") or result.get("ename") or "unknown error"
                raise ValueError(f"Notebook cell failed: {text}")
            if result.get("output_type") == "stream" and result.get("name") == "stderr":
                warnings.append("".join(result.get("text", [])).strip())
            if isinstance(result.get("data"), dict) and any(
                key.startswith("image/") for key in result["data"]
            ):
                image_outputs += 1
    warnings = [warning for warning in warnings if warning]

    evidence = {
        "status": "executed",
        "jamovi_gap": reason.strip(),
        "executed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "notebook": relative(source, evidence_path.parent),
        "notebook_sha256": source_hash,
        "executed_notebook": relative(output, evidence_path.parent),
        "executed_notebook_sha256": hashlib.sha256(executed_bytes).hexdigest(),
        "kernel": executed.get("metadata", {}).get("kernelspec", {}).get("name"),
        "language": executed.get("metadata", {}).get("language_info", {}).get("name"),
        "language_version": executed.get("metadata", {}).get("language_info", {}).get("version"),
        "jupyter": jupyter_version,
        "code_cells": code_count,
        "executed_cells": len(code_cells),
        "image_outputs": image_outputs,
        "warnings": warnings,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    evidence_path.parent.mkdir(parents=True, exist_ok=True)
    output_created = False
    try:
        write_new(output, executed_bytes)
        output_created = True
        write_new(
            evidence_path,
            (json.dumps(evidence, indent=2) + "\n").encode("utf-8"),
        )
    except OSError:
        if output_created:
            output.unlink(missing_ok=True)
        raise
    return evidence


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("notebook", type=Path, help="Source .ipynb to execute")
    parser.add_argument("executed", type=Path, help="New path for the executed notebook")
    parser.add_argument("evidence", type=Path, help="New JSON path for execution evidence")
    parser.add_argument("--reason", required=True, help="Why installed jamovi cannot run this analysis")
    parser.add_argument("--timeout", type=int, default=600, help="Timeout per code cell in seconds")
    parser.add_argument("--kernel", help="Jupyter kernel name; defaults to the notebook kernel")
    args = parser.parse_args()
    try:
        evidence = execute(
            args.notebook, args.executed, args.evidence, args.reason, args.timeout, args.kernel
        )
    except (ValueError, TypeError, OSError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
    print(f"Executed notebook: {args.executed}")
    print(f"Evidence: {args.evidence}")
    print(f"Execution status: {evidence['status']}; review the computation before reporting.")


if __name__ == "__main__":
    main()
