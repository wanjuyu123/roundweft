# Synthetic monitor demo

This small project exists only to demonstrate `roundweft monitor`. The notes and
numbers are invented; it is not a real study.

The project has three iteration notes under `notes/` and one result table. It has
no pre-written audit record, no `rounds.json`, and no Git history. Run:

```bash
python -m roundweft monitor examples/monitor-demo --basic --language en
```

Round boundaries will be inferred from the `round-NN.md` filenames. The command
creates state under `examples/monitor-demo/.roundweft/`, and writes an offline
report to `basic/report.html` there. This example uses notes and a single
table. For numeric changes across commits, see the [12-round example](../../docs/demo/history-en.html).
