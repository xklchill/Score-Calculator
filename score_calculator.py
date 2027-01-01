# -*- coding: utf-8 -*-
"""Score Calculator · 逐题评语与总分计算器（Tkinter 桌面版）

功能概览：
- 逐题「题号 + 原定满分」可增删、上下移动；每题填评语与得分，可一键满分
- 「完成」按题号汇总总评语并累加总分，可复制；成绩自动校验超满分与扣分
- 多份评分记录（学生姓名/学号）、记录回看、载入、导出 CSV
- 多套试卷模板；常用评语短语；总评语格式可切换
- 重置 / 删除前保存快照，可「恢复上一条」；快照随配置持久化
- 配置默认保存在 G:\\分数计算器（禁止写入 C 盘，可在设置中更改目录）
"""

import copy
import csv
import json
import os
import re
import shutil
import sys
import time
import uuid
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

# conda 环境装在含中文的路径下时，Tcl 自动推导的路径会乱码，需显式指定
if not getattr(sys, "frozen", False):
    _conda_tcl = os.path.join(sys.prefix, "Library", "lib", "tcl8.6")
    _conda_tk = os.path.join(sys.prefix, "Library", "lib", "tk8.6")
    if os.path.isdir(_conda_tcl) and os.path.isdir(_conda_tk):
        os.environ["TCL_LIBRARY"] = _conda_tcl
        os.environ["TK_LIBRARY"] = _conda_tk

# ---------------------------------------------------------------------------
# 配色与字体
# ---------------------------------------------------------------------------
BG = "#F1F5F9"
CARD_BG = "#FFFFFF"
INNER_BG = "#F8FAFC"
BORDER = "#E2E8F0"
TEXT = "#1E293B"
MUTED = "#64748B"
ACCENT = "#2563EB"
ACCENT_HOVER = "#1D4ED8"
DANGER = "#DC2626"
DANGER_HOVER = "#B91C1C"
SUCCESS = "#059669"
SUCCESS_HOVER = "#047857"

FONT_NAME = "Microsoft YaHei UI"
FONT_MIN, FONT_MAX, FONT_STEP = 0.8, 1.5, 0.1
_FONT_SCALE = 1.0


def F(size, bold=False):
    """按全局字号缩放生成字体元组。"""
    scaled = max(7, int(round(size * _FONT_SCALE)))
    return (FONT_NAME, scaled, "bold" if bold else "normal")


MAX_HISTORY = 30          # 内存中保留的历史快照数
PERSIST_HISTORY = 10      # 写入配置持久化的历史快照数

# 配置文件默认保存在当前项目文件夹，禁止写入 C 盘
CONFIG_FOLDER = r"G:\分数计算器"
CONFIG_FILENAME = "分数计算器配置.json"
STORAGE_POINTER_NAME = ".storage_dir"      # 自定义保存目录时写入的指针文件

DEFAULT_PAPER_NAME = "默认试卷"
COMMENT_FORMATS = (
    ("title_newline", "题号一行、评语一行（默认）"),
    ("di_ti", "第X题：评语"),
    ("title_colon", "题号：评语"),
)
COMMENT_FORMAT_KEYS = tuple(k for k, _ in COMMENT_FORMATS)

DEFAULT_PHRASES = ["思路清晰", "步骤不完整", "计算有误", "概念不清", "未作答", "表述不准确"]

# 默认题目配置（首次启动或配置文件不存在时使用）
DEFAULT_QUESTIONS = [
    ("1", "9"), ("2", "7"), ("24-1-1", "7"), ("24-4-1", "6"),
    ("25.2-1", "11"), ("25.3-1", "7"), ("24.1-3", "5"), ("24-3", "8"),
    ("25.2-7", "7"), ("25.2-6", "4"), ("26.1-1", "6"), ("26.2-3", "6"),
    ("26.3-1", "8"), ("附加题", "9"),
]

PLACEHOLDER_TEXT = "点击「完成」后，按题号汇总的评语会显示在这里"
PLACEHOLDER_MARK = "点击「完成」后"


# ---------------------------------------------------------------------------
# 纯逻辑函数（便于测试）
# ---------------------------------------------------------------------------
def _is_c_drive(path):
    """判断路径是否位于 C 盘。"""
    try:
        drive = os.path.splitdrive(os.path.abspath(str(path)))[0].upper()
    except (TypeError, ValueError):
        return False
    return drive == "C:"


def parse_number(value):
    """把输入解析为非负浮点数；空字符串返回 0.0；非法返回 None。"""
    if value is None:
        return 0.0
    s = str(value).strip()
    if s == "":
        return 0.0
    try:
        num = float(s)
    except ValueError:
        return None
    if num < 0:
        return None
    return num


def fmt_number(num):
    """整数不带小数点，小数去掉多余尾零。"""
    if abs(num - round(num)) < 1e-9:
        return str(int(round(num)))
    return ("%.4f" % num).rstrip("0").rstrip(".")


def build_comment(questions, style="title_newline", blank_line=False):
    """按题号顺序拼接总评语。

    style:
      - title_newline: 题号独占一行，下一行为评语（默认）
      - di_ti:         第X题：评语
      - title_colon:   题号：评语
    blank_line: 每道题之间是否空一行
    """
    blocks = []
    for q in questions:
        title = str(q.get("title", "")).strip()
        comment = str(q.get("comment", "")).strip()
        if not comment:
            continue
        if style == "di_ti":
            prefix = title if title.endswith("题") else f"第{title}题"
            blocks.append(f"{prefix}：{comment}")
        elif style == "title_colon":
            blocks.append(f"{title}：{comment}")
        else:
            blocks.append(f"{title}\n{comment}")
    sep = "\n\n" if blank_line else "\n"
    return sep.join(blocks)


def compute_total(questions):
    """返回 (总分, 已填分数题数, 满分合计, 非法输入列表, 超出满分列表)。

    超出满分列表元素为 (题号, 得分, 原定满分)。
    """
    total = 0.0
    filled = 0
    full = 0.0
    invalid = []
    over = []
    for q in questions:
        title = str(q.get("title", "")).strip()
        max_val = parse_number(q.get("max", ""))
        if max_val is not None:
            full += max_val
        else:
            invalid.append(f"第{title or '?'}题的满分")
        raw = str(q.get("score", "")).strip()
        if raw == "":
            continue
        val = parse_number(raw)
        if val is None:
            invalid.append(f"第{title or '?'}题的得分")
            continue
        total += val
        filled += 1
        if max_val is not None and val > max_val + 1e-9:
            over.append((title or "?", val, max_val))
    return total, filled, full, invalid, over


def parse_geometry(geo):
    """解析 Tk 的 'WxH+X+Y' 字符串，返回 (w, h, x, y) 或 None（x/y 可能为 None）。"""
    if not geo:
        return None
    m = re.match(r"^\s*(\d+)x(\d+)(?:([+-]\d+)([+-]\d+))?\s*$", str(geo))
    if not m:
        return None
    w, h = int(m.group(1)), int(m.group(2))
    if w < 200 or h < 150:
        return None
    x = y = None
    if m.group(3) is not None and m.group(4) is not None:
        x, y = int(m.group(3)), int(m.group(4))
    return w, h, x, y


