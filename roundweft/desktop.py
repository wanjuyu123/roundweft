"""Optional desktop entry point for local Basic reports only."""
import hashlib
import os
from pathlib import Path
import queue
import sys
import threading
import webbrowser

from roundweft.basic_mode import run_basic


def storage(folder):
    """Keep generated reports outside the research tree, stable across launches."""
    root = Path(folder).resolve(strict=True)
    if not root.is_dir() or root == Path(root.anchor) or root == Path.home().resolve():
        raise ValueError("请选择具体项目文件夹。 / Choose a single project folder.")
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
    store = (base / "Roundweft" / "Projects").resolve()
    if store.is_relative_to(root) or root.is_relative_to(store):
        raise ValueError("请选择研究项目，避开报告目录。 / Choose a project outside report storage.")
    key = hashlib.sha256(os.fsencode(os.path.normcase(str(root)))).hexdigest()[:24]
    path = store / key
    if path.resolve() != path:
        raise ValueError("报告目录包含重定向。 / Report directory is redirected.")
    return path


def generate(folder, language, accept=False):
    return run_basic(folder, language=language, state_dir=storage(folder),
                     accept_inferred=accept)


def open_file(path):
    if not path.is_file():
        raise FileNotFoundError(path)
    if sys.platform == "win32":
        os.startfile(str(path))
    elif not webbrowser.open(path.resolve().as_uri()):
        raise OSError(str(path))


