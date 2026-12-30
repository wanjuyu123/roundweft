# Synthetic monitor demo

This small project exists only to demonstrate `roundweft monitor`. The notes and
numbers are invented; it is not a real study.

The project has three iteration notes under `notes/` and one result table. It has
no pre-written audit record, no `rounds.json`, and no Git history. Run:

```bash
python -m roundweft monitor examples/monitor-demo --agent claude-code
```

Round boundaries will be inferred from the `round-NN.md` filenames. The command
creates state under `examples/monitor-demo/.roundweft/`, runs a separate Claude
Code auditor on a read-only snapshot, verifies evidence and numeric assertions,
and writes a report.