def clamp_geometry(geo, screen_w, screen_h, min_w=900, min_h=620):
    """把保存的窗口几何修正到屏幕内（底部给任务栏留出空间），返回 'WxH+X+Y' 或 None。"""
    parsed = parse_geometry(geo)
    if not parsed:
        return None
    w, h, x, y = parsed
    w = max(min_w, min(w, screen_w))
    # 给底部任务栏留出空间，避免状态栏被挡住
    h = max(min_h, min(h, max(min_h, screen_h - 120)))
    if x is None or y is None:
        return f"{w}x{h}"
    if x + w <= 60 or y + h <= 60 or x >= screen_w - 120 or y >= screen_h - 80:
        # 上次的位置已经基本移出屏幕，重新居中
        x = max(0, (screen_w - w) // 2)
        y = max(0, (screen_h - h) // 3)
    x = max(0, min(x, max(0, screen_w - 120)))
    y = max(0, min(y, max(0, screen_h - h - 80)))
    return f"{w}x{h}+{x}+{y}"


def collect_record_titles(records):
    """收集所有评分记录中出现过的题号（保持首次出现顺序）。"""
    titles = []
    for rec in records:
        for item in rec.get("items", []) or []:
            t = str(item.get("title", ""))
            if t not in titles:
                titles.append(t)
    return titles


def records_to_csv_rows(records, comment_style="title_newline", blank_line=False):
    """把评分记录转换成 CSV 行（含表头），便于导出和测试。"""
    titles = collect_record_titles(records)
    header = (["序号", "姓名", "学号", "试卷", "总分", "满分", "时间"]
              + [f"{t}-得分" for t in titles]
              + [f"{t}-评语" for t in titles]
              + ["总评语"])
    rows = [header]
    for i, rec in enumerate(records, 1):
        by_title = {str(it.get("title", "")): it for it in rec.get("items", []) or []}
        row = [
            i,
            rec.get("student", ""),
            rec.get("sid", ""),
            rec.get("paper", ""),
            fmt_number(rec.get("total", 0.0)),
            fmt_number(rec.get("full", 0.0)),
            rec.get("time", ""),
        ]
        for t in titles:
            it = by_title.get(t)
            row.append(str(it.get("score", "")) if it else "")
        for t in titles:
            it = by_title.get(t)
            row.append(str(it.get("comment", "")) if it else "")
        row.append(build_comment(rec.get("items", []), comment_style, blank_line))
        rows.append(row)
    return rows


def export_records_csv(path, records, comment_style="title_newline", blank_line=False):
    """导出评分记录为 CSV（utf-8-sig，Excel 可直接打开），返回记录条数。"""
    rows = records_to_csv_rows(records, comment_style, blank_line)
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerows(rows)
    return len(rows) - 1


# ---------------------------------------------------------------------------
# GUI
# ---------------------------------------------------------------------------
class ScoreCalculatorApp:
    def __init__(self, root):
        self.root = root
        self.root.title("分数计算器 · 逐题评语与总分")
        self.root.minsize(900, 620)
        self.root.configure(bg=BG)

        # ---- 基础状态（加载配置前先给出默认值）----
        self.questions = []
        self.papers = {}
        self.active_paper = DEFAULT_PAPER_NAME
        self.records = []
        self.current_record_id = None
        self.student_name = ""
        self.student_id = ""
        self.history = []
        self.new_default_max = "10"
        self.comment_format = "title_newline"
        self.blank_line_between = False
        self.quick_phrases = list(DEFAULT_PHRASES)
        self.font_scale = 1.0
        self.window_geometry = ""
        self.storage_dir = CONFIG_FOLDER

        self._save_job = None
        self._scroll_job = None
        self._widgets = {}
        self._settings_win = None
        self._records_win = None
        self._papers_win = None
        self._phrases_win = None

        self.config_path = self._get_config_path()
        self._load_config()
        self.storage_dir = os.path.dirname(self.config_path)

        global _FONT_SCALE
        _FONT_SCALE = self.font_scale

        # 窗口大小/位置（首次启动时居中偏上，避免被任务栏遮挡）
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        geo = clamp_geometry(self.window_geometry, sw, sh)
        if geo:
            self.root.geometry(geo)
        else:
            w = max(900, min(1140, sw - 60))
            h = max(620, min(760, sh - 140))
            self.root.geometry(f"{w}x{h}+{max(0, (sw - w) // 2)}+{max(10, (sh - h) // 3)}")

        self._setup_styles()
        self._build_ui()
        self._clear_result_panel()
        self._render_questions()
        self._update_history_button()
        self._set_status("已就绪 · 题目与分数会自动保存（Ctrl+Enter 完成 / Ctrl+S 保存本份 / Ctrl+滚轮缩放）")

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # --------------------------- 配置路径与读写 ---------------------------
    def _resolve_storage_dir(self):
        folder = CONFIG_FOLDER
        pointer = os.path.join(CONFIG_FOLDER, STORAGE_POINTER_NAME)
        try:
            if os.path.isfile(pointer):
                with open(pointer, "r", encoding="utf-8") as fh:
                    candidate = fh.read().strip()
                if candidate and os.path.isdir(candidate) and not _is_c_drive(candidate):
                    folder = candidate
        except OSError:
            pass
        if not os.path.isdir(folder):
            # 项目文件夹不可用时，退回 exe 所在目录（仍禁止 C 盘）
            folder = os.path.dirname(sys.executable)
        return folder

    def _get_config_path(self):
        folder = self._resolve_storage_dir()
        abs_folder = os.path.abspath(folder)
        if _is_c_drive(abs_folder):
            raise RuntimeError("禁止保存到 C 盘")
        os.makedirs(abs_folder, exist_ok=True)
        self.storage_dir = abs_folder
        return os.path.join(abs_folder, CONFIG_FILENAME)

    def _normalize_question(self, item):
        return {
            "id": str(item.get("id") or uuid.uuid4().hex),
            "title": str(item.get("title", "")),
            "max": str(item.get("max", "")),
            "comment": str(item.get("comment", "")),
            "score": str(item.get("score", "")),
        }

    def _normalize_record(self, item):
        items = []
        for it in item.get("items", []) or []:
            if isinstance(it, dict):
                items.append({
                    "title": str(it.get("title", "")),
                    "max": str(it.get("max", "")),
                    "score": str(it.get("score", "")),
                    "comment": str(it.get("comment", "")),
                })
        try:
            total = float(item.get("total", 0.0))
        except (TypeError, ValueError):
            total = 0.0
        try:
            full = float(item.get("full", 0.0))
        except (TypeError, ValueError):
            full = 0.0
        return {
            "id": str(item.get("id") or uuid.uuid4().hex),
            "time": str(item.get("time", "")),
            "student": str(item.get("student", "")),
            "sid": str(item.get("sid", "")),
            "paper": str(item.get("paper", "")),
            "total": total,
            "full": full,
            "items": items,
        }

    def _default_paper_questions(self):
        return [self._new_question(title, score) for title, score in DEFAULT_QUESTIONS]

    def _new_question(self, title=None, max_score=None):
        next_no = (len(self.questions) + 1) if self.questions else 1
        return {
            "id": uuid.uuid4().hex,
            "title": title if title is not None else str(next_no),
            "max": max_score if max_score is not None else self.new_default_max,
            "comment": "",
            "score": "",
        }

    def _apply_config_data(self, data):
        """把配置字典应用到当前状态（兼容 v1 顶层 questions 格式）。"""
        self.new_default_max = str(data.get("new_default_max", "10"))

        fmt = data.get("comment_format", "title_newline")
        self.comment_format = fmt if fmt in COMMENT_FORMAT_KEYS else "title_newline"
        self.blank_line_between = bool(data.get("blank_line_between", False))

        qp = data.get("quick_phrases")
        if isinstance(qp, list):
            self.quick_phrases = [str(x) for x in qp if str(x).strip()]
        else:
            self.quick_phrases = list(DEFAULT_PHRASES)

        try:
            self.font_scale = round(min(FONT_MAX, max(FONT_MIN, float(data.get("font_scale", 1.0)))), 2)
        except (TypeError, ValueError):
            self.font_scale = 1.0
        self.window_geometry = str(data.get("window_geometry", ""))

        student = data.get("student") if isinstance(data.get("student"), dict) else {}
        self.student_name = str(student.get("name", ""))
        self.student_id = str(student.get("sid", ""))

        papers = {}
        raw_papers = data.get("papers")
        if isinstance(raw_papers, dict):
            for name, pdata in raw_papers.items():
                qs = pdata.get("questions") if isinstance(pdata, dict) else pdata
                if isinstance(qs, list):
                    papers[str(name)] = [self._normalize_question(it) for it in qs if isinstance(it, dict)]
        if not papers:
            raw_qs = data.get("questions") if isinstance(data.get("questions"), list) else []
            papers = {DEFAULT_PAPER_NAME: [self._normalize_question(it) for it in raw_qs if isinstance(it, dict)]}
        if not papers:
            papers = {DEFAULT_PAPER_NAME: self._default_paper_questions()}
        self.papers = papers
        active = data.get("active_paper")
        self.active_paper = active if active in papers else next(iter(papers))
        if not self.papers[self.active_paper]:
            self.papers[self.active_paper] = self._default_paper_questions()
        self.questions = self.papers[self.active_paper]

        raw_records = data.get("records")
        self.records = ([self._normalize_record(r) for r in raw_records if isinstance(r, dict)]
                        if isinstance(raw_records, list) else [])
        crid = data.get("current_record_id")
        self.current_record_id = crid if any(r["id"] == crid for r in self.records) else None

        self.history = []
        raw_hist = data.get("history")
        if isinstance(raw_hist, list):
            for h in raw_hist[-PERSIST_HISTORY:]:
                if not isinstance(h, dict) or not isinstance(h.get("questions"), list):
                    continue
                self.history.append({
                    "questions": [self._normalize_question(it) for it in h["questions"] if isinstance(it, dict)],
                    "comment": str(h.get("comment", "")),
                    "total": str(h.get("total", "0")),
                    "detail": str(h.get("detail", "")),
                    "detail_fg": str(h.get("detail_fg", MUTED)),
                    "student_name": str(h.get("student_name", "")),
                    "student_id": str(h.get("student_id", "")),
                    "current_record_id": h.get("current_record_id"),
                })

    def _reset_to_defaults(self):
        self.papers = {DEFAULT_PAPER_NAME: self._default_paper_questions()}
        self.active_paper = DEFAULT_PAPER_NAME
        self.questions = self.papers[DEFAULT_PAPER_NAME]
        self.records = []
        self.current_record_id = None
        self.student_name = ""
        self.student_id = ""
        self.history = []
        self.new_default_max = "10"
        self.comment_format = "title_newline"
        self.blank_line_between = False
        self.quick_phrases = list(DEFAULT_PHRASES)
        self.font_scale = 1.0
        self.window_geometry = ""

    def _load_config(self):
        try:
            if not os.path.exists(self.config_path):
                self._reset_to_defaults()
                return
            with open(self.config_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if not isinstance(data, dict):
                raise ValueError("配置格式错误")
            self._apply_config_data(data)
        except Exception:
            # 配置文件为空或损坏时，直接使用默认数据
            self._reset_to_defaults()

    def _current_geometry(self):
        try:
            if self.root.winfo_exists() and self.root.state() == "normal":
                return self.root.geometry()
        except tk.TclError:
            pass
        return self.window_geometry

    def _schedule_save(self):
        if self._save_job is not None:
            try:
                self.root.after_cancel(self._save_job)
            except Exception:
                pass
        self._save_job = self.root.after(400, self._save_config)

    def _save_config(self):
        self._save_job = None
        try:
            self.window_geometry = self._current_geometry()
            self.papers[self.active_paper] = self.questions
            data = {
                "version": 2,
                "new_default_max": self.new_default_max,
                "papers": {name: {"questions": qs} for name, qs in self.papers.items()},
                "active_paper": self.active_paper,
                "records": self.records,
                "current_record_id": self.current_record_id,
                "student": {"name": self.student_name, "sid": self.student_id},
                "history": self.history[-PERSIST_HISTORY:],
                "comment_format": self.comment_format,
                "blank_line_between": self.blank_line_between,
                "quick_phrases": self.quick_phrases,
                "font_scale": self.font_scale,
                "window_geometry": self.window_geometry,
            }
            with open(self.config_path, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False, indent=2)
        except Exception as exc:
            try:
                self._set_status(f"自动保存失败：{exc}", DANGER)
            except Exception:
                pass

    def _on_close(self):
        if self._save_job is not None:
            try:
                self.root.after_cancel(self._save_job)
            except Exception:
                pass
        self._save_config()
        self.root.destroy()

    # --------------------------- 样式 ---------------------------
    def _setup_styles(self):
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("TScrollbar", background="#E2E8F0", troughcolor=BG,
                        borderwidth=0, arrowsize=12)
        style.configure("TCombobox", padding=3)

    def _flat_button(self, parent, text, command, bg="#FFFFFF", fg=TEXT,
                     hover=None, font=None, padx=14, pady=6, bd=1, **kw):
        hover = hover or bg
        btn = tk.Button(
            parent, text=text, command=command, font=font or F(10),
            bg=bg, fg=fg, activebackground=hover,
            activeforeground=fg, disabledforeground="#CBD5E1",
            relief="flat", bd=bd,
            padx=padx, pady=pady, cursor="hand2",
            highlightthickness=1, highlightbackground=BORDER,
            **kw
        )
        btn._base_bg = bg
        btn._hover_bg = hover

        def on_enter(event, b=btn):
            if str(b["state"]) != "disabled":
                b.configure(bg=b._hover_bg)

        def on_leave(event, b=btn):
            if str(b["state"]) != "disabled":
                b.configure(bg=b._base_bg)

        btn.bind("<Enter>", on_enter)
        btn.bind("<Leave>", on_leave)
        return btn

    def _set_status(self, text, color=MUTED):
        self.status_var.set(text)
        self.status_label.configure(fg=color)

    # --------------------------- 界面搭建 ---------------------------
    def _build_ui(self):
        # ===== 顶部两行工具栏 =====
        top = tk.Frame(self.root, bg=CARD_BG, highlightthickness=1, highlightbackground=BORDER)
        top.pack(fill="x", side="top")

        row1 = tk.Frame(top, bg=CARD_BG)
        row1.pack(fill="x", padx=16, pady=(8, 2))

        brand = tk.Frame(row1, bg=CARD_BG)
        brand.pack(side="left")
        tk.Label(brand, text="分数计算器", font=F(15, True), fg=TEXT,
                 bg=CARD_BG).pack(side="left")
        tk.Label(brand, text="  逐题评语 · 自动汇总", font=F(9), fg=MUTED,
                 bg=CARD_BG).pack(side="left", pady=(4, 0))

        paper_box = tk.Frame(row1, bg=CARD_BG)
        paper_box.pack(side="right")
        tk.Label(paper_box, text="试卷", font=F(9), fg=MUTED, bg=CARD_BG).pack(side="left")
        self.paper_var = tk.StringVar(value=self.active_paper)
        self.paper_combo = ttk.Combobox(paper_box, textvariable=self.paper_var,
                                        state="readonly", width=14, font=F(10),
                                        values=list(self.papers.keys()))
        self.paper_combo.pack(side="left", padx=(4, 4))
        self.paper_combo.bind("<<ComboboxSelected>>", self._on_paper_selected)
        self._flat_button(paper_box, "管理试卷", self.open_papers_dialog,
                          bg="#F8FAFC", fg=TEXT, hover="#E2E8F0",
                          font=F(9), padx=10, pady=4).pack(side="left", padx=3)
        self._flat_button(paper_box, "⚙ 设置", self.open_settings_dialog,
                          bg="#F8FAFC", fg=TEXT, hover="#E2E8F0",
                          font=F(9), padx=10, pady=4).pack(side="left", padx=(3, 0))

        row2 = tk.Frame(top, bg=CARD_BG)
        row2.pack(fill="x", padx=16, pady=(2, 8))

        act = tk.Frame(row2, bg=CARD_BG)
        act.pack(side="left")
        tk.Label(act, text="新题满分", font=F(9), fg=MUTED, bg=CARD_BG).pack(side="left", padx=(0, 4))
        self.default_max_var = tk.StringVar(value=self.new_default_max)
        default_max_entry = tk.Entry(act, textvariable=self.default_max_var, width=5,
                                     font=F(10), justify="center", relief="solid", bd=1,
                                     highlightthickness=0)
        default_max_entry.pack(side="left", padx=(0, 10))
        default_max_entry.bind("<KeyRelease>", self._on_default_max_change)

        self._flat_button(act, "＋ 添加题目", self.add_question,
                          bg="#EFF6FF", fg=ACCENT, hover="#DBEAFE", font=F(10, True)).pack(side="left", padx=3)
        self._flat_button(act, "全部满分", self.fill_all_full,
                          bg="#ECFDF5", fg=SUCCESS, hover="#D1FAE5", font=F(10, True)).pack(side="left", padx=3)
        self._flat_button(act, "清零得分", self.clear_all_scores,
                          bg="#F8FAFC", fg=TEXT, hover="#E2E8F0", font=F(10)).pack(side="left", padx=3)
        self._flat_button(act, "重置", self.reset_scores,
                          bg="#FEF2F2", fg=DANGER, hover="#FEE2E2", font=F(10, True)).pack(side="left", padx=3)
        self.restore_btn = self._flat_button(act, "恢复上一条", self.restore_last,
                                             bg="#F1F5F9", fg=TEXT, hover="#E2E8F0", font=F(10))
        self.restore_btn.pack(side="left", padx=3)

        self._flat_button(row2, "✓ 完成", self.generate_result,
                          bg=ACCENT, fg="#FFFFFF", hover=ACCENT_HOVER,
                          font=F(10, True), padx=18).pack(side="right")

        # ===== 主体：左题目列表，右结果面板 =====
        body = tk.Frame(self.root, bg=BG)
        body.pack(fill="both", expand=True, padx=14, pady=12)

        # ---- 左侧 ----
        left = tk.Frame(body, bg=BG)
        left.pack(side="left", fill="both", expand=True, padx=(0, 10))

        left_header = tk.Frame(left, bg=BG)
        left_header.pack(fill="x", pady=(0, 8))
        tk.Label(left_header, text="题目与评分", font=F(11, True), fg=TEXT, bg=BG).pack(side="left")
        self.q_count_var = tk.StringVar()
        tk.Label(left_header, textvariable=self.q_count_var, font=F(9), fg=MUTED, bg=BG).pack(side="left", padx=8)

        list_shell = tk.Frame(left, bg=CARD_BG, highlightthickness=1, highlightbackground=BORDER)
        list_shell.pack(fill="both", expand=True)

        self.canvas = tk.Canvas(list_shell, bg=BG, highlightthickness=0, bd=0)
        self.canvas.pack(side="left", fill="both", expand=True)
        vscroll = ttk.Scrollbar(list_shell, orient="vertical", command=self.canvas.yview)
        vscroll.pack(side="right", fill="y")
        self.canvas.configure(yscrollcommand=vscroll.set)

        self.cards_frame = tk.Frame(self.canvas, bg=BG, padx=10, pady=10)
        self.canvas_window = self.canvas.create_window((0, 0), window=self.cards_frame, anchor="nw")
        self.cards_frame.bind("<Configure>", self._on_frame_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)

        # ---- 右侧 ----
        right = tk.Frame(body, bg=BG, width=350)
        right.pack(side="right", fill="both")
        right.pack_propagate(False)

        # 学生与记录
        student_card = tk.Frame(right, bg=CARD_BG, highlightthickness=1, highlightbackground=BORDER)
        student_card.pack(fill="x", pady=(0, 10))

        s_head = tk.Frame(student_card, bg=CARD_BG)
        s_head.pack(fill="x", padx=14, pady=(10, 4))
        tk.Label(s_head, text="学生信息", font=F(11, True), fg=TEXT, bg=CARD_BG).pack(side="left")
        self.records_btn = self._flat_button(s_head, f"记录 ({len(self.records)})", self.open_records_dialog,
                                             bg="#F1F5F9", fg=TEXT, hover="#E2E8F0",
                                             font=F(9, True), padx=10, pady=3)
        self.records_btn.pack(side="right")

        s_row = tk.Frame(student_card, bg=CARD_BG)
        s_row.pack(fill="x", padx=14)
        tk.Label(s_row, text="姓名", font=F(9), fg=MUTED, bg=CARD_BG).pack(side="left")
        self.student_name_var = tk.StringVar(value=self.student_name)
        tk.Entry(s_row, textvariable=self.student_name_var, width=8, font=F(10),
                 relief="solid", bd=1, highlightthickness=0).pack(side="left", padx=(4, 10))
        tk.Label(s_row, text="学号", font=F(9), fg=MUTED, bg=CARD_BG).pack(side="left")
        self.student_id_var = tk.StringVar(value=self.student_id)
        tk.Entry(s_row, textvariable=self.student_id_var, width=11, font=F(10),
                 relief="solid", bd=1, highlightthickness=0).pack(side="left", padx=(4, 0))

        def on_student_change(*_args):
            self.student_name = self.student_name_var.get()
            self.student_id = self.student_id_var.get()
            self._schedule_save()

        self.student_name_var.trace_add("write", on_student_change)
        self.student_id_var.trace_add("write", on_student_change)

        s_btns = tk.Frame(student_card, bg=CARD_BG)
        s_btns.pack(fill="x", padx=14, pady=(8, 10))
        self._flat_button(s_btns, "保存本份", self.save_record,
                          bg="#EFF6FF", fg=ACCENT, hover="#DBEAFE",
                          font=F(9, True), padx=10, pady=4).pack(side="left")
        self._flat_button(s_btns, "新的一份", self.new_student,
                          bg="#F1F5F9", fg=TEXT, hover="#E2E8F0",
                          font=F(9), padx=10, pady=4).pack(side="left", padx=6)

        # 总评语卡片
        comment_card = tk.Frame(right, bg=CARD_BG, highlightthickness=1, highlightbackground=BORDER)
        comment_card.pack(fill="both", expand=True, pady=(0, 10))

        c_head = tk.Frame(comment_card, bg=CARD_BG)
        c_head.pack(fill="x", padx=14, pady=(12, 6))
        tk.Label(c_head, text="总评语", font=F(11, True), fg=TEXT, bg=CARD_BG).pack(side="left")
        self._flat_button(c_head, "复制评语", self.copy_comment,
                          bg="#EFF6FF", fg=ACCENT, hover="#DBEAFE",
                          font=F(9, True), padx=10, pady=4).pack(side="right")

        self.comment_result = tk.Text(
            comment_card, font=F(10), fg=TEXT, bg=INNER_BG,
            wrap="word", relief="flat", bd=0, padx=12, pady=10,
            highlightthickness=1, highlightbackground=BORDER,
            state="disabled", height=8
        )
        self.comment_result.pack(fill="both", expand=True, padx=14, pady=(0, 14))
        self.comment_result.tag_configure("placeholder", foreground="#94A3B8")

        # 总分卡片
        total_card = tk.Frame(right, bg=CARD_BG, highlightthickness=1, highlightbackground=BORDER)
        total_card.pack(fill="x")

        t_head = tk.Frame(total_card, bg=CARD_BG)
        t_head.pack(fill="x", padx=14, pady=(12, 2))
        tk.Label(t_head, text="总分", font=F(11, True), fg=TEXT, bg=CARD_BG).pack(side="left")
        self._flat_button(t_head, "复制总分", self.copy_total,
                          bg="#ECFDF5", fg=SUCCESS, hover="#D1FAE5",
                          font=F(9, True), padx=10, pady=4).pack(side="right")

        score_row = tk.Frame(total_card, bg=CARD_BG)
        score_row.pack(fill="x", padx=14, pady=(2, 0))
        self.total_var = tk.StringVar(value="0")
        tk.Label(score_row, textvariable=self.total_var, font=F(34, True), fg=ACCENT,
                 bg=CARD_BG).pack(side="left")
        tk.Label(score_row, text=" 分", font=F(12), fg=MUTED, bg=CARD_BG).pack(side="left", pady=(14, 0))

        self.total_detail_var = tk.StringVar(value="点击「完成」生成汇总")
        self.total_detail_label = tk.Label(total_card, textvariable=self.total_detail_var, font=F(9),
                                           fg=MUTED, bg=CARD_BG, anchor="w")
        self.total_detail_label.pack(fill="x", padx=14, pady=(0, 12))

        copy_all = self._flat_button(total_card, "复制评语 + 总分", self.copy_all,
                                     bg="#F1F5F9", fg=TEXT, hover="#E2E8F0",
                                     font=F(9), padx=10, pady=5)
        copy_all.pack(fill="x", padx=14, pady=(0, 14))

        # 状态栏
        status_bar = tk.Frame(self.root, bg=CARD_BG, height=28,
                              highlightthickness=1, highlightbackground=BORDER)
        status_bar.pack(fill="x", side="bottom")
        status_bar.pack_propagate(False)
        self.status_var = tk.StringVar()
        self.status_label = tk.Label(status_bar, textvariable=self.status_var,
                                     font=F(9), fg=MUTED, bg=CARD_BG, anchor="w")
        self.status_label.pack(fill="x", padx=16)

        # 全局绑定
        self.root.bind_all("<MouseWheel>", self._on_mousewheel)
        self.root.bind_all("<Control-MouseWheel>", self._on_ctrl_mousewheel)
        self.root.bind_all("<Control-Return>", self._on_shortcut_generate)
        self.root.bind_all("<Control-Shift-C>", self._on_shortcut_copy_comment)
        self.root.bind_all("<Control-Shift-c>", self._on_shortcut_copy_comment)
        self.root.bind_all("<Control-s>", self._on_shortcut_save)
        self.root.bind_all("<Control-S>", self._on_shortcut_save)

    def _on_frame_configure(self, event=None):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, event):
        self.canvas.itemconfigure(self.canvas_window, width=event.width)

    def _on_mousewheel(self, event):
        w = event.widget
        # 在右侧结果文本框、弹窗上滚动时不联动左侧列表
        while w is not None:
            if w in (self.comment_result,) or isinstance(w, (tk.Toplevel,)):
                return
            w = w.master
        self.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    def _on_ctrl_mousewheel(self, event):
        self.change_font_scale(FONT_STEP if event.delta > 0 else -FONT_STEP)
        return "break"

    def _on_default_max_change(self, event=None):
        self.new_default_max = self.default_max_var.get()
        self._schedule_save()

    # --------------------------- 快捷键 ---------------------------
    def _on_shortcut_generate(self, event=None):
        self.generate_result()
        return "break"

    def _on_shortcut_copy_comment(self, event=None):
        self.copy_comment()
        return "break"

    def _on_shortcut_save(self, event=None):
        self.save_record()
        return "break"

    # --------------------------- 题目卡片 ---------------------------
    def _pending_scroll(self, frac):
        """延迟滚动到指定比例，并取消之前未执行的滚动。"""
        if self._scroll_job is not None:
            try:
                self.root.after_cancel(self._scroll_job)
            except Exception:
                pass
            self._scroll_job = None

        def run():
            self._scroll_job = None
            try:
                self.canvas.yview_moveto(max(0.0, min(1.0, frac)))
            except tk.TclError:
                pass

        self._scroll_job = self.root.after(30, run)

    def _render_questions(self, reset_scroll=True):
        top_frac = 0.0 if reset_scroll else self.canvas.yview()[0]
        for child in self.cards_frame.winfo_children():
            child.destroy()
        self._widgets.clear()

        for q in self.questions:
            self._render_card(q)

        self.q_count_var.set(f"共 {len(self.questions)} 题")
        self._on_frame_configure()
        self.canvas.yview_moveto(top_frac)
        self._pending_scroll(top_frac)

    def _render_card(self, q):
        qid = q["id"]
        card = tk.Frame(self.cards_frame, bg=CARD_BG, highlightthickness=1,
                        highlightbackground=BORDER, padx=12, pady=10)
        card.pack(fill="x", pady=(0, 10))

        # 标题行：题号 + 原定满分 + 上移/下移 + 删除
        head = tk.Frame(card, bg=CARD_BG)
        head.pack(fill="x")

        tk.Label(head, text="第", font=F(11, True), fg=TEXT, bg=CARD_BG).pack(side="left")
        title_var = tk.StringVar(value=q["title"])
        title_entry = tk.Entry(head, textvariable=title_var, width=7, font=F(11, True),
                               justify="center", relief="solid", bd=1, highlightthickness=0)
        title_entry.pack(side="left", padx=3)
        tk.Label(head, text="题", font=F(11, True), fg=TEXT, bg=CARD_BG).pack(side="left")

        tk.Label(head, text="    原定满分", font=F(9), fg=MUTED, bg=CARD_BG).pack(side="left", padx=(12, 4))
        max_var = tk.StringVar(value=q["max"])
        max_entry = tk.Entry(head, textvariable=max_var, width=7, font=F(10),
                             justify="center", relief="solid", bd=1, highlightthickness=0)
        max_entry.pack(side="left")
        tk.Label(head, text="分", font=F(9), fg=MUTED, bg=CARD_BG).pack(side="left", padx=4)

        idx = next((i for i, item in enumerate(self.questions) if item["id"] == qid), 0)
        last_idx = len(self.questions) - 1

        del_btn = self._flat_button(head, "删除", lambda: self.delete_question(qid),
                                    bg="#F8FAFC", fg=MUTED, hover="#FEE2E2",
                                    font=F(9), padx=8, pady=3)
        del_btn.pack(side="right")

        down_btn = self._flat_button(head, "↓ 下移", lambda: self.move_question(qid, 1),
                                     bg="#F8FAFC", fg=TEXT, hover="#E2E8F0",
                                     font=F(9), padx=8, pady=3)
        down_btn.pack(side="right", padx=(0, 4))
        if idx >= last_idx:
            down_btn.configure(state="disabled")

        up_btn = self._flat_button(head, "↑ 上移", lambda: self.move_question(qid, -1),
                                   bg="#F8FAFC", fg=TEXT, hover="#E2E8F0",
                                   font=F(9), padx=8, pady=3)
        up_btn.pack(side="right", padx=(0, 4))
        if idx <= 0:
            up_btn.configure(state="disabled")

        # 内部输入区：评语 + 得分
        inner = tk.Frame(card, bg=INNER_BG, highlightthickness=1,
                         highlightbackground=BORDER, padx=10, pady=8)
        inner.pack(fill="x", pady=(10, 0))

        row1 = tk.Frame(inner, bg=INNER_BG)
        row1.pack(fill="x")
        tk.Label(row1, text="评语", font=F(9), fg=MUTED, bg=INNER_BG).pack(side="left", anchor="n", pady=(4, 0))
        phrase_btn = self._flat_button(row1, "短语 ▾", lambda: None,
                                       bg="#FFFFFF", fg=MUTED, hover="#E2E8F0",
                                       font=F(9), padx=8, pady=2)
        phrase_btn.pack(side="right", padx=(6, 0), anchor="n")
        comment_text = tk.Text(row1, height=2, font=F(10), fg=TEXT, bg=CARD_BG,
                               wrap="word", relief="solid", bd=1, padx=8, pady=6,
                               highlightthickness=0)
        comment_text.pack(side="left", fill="x", expand=True, padx=(10, 0))
        comment_text.insert("1.0", q["comment"])
        comment_text.edit_modified(False)
        phrase_btn.configure(command=lambda b=phrase_btn, t=comment_text: self._post_phrase_menu(b, t))

        row2 = tk.Frame(inner, bg=INNER_BG)
        row2.pack(fill="x", pady=(8, 0))

        score_var = tk.StringVar(value=q["score"])

        def set_full_score():
            val = parse_number(max_var.get())
            if val is None:
                messagebox.showwarning("提示", f"第 {title_var.get() or '?'} 题的原定满分不是有效数字，请先修改。")
                return
            text = fmt_number(val)
            score_var.set(text)
            self._set_status(f"第 {title_var.get() or '?'} 题：已给满分 {text} 分", SUCCESS)

        self._flat_button(row2, "满分", set_full_score,
                          bg="#ECFDF5", fg=SUCCESS, hover="#D1FAE5",
                          font=F(9, True), padx=10, pady=2).pack(side="right")

        tk.Label(row2, text="得分", font=F(9), fg=MUTED, bg=INNER_BG).pack(side="left", pady=(3, 0))
        score_entry = tk.Entry(row2, textvariable=score_var, width=10, font=F(10, True),
                               justify="center", relief="solid", bd=1, highlightthickness=0)
        score_entry.pack(side="left", padx=(10, 4))
        hint_label = tk.Label(row2, text="分（留空按 0 分计）", font=F(9), fg=MUTED, bg=INNER_BG)
        hint_label.pack(side="left")

        def refresh_over_hint(*_args):
            sv = parse_number(score_var.get())
            mv = parse_number(max_var.get())
            if sv is not None and mv is not None and sv > mv + 1e-9:
                hint_label.configure(text=f"⚠ 超出原定满分 {fmt_number(mv)} 分", fg=DANGER)
            else:
                hint_label.configure(text="分（留空按 0 分计）", fg=MUTED)

        self._widgets[qid] = {
            "title_var": title_var, "max_var": max_var,
            "score_var": score_var, "comment_text": comment_text,
            "score_entry": score_entry, "card": card,
        }

        def sync(*_args):
            q["title"] = title_var.get()
            q["max"] = max_var.get()
            q["score"] = score_var.get()
            q["comment"] = comment_text.get("1.0", "end-1c")
            refresh_over_hint()
            self._schedule_save()

        title_var.trace_add("write", sync)
        max_var.trace_add("write", sync)
        score_var.trace_add("write", sync)

        def on_comment_change(event=None):
            if comment_text.edit_modified():
                q["comment"] = comment_text.get("1.0", "end-1c")
                comment_text.edit_modified(False)
                self._schedule_save()

        comment_text.bind("<<Modified>>", on_comment_change)
        comment_text.bind("<FocusOut>", on_comment_change)

        # 键盘操作：得分框回车跳到下一题得分框（最后一题则触发完成）；评语框 Tab 跳到得分框
        score_entry.bind("<Return>", lambda e, q_id=qid: self._focus_next_score(q_id))
        score_entry.bind("<KP_Enter>", lambda e, q_id=qid: self._focus_next_score(q_id))

        def select_all(event):
            w = event.widget
            w.after_idle(lambda: (w.select_range(0, "end"), w.icursor("end")))

        score_entry.bind("<FocusIn>", select_all)
        comment_text.bind("<Tab>", lambda e, w=score_entry: (w.focus_set(), "break")[1])

        refresh_over_hint()

    def _focus_next_score(self, qid):
        ids = [q["id"] for q in self.questions]
        try:
            idx = ids.index(qid)
        except ValueError:
            return "break"
        if idx + 1 < len(ids):
            next_id = ids[idx + 1]
            w = self._widgets.get(next_id)
            if w:
                self._scroll_to_question(next_id)
                w["score_entry"].focus_set()
        else:
            self.generate_result()
        return "break"

    # --------------------------- 评语短语 ---------------------------
    def _post_phrase_menu(self, btn, comment_text):
        menu = tk.Menu(self.root, tearoff=0, font=F(10))
        if self.quick_phrases:
            for phrase in self.quick_phrases:
                menu.add_command(label=phrase,
                                 command=lambda p=phrase, t=comment_text: self._append_phrase(t, p))
        else:
            menu.add_command(label="（暂无短语，点击下方管理添加）", state="disabled")
        menu.add_separator()
        menu.add_command(label="管理短语…", command=self.open_phrases_dialog)
        try:
            menu.tk_popup(btn.winfo_rootx(), btn.winfo_rooty() + btn.winfo_height())
        finally:
            menu.grab_release()

    def _append_phrase(self, comment_text, phrase):
        current = comment_text.get("1.0", "end-1c").rstrip()
        if not current:
            new_text = phrase
        else:
            sep = "" if current[-1] in "，,。.；;：:！!？?、\n " else "，"
            new_text = current + sep + phrase
        comment_text.delete("1.0", "end")
        comment_text.insert("1.0", new_text)
        comment_text.mark_set("insert", "end-1c")
        comment_text.focus_set()
        self._sync_all_from_ui()
        self._schedule_save()
        self._set_status(f"已追加短语：{phrase}", ACCENT)

    def open_phrases_dialog(self):
        if self._phrases_win is not None and self._phrases_win.winfo_exists():
            self._phrases_win.lift()
            return
        win = tk.Toplevel(self.root)
        self._phrases_win = win
        win.title("常用短语")
        win.configure(bg=BG)
        win.geometry("460x500")
        win.transient(self.root)

        tk.Label(win, text="短语会显示在每道题评语旁的「短语 ▾」菜单里，点选即可追加到当前评语。",
                 font=F(9), fg=MUTED, bg=BG, wraplength=420, justify="left").pack(anchor="w", padx=14, pady=(12, 8))

        listbox = tk.Listbox(win, font=F(10), activestyle="none", exportselection=False,
                             relief="solid", bd=1, highlightthickness=0)
        listbox.pack(fill="both", expand=True, padx=14, pady=(0, 8))

        row = tk.Frame(win, bg=BG)
        row.pack(fill="x", padx=14)
        entry_var = tk.StringVar()
        entry = tk.Entry(row, textvariable=entry_var, font=F(10), relief="solid", bd=1, highlightthickness=0)
        entry.pack(side="left", fill="x", expand=True, padx=(0, 6))

        def refresh(select=None):
            listbox.delete(0, "end")
            for p in self.quick_phrases:
                listbox.insert("end", p)
            if select is not None and 0 <= select < len(self.quick_phrases):
                listbox.selection_set(select)
                listbox.see(select)

        def selected():
            s = listbox.curselection()
            return s[0] if s else None

        def add_phrase():
            text = entry_var.get().strip()
            if not text:
                return
            if text in self.quick_phrases:
                messagebox.showinfo("提示", "这个短语已经在列表里了。", parent=win)
                return
            self.quick_phrases.append(text)
            entry_var.set("")
            self._schedule_save()
            refresh(len(self.quick_phrases) - 1)

        def remove_phrase():
            i = selected()
            if i is None:
                return
            self.quick_phrases.pop(i)
            self._schedule_save()
            refresh(min(i, len(self.quick_phrases) - 1))

        def move(delta):
            i = selected()
            if i is None:
                return
            j = i + delta
            if 0 <= j < len(self.quick_phrases):
                self.quick_phrases[i], self.quick_phrases[j] = self.quick_phrases[j], self.quick_phrases[i]
                self._schedule_save()
                refresh(j)

        def restore_defaults():
            if not messagebox.askyesno("恢复默认短语", "将把短语列表恢复为默认内容，确定吗？", parent=win):
                return
            self.quick_phrases = list(DEFAULT_PHRASES)
            self._schedule_save()
            refresh(0)

        def close():
            self._phrases_win = None
            win.destroy()

        entry.bind("<Return>", lambda e: add_phrase())
        self._flat_button(row, "添加", add_phrase, bg="#EFF6FF", fg=ACCENT,
                          hover="#DBEAFE", font=F(9, True), padx=10, pady=4).pack(side="left")

        btns = tk.Frame(win, bg=BG)
        btns.pack(fill="x", padx=14, pady=(8, 12))
        self._flat_button(btns, "删除所选", remove_phrase, bg="#FEF2F2", fg=DANGER,
                          hover="#FEE2E2", font=F(9), padx=10, pady=4).pack(side="left")
        self._flat_button(btns, "上移", lambda: move(-1), bg="#F8FAFC", fg=TEXT,
                          hover="#E2E8F0", font=F(9), padx=10, pady=4).pack(side="left", padx=4)
        self._flat_button(btns, "下移", lambda: move(1), bg="#F8FAFC", fg=TEXT,
                          hover="#E2E8F0", font=F(9), padx=10, pady=4).pack(side="left", padx=4)
        self._flat_button(btns, "恢复默认", restore_defaults, bg="#F8FAFC", fg=TEXT,
                          hover="#E2E8F0", font=F(9), padx=10, pady=4).pack(side="left", padx=4)
        self._flat_button(btns, "关闭", close, bg="#F1F5F9", fg=TEXT,
                          hover="#E2E8F0", font=F(9), padx=10, pady=4).pack(side="right")
        win.protocol("WM_DELETE_WINDOW", close)
        refresh()

    # --------------------------- 题目操作 ---------------------------
    def add_question(self):
        self._sync_all_from_ui()
        q = self._new_question()
        self.questions.append(q)
        self._render_questions(reset_scroll=False)
        self._schedule_save()
        self._set_status(f"已添加第 {q['title']} 题（原定满分 {q['max']} 分）· 可用「↑ 上移 / ↓ 下移」调整位置", ACCENT)
        # 滚动到底部并聚焦新题
        self._pending_scroll(1.0)
        w = self._widgets.get(q["id"])
        if w:
            self.root.after(40, w["comment_text"].focus_set)

    def move_question(self, qid, delta):
        """把题目上移(-1)或下移(+1)。"""
        self._sync_all_from_ui()
        idx = next((i for i, q in enumerate(self.questions) if q["id"] == qid), None)
        if idx is None:
            return
        new_idx = idx + delta
        if not (0 <= new_idx < len(self.questions)):
            return
        self.questions[idx], self.questions[new_idx] = self.questions[new_idx], self.questions[idx]
        self._render_questions(reset_scroll=False)
        self._scroll_to_question(qid)
        self._schedule_save()
        title = str(self.questions[new_idx].get("title", "")).strip() or "未命名"
        self._set_status(f"第 {title} 题已移动到第 {new_idx + 1} 个位置（上→下）", ACCENT)

    def _scroll_to_question(self, qid):
        """若题目卡片不在可视区域内，则滚动到可见位置。"""
        def run():
            w = self._widgets.get(qid)
            if not w or "card" not in w:
                return
            try:
                card = w["card"]
                self.canvas.update_idletasks()
                bbox = self.canvas.bbox("all")
                canvas_h = self.canvas.winfo_height()
            except tk.TclError:
                return
            if not bbox or canvas_h <= 0:
                return
            total = bbox[3] - bbox[1]
            if total <= 0:
                return
            y = card.winfo_y() - bbox[1]
            h = card.winfo_height()
            top = self.canvas.canvasy(0) - bbox[1]
            margin = 12
            if y < top + margin:
                new_top = max(0, y - margin)
            elif y + h > top + canvas_h - margin:
                new_top = min(max(0, total - canvas_h), y + h - canvas_h + margin)
            else:
                return
            self._pending_scroll(new_top / total)

        self.root.after(20, run)

    def fill_all_full(self):
        """把所有题目的得分设为其原定满分。"""
        self._sync_all_from_ui()
        self._push_history()
        bad = []
        for q in self.questions:
            mv = parse_number(q.get("max", ""))
            if mv is None:
                bad.append(str(q.get("title", "")).strip() or "?")
                continue
            text = fmt_number(mv)
            q["score"] = text
            w = self._widgets.get(q["id"])
            if w:
                w["score_var"].set(text)
        self._update_history_button()
        self._schedule_save()
        if self._result_is_shown():
            self.generate_result()
        if bad:
            self._set_status("已把其余题目设为满分；以下题目的原定满分无效已跳过：" +
                             "、".join(f"第{t}题" for t in bad), DANGER)
        else:
            self._set_status("已把所有题目设为满分 · 可点「恢复上一条」撤销", SUCCESS)

    def clear_all_scores(self):
        """清空所有题目的得分（保留评语、题号和原定满分）。"""
        self._sync_all_from_ui()
        self._push_history()
        for q in self.questions:
            q["score"] = ""
            w = self._widgets.get(q["id"])
            if w:
                w["score_var"].set("")
        self._clear_result_panel()
        self._update_history_button()
        self._schedule_save()
        self._set_status("已清空所有得分（评语、题号和原定满分保留）· 可点「恢复上一条」撤销", MUTED)

    def _push_history(self):
        """保存当前完整状态到历史栈（用于「恢复上一条」）。"""
        comment = self.comment_result.get("1.0", "end-1c")
        if PLACEHOLDER_MARK in comment:
            comment = ""
        try:
            detail_fg = self.total_detail_label.cget("fg")
        except tk.TclError:
            detail_fg = MUTED
        snapshot = {
            "questions": copy.deepcopy(self.questions),
            "comment": comment,
            "total": self.total_var.get(),
            "detail": self.total_detail_var.get(),
            "detail_fg": detail_fg,
            "student_name": self.student_name,
            "student_id": self.student_id,
            "current_record_id": self.current_record_id,
        }
        self.history.append(snapshot)
        if len(self.history) > MAX_HISTORY:
            self.history.pop(0)

    def delete_question(self, qid):
        self._sync_all_from_ui()
        target = next((q for q in self.questions if q["id"] == qid), None)
        if target is None:
            return
        title = str(target.get("title", "")).strip() or "未命名"
        has_data = bool(str(target.get("comment", "")).strip() or str(target.get("score", "")).strip())
        msg = f"确定要删除第 {title} 题吗？"
        if has_data:
            msg += "\n该题已填写的评语和得分也会一并删除。"
        msg += "\n删除后可通过顶部「恢复上一条」找回。"
        if not messagebox.askyesno("确认删除", msg, icon="warning",
                                   default=messagebox.NO, parent=self.root):
            self._set_status("已取消删除", MUTED)
            return
        self._push_history()
        remaining = [q for q in self.questions if q["id"] != qid]
        if not remaining:
            remaining = [self._new_question("1", self.new_default_max)]
        self._set_active_questions(remaining)
        self._render_questions(reset_scroll=False)
        self._update_history_button()
        self._schedule_save()
        self._set_status(f"已删除第 {title} 题 · 可点「恢复上一条」撤销", MUTED)

    def reset_scores(self):
        """只清空评语与给出的分数，保留题号与原定满分；保存快照以便恢复。"""
        self._sync_all_from_ui()
        self._push_history()

        for q in self.questions:
            q["comment"] = ""
            q["score"] = ""
        self._render_questions()
        self._clear_result_panel()
        self._update_history_button()
        self._schedule_save()
        self._set_status("已清空所有评语与得分（题号和原定满分已保留）· 可点「恢复上一条」撤销", DANGER)

    def restore_last(self):
        if not self.history:
            return
        snapshot = self.history.pop()
        qs = [self._normalize_question(it) for it in snapshot.get("questions", [])]
        if not qs:
            qs = [self._new_question("1", self.new_default_max)]
        self._set_active_questions(qs)

        self.student_name = str(snapshot.get("student_name", ""))
        self.student_id = str(snapshot.get("student_id", ""))
        self.student_name_var.set(self.student_name)
        self.student_id_var.set(self.student_id)
        self.current_record_id = snapshot.get("current_record_id")

        self._render_questions()
        self._set_result_text(snapshot.get("comment", ""))
        self.total_var.set(snapshot.get("total", "0"))
        self.total_detail_var.set(snapshot.get("detail", ""))
        self.total_detail_label.configure(fg=snapshot.get("detail_fg", MUTED))
        self._update_history_button()
        self._update_records_button()
        self._schedule_save()
        self._set_status("已恢复上一条记录", SUCCESS)

    def _update_history_button(self):
        count = len(self.history)
        if count:
            self.restore_btn.configure(text=f"↩ 恢复上一条 ({count})", state="normal",
                                       bg="#ECFDF5", fg=SUCCESS)
            self.restore_btn._base_bg = "#ECFDF5"
            self.restore_btn._hover_bg = "#D1FAE5"
        else:
            self.restore_btn.configure(text="↩ 恢复上一条", state="disabled",
                                       bg="#F1F5F9", fg=MUTED)
            self.restore_btn._base_bg = "#F1F5F9"
            self.restore_btn._hover_bg = "#E2E8F0"

    # --------------------------- 试卷管理 ---------------------------
    def _set_active_questions(self, questions):
        self.questions = questions
        self.papers[self.active_paper] = questions

    def _refresh_paper_combo(self):
        if getattr(self, "paper_combo", None) is not None:
            try:
                self.paper_combo.configure(values=list(self.papers.keys()))
                self.paper_var.set(self.active_paper)
            except tk.TclError:
                pass

    def _on_paper_selected(self, event=None):
        name = self.paper_var.get()
        if name != self.active_paper and name in self.papers:
            self.switch_paper(name)
        else:
            self.paper_var.set(self.active_paper)

    def switch_paper(self, name):
        if name not in self.papers:
            return
        if name == self.active_paper:
            self._refresh_paper_combo()
            return
        self._sync_all_from_ui()
        self.papers[self.active_paper] = self.questions
        self.active_paper = name
        self.questions = self.papers[name]
        self._render_questions()
        self._refresh_paper_combo()
        self._schedule_save()
        self._set_status(f"已切换到试卷：{name}", ACCENT)

    def open_papers_dialog(self):
        if self._papers_win is not None and self._papers_win.winfo_exists():
            self._papers_win.lift()
            return
        win = tk.Toplevel(self.root)
        self._papers_win = win
        win.title("管理试卷")
        win.configure(bg=BG)
        win.geometry("580x440")
        win.transient(self.root)

        tk.Label(win, text="每套试卷有独立的题号、满分和评分内容，切换时各自保留。",
                 font=F(9), fg=MUTED, bg=BG).pack(anchor="w", padx=14, pady=(12, 6))
        listbox = tk.Listbox(win, font=F(10), activestyle="none", exportselection=False,
                             relief="solid", bd=1, highlightthickness=0)
        listbox.pack(fill="both", expand=True, padx=14, pady=(0, 8))

        def refresh(select=None):
            listbox.delete(0, "end")
            names = list(self.papers.keys())
            for name in names:
                mark = "   ✓ 当前" if name == self.active_paper else ""
                listbox.insert("end", f"{name}  （{len(self.papers[name])} 题）{mark}")
            target = select if select in names else self.active_paper
            if target in names:
                idx = names.index(target)
                listbox.selection_set(idx)
                listbox.see(idx)

        def selected_name():
            sel = listbox.curselection()
            names = list(self.papers.keys())
            if not sel or sel[0] >= len(names):
                return None
            return names[sel[0]]

        def ask_new_name(title, initial):
            name = simpledialog.askstring(title, "请输入试卷名称：", initialvalue=initial, parent=win)
            if name is None:
                return None
            name = name.strip()
            if not name:
                return None
            if name in self.papers:
                messagebox.showwarning("提示", f"试卷「{name}」已存在。", parent=win)
                return None
            return name

        def do_switch():
            name = selected_name()
            if name and name != self.active_paper:
                self.switch_paper(name)
                refresh(name)

        def do_new_blank():
            name = ask_new_name("新建空白试卷", "新试卷")
            if not name:
                return
            self.papers[name] = [self._new_question("1", self.new_default_max)]
            self.switch_paper(name)
            refresh(name)

        def do_copy():
            src = selected_name() or self.active_paper
            name = ask_new_name("复制所选试卷的结构", f"{src} - 副本")
            if not name:
                return
            copied = [self._new_question(q.get("title", ""), q.get("max", "")) for q in self.papers.get(src, [])]
            if not copied:
                copied = [self._new_question("1", self.new_default_max)]
            self.papers[name] = copied
            self.switch_paper(name)
            refresh(name)

        def do_rename():
            old = selected_name()
            if not old:
                return
            name = simpledialog.askstring("重命名试卷", "请输入新的试卷名称：", initialvalue=old, parent=win)
            if name is None:
                return
            name = name.strip()
            if not name or name == old:
                return
            if name in self.papers:
                messagebox.showwarning("提示", f"试卷「{name}」已存在。", parent=win)
                return
            self.papers = {(name if k == old else k): v for k, v in self.papers.items()}
            if self.active_paper == old:
                self.active_paper = name
            self._refresh_paper_combo()
            self._schedule_save()
            refresh(name)

        def do_delete():
            name = selected_name()
            if not name:
                return
            if len(self.papers) <= 1:
                messagebox.showinfo("提示", "至少要保留一套试卷。", parent=win)
                return
            if not messagebox.askyesno("确认删除试卷",
                                       f"确定删除试卷「{name}」吗？\n该试卷下填写的评语和得分也会一起删除。",
                                       icon="warning", default=messagebox.NO, parent=win):
                return
            self._sync_all_from_ui()
            was_active = (name == self.active_paper)
            self.papers.pop(name, None)
            if was_active:
                first = next(iter(self.papers))
                self.active_paper = first
                self.questions = self.papers[first]
                self._render_questions()
            self._refresh_paper_combo()
            self._schedule_save()
            refresh()
            self._set_status(f"已删除试卷「{name}」", MUTED)

        def close():
            self._papers_win = None
            win.destroy()

        btns = tk.Frame(win, bg=BG)
        btns.pack(fill="x", padx=14, pady=(0, 12))
        self._flat_button(btns, "切换到此试卷", do_switch, bg=ACCENT, fg="#FFFFFF",
                          hover=ACCENT_HOVER, font=F(9, True), padx=10, pady=5).pack(side="left")
        self._flat_button(btns, "新建空白", do_new_blank, bg="#EFF6FF", fg=ACCENT,
                          hover="#DBEAFE", font=F(9), padx=10, pady=5).pack(side="left", padx=4)
        self._flat_button(btns, "复制所选结构", do_copy, bg="#F8FAFC", fg=TEXT,
                          hover="#E2E8F0", font=F(9), padx=10, pady=5).pack(side="left", padx=4)
        self._flat_button(btns, "重命名", do_rename, bg="#F8FAFC", fg=TEXT,
                          hover="#E2E8F0", font=F(9), padx=10, pady=5).pack(side="left", padx=4)
        self._flat_button(btns, "删除", do_delete, bg="#FEF2F2", fg=DANGER,
                          hover="#FEE2E2", font=F(9), padx=10, pady=5).pack(side="left", padx=4)
        self._flat_button(btns, "关闭", close, bg="#F1F5F9", fg=TEXT,
                          hover="#E2E8F0", font=F(9), padx=10, pady=5).pack(side="right")

        listbox.bind("<Double-Button-1>", lambda e: do_switch())
        win.protocol("WM_DELETE_WINDOW", close)
        refresh()

    # --------------------------- 评分记录 ---------------------------
    def _result_is_shown(self):
        try:
            text = self.comment_result.get("1.0", "end-1c")
        except tk.TclError:
            return False
        return PLACEHOLDER_MARK not in text and bool(text.strip())

    def _update_records_button(self):
        btn = getattr(self, "records_btn", None)
        if btn is not None:
            try:
                btn.configure(text=f"记录 ({len(self.records)})")
            except tk.TclError:
                pass

    def _has_current_content(self):
        if self.student_name.strip() or self.student_id.strip():
            return True
        return any(str(q.get("comment", "")).strip() or str(q.get("score", "")).strip()
                   for q in self.questions)

    def save_record(self, silent=False):
        """保存当前这一份评分；若之前已保存过（未换人）则更新同一条记录。"""
        self._sync_all_from_ui()
        if not self._has_current_content():
            if not silent:
                messagebox.showinfo("提示", "还没有填写学生信息或评语、得分，暂无内容可保存。", parent=self.root)
            return False
        total, filled, full, invalid, over = compute_total(self.questions)
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        items = [{"title": q["title"], "max": q["max"], "score": q["score"], "comment": q["comment"]}
                 for q in self.questions]
        payload = {
            "time": now,
            "student": self.student_name.strip(),
            "sid": self.student_id.strip(),
            "paper": self.active_paper,
            "total": total,
            "full": full,
            "items": items,
        }
        existing = next((r for r in self.records if r["id"] == self.current_record_id), None)
        updated = existing is not None
        if updated:
            existing.update(payload)
        else:
            rec = {"id": uuid.uuid4().hex}
            rec.update(payload)
            self.records.append(rec)
            self.current_record_id = rec["id"]
        self._update_records_button()
        self._schedule_save()
        if not silent:
            label = self.student_name.strip() or "未填姓名"
            act = "已更新本份记录" if updated else f"已保存第 {len(self.records)} 条评分记录"
            self._set_status(f"{act}（{label}，总分 {fmt_number(total)} 分）", SUCCESS)
        return True

    def new_student(self):
        """保存当前一份（如有内容），然后清空评语、得分与学生信息，开始评下一份。"""
        self._sync_all_from_ui()
        had_content = self._has_current_content()
        if had_content:
            self.save_record(silent=True)
            self._push_history()
        self.student_name = ""
        self.student_id = ""
        self.student_name_var.set("")
        self.student_id_var.set("")
        for q in self.questions:
            q["comment"] = ""
            q["score"] = ""
        self.current_record_id = None
        self._render_questions()
        self._clear_result_panel()
        self._update_history_button()
        self._schedule_save()
        if had_content:
            self._set_status(f"已开始新的一份 · 目前共 {len(self.records)} 条评分记录 · 可点「恢复上一条」撤销", ACCENT)
        else:
            self._set_status("已清空学生信息，开始新的一份", MUTED)

    def _record_full_text(self, rec):
        c = build_comment(rec.get("items", []), self.comment_format, self.blank_line_between)
        total_line = f"总分：{fmt_number(rec.get('total', 0.0))} 分"
        return (c + "\n\n" if c else "") + total_line

    def load_record_to_current(self, rec):
        """把某条记录载入当前编辑区继续修改。"""
        self._sync_all_from_ui()
        self._push_history()
        qs = [self._normalize_question({
            "title": it.get("title", ""), "max": it.get("max", ""),
            "comment": it.get("comment", ""), "score": it.get("score", ""),
        }) for it in rec.get("items", [])]
        if not qs:
            qs = [self._new_question("1", self.new_default_max)]
        self._set_active_questions(qs)
        self.student_name = str(rec.get("student", ""))
        self.student_id = str(rec.get("sid", ""))
        self.student_name_var.set(self.student_name)
        self.student_id_var.set(self.student_id)
        self.current_record_id = rec.get("id")
        self._render_questions()
        self._clear_result_panel()
        self._update_history_button()
        self._update_records_button()
        self._schedule_save()
        label = self.student_name.strip() or "未填姓名"
        self._set_status(f"已载入 {label} 的评分记录到当前编辑区 · 可点「恢复上一条」撤销", ACCENT)

    def open_records_dialog(self):
        if self._records_win is not None and self._records_win.winfo_exists():
            self._records_win.lift()
            return
        win = tk.Toplevel(self.root)
        self._records_win = win
        win.title("评分记录")
        win.configure(bg=BG)
        win.geometry("960x600")
        win.minsize(840, 520)
        win.transient(self.root)

        top = tk.Frame(win, bg=BG)
        top.pack(fill="both", expand=True, padx=14, pady=(12, 8))

        left = tk.Frame(top, bg=CARD_BG, highlightthickness=1, highlightbackground=BORDER)
        left.pack(side="left", fill="both", expand=True, padx=(0, 10))
        listbox = tk.Listbox(left, font=F(10), activestyle="none", exportselection=False,
                             relief="flat", bd=0, highlightthickness=0,
                             selectbackground="#DBEAFE", selectforeground=TEXT)
        listbox.pack(side="left", fill="both", expand=True, padx=8, pady=8)
        sb = ttk.Scrollbar(left, orient="vertical", command=listbox.yview)
        sb.pack(side="right", fill="y")
        listbox.configure(yscrollcommand=sb.set)

        right = tk.Frame(top, bg=CARD_BG, width=360, highlightthickness=1, highlightbackground=BORDER)
        right.pack(side="right", fill="both")
        right.pack_propagate(False)
        info_var = tk.StringVar()
        tk.Label(right, textvariable=info_var, font=F(9), fg=MUTED, bg=CARD_BG, anchor="w",
                 justify="left", wraplength=320).pack(fill="x", padx=12, pady=(10, 6))
        preview = tk.Text(right, font=F(10), fg=TEXT, bg=INNER_BG, wrap="word",
                          relief="flat", bd=0, padx=10, pady=10,
                          highlightthickness=1, highlightbackground=BORDER, state="disabled")
        preview.pack(fill="both", expand=True, padx=12, pady=(0, 12))

        def record_label(i, rec):
            name = rec.get("student", "").strip() or "未填姓名"
            sid = rec.get("sid", "").strip()
            sid_part = f"（{sid}）" if sid else ""
            t = rec.get("time", "")
            short_time = t[5:16] if len(t) >= 16 else t
            return (f"#{i}  {name}{sid_part} · "
                    f"{fmt_number(rec.get('total', 0.0))}/{fmt_number(rec.get('full', 0.0))} 分 · {short_time}")

        def selected_index():
            sel = listbox.curselection()
            return sel[0] if sel else None

        def set_preview(text):
            preview.configure(state="normal")
            preview.delete("1.0", "end")
            preview.insert("1.0", text)
            preview.configure(state="disabled")

        def show_selected(event=None):
            idx = selected_index()
            if idx is None or idx >= len(self.records):
                info_var.set("")
                set_preview("")
                return
            rec = self.records[idx]
            nm = rec.get("student", "").strip() or "未填姓名"
            sid = rec.get("sid", "").strip()
            info_var.set("\n".join([
                f"{nm}{'（' + sid + '）' if sid else ''}",
                f"试卷：{rec.get('paper', '') or '-'}",
                f"时间：{rec.get('time', '')}",
                f"总分：{fmt_number(rec.get('total', 0.0))} / {fmt_number(rec.get('full', 0.0))}",
            ]))
            set_preview(self._record_full_text(rec))
            if rec["id"] == self.current_record_id:
                info_var.set(info_var.get() + "\n（当前正在编辑这一份）")

        def refresh(select_id=None):
            listbox.delete(0, "end")
            sel_idx = None
            for i, rec in enumerate(self.records, 1):
                listbox.insert("end", record_label(i, rec))
                if select_id and rec["id"] == select_id:
                    sel_idx = i - 1
            if not self.records:
                info_var.set("还没有保存的评分记录")
                set_preview("")
                return
            if sel_idx is None:
                sel_idx = 0
            listbox.selection_set(sel_idx)
            listbox.see(sel_idx)
            show_selected()

        def copy_selected(mode):
            idx = selected_index()
            if idx is None:
                return
            rec = self.records[idx]
            if mode == "comment":
                c = build_comment(rec.get("items", []), self.comment_format, self.blank_line_between)
                if not c:
                    messagebox.showinfo("提示", "这条记录没有评语。", parent=win)
                    return
                self._copy_to_clipboard(c)
                self._set_status("已复制该记录的评语", SUCCESS)
            elif mode == "total":
                t = fmt_number(rec.get("total", 0.0))
                self._copy_to_clipboard(t)
                self._set_status(f"已复制该记录的总分 {t}", SUCCESS)
            else:
                self._copy_to_clipboard(self._record_full_text(rec))
                self._set_status("已复制该记录的评语与总分", SUCCESS)

        def delete_selected():
            idx = selected_index()
            if idx is None:
                return
            rec = self.records[idx]
            if not messagebox.askyesno("确认删除",
                                       f"确定删除这条评分记录吗？\n{record_label(idx + 1, rec)}",
                                       icon="warning", default=messagebox.NO, parent=win):
                return
            self.records.pop(idx)
            if self.current_record_id == rec["id"]:
                self.current_record_id = None
            self._update_records_button()
            self._schedule_save()
            refresh()
            self._set_status("已删除评分记录", MUTED)

        def load_selected():
            idx = selected_index()
            if idx is None:
                return
            rec = self.records[idx]
            close()
            self.load_record_to_current(rec)

        def export_csv():
            if not self.records:
                messagebox.showinfo("提示", "还没有可导出的评分记录。", parent=win)
                return
            default_name = time.strftime("评分记录_%Y%m%d_%H%M.csv")
            path = filedialog.asksaveasfilename(
                parent=win, title="导出评分记录", defaultextension=".csv",
                initialfile=default_name, filetypes=[("CSV 文件", "*.csv")])
            if not path:
                return
            try:
                n = export_records_csv(path, self.records, self.comment_format, self.blank_line_between)
            except OSError as exc:
                messagebox.showwarning("导出失败", str(exc), parent=win)
                return
            messagebox.showinfo("导出成功", f"已导出 {n} 条记录到：\n{path}\n（可用 Excel 直接打开）", parent=win)
            self._set_status(f"已导出 {n} 条评分记录", SUCCESS)

        def close():
            self._records_win = None
            win.destroy()

        listbox.bind("<<ListboxSelect>>", show_selected)

        bottom = tk.Frame(win, bg=BG)
        bottom.pack(fill="x", padx=14, pady=(0, 12))
        self._flat_button(bottom, "复制评语", lambda: copy_selected("comment"), bg="#EFF6FF", fg=ACCENT,
                          hover="#DBEAFE", font=F(9, True), padx=10, pady=5).pack(side="left")
        self._flat_button(bottom, "复制全部", lambda: copy_selected("all"), bg="#F1F5F9", fg=TEXT,
                          hover="#E2E8F0", font=F(9), padx=10, pady=5).pack(side="left", padx=4)
        self._flat_button(bottom, "复制总分", lambda: copy_selected("total"), bg="#ECFDF5", fg=SUCCESS,
                          hover="#D1FAE5", font=F(9), padx=10, pady=5).pack(side="left", padx=4)
        self._flat_button(bottom, "载入当前编辑", load_selected, bg="#F8FAFC", fg=TEXT,
                          hover="#E2E8F0", font=F(9), padx=10, pady=5).pack(side="left", padx=4)
        self._flat_button(bottom, "删除记录", delete_selected, bg="#FEF2F2", fg=DANGER,
                          hover="#FEE2E2", font=F(9), padx=10, pady=5).pack(side="left", padx=4)
        self._flat_button(bottom, "关闭", close, bg="#F1F5F9", fg=TEXT,
                          hover="#E2E8F0", font=F(9), padx=10, pady=5).pack(side="right")
        self._flat_button(bottom, "导出 CSV…", export_csv, bg=ACCENT, fg="#FFFFFF",
                          hover=ACCENT_HOVER, font=F(9, True), padx=12, pady=5).pack(side="right", padx=(0, 6))

        win.protocol("WM_DELETE_WINDOW", close)
        refresh()

    # --------------------------- 设置 ---------------------------
    def _rebuild_ui(self, keep=None, sync=True, reset_result=False):
        """按当前字体缩放重建整个界面（保留指定弹窗）。"""
        keep = [w for w in (keep or []) if w is not None and w.winfo_exists()]
        if sync:
            self._sync_all_from_ui()
        if reset_result:
            comment_text, total, detail, fg = "", "0", "点击「完成」生成汇总", MUTED
        else:
            comment_text = self.comment_result.get("1.0", "end-1c")
            if PLACEHOLDER_MARK in comment_text:
                comment_text = ""
            total = self.total_var.get()
            detail = self.total_detail_var.get()
            fg = self.total_detail_label.cget("fg")

        for w in list(self.root.winfo_children()):
            if w in keep:
                continue
            w.destroy()
        if self._scroll_job is not None:
            try:
                self.root.after_cancel(self._scroll_job)
            except Exception:
                pass
            self._scroll_job = None
        self._widgets.clear()

        global _FONT_SCALE
        _FONT_SCALE = self.font_scale
        self._setup_styles()
        self._build_ui()
        self._render_questions()
        if reset_result:
            self._clear_result_panel()
        else:
            self._set_result_text(comment_text)
            self.total_var.set(total)
            self.total_detail_var.set(detail)
            self.total_detail_label.configure(fg=fg)
        self._update_history_button()
        self._update_records_button()

    def change_font_scale(self, delta):
        new = round(min(FONT_MAX, max(FONT_MIN, self.font_scale + delta)), 2)
        if abs(new - self.font_scale) < 1e-6:
            return self.font_scale
        self.font_scale = new
        self._schedule_save()
        keep = [self._settings_win, self._records_win, self._papers_win, self._phrases_win]
        self._rebuild_ui(keep=keep)
        self._set_status(f"界面字号：{int(round(self.font_scale * 100))}%", ACCENT)
        return self.font_scale

    def change_storage_dir(self, new_dir):
        """更改配置保存目录（禁止 C 盘），返回是否成功。"""
        new_dir = os.path.abspath(new_dir)
        if _is_c_drive(new_dir):
            self._set_status("禁止保存到 C 盘", DANGER)
            return False
        self._sync_all_from_ui()
        old_path = os.path.abspath(self.config_path)
        new_path = os.path.join(new_dir, CONFIG_FILENAME)
        try:
            os.makedirs(new_dir, exist_ok=True)
            probe = os.path.join(new_dir, ".write_probe")
            with open(probe, "w", encoding="utf-8"):
                pass
            os.remove(probe)
        except OSError:
            self._set_status(f"目录不可写：{new_dir}", DANGER)
            return False
        self.storage_dir = new_dir
        self.config_path = new_path
        self._save_config()
        if not os.path.exists(new_path):
            self.config_path = old_path
            self.storage_dir = os.path.dirname(old_path)
            self._set_status("保存失败，目录未更改", DANGER)
            return False
        # 写入指针文件，下次启动按新目录读取配置
        try:
            os.makedirs(CONFIG_FOLDER, exist_ok=True)
            pointer = os.path.join(CONFIG_FOLDER, STORAGE_POINTER_NAME)
            if os.path.abspath(new_dir) == os.path.abspath(CONFIG_FOLDER):
                if os.path.exists(pointer):
                    os.remove(pointer)
            else:
                with open(pointer, "w", encoding="utf-8") as fh:
                    fh.write(new_dir)
        except OSError:
            pass
        if old_path != os.path.abspath(new_path):
            try:
                os.remove(old_path)
            except OSError:
                pass
        self._set_status(f"配置保存目录已更改为：{new_dir}", SUCCESS)
        return True

    def export_config_backup(self):
        parent = self._settings_win or self.root
        self._sync_all_from_ui()
        self._save_config()
        default_name = time.strftime("分数计算器备份_%Y%m%d_%H%M.json")
        path = filedialog.asksaveasfilename(parent=parent, title="导出配置备份",
                                            defaultextension=".json", initialfile=default_name,
                                            filetypes=[("JSON 文件", "*.json")])
        if not path:
            return
        try:
            shutil.copyfile(self.config_path, path)
        except OSError as exc:
            messagebox.showwarning("导出失败", str(exc), parent=parent)
            return
        messagebox.showinfo("导出成功", f"配置备份已保存到：\n{path}", parent=parent)
        self._set_status(f"配置备份已导出：{path}", SUCCESS)

    def import_config_backup(self):
        parent = self._settings_win or self.root
        path = filedialog.askopenfilename(parent=parent, title="导入配置备份",
                                          filetypes=[("JSON 文件", "*.json")])
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if not isinstance(data, dict) or not ("papers" in data or "questions" in data):
                raise ValueError("文件内容不是分数计算器配置")
        except Exception as exc:
            messagebox.showwarning("导入失败", f"无法读取配置文件：{exc}", parent=parent)
            return
        if not messagebox.askyesno("确认导入",
                                   "导入将覆盖当前的试卷、评分记录和全部设置，确定继续吗？\n建议先导出当前配置作为备份。",
                                   icon="warning", default=messagebox.NO, parent=parent):
            return
        self._apply_config_data(data)
        keep = [self._settings_win] if self._settings_win is not None and self._settings_win.winfo_exists() else []
        self._rebuild_ui(keep=keep, sync=False, reset_result=True)
        self._save_config()
        self._set_status("已从备份导入配置", SUCCESS)
        messagebox.showinfo("导入成功", "配置已导入。", parent=parent)

    def open_settings_dialog(self):
        if self._settings_win is not None and self._settings_win.winfo_exists():
            self._settings_win.lift()
            return
        win = tk.Toplevel(self.root)
        self._settings_win = win
        win.title("设置")
        win.configure(bg=BG)
        win.geometry("560x620")
        win.transient(self.root)

        def section(title_text):
            box = tk.LabelFrame(win, text=title_text, font=F(10, True), fg=TEXT, bg=CARD_BG,
                                bd=1, relief="solid", padx=12, pady=8)
            box.pack(fill="x", padx=14, pady=(10, 0))
            return box

        # 1) 总评语格式
        fmt_box = section("总评语格式")
        fmt_var = tk.StringVar(value=self.comment_format)
        blank_var = tk.BooleanVar(value=self.blank_line_between)

        def on_format_change():
            self.comment_format = fmt_var.get()
            self.blank_line_between = bool(blank_var.get())
            self._schedule_save()
            if self._result_is_shown():
                self.generate_result()
            self._set_status("总评语格式已更新，下次点「完成」生效", ACCENT)

        for key, label in COMMENT_FORMATS:
            tk.Radiobutton(fmt_box, text=label, value=key, variable=fmt_var, command=on_format_change,
                           font=F(9), fg=TEXT, bg=CARD_BG, activebackground=CARD_BG,
                           selectcolor=CARD_BG, anchor="w").pack(fill="x", pady=1)
        tk.Checkbutton(fmt_box, text="每题之间空一行", variable=blank_var, command=on_format_change,
                       font=F(9), fg=TEXT, bg=CARD_BG, activebackground=CARD_BG,
                       selectcolor=CARD_BG, anchor="w").pack(fill="x", pady=(4, 0))

        # 2) 界面字号
        font_box = section("界面字号")
        frow = tk.Frame(font_box, bg=CARD_BG)
        frow.pack(fill="x")
        scale_label = tk.Label(frow, text=f"{int(round(self.font_scale * 100))}%",
                               font=F(10, True), fg=TEXT, bg=CARD_BG, width=6)

        def change_scale(delta):
            scale = self.change_font_scale(delta)
            scale_label.configure(text=f"{int(round(scale * 100))}%")

        self._flat_button(frow, "A-", lambda: change_scale(-FONT_STEP), bg="#F1F5F9", fg=TEXT,
                          hover="#E2E8F0", font=F(9, True), padx=10, pady=3).pack(side="left")
        scale_label.pack(side="left", padx=8)
        self._flat_button(frow, "A+", lambda: change_scale(FONT_STEP), bg="#F1F5F9", fg=TEXT,
                          hover="#E2E8F0", font=F(9, True), padx=10, pady=3).pack(side="left")
        tk.Label(frow, text="  也可在主界面按住 Ctrl 滚动鼠标滚轮", font=F(9), fg=MUTED,
                 bg=CARD_BG).pack(side="left", padx=6)

        # 3) 配置保存位置
        store_box = section("配置保存位置（禁止 C 盘）")
        path_label = tk.Label(store_box, text=self.config_path, font=F(9), fg=MUTED, bg=CARD_BG,
                              wraplength=470, justify="left", anchor="w")
        path_label.pack(fill="x")

        def change_dir():
            new_dir = filedialog.askdirectory(parent=win, title="选择配置保存目录",
                                              initialdir=os.path.dirname(self.config_path))
            if not new_dir:
                return
            if os.path.abspath(new_dir) == os.path.abspath(os.path.dirname(self.config_path)):
                return
            if _is_c_drive(new_dir):
                messagebox.showwarning("不允许", "禁止保存到 C 盘，请选择其他盘符的文件夹。", parent=win)
                return
            if self.change_storage_dir(new_dir):
                path_label.configure(text=self.config_path)

        self._flat_button(store_box, "更改目录…", change_dir, bg="#F1F5F9", fg=TEXT,
                          hover="#E2E8F0", font=F(9), padx=10, pady=4).pack(anchor="w", pady=(6, 0))

        # 4) 备份与迁移
        backup_box = section("备份与迁移")
        brow = tk.Frame(backup_box, bg=CARD_BG)
        brow.pack(fill="x")
        self._flat_button(brow, "导出配置备份…", self.export_config_backup, bg="#EFF6FF", fg=ACCENT,
                          hover="#DBEAFE", font=F(9), padx=10, pady=4).pack(side="left")
        self._flat_button(brow, "导入配置…", self.import_config_backup, bg="#F8FAFC", fg=TEXT,
                          hover="#E2E8F0", font=F(9), padx=10, pady=4).pack(side="left", padx=6)
        tk.Label(backup_box, text="备份包含：试卷与题目、评分记录、常用短语、总评语格式、保存目录等全部设置。",
                 font=F(9), fg=MUTED, bg=CARD_BG, wraplength=470, justify="left").pack(anchor="w", pady=(6, 0))

        # 快捷键提示
        tip = tk.Label(win, text="快捷键：Ctrl+Enter 完成 · Ctrl+Shift+C 复制评语 · Ctrl+S 保存本份 · Ctrl+滚轮 缩放 · 得分框回车跳下一题",
                       font=F(9), fg=MUTED, bg=BG, wraplength=520, justify="left")
        tip.pack(anchor="w", padx=16, pady=(10, 0))

        def close():
            self._settings_win = None
            win.destroy()

        self._flat_button(win, "关闭", close, bg=ACCENT, fg="#FFFFFF", hover=ACCENT_HOVER,
                          font=F(10, True), padx=20, pady=6).pack(pady=12)
        win.protocol("WM_DELETE_WINDOW", close)

    # --------------------------- 结果生成与复制 ---------------------------
    def generate_result(self):
        self._sync_all_from_ui()
        comment = build_comment(self.questions, self.comment_format, self.blank_line_between)
        total, filled, full, invalid, over = compute_total(self.questions)

        self._set_result_text(comment)
        self.total_var.set(fmt_number(total))

        n = len(self.questions)
        deduct = full - total
        bits = [f"已评 {filled}/{n} 题"]
        if full > 0 or deduct > 1e-9:
            if deduct >= -1e-9:
                bits.append(f"扣 {fmt_number(max(0.0, deduct))} 分")
            else:
                bits.append(f"超出满分 {fmt_number(-deduct)} 分")
        if over:
            bits.append(f"{len(over)} 题超分")
        self.total_detail_var.set(" · ".join(bits))
        self.total_detail_label.configure(fg=DANGER if (over or deduct < -1e-9) else MUTED)

        if invalid:
            self._set_status("注意：" + "、".join(invalid) + " 不是有效数字，已按 0 分处理", DANGER)
        elif over:
            names = "、".join(f"第{t}题 {fmt_number(v)}>{fmt_number(m)}" for t, v, m in over)
            self._set_status(f"注意：有题目超出原定满分（{names}）", DANGER)
        elif not comment:
            self._set_status(f"总分 {fmt_number(total)} 分 · 尚未填写评语", ACCENT)
        else:
            n_comments = sum(1 for q in self.questions if str(q.get("comment", "")).strip())
            self._set_status(f"已生成汇总 · 总分 {fmt_number(total)} 分 · 共 {n_comments} 条评语", SUCCESS)

    def _set_result_text(self, text):
        self.comment_result.configure(state="normal")
        self.comment_result.delete("1.0", "end")
        if text:
            self.comment_result.insert("1.0", text)
        else:
            self.comment_result.insert("1.0", PLACEHOLDER_TEXT, "placeholder")
        self.comment_result.configure(state="disabled")

    def _clear_result_panel(self):
        self._set_result_text("")
        self.total_var.set("0")
        self.total_detail_var.set("点击「完成」生成汇总")
        self.total_detail_label.configure(fg=MUTED)

    def copy_comment(self):
        self._sync_all_from_ui()
        text = ""
        if self._result_is_shown():
            text = self.comment_result.get("1.0", "end-1c").strip()
        if not text:
            text = build_comment(self.questions, self.comment_format, self.blank_line_between)
        if not text.strip():
            messagebox.showinfo("提示", "暂无可复制的评语，请先填写评语并点击「完成」。")
            return
        self._copy_to_clipboard(text)
        self._set_status("总评语已复制到剪贴板", SUCCESS)

    def copy_total(self):
        self._sync_all_from_ui()
        total, _, _, _, _ = compute_total(self.questions)
        text = fmt_number(total)
        self._copy_to_clipboard(text)
        self._set_status(f"总分 {text} 已复制到剪贴板", SUCCESS)

    def copy_all(self):
        self._sync_all_from_ui()
        comment = build_comment(self.questions, self.comment_format, self.blank_line_between)
        total, _, _, _, _ = compute_total(self.questions)
        text = (comment + "\n\n" if comment else "") + f"总分：{fmt_number(total)} 分"
        self._copy_to_clipboard(text)
        self._set_status("评语与总分已一起复制到剪贴板", SUCCESS)

    def _copy_to_clipboard(self, text):
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.root.update()

    def _sync_all_from_ui(self):
        for q in self.questions:
            w = self._widgets.get(q["id"])
            if not w:
                continue
            q["title"] = w["title_var"].get()
            q["max"] = w["max_var"].get()
            q["score"] = w["score_var"].get()
            q["comment"] = w["comment_text"].get("1.0", "end-1c").rstrip("\n")
        self.new_default_max = self.default_max_var.get()
        self.student_name = self.student_name_var.get()
        self.student_id = self.student_id_var.get()


def main():
    root = tk.Tk()
    ScoreCalculatorApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
