# -*- coding: utf-8 -*-
"""Score Calculator 的自动化测试（pytest）。

运行方式（在仓库根目录）：
    python -m pytest -q

纯逻辑测试不依赖界面；GUI 测试需要本机 Tk 可用（Windows / 有显示环境），不可用时会自动跳过。
"""

import copy
import csv
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import score_calculator as sc  # noqa: E402

REAL_IS_C_DRIVE = sc._is_c_drive


# ---------------------------------------------------------------------------
# 夹具与辅助函数
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def tk_root():
    """整个测试模块共用一个隐藏的 Tk 根窗口，避免反复创建/销毁 Tk 导致的初始化不稳定。"""
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except tk.TclError as exc:  # 无显示环境
        pytest.skip(f"Tk 不可用: {exc}")
    root.withdraw()
    yield root
    try:
        root.destroy()
    except tk.TclError:
        pass


def _clear_root(root):
    for child in list(root.winfo_children()):
        try:
            child.destroy()
        except tk.TclError:
            pass


def _cancel_jobs(root, application):
    for attr in ("_save_job", "_scroll_job"):
        job = getattr(application, attr, None)
        if job is not None:
            try:
                root.after_cancel(job)
            except Exception:
                pass
            setattr(application, attr, None)


@pytest.fixture
def app(tk_root, tmp_path, monkeypatch):
    """创建运行在临时目录中的程序实例（不触碰真实配置）。"""
    monkeypatch.setattr(sc, "CONFIG_FOLDER", str(tmp_path))
    monkeypatch.setattr(sc, "_is_c_drive", lambda path: False)
    monkeypatch.setattr(sc, "_FONT_SCALE", 1.0)
    _clear_root(tk_root)
    application = sc.ScoreCalculatorApp(tk_root)
    yield application
    try:
        _cancel_jobs(tk_root, application)
    except Exception:
        pass
    _clear_root(tk_root)


def widget(app, index):
    return app._widgets[app.questions[index]["id"]]


def set_comment(app, index, text):
    w = widget(app, index)
    w["comment_text"].delete("1.0", "end")
    w["comment_text"].insert("1.0", text)


# ---------------------------------------------------------------------------
# 纯逻辑测试
# ---------------------------------------------------------------------------
def test_parse_number_and_fmt_number():
    assert sc.parse_number("") == 0.0
    assert sc.parse_number(None) == 0.0
    assert sc.parse_number("9") == 9.0
    assert sc.parse_number(" 7.5 ") == 7.5
    assert sc.parse_number("abc") is None
    assert sc.parse_number("-1") is None
    assert sc.fmt_number(9.0) == "9"
    assert sc.fmt_number(7.5) == "7.5"
    assert sc.fmt_number(2.5000) == "2.5"
    assert sc.fmt_number(0.0) == "0"


def test_build_comment_default_style():
    qs = [
        {"title": "1", "comment": "没写"},
        {"title": "2", "comment": ""},
        {"title": "附加题", "comment": "未列最终值班"},
    ]
    assert sc.build_comment(qs) == "1\n没写\n附加题\n未列最终值班"


def test_build_comment_other_styles():
    qs = [
        {"title": "1", "comment": "没写"},
        {"title": "2", "comment": "写了没说"},
        {"title": "附加题", "comment": "未列最终值班"},
    ]
    assert sc.build_comment(qs, "di_ti") == "第1题：没写\n第2题：写了没说\n附加题：未列最终值班"
    assert sc.build_comment(qs, "title_colon") == "1：没写\n2：写了没说\n附加题：未列最终值班"
    assert sc.build_comment(qs, "title_newline", blank_line=True) == (
        "1\n没写\n\n2\n写了没说\n\n附加题\n未列最终值班"
    )
    assert sc.build_comment([]) == ""