def main():
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    root = tk.Tk()
    from roundweft import __version__
    root.title(f"Roundweft {__version__}   ·   Basic")
    root.geometry("700x520")
    root.minsize(590, 475)
    bg, ink, green, soft = "#faf9f5", "#192e36", "#185e50", "#56696b"
    root.configure(bg=bg)
    font = "Microsoft YaHei UI" if sys.platform == "win32" else "TkDefaultFont"
    root.option_add("*Font", (font, 10))
    lang = tk.StringVar(value="zh")
    events = queue.Queue()
    folder = None
    running = False
    report = None

    def tr(zh, en):
        return zh if lang.get() == "zh" else en

    def label(parent, **kw):
        return tk.Label(parent, bg=bg, fg=ink, anchor="w", justify="left", **kw)

    def button(parent, command, primary=False):
        return tk.Button(parent, command=command, fg="white" if primary else green,
                         bg=green if primary else "#e6eee9", relief="flat", bd=0,
                         padx=15, pady=8, cursor="hand2", activebackground="#ceddd7")

    box = tk.Frame(root, bg=bg)
    box.pack(fill="both", expand=True, padx=32, pady=22)
    top = tk.Frame(box, bg=bg)
    top.pack(fill="x")
    label(top, text="Roundweft", font=("Georgia", 20, "bold")).pack(side="left")
    language = ttk.Combobox(top, state="readonly", values=("简体中文", "English"), width=11)
    language.current(0)
    language.pack(side="right", pady=4)
    tk.Frame(box, bg=ink, height=2).pack(fill="x", pady=(14, 16))
    title = label(box, font=(font, 15, "bold"))
    title.pack(fill="x")
    tip = label(box, wraplength=570)
    tip.pack(fill="x", pady=(5, 14))
    row = tk.Frame(box, bg=bg)
    row.pack(fill="x")
    location = tk.StringVar()
    entry = ttk.Entry(row, textvariable=location, state="readonly")
    entry.pack(side="left", fill="both", expand=True, padx=(0, 10))
    choose = button(row, lambda: select())
    choose.pack(side="right")
    notice = label(box, wraplength=575)
    notice.configure(fg=soft, font=(font, 9))
    notice.pack(fill="x", pady=(9, 16))
    actions = tk.Frame(box, bg=bg)
    actions.pack(fill="x")
    start = button(actions, lambda: launch(), True)
    start.pack(side="left")
    example = button(actions, lambda: demo())
    example.pack(side="left", padx=9)
    previous = button(actions, lambda: show(report))
    previous.pack(side="left")
    bar = ttk.Progressbar(box, mode="indeterminate")
    bar.pack(fill="x", pady=(17, 8))
    status = label(box, wraplength=560)
    status.pack(fill="x")
    directory = button(box, lambda: reveal())
    directory.pack(anchor="w", pady=8)

    def update(*unused):
        nonlocal report
        lang.set("en" if language.current() else "zh")
        title.config(text=tr("查看研究项目的变化", "Review changes in a research project"))
        tip.config(text=tr("选择项目文件夹。有 Git 时可回看提交记录。普通文件夹会从第一次运行开始记录，修改后再运行即可对比。",
                           "Choose a project folder. Git history is used when available. Otherwise run once to save a baseline and again after editing."))
        choose.config(text=tr("选择文件夹", "Browse…"))
        location.set(str(folder) if folder else tr("尚未选择项目", "No project selected"))
        entry.xview_moveto(1)
        notice.config(text=tr("只在本机运行，不调用模型。报告和对比记录可能含研究原文，保存在项目之外的本机用户目录。",
                              "Local only. No model calls. Reports and baselines may contain private text. They stay in your local profile, outside the project."))
        report = storage(folder) / "basic" / "report.html" if folder else None
        exists = bool(report and report.is_file())
        start.config(text=tr("更新并打开报告", "Update report") if exists else tr("生成并打开报告", "Generate report"),
                     state="normal" if folder else "disabled")
        example.config(text=tr("查看示例", "View sample"))
        previous.config(text=tr("打开上次报告", "Last report"), state="normal" if exists else "disabled")
        directory.config(text=tr("打开保存位置", "Show saved files"), state="normal" if exists else "disabled")
        status.config(text=tr("可以先查看 12 轮虚构研究示例。", "Explore a fictional study with 12 revisions.") if not folder else
                      (tr("已找到上次报告。", "A saved report is available.") if exists else tr("已选择项目，可以开始。", "Ready to generate your first report.")))

    def select():
        nonlocal folder
        value = filedialog.askdirectory(parent=root, mustexist=True, title=tr("选择一个研究项目", "Choose one project"))
        if value:
            try:
                candidate = Path(value).resolve()
                storage(candidate)
                folder = candidate
                update()
            except (ValueError, OSError) as error:
                messagebox.showerror("Roundweft", str(error), parent=root)

    def show(path):
        try:
            open_file(path)
        except OSError as error:
            messagebox.showerror("Roundweft", tr("无法打开文件，请从保存位置手动打开。", "Open this file manually.") + "\n" + str(error))

    def reveal():
        if sys.platform == "win32":
            os.startfile(str(report.parent))
        else:
            webbrowser.open(report.parent.as_uri())

    def demo():
        base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
        sample = base / "docs" / "demo" / tr("history.html", "history-en.html")
        if sample.is_file():
            show(sample)
        else:
            messagebox.showinfo("Roundweft", tr("此安装方式未含示例。", "Sample unavailable in this installation."))

    def launch(accept=False):
        nonlocal running
        if running or not folder:
            return
        running = True
        selected = lang.get()
        for widget in (language, choose, start, example, previous, directory):
            widget.config(state="disabled")
        status.config(text=tr("正在读取文件和本地历史，大项目可能需要几分钟。", "Reading files and local history. Large projects may take several minutes."))
        bar.start(15)

        def work():
            try:
                events.put(generate(folder, selected, accept))
            except Exception as error:
                events.put(error)

        threading.Thread(target=work, daemon=True).start()
        root.after(100, poll)

    def poll():
        nonlocal running
        try:
            result = events.get_nowait()
        except queue.Empty:
            root.after(100, poll)
            return
        running = False
        bar.stop()
        language.config(state="readonly")
        choose.config(state="normal")
        example.config(state="normal")
        update()
        if isinstance(result, Exception):
            status.config(text=tr("未能生成新报告。请检查项目目录和读取权限。", "Report generation failed. Check the folder and permissions."))
            messagebox.showerror("Roundweft", str(result), parent=root)
        elif result["status"] == "needs_confirmation":
            rounds = result["rounds"]
            detail = "\n".join(f"{r['id']}  {r.get('title', '')[:70]}" for r in rounds[:10])
            if len(rounds) > 10:
                detail += "\n…"
            question = tr(f"根据文件推测出 {len(rounds)} 轮，分组可能有误。是否采用？",
                          f"Use these {len(rounds)} inferred rounds? Grouping is uncertain.")
            if result["inference"]["method"] in {"mtime", "round-paths", "dated-workdirs"}:
                question = tr("要记录当前文件并整理历史线索吗？目录名和修改时间只能帮助分组，无法确认迭代次数。",
                              "Record current files and look for earlier activity? Names and timestamps cannot establish revision counts.")
                detail = tr("报告将保存在本机。", "The report will be stored locally.")
            if messagebox.askyesno("Roundweft", question + "\n\n" + detail, default="no", parent=root):
                launch(True)
            else:
                status.config(text=tr("已取消，未保存新报告。", "Cancelled. No new report saved."))
        else:
            count = len(result["rounds"])
            status.config(text=tr(f"已生成 {count} 轮报告。项目有变化时，再点一次更新。",
                                  f"Report ready · {count} rounds. Run again after making changes."))
            previous_run = result.get("since_last_run") or {}
            if result["observations"].get("folder_history"):
                status.config(text=tr("已整理项目文件和历史线索。", "Project files and history clues are ready."))
            if previous_run.get("status") == "baseline_established":
                status.config(text=tr("已保存第一份记录。修改文件后再运行，就能看到变化。", "Baseline saved. Run again after changing your files."))
            elif previous_run.get("status") == "changed":
                n = previous_run["summary"]["file_change_counts"]["total"]
                status.config(text=tr(f"自上次运行以来，有 {n} 个文件发生变化。", f"Files changed since the last run: {n}."))
            show(Path(result["report"]))

    def close():
        if running:
            messagebox.showinfo("Roundweft", tr("正在生成报告，请完成后关闭。", "Wait for report generation to finish."))
        else:
            root.destroy()

    language.bind("<<ComboboxSelected>>", update)
    root.protocol("WM_DELETE_WINDOW", close)
    update()
    if sys.argv[1:] == ["--self-test"]:
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["LOCALAPPDATA"] = tmp
            folder = Path(tmp) / "demo study"
            folder.mkdir()
            (folder / "scores.csv").write_text("model,score\nbase,0.7\n", encoding="utf-8")
            root.withdraw()
            for idx in (0, 1):
                language.current(idx)
                update()
                result = generate(folder, lang.get(), True)
                page = Path(result["report"]).read_text(encoding="utf-8")
                if "Roundweft" not in page or (folder / ".roundweft").exists():
                    raise RuntimeError("Offline smoke test failed")
                (folder / "scores.csv").write_text("model,score\nbase,0.8\n", encoding="utf-8")
        root.destroy()
        return
    root.mainloop()


if __name__ == "__main__":
    main()
