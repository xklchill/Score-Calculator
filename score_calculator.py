# -*- coding: utf-8 -*-
"""逐题评语与总分计算器（Tkinter 桌面版）"""

import copy
import json
import os
import sys
import uuid
import tkinter as tk
from tkinter import messagebox, ttk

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

FONT_NAME = "Microsoft YaHei UI"
F = lambda size, bold=False: (FONT_NAME, size, "bold" if bold else "normal")

MAX_HISTORY = 30

# 配置文件固定保存在当前项目文件夹，禁止写入 C 盘
CONFIG_FOLDER = r"G:\分数计算器"

# 默认题目配置（首次启动或配置文件不存在时使用）
DEFAULT_QUESTIONS = [
    ("1", "9"), ("2", "7"), ("24-1-1", "7"), ("24-4-1", "6"),
    ("25.2-1", "11"), ("25.3-1", "7"), ("24.1-3", "5"), ("24-3", "8"),
    ("25.2-7", "7"), ("25.2-6", "4"), ("26.1-1", "6"), ("26.2-3", "6"),
    ("26.3-1", "8"), ("附加题", "9"),
]


# ---------------------------------------------------------------------------
# 纯逻辑函数（便于测试）
# ---------------------------------------------------------------------------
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


def build_comment(questions):
    """按题号顺序拼接总评语：题号独占一行，下一行为评语"""
    lines = []
    for q in questions:
        title = str(q.get("title", "")).strip()
        comment = str(q.get("comment", "")).strip()
        if not comment:
            continue
        lines.append(title)
        lines.append(comment)
    return "\n".join(lines)


def compute_total(questions):
    """返回 (总分, 已填分数题数, 满分合计, 非法输入题号列表)"""
    total = 0.0
    filled = 0
    full = 0.0
    invalid = []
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
    return total, filled, full, invalid