def test_compute_total_basic_and_over_max():
    qs = [
        {"title": "1", "max": "9", "score": "9"},
        {"title": "2", "max": "7", "score": "8"},
        {"title": "3", "max": "5", "score": ""},
        {"title": "4", "max": "abc", "score": "x"},
    ]
    total, filled, full, invalid, over = sc.compute_total(qs)
    assert total == 17.0
    assert filled == 2
    assert full == 21.0
    assert over == [("2", 8.0, 7.0)]
    assert len(invalid) == 2
    assert any("满分" in item for item in invalid)
    assert any("得分" in item for item in invalid)


def test_parse_geometry_and_clamp():
    assert sc.parse_geometry("1120x760+100+80") == (1120, 760, 100, 80)
    assert sc.parse_geometry("1120x760") == (1120, 760, None, None)
    assert sc.parse_geometry("abc") is None
    assert sc.parse_geometry("") is None
    assert sc.parse_geometry("100x50+0+0") is None  # 尺寸过小视为非法

    assert sc.clamp_geometry("1120x760+100+80", 1920, 1080) == "1120x760+100+80"
    assert sc.clamp_geometry("300x200", 1920, 1080) == "900x620"
    moved = sc.clamp_geometry("1120x760+5000+5000", 1920, 1080)
    assert moved is not None
    parsed = sc.parse_geometry(moved)
    assert parsed is not None and 0 <= parsed[2] <= 1920 and 0 <= parsed[3] <= 1080
    assert sc.clamp_geometry("garbage", 1920, 1080) is None


def test_records_to_csv_rows():
    records = [
        {
            "student": "张三", "sid": "202301", "paper": "默认试卷",
            "time": "2027-01-01 10:00:00", "total": 9.0, "full": 100.0,
            "items": [
                {"title": "1", "max": "9", "score": "9", "comment": "很好"},
                {"title": "2", "max": "7", "score": "", "comment": ""},
            ],
        },
        {
            "student": "李四", "sid": "", "paper": "第二套",
            "time": "2027-01-01 10:05:00", "total": 4.0, "full": 20.0,
            "items": [
                {"title": "1", "max": "9", "score": "4", "comment": "步骤缺失"},
                {"title": "A", "max": "11", "score": "", "comment": "没写"},
            ],
        },
    ]
    rows = sc.records_to_csv_rows(records)
    header = rows[0]
    assert header[:7] == ["序号", "姓名", "学号", "试卷", "总分", "满分", "时间"]
    # 题号按出现顺序合并：1, 2, A
    assert "1-得分" in header and "2-得分" in header and "A-评语" in header
    assert len(header) == 7 + 3 * 2 + 1
    row1, row2 = rows[1], rows[2]
    assert row1[1] == "张三" and row1[4] == "9" and row1[5] == "100"
    idx_score_1 = header.index("1-得分")
    idx_comment_1 = header.index("1-评语")
    idx_score_A = header.index("A-得分")
    idx_all = header.index("总评语")
    assert row1[idx_score_1] == "9" and row1[idx_comment_1] == "很好"
    assert row2[idx_score_1] == "4" and row2[idx_score_A] == ""
    # 默认总评语格式：题号一行、评语一行
    assert row2[idx_all] == "1\n步骤缺失\nA\n没写"


