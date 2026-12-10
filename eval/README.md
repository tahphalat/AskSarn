# Offline dev baseline

Run from the repository root in PowerShell after installing the project dependencies into `.venv`.

```powershell
.\.venv\Scripts\python.exe -X utf8 -m eval.run_dev
.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider -q
```

The evaluator prints JSON for the dev split. It records the first retrieved page separately from the final answer and citation. A top-1 hit requires the gold filename and physical PDF page. A final evidence match additionally requires the exact gold quote. Automatic correctness requires both that evidence match and a full match to an accepted answer, ignoring whitespace. Other returned answers on answerable cases are marked for manual review. Any answer on an unanswerable case counts as a false answer.