# ---------------------------------------------------------------------------
# GUI
# ---------------------------------------------------------------------------
class ScoreCalculatorApp:
    def __init__(self, root):
        self.root = root
        self.root.title("分数计算器 · 逐题评语与总分")
        self.root.geometry("1120x760")
        self.root.minsize(900, 620)
        self.root.configure(bg=BG)

        self.config_path = self._get_config_path()
        self.questions = []
        self.history = []          # 重置前状态快照栈（用于“恢复上一条”）
        self.new_default_max = "10"
        self._save_job = None
        self._scroll_job = None
        self._widgets = {}         # qid -> dict of widgets

        self._load_config()
        if not self.questions:
            self.questions = [self._new_question(title, score) for title, score in DEFAULT_QUESTIONS]

        self._setup_styles()
        self._build_ui()
        self._clear_result_panel()
        self._render_questions()
        self._update_history_button()
        self._set_status("已就绪 · 题目与分数会自动保存")

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # --------------------------- 配置持久化 ---------------------------
    def _get_config_path(self):
        folder = CONFIG_FOLDER
        if not os.path.isdir(folder):
            # 项目文件夹不可用时，退回 exe 所在目录（但绝不允许在 C 盘）
            folder = os.path.dirname(sys.executable)
        abs_folder = os.path.abspath(folder)
        if os.path.splitdrive(abs_folder)[0].upper() == "C:":
            raise RuntimeError("禁止保存到 C 盘")
        os.makedirs(abs_folder, exist_ok=True)
        return os.path.join(abs_folder, "分数计算器配置.json")

    def _load_config(self):
        try:
            if not os.path.exists(self.config_path):
                return
            with open(self.config_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            self.new_default_max = str(data.get("new_default_max", "10"))
            for item in data.get("questions", []):
                self.questions.append({
                    "id": str(item.get("id") or uuid.uuid4().hex),
                    "title": str(item.get("title", "")),
                    "max": str(item.get("max", "")),
                    "comment": str(item.get("comment", "")),
                    "score": str(item.get("score", "")),
                })
        except Exception:
            # 配置文件为空或损坏时，直接使用空白数据
            self.questions = []

    def _schedule_save(self):
        if self._save_job is not None:
            self.root.after_cancel(self._save_job)
        self._save_job = self.root.after(400, self._save_config)

    def _save_config(self):
        self._save_job = None
        try:
            data = {
                "version": 1,
                "new_default_max": self.new_default_max,
                "questions": self.questions,
            }
            with open(self.config_path, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False, indent=2)
        except Exception as exc:
            self._set_status(f"自动保存失败：{exc}")

    def _on_close(self):
        if self._save_job is not None:
            self.root.after_cancel(self._save_job)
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
        # 顶部工具栏
        toolbar = tk.Frame(self.root, bg=CARD_BG, height=60,
                           highlightthickness=1, highlightbackground=BORDER)
        toolbar.pack(fill="x", side="top")
        toolbar.pack_propagate(False)

        brand = tk.Frame(toolbar, bg=CARD_BG)
        brand.pack(side="left", padx=18)
        tk.Label(brand, text="分数计算器", font=F(15, True), fg=TEXT,
                 bg=CARD_BG).pack(side="left")
        tk.Label(brand, text="  逐题评语 · 自动汇总", font=F(9), fg=MUTED,
                 bg=CARD_BG).pack(side="left", pady=(4, 0))

        actions = tk.Frame(toolbar, bg=CARD_BG)
        actions.pack(side="right", padx=16)

        tk.Label(actions, text="新题满分", font=F(9), fg=MUTED, bg=CARD_BG).pack(side="left", padx=(0, 4))
        self.default_max_var = tk.StringVar(value=self.new_default_max)
        default_max_entry = tk.Entry(actions, textvariable=self.default_max_var, width=6,
                                     font=F(10), justify="center", relief="solid", bd=1,
                                     highlightthickness=0)
        default_max_entry.pack(side="left", padx=(0, 12))
        default_max_entry.bind("<KeyRelease>", self._on_default_max_change)

        self._flat_button(actions, "＋ 添加题目", self.add_question,
                          bg="#EFF6FF", fg=ACCENT, hover="#DBEAFE", font=F(10, True)).pack(side="left", padx=4)
        self._flat_button(actions, "重置", self.reset_scores,
                          bg="#FEF2F2", fg=DANGER, hover="#FEE2E2", font=F(10, True)).pack(side="left", padx=4)
        self.restore_btn = self._flat_button(actions, "恢复上一条", self.restore_last,
                                             bg="#F1F5F9", fg=TEXT, hover="#E2E8F0", font=F(10))
        self.restore_btn.pack(side="left", padx=4)
        self._flat_button(actions, "✓ 完成", self.generate_result,
                          bg=ACCENT, fg="#FFFFFF", hover=ACCENT_HOVER,
                          font=F(10, True), padx=18).pack(side="left", padx=(8, 0))

        # 主体：左题目列表，右结果面板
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
        self.root.bind_all("<MouseWheel>", self._on_mousewheel)

        # ---- 右侧 ----
        right = tk.Frame(body, bg=BG, width=350)
        right.pack(side="right", fill="both", padx=(0, 0))
        right.pack_propagate(False)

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
            state="disabled", height=10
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
        tk.Label(total_card, textvariable=self.total_detail_var, font=F(9), fg=MUTED,
                 bg=CARD_BG, anchor="w").pack(fill="x", padx=14, pady=(0, 12))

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

    def _on_frame_configure(self, event=None):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, event):
        self.canvas.itemconfigure(self.canvas_window, width=event.width)

    def _on_mousewheel(self, event):
        w = event.widget
        # 在右侧结果文本框上滚动时不联动左侧
        while w is not None:
            if w in (self.comment_result,):
                return
            w = w.master
        self.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    def _on_default_max_change(self, event=None):
        self.new_default_max = self.default_max_var.get()
        self._schedule_save()

    # --------------------------- 题目卡片 ---------------------------
    def _new_question(self, title=None, max_score=None):
        next_no = len(self.questions) + 1
        return {
            "id": uuid.uuid4().hex,
            "title": title if title is not None else str(next_no),
            "max": max_score if max_score is not None else self.new_default_max,
            "comment": "",
            "score": "",
        }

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
            self.canvas.yview_moveto(max(0.0, min(1.0, frac)))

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
        comment_text = tk.Text(row1, height=2, font=F(10), fg=TEXT, bg=CARD_BG,
                               wrap="word", relief="solid", bd=1, padx=8, pady=6,
                               highlightthickness=0)
        comment_text.pack(side="left", fill="x", expand=True, padx=(10, 0))
        comment_text.insert("1.0", q["comment"])
        comment_text.edit_modified(False)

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
        tk.Label(row2, text="分（留空按 0 分计）", font=F(9), fg=MUTED, bg=INNER_BG).pack(side="left")

        self._widgets[qid] = {
            "title_var": title_var, "max_var": max_var,
            "score_var": score_var, "comment_text": comment_text,
            "card": card,
        }

        def sync(*_args):
            q["title"] = title_var.get()
            q["max"] = max_var.get()
            q["score"] = score_var.get()
            q["comment"] = comment_text.get("1.0", "end-1c")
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

    # --------------------------- 操作 ---------------------------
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
            card = w["card"]
            self.canvas.update_idletasks()
            bbox = self.canvas.bbox("all")
            canvas_h = self.canvas.winfo_height()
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

    def _push_history(self):
        """保存当前完整状态到历史栈（用于「恢复上一条」）。"""
        comment = self.comment_result.get("1.0", "end-1c")
        if "点击「完成」后" in comment:
            comment = ""
        snapshot = {
            "questions": copy.deepcopy(self.questions),
            "comment": comment,
            "total": self.total_var.get(),
            "detail": self.total_detail_var.get(),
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
        self.questions = [q for q in self.questions if q["id"] != qid]
        if not self.questions:
            self.questions = [self._new_question("1", self.new_default_max)]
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
        self.questions = snapshot["questions"]
        self._render_questions()
        self._set_result_text(snapshot["comment"])
        self.total_var.set(snapshot["total"])
        self.total_detail_var.set(snapshot["detail"])
        self._update_history_button()
        self._schedule_save()
        self._set_status("已恢复上一条评分记录", SUCCESS)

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

    def generate_result(self):
        self._sync_all_from_ui()
        comment = build_comment(self.questions)
        total, filled, full, invalid = compute_total(self.questions)

        self._set_result_text(comment)
        self.total_var.set(fmt_number(total))
        self.total_detail_var.set(f"已评 {filled}/{len(self.questions)} 题 · 原定满分合计 {fmt_number(full)} 分")

        if invalid:
            self._set_status("注意：" + "、".join(invalid) + " 不是有效数字，已按 0 分处理", DANGER)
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
            self.comment_result.insert("1.0", "点击「完成」后，按题号汇总的评语会显示在这里", "placeholder")
        self.comment_result.configure(state="disabled")

    def _clear_result_panel(self):
        self._set_result_text("")
        self.total_var.set("0")
        self.total_detail_var.set("点击「完成」生成汇总")

    def copy_comment(self):
        self._sync_all_from_ui()
        text = self.comment_result.get("1.0", "end-1c")
        if "点击「完成」后" in text:
            text = build_comment(self.questions)
        if not text:
            messagebox.showinfo("提示", "暂无可复制的评语，请先填写评语并点击「完成」。")
            return
        self._copy_to_clipboard(text)
        self._set_status("总评语已复制到剪贴板", SUCCESS)

    def copy_total(self):
        self._sync_all_from_ui()
        total, _, _, _ = compute_total(self.questions)
        text = fmt_number(total)
        self._copy_to_clipboard(text)
        self._set_status(f"总分 {text} 已复制到剪贴板", SUCCESS)

    def copy_all(self):
        self._sync_all_from_ui()
        comment = build_comment(self.questions)
        total, _, _, _ = compute_total(self.questions)
        text = (comment + "\n" if comment else "") + f"总分：{fmt_number(total)} 分"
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


def main():
    root = tk.Tk()
    ScoreCalculatorApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