def test_export_records_csv_roundtrip(tmp_path):
    records = [{
        "student": "张三", "sid": "1", "paper": "默认试卷",
        "time": "2027-01-01 10:00:00", "total": 9.0, "full": 100.0,
        "items": [{"title": "1", "max": "9", "score": "9", "comment": "很好"}],
    }]
    path = tmp_path / "out.csv"
    n = sc.export_records_csv(str(path), records, "di_ti")
    assert n == 1
    with open(path, "r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.reader(fh))
    assert rows[0][0] == "序号"
    assert rows[1][0] == "1"
    assert rows[1][-1] == "第1题：很好"


def test_config_path_forbids_c_drive(tk_root, monkeypatch):
    monkeypatch.setattr(sc.ScoreCalculatorApp, "_resolve_storage_dir",
                        lambda self: r"C:\ScoreCalculatorTest_should_not_exist")
    _clear_root(tk_root)
    with pytest.raises(RuntimeError):
        sc.ScoreCalculatorApp(tk_root)
    assert not os.path.exists(r"C:\ScoreCalculatorTest_should_not_exist")


# ---------------------------------------------------------------------------
# GUI 测试
# ---------------------------------------------------------------------------
def test_initial_defaults(app):
    assert len(app.questions) == 14
    assert sum(float(q["max"]) for q in app.questions) == 100.0
    assert app.questions[0]["title"] == "1" and app.questions[0]["max"] == "9"
    assert app.questions[-1]["title"] == "附加题" and app.questions[-1]["max"] == "9"
    assert app.comment_format == "title_newline"
    assert app.records == [] and app.history == []


def test_full_button_sets_score(app):
    q0 = app.questions[0]
    w = widget(app, 0)
    # 找到该卡片里的「满分」按钮并点击
    buttons = []

    def walk(node):
        for child in node.winfo_children():
            if isinstance(child, sc.tk.Button) and child.cget("text") == "满分":
                buttons.append(child)
            walk(child)

    walk(w["card"])
    assert len(buttons) == 1
    buttons[0].invoke()
    assert q0["score"] == "9"


def test_generate_result_and_copy(app):
    app.student_name_var.set("张三")
    set_comment(app, 0, "没写")
    widget(app, 0)["score_var"].set("9")
    set_comment(app, 1, "写了没说")
    widget(app, 1)["score_var"].set("4")
    app.generate_result()

    assert app.comment_result.get("1.0", "end-1c") == "1\n没写\n2\n写了没说"
    assert app.total_var.get() == "13"
    detail = app.total_detail_var.get()
    assert "已评 2/14 题" in detail and "扣 87 分" in detail
    assert app.total_detail_label.cget("fg") == sc.MUTED

    app.copy_comment()
    assert app.root.clipboard_get() == "1\n没写\n2\n写了没说"
    app.copy_total()
    assert app.root.clipboard_get() == "13"
    app.copy_all()
    assert app.root.clipboard_get() == "1\n没写\n2\n写了没说\n\n总分：13 分"


def test_over_max_warning(app):
    widget(app, 0)["score_var"].set("12")  # 原定满分 9
    app.generate_result()
    detail = app.total_detail_var.get()
    assert "1 题超分" in detail
    assert app.total_detail_label.cget("fg") == sc.DANGER
    assert "超出" in app.status_var.get()

    # 总分高于满分合计时，明细提示「超出满分」
    for i in range(len(app.questions)):
        widget(app, i)["score_var"].set(app.questions[i]["max"])
    widget(app, 0)["score_var"].set("20")
    app.generate_result()
    assert "超出满分" in app.total_detail_var.get()
    assert app.total_detail_label.cget("fg") == sc.DANGER


def test_bulk_fill_and_clear(app):
    app.fill_all_full()
    assert all(q["score"] == q["max"] for q in app.questions)
    assert len(app.history) == 1

    app.clear_all_scores()
    assert all(q["score"] == "" for q in app.questions)
    assert all(q["title"] and q["max"] for q in app.questions)  # 题号与满分保留
    assert app.total_var.get() == "0"

    app.restore_last()  # 恢复到全部满分
    assert all(q["score"] == q["max"] for q in app.questions)
    app.restore_last()  # 恢复初始（无得分）
    assert all(q["score"] == "" for q in app.questions)


def test_fill_all_full_skips_invalid_max(app):
    widget(app, 0)["max_var"].set("abc")
    app.fill_all_full()
    assert app.questions[0]["score"] == ""
    assert app.questions[1]["score"] == app.questions[1]["max"]
    assert "跳过" in app.status_var.get()


def test_reset_clears_only_scores_and_restore(app):
    app.student_name_var.set("张三")
    app.student_id_var.set("202301")
    set_comment(app, 0, "没写")
    widget(app, 0)["score_var"].set("9")
    app.generate_result()

    app.reset_scores()
    q0 = app.questions[0]
    assert q0["comment"] == "" and q0["score"] == ""
    assert q0["title"] == "1" and q0["max"] == "9"
    assert app.total_var.get() == "0"
    assert len(app.history) == 1
    assert "恢复上一条 (1)" in app.restore_btn.cget("text")

    app.restore_last()
    assert app.questions[0]["comment"] == "没写"
    assert app.questions[0]["score"] == "9"
    assert app.total_var.get() == "9"
    assert app.student_name_var.get() == "张三"
    assert len(app.history) == 0


def test_move_question_up_down(app):
    titles = [q["title"] for q in app.questions]
    app.move_question(app.questions[0]["id"], 1)
    assert [q["title"] for q in app.questions][:2] == [titles[1], titles[0]]
    # 把刚才下移的题目移回原位
    app.move_question(app.questions[1]["id"], -1)
    assert [q["title"] for q in app.questions] == titles
    # 越界移动无效
    app.move_question(app.questions[0]["id"], -1)
    assert [q["title"] for q in app.questions] == titles
    app.move_question(app.questions[-1]["id"], 1)
    assert [q["title"] for q in app.questions] == titles
    # 移动后题目内容跟着移动
    set_comment(app, 0, "第一题评语")
    app.move_question(app.questions[0]["id"], 1)
    assert app.questions[1]["comment"] == "第一题评语"


def test_delete_with_confirm_cancel_and_restore(app, monkeypatch):
    titles = [q["title"] for q in app.questions]
    calls = []

    def fake_no(*args, **kwargs):
        calls.append(args)
        return False

    monkeypatch.setattr(sc.messagebox, "askyesno", fake_no)
    app.delete_question(app.questions[0]["id"])
    assert len(app.questions) == len(titles)
    assert app.history == []
    assert calls and "确认删除" in calls[0][0]

    monkeypatch.setattr(sc.messagebox, "askyesno", lambda *a, **k: True)
    app.delete_question(app.questions[0]["id"])
    assert len(app.questions) == len(titles) - 1
    assert len(app.history) == 1

    app.restore_last()
    assert [q["title"] for q in app.questions] == titles


def test_save_record_update_and_new_student(app, tmp_path):
    app.student_name_var.set("张三")
    app.student_id_var.set("202301")
    set_comment(app, 0, "没写")
    widget(app, 0)["score_var"].set("9")

    assert app.save_record() is True
    assert len(app.records) == 1
    assert app.records[0]["total"] == 9.0
    assert app.records[0]["student"] == "张三"
    assert "记录 (1)" in app.records_btn.cget("text")

    # 同一份再次保存 -> 更新同一条记录
    widget(app, 0)["score_var"].set("8")
    assert app.save_record() is True
    assert len(app.records) == 1
    assert app.records[0]["total"] == 8.0

    # 新的一份：自动保存当前并清空
    app.new_student()
    assert len(app.records) == 1
    assert app.student_name_var.get() == "" and app.student_id_var.get() == ""
    assert app.questions[0]["comment"] == "" and app.questions[0]["score"] == ""
    assert app.current_record_id is None

    # 恢复上一条找回刚才的学生与内容
    app.restore_last()
    assert app.student_name_var.get() == "张三"
    assert app.questions[0]["score"] == "8"
    assert app.questions[0]["comment"] == "没写"

    # 导出 CSV
    csv_path = tmp_path / "records.csv"
    n = sc.export_records_csv(str(csv_path), app.records)
    assert n == 1
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.reader(fh))
    assert rows[1][1] == "张三" and rows[1][2] == "202301" and rows[1][4] == "8"


def test_save_record_empty_and_new_student_empty(app, monkeypatch):
    shown = []
    monkeypatch.setattr(sc.messagebox, "showinfo", lambda *a, **k: shown.append(a))
    assert app.save_record() is False
    assert shown
    app.new_student()
    assert app.records == [] and app.history == []


def test_load_record_to_current(app):
    app.student_name_var.set("李四")
    set_comment(app, 0, "步骤缺失")
    widget(app, 0)["score_var"].set("5")
    app.save_record()
    rec = app.records[0]

    app.new_student()
    assert app.questions[0]["comment"] == ""

    app.load_record_to_current(rec)
    assert app.student_name_var.get() == "李四"
    assert app.questions[0]["comment"] == "步骤缺失"
    assert app.questions[0]["score"] == "5"
    assert app.current_record_id == rec["id"]


def test_append_phrase(app):
    app.quick_phrases = ["思路清晰", "计算有误"]
    w = widget(app, 0)
    app._append_phrase(w["comment_text"], "思路清晰")
    assert app.questions[0]["comment"] == "思路清晰"
    app._append_phrase(w["comment_text"], "计算有误")
    assert app.questions[0]["comment"] == "思路清晰，计算有误"
    # 已有结束标点时不再补逗号
    set_comment(app, 0, "写完了。")
    app._append_phrase(w["comment_text"], "思路清晰")
    assert app.questions[0]["comment"] == "写完了。思路清晰"


def test_comment_format_switch(app):
    set_comment(app, 0, "没写")
    set_comment(app, 1, "写了没说")
    app.generate_result()
    assert app.comment_result.get("1.0", "end-1c") == "1\n没写\n2\n写了没说"

    app.comment_format = "di_ti"
    app.generate_result()
    assert app.comment_result.get("1.0", "end-1c") == "第1题：没写\n第2题：写了没说"

    app.comment_format = "title_colon"
    app.blank_line_between = True
    app.generate_result()
    assert app.comment_result.get("1.0", "end-1c") == "1：没写\n\n2：写了没说"


def test_font_scale_rebuild_keeps_content(app):
    app.student_name_var.set("张三")
    set_comment(app, 0, "没写")
    widget(app, 0)["score_var"].set("9")
    app.generate_result()
    before_comment = app.comment_result.get("1.0", "end-1c")

    scale = app.change_font_scale(0.1)
    assert round(scale, 2) == 1.1
    assert app.font_scale == 1.1
    assert app.comment_result.get("1.0", "end-1c") == before_comment
    assert app.total_var.get() == "9"
    assert app.student_name_var.get() == "张三"
    assert widget(app, 0)["comment_text"].get("1.0", "end-1c") == "没写"
    assert app.questions[0]["score"] == "9"

    # 超出范围会被夹紧
    assert app.change_font_scale(10) == sc.FONT_MAX
    assert app.change_font_scale(-10) == sc.FONT_MIN


def test_switch_papers_keeps_separate_content(app):
    set_comment(app, 0, "默认卷评语")

    app.papers["第二套"] = [app._new_question("A", "10"), app._new_question("B", "20")]
    app.switch_paper("第二套")
    assert app.active_paper == "第二套"
    assert [q["title"] for q in app.questions] == ["A", "B"]
    set_comment(app, 0, "第二套评语")

    app.switch_paper(sc.DEFAULT_PAPER_NAME)
    assert len(app.questions) == 14
    assert app.questions[0]["comment"] == "默认卷评语"

    app.switch_paper("第二套")
    assert app.questions[0]["comment"] == "第二套评语"


def test_config_roundtrip_and_v1_migration(tk_root, tmp_path, monkeypatch):
    monkeypatch.setattr(sc, "CONFIG_FOLDER", str(tmp_path))
    monkeypatch.setattr(sc, "_is_c_drive", lambda path: False)
    monkeypatch.setattr(sc, "_FONT_SCALE", 1.0)
    # 写入一份 v1 旧版配置（顶层 questions）
    v1 = {
        "version": 1,
        "new_default_max": "10",
        "questions": [
            {"id": "a", "title": "1", "max": "9", "comment": "旧评语", "score": "8"},
            {"id": "b", "title": "附件", "max": "11", "comment": "", "score": ""},
        ],
    }
    (tmp_path / sc.CONFIG_FILENAME).write_text(json.dumps(v1, ensure_ascii=False), encoding="utf-8")

    _clear_root(tk_root)
    app = sc.ScoreCalculatorApp(tk_root)
    try:
        assert app.active_paper == sc.DEFAULT_PAPER_NAME
        assert len(app.questions) == 2
        assert app.questions[0]["comment"] == "旧评语"
        assert app.quick_phrases == sc.DEFAULT_PHRASES
        assert app.comment_format == "title_newline"

        # 保存后升级为 v2 结构
        app.student_name_var.set("王五")
        set_comment(app, 0, "新评语")
        app.generate_result()
        app.comment_format = "di_ti"
        app.blank_line_between = True
        app.quick_phrases = ["A", "B"]
        app._save_config()

        data = json.loads((tmp_path / sc.CONFIG_FILENAME).read_text(encoding="utf-8"))
        assert data["version"] == 2
        assert data["comment_format"] == "di_ti" and data["blank_line_between"] is True
        assert data["quick_phrases"] == ["A", "B"]
        assert data["student"] == {"name": "王五", "sid": ""}
        assert data["papers"][sc.DEFAULT_PAPER_NAME]["questions"][0]["comment"] == "新评语"
        assert data["records"] == []
    finally:
        _cancel_jobs(tk_root, app)
        _clear_root(tk_root)


def test_change_storage_dir(app, tmp_path, monkeypatch):
    new_dir = tmp_path / "new_location"
    assert app.change_storage_dir(str(new_dir)) is True
    assert os.path.dirname(app.config_path) == str(new_dir)
    assert os.path.exists(os.path.join(str(new_dir), sc.CONFIG_FILENAME))
    # 旧位置的配置文件已移除，并写入了指针文件
    assert not os.path.exists(os.path.join(sc.CONFIG_FOLDER, sc.CONFIG_FILENAME))
    pointer = os.path.join(sc.CONFIG_FOLDER, sc.STORAGE_POINTER_NAME)
    assert open(pointer, encoding="utf-8").read().strip() == str(new_dir)

    # 使用真实的 C 盘判断时，不允许指向 C 盘
    monkeypatch.setattr(sc, "_is_c_drive", REAL_IS_C_DRIVE)
    assert app.change_storage_dir(r"C:\ScoreCalculatorTest_should_not_exist") is False
    assert not os.path.exists(r"C:\ScoreCalculatorTest_should_not_exist")


def test_keyboard_shortcuts_entries(app):
    # 得分框回车：非最后一题只移动焦点；最后一题触发「完成」
    set_comment(app, 0, "没写")
    widget(app, 0)["score_var"].set("9")
    app._focus_next_score(app.questions[0]["id"])
    assert app.total_var.get() == "0"  # 还没到最后一题，不会自动汇总
    app._focus_next_score(app.questions[-1]["id"])
    assert app.total_var.get() == "9"  # 最后一题回车触发完成

    # Ctrl+Enter 完成 / Ctrl+Shift+C 复制评语 / Ctrl+S 保存本份
    app._on_shortcut_generate()
    assert app.comment_result.get("1.0", "end-1c") == "1\n没写"
    app._on_shortcut_copy_comment()
    assert app.root.clipboard_get() == "1\n没写"
    app.student_name_var.set("赵六")
    app._on_shortcut_save()
    assert len(app.records) == 1 and app.records[0]["student"] == "赵六"


def test_persisted_history_loaded_on_restart(tk_root, tmp_path, monkeypatch):
    """重置后的快照写入配置，重新启动程序仍可恢复。"""
    monkeypatch.setattr(sc, "CONFIG_FOLDER", str(tmp_path))
    monkeypatch.setattr(sc, "_is_c_drive", lambda path: False)
    monkeypatch.setattr(sc, "_FONT_SCALE", 1.0)

    _clear_root(tk_root)
    app = sc.ScoreCalculatorApp(tk_root)
    try:
        set_comment(app, 0, "没写")
        widget(app, 0)["score_var"].set("9")
        app.reset_scores()
        app._save_config()
    finally:
        _cancel_jobs(tk_root, app)
        _clear_root(tk_root)

    app2 = sc.ScoreCalculatorApp(tk_root)
    try:
        assert len(app2.history) == 1
        assert app2.questions[0]["comment"] == "" and app2.questions[0]["score"] == ""
        app2.restore_last()
        assert app2.questions[0]["comment"] == "没写"
        assert app2.questions[0]["score"] == "9"
    finally:
        _cancel_jobs(tk_root, app2)
        _clear_root(tk_root)
