"""
Mini mode — JARVIS as a small floating orb instead of the full HUD.

The orb sits on top of whatever you are doing. It glows with the assistant's
state (listening, thinking, speaking, asleep), shows what it last said in a
bubble beside it, and opens into a compact card on a click:

  * the recent conversation and a box to type into,
  * stop / mute / back-to-full-window buttons,
  * SECURITY MODE — a red "ops" skin with one-click access to the security
    workbench (plugins/security_ops.py): scan my network, reverse-engineer a
    file, debug a crashing program, audit a website, look up CVEs, check and
    install tools, authorise a target.

Everything here runs on the Qt thread. The window receives the same signals the
main window does (log lines, state, content, reviews) — it is connected to
them in ui.py — so nothing new had to be made thread-safe. Security jobs are
started on a worker thread and report back through `player`, as every tool does.

Wayland note: compositors ignore an app's own "stay on top" / position hints.
The window is titled "JARVIS Mini" so a compositor rule can float it (niri:
`open-floating true`), and dragging uses the compositor's own move.
"""
from __future__ import annotations

import math
import socket
import threading
import time

from PyQt6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (QColor, QFont, QKeySequence, QPainter, QPen,
                         QRadialGradient, QShortcut)
from PyQt6.QtWidgets import (QFileDialog, QGridLayout, QHBoxLayout,
                             QInputDialog, QLabel, QLineEdit, QMenu,
                             QPushButton, QTextEdit, QVBoxLayout, QWidget)

from gui.style import mono_font, px_font
from gui.theme import C

MINI_TITLE = "JARVIS Mini"

# State -> (core colour, pulse speed)
_STATE_LOOK = {
    "LISTENING": (lambda: C.PRI, 1.2),
    "SPEAKING": (lambda: C.WHITE, 3.2),
    "THINKING": (lambda: C.ACC2, 2.2),
    "PROCESSING": (lambda: C.ACC2, 2.2),
    "SLEEPING": (lambda: C.PRI_DIM, 0.4),
    "MUTED": (lambda: C.MUTED_C, 0.6),
}
_SEC_COL = "#ff2a4d"          # security-mode red (a status colour, like C.RED)
_SEC_GLOW = "#39ff88"         # terminal green for the ops text


def _cfg_get(key: str, default=None):
    try:
        from memory.config_manager import load_api_keys
        return load_api_keys().get(key, default)
    except Exception:
        return default


def _cfg_set(**fields) -> None:
    def work():
        try:
            from memory.config_manager import update_config
            update_config(**fields)
        except Exception as e:
            print(f"[Mini] could not save setting: {e}")
    threading.Thread(target=work, daemon=True).start()


# ── the orb ──────────────────────────────────────────────────────────────────

class Orb(QWidget):
    clicked = pyqtSignal()
    double_clicked = pyqtSignal()
    menu_requested = pyqtSignal(QPoint)

    SIZE = 64

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Click: open · Double-click: full window · Drag: move · Right-click: menu")
        self.state = "LISTENING"
        self.security = False
        self.level = 0.0
        self._t0 = time.monotonic()
        self._press: QPointF | None = None
        self._dragged = False
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.update)
        self._timer.start(33)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = time.monotonic() - self._t0
        look, speed = _STATE_LOOK.get(self.state, _STATE_LOOK["LISTENING"])
        core = QColor(_SEC_COL if self.security and self.state != "SPEAKING" else look())
        pulse = 0.5 + 0.5 * math.sin(t * speed * math.pi)
        r = self.SIZE / 2
        c = QPointF(r, r)

        # outer glow
        g = QRadialGradient(c, r)
        glow = QColor(core)
        glow.setAlpha(int(70 + 70 * pulse + 80 * min(self.level, 1.0)))
        g.setColorAt(0.45, glow)
        glow.setAlpha(0)
        g.setColorAt(1.0, glow)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(g)
        p.drawEllipse(c, r, r)

        # body
        body_r = r * (0.52 + 0.05 * pulse + 0.08 * min(self.level, 1.0))
        g2 = QRadialGradient(QPointF(r - body_r * 0.3, r - body_r * 0.3), body_r * 1.4)
        hi = QColor(core).lighter(160)
        g2.setColorAt(0.0, hi)
        g2.setColorAt(0.6, core)
        dark = QColor(C.BG)
        g2.setColorAt(1.0, dark)
        p.setBrush(g2)
        p.drawEllipse(c, body_r, body_r)

        # rotating ring — two arcs
        pen = QPen(QColor(core))
        pen.setWidthF(2.0)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        ring = QRectF(4, 4, self.SIZE - 8, self.SIZE - 8)
        a = int((t * 90 * speed) % 360 * 16)
        p.drawArc(ring, a, 70 * 16)
        p.drawArc(ring, a + 180 * 16, 70 * 16)

        if self.security:
            p.setPen(QColor(_SEC_GLOW))
            p.setFont(mono_font(7, QFont.Weight.Bold))
            p.drawText(QRectF(0, 0, self.SIZE, self.SIZE),
                       Qt.AlignmentFlag.AlignCenter, "SEC")
        p.end()

    # click vs drag
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._press = e.globalPosition()
            self._dragged = False
        elif e.button() == Qt.MouseButton.RightButton:
            self.menu_requested.emit(e.globalPosition().toPoint())

    def mouseMoveEvent(self, e):
        if self._press is None or self._dragged:
            return
        if (e.globalPosition() - self._press).manhattanLength() > 6:
            self._dragged = True
            win = self.window()
            handle = win.windowHandle()
            # The compositor's own move works on Wayland, where move() cannot.
            if handle is None or not handle.startSystemMove():
                win._drag_from(self._press)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self._press is not None:
            if not self._dragged:
                self.clicked.emit()
            else:
                self.window()._drag_end()
        self._press = None

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.double_clicked.emit()


# ── the window ───────────────────────────────────────────────────────────────

class MiniWindow(QWidget):
    """The floating orb plus its expanding card."""

    run_security = pyqtSignal(dict, str)      # (parameters, label) — Qt side

    CARD_W = 380

    def __init__(self, main_window, player=None):
        super().__init__(None)
        self._main = main_window
        self._player = player
        self.setWindowTitle(MINI_TITLE)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self._expanded = False
        self._security = bool(_cfg_get("mini_security", False))
        self._lines: list[tuple[str, str]] = []     # (who, text)
        self._drag_origin: QPoint | None = None
        self._win_origin: QPoint | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        # top row: orb + bubble
        top = QHBoxLayout()
        top.setSpacing(8)
        self.orb = Orb(self)
        self.orb.security = self._security
        self.orb.clicked.connect(self.toggle_card)
        self.orb.double_clicked.connect(self.to_full)
        self.orb.menu_requested.connect(self._menu)
        # The window has a FIXED size and is anchored at the top-right; the
        # orb sits in that corner and everything grows left and down from it.
        # Compositors such as niri keep a floating window's top-left fixed, so
        # a window that resized itself would grow off the screen edge. What is
        # not drawn is masked out (see _update_mask), so clicks pass through.
        self.bubble = QLabel("")
        self.bubble.setWordWrap(True)
        self.bubble.setMaximumWidth(300)
        self.bubble.setFont(px_font(12))
        self.bubble.hide()
        top.addStretch(1)
        top.addWidget(self.bubble, 0, Qt.AlignmentFlag.AlignVCenter)
        top.addWidget(self.orb, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(top)

        # the card
        self.card = QWidget(self)
        self.card.setObjectName("miniCard")
        self.card.setFixedWidth(self.CARD_W)
        cl = QVBoxLayout(self.card)
        cl.setContentsMargins(12, 10, 12, 12)
        cl.setSpacing(8)

        head = QHBoxLayout()
        self.title = QLabel("JARVIS")
        self.title.setFont(px_font(13, QFont.Weight.DemiBold, spacing=1.5))
        head.addWidget(self.title, 1)
        self.sec_btn = self._small("SEC", "Security mode — pentest, reverse engineering, debugging")
        self.sec_btn.clicked.connect(lambda: self.set_security(not self._security))
        self.stop_btn = self._small("■", "Stop talking (Esc)")
        self.stop_btn.clicked.connect(self._interrupt)
        self.mute_btn = self._small("MIC", "Mute / unmute the microphone")
        self.mute_btn.clicked.connect(self._toggle_mute)
        self.full_btn = self._small("FULL", "Back to the full window (F9)")
        self.full_btn.clicked.connect(self.to_full)
        self.close_btn = self._small("–", "Fold the card")
        self.close_btn.clicked.connect(self.toggle_card)
        for b in (self.sec_btn, self.stop_btn, self.mute_btn, self.full_btn, self.close_btn):
            head.addWidget(b)
        cl.addLayout(head)

        self.chat = QTextEdit()
        self.chat.setReadOnly(True)
        self.chat.setFixedHeight(150)
        self.chat.setFont(px_font(11))
        cl.addWidget(self.chat)

        # security panel
        self.sec_panel = QWidget()
        sg = QGridLayout(self.sec_panel)
        sg.setContentsMargins(0, 0, 0, 0)
        sg.setSpacing(5)
        hdr = QLabel("▌ OPS CONSOLE — authorised targets only")
        hdr.setFont(mono_font(9, QFont.Weight.Bold))
        hdr.setObjectName("secHdr")
        sg.addWidget(hdr, 0, 0, 1, 2)
        actions = [
            ("› Scan my network", self._act_scan_lan),
            ("› Scan a host…", self._act_scan_host),
            ("› Vuln scan…", self._act_vuln),
            ("› Reverse-engineer…", self._act_re),
            ("› Debug a program…", self._act_debug),
            ("› Web audit…", self._act_web),
            ("› CVE lookup…", self._act_cve),
            ("› Identify / hash…", self._act_hash),
            ("› Tools status", lambda: self._run({"action": "tools"}, "Tools")),
            ("› Install all tools", lambda: self._run({"action": "install", "args": "all"},
                                                      "Install tools")),
            ("› Authorise target…", self._act_scope),
            ("› Show scope", lambda: self._run({"action": "scope_list"}, "Scope")),
        ]
        self._sec_buttons = []
        for i, (label, fn) in enumerate(actions):
            b = QPushButton(label)
            b.setFixedHeight(26)
            b.setFont(px_font(10, QFont.Weight.DemiBold))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(fn)
            sg.addWidget(b, 1 + i // 2, i % 2)
            self._sec_buttons.append(b)
        cl.addWidget(self.sec_panel)

        self.result = QTextEdit()
        self.result.setReadOnly(True)
        self.result.setFont(px_font(11))
        self.result.setMaximumHeight(140)     # long results scroll, the card stays small
        self.result.hide()
        cl.addWidget(self.result)

        # confirmation row (mirrors the main window's gate while it is hidden)
        self.confirm_row = QWidget()
        cr = QVBoxLayout(self.confirm_row)
        cr.setContentsMargins(0, 0, 0, 0)
        self.confirm_lbl = QLabel("")
        self.confirm_lbl.setWordWrap(True)
        self.confirm_lbl.setFont(px_font(11, QFont.Weight.DemiBold))
        cr.addWidget(self.confirm_lbl)
        crb = QHBoxLayout()
        self.confirm_yes = QPushButton("✔ CONFIRM")
        self.confirm_no = QPushButton("✕ CANCEL")
        for b in (self.confirm_yes, self.confirm_no):
            b.setFixedHeight(28)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            crb.addWidget(b)
        self.confirm_yes.clicked.connect(lambda: self._answer_confirm(True))
        self.confirm_no.clicked.connect(lambda: self._answer_confirm(False))
        cr.addLayout(crb)
        self.confirm_row.hide()
        cl.addWidget(self.confirm_row)

        self.input = QLineEdit()
        self.input.setPlaceholderText("Type to JARVIS, or just talk…")
        self.input.setFont(px_font(12))
        self.input.returnPressed.connect(self._send)
        cl.addWidget(self.input)

        root.addWidget(self.card, 0, Qt.AlignmentFlag.AlignRight)
        root.addStretch(1)
        self.card.hide()
        self.setFixedSize(self.CARD_W + 12, 780)

        self._bubble_timer = QTimer(self)
        self._bubble_timer.setSingleShot(True)
        self._bubble_timer.timeout.connect(self.bubble.hide)
        self._bubble_timer.timeout.connect(self._fit)

        sc = QShortcut(QKeySequence("F9"), self)
        sc.activated.connect(self.to_full)
        sc2 = QShortcut(QKeySequence("Escape"), self)
        sc2.activated.connect(self._interrupt)

        self.run_security.connect(self._start_security)
        self._restyle()
        self._apply_security_look()
        self._fit()

    # ── look ────────────────────────────────────────────────────────────────

    def _small(self, text: str, tip: str) -> QPushButton:
        b = QPushButton(text)
        b.setToolTip(tip)
        b.setFixedSize(38 if len(text) > 2 else 28, 24)
        b.setFont(px_font(9, QFont.Weight.Bold))
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        return b

    def _accent(self) -> str:
        return _SEC_COL if self._security else C.PRI

    def _restyle(self) -> None:
        acc = self._accent()
        text = _SEC_GLOW if self._security else C.TEXT
        self.card.setStyleSheet(f"""
            #miniCard {{ background: {C.BG}; border: 1px solid {acc};
                         border-radius: 10px; }}
            QLabel {{ color: {text}; background: transparent; }}
            QLabel#secHdr {{ color: {_SEC_COL}; }}
            QTextEdit {{ background: {C.PANEL}; color: {text};
                         border: 1px solid {C.BORDER}; border-radius: 6px; }}
            QLineEdit {{ background: {C.PANEL2}; color: {C.WHITE};
                         border: 1px solid {acc}; border-radius: 6px; padding: 5px 8px; }}
            QPushButton {{ background: {C.PANEL2}; color: {text};
                           border: 1px solid {C.BORDER_A}; border-radius: 5px; }}
            QPushButton:hover {{ border-color: {acc}; color: {C.WHITE}; }}
        """)
        self.bubble.setStyleSheet(
            f"QLabel {{ background: {C.BG}; color: {text}; border: 1px solid {acc};"
            f" border-radius: 10px; padding: 7px 10px; }}")
        self.sec_btn.setStyleSheet(
            f"QPushButton {{ background: {_SEC_COL if self._security else C.PANEL2};"
            f" color: {C.WHITE}; border: 1px solid {_SEC_COL}; border-radius: 5px;"
            f" font-size: 9px; }}")

    def _apply_security_look(self) -> None:
        self.orb.security = self._security
        self.sec_panel.setVisible(self._security)
        self.title.setText("JARVIS · SEC OPS" if self._security else "JARVIS")
        self._restyle()
        self._fit()

    def _fit(self) -> None:
        # Layout settles on the next event-loop pass; mask after it.
        QTimer.singleShot(0, self._update_mask)

    def _update_mask(self) -> None:
        from PyQt6.QtGui import QRegion
        self.layout().activate()
        region = QRegion(self.orb.geometry())
        for w in (self.bubble, self.card):
            if w.isVisible():
                region = region.united(QRegion(w.geometry().adjusted(-2, -2, 2, 2)))
        self.setMask(region)

    # ── public, Qt thread ────────────────────────────────────────────────────

    def set_security(self, on: bool, tell_assistant: bool = True) -> None:
        if on == self._security:
            return
        self._security = on
        _cfg_set(mini_security=on)
        self._apply_security_look()
        if on and not self._expanded:
            self.toggle_card()
        self._add("SYS", "Security mode ON — red-team console ready." if on
                  else "Security mode OFF.")
        if tell_assistant:
            self._say_to_assistant(
                "[SECURITY_MODE] on — act as my senior penetration tester, reverse "
                "engineer and debugger from now on. Acknowledge in one short sentence."
                if on else "[SECURITY_MODE] off — back to normal assistant mode. "
                           "Acknowledge in a few words.")

    def toggle_card(self) -> None:
        self._expanded = not self._expanded
        self.card.setVisible(self._expanded)
        if self._expanded:
            self.bubble.hide()
            self.activateWindow()
            self.input.setFocus()
        self._fit()

    def to_full(self) -> None:
        self.hide()
        try:
            self._main.showNormal()
            self._main.raise_()
            self._main.activateWindow()
        except Exception:
            pass
        _cfg_set(mini_mode=False)

    def to_mini(self) -> None:
        pos = _cfg_get("mini_pos")
        if isinstance(pos, list) and len(pos) == 2:
            self.move(int(pos[0]), int(pos[1]))
        else:
            scr = self._main.screen().availableGeometry() if self._main.screen() else None
            if scr is not None:
                self.move(scr.right() - self.width() - 16, scr.top() + 48)
        self._main.hide()
        self.show()
        self.raise_()
        _cfg_set(mini_mode=True)

    # Slots for the main window's signals.
    def on_state(self, state: str) -> None:
        self.orb.state = state

    def on_level(self, level: float) -> None:
        self.orb.level = level

    def on_log(self, text: str) -> None:
        text = str(text or "")
        who, _, body = text.partition(":")
        who = who.strip()
        body = body.strip()
        if not body:
            return
        up = who.upper()
        if up in ("YOU",):
            self._add("You", body)
        elif up in ("SYS", "ERR", "NET"):
            # Only the security and mode lines are worth the small window.
            if any(k in body for k in ("Security", "security", "offline", "OFFLINE",
                                       "online", "Installing", "installed", "Interrupted")) \
                    or up == "ERR":
                self._add(up, body)
        elif len(who) <= 20 and " " not in who.strip():
            self._add(who, body)
            self._show_bubble(body)

    def on_content(self, title: str, text: str) -> None:
        self._show_result(f"<b>{_esc(title)}</b><br>{_esc(text[:900])}")

    def on_review(self, title: str, summary: str, findings, _unclear) -> None:
        rows = []
        order = {"serious": 0, "caution": 1, "note": 2}
        for f in sorted(findings or [], key=lambda f: order.get(f.get("severity"), 3))[:8]:
            col = {"serious": C.RED, "caution": C.ACC2}.get(f.get("severity"), C.TEXT_MED)
            rows.append(f"<span style='color:{col}'>●</span> {_esc(f.get('heading', ''))}")
        more = len(findings or []) - len(rows)
        self._show_result(f"<b>{_esc(title)}</b><br>{_esc(summary[:500])}"
                          + ("<br>" + "<br>".join(rows) if rows else "")
                          + (f"<br><i>+{more} more in the full window</i>" if more > 0 else ""))

    def on_confirm(self, title: str, detail: str) -> None:
        if not self.isVisible():
            return
        self.confirm_lbl.setText(f"⚠ {title}\n{detail}")
        self.confirm_row.show()
        if not self._expanded:
            self.toggle_card()
        self._fit()

    def on_confirm_hide(self) -> None:
        self.confirm_row.hide()
        self._fit()

    def _answer_confirm(self, accepted: bool) -> None:
        self.on_confirm_hide()
        try:
            self._main._on_confirm_answered(bool(accepted))
        except Exception as e:
            self._add("ERR", f"Confirmation failed — {e}")

    # ── internals ────────────────────────────────────────────────────────────

    def _add(self, who: str, text: str) -> None:
        self._lines.append((who, text))
        self._lines = self._lines[-40:]
        acc = self._accent()
        html = []
        for w, t in self._lines[-12:]:
            col = C.WHITE if w == "You" else (C.ACC2 if w in ("SYS", "NET") else
                                              C.RED if w == "ERR" else acc)
            html.append(f"<span style='color:{col}'><b>{_esc(w)}</b></span> {_esc(t)}")
        self.chat.setHtml("<br>".join(html))
        sb = self.chat.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _show_bubble(self, text: str) -> None:
        if self._expanded or not self.isVisible():
            return
        self.bubble.setText(text if len(text) < 220 else text[:217] + "…")
        self.bubble.show()
        self._fit()
        self._bubble_timer.start(max(5000, min(14000, 60 * len(text))))

    def _show_result(self, html: str) -> None:
        self.result.setHtml(html)
        self.result.show()
        if not self._expanded and self.isVisible():
            self.toggle_card()
        self._fit()

    def _say_to_assistant(self, text: str) -> None:
        cb = getattr(self._main, "on_text_command", None)
        if cb:
            threading.Thread(target=cb, args=(text,), daemon=True).start()

    def _send(self) -> None:
        text = self.input.text().strip()
        if not text:
            return
        self.input.clear()
        self._say_to_assistant(text)

    def _interrupt(self) -> None:
        cb = getattr(self._main, "on_interrupt", None)
        if cb:
            try:
                cb()
            except Exception:
                pass

    def _toggle_mute(self) -> None:
        try:
            self._main._toggle_mute()
            muted = bool(self._main._muted)
            self.mute_btn.setText("OFF" if muted else "MIC")
            self.orb.state = "MUTED" if muted else "LISTENING"
        except Exception:
            pass

    def _menu(self, at: QPoint) -> None:
        m = QMenu(self)
        m.addAction("Open card", self.toggle_card)
        m.addAction("Security mode: " + ("ON → turn off" if self._security else "OFF → turn on"),
                    lambda: self.set_security(not self._security))
        m.addAction("Stop talking", self._interrupt)
        m.addAction("Mute / unmute", self._toggle_mute)
        m.addSeparator()
        m.addAction("Full window", self.to_full)
        m.exec(at)

    # dragging where the compositor allows client moves (X11, Windows, macOS)
    def _drag_from(self, global_press: QPointF) -> None:
        self._drag_origin = global_press.toPoint()
        self._win_origin = self.pos()
        self.grabMouse()

    def mouseMoveEvent(self, e):
        if self._drag_origin is not None:
            self.move(self._win_origin + (e.globalPosition().toPoint() - self._drag_origin))

    def mouseReleaseEvent(self, e):
        if self._drag_origin is not None:
            self._drag_end()

    def _drag_end(self) -> None:
        if self._drag_origin is not None:
            self.releaseMouse()
        self._drag_origin = None
        p = self.pos()
        _cfg_set(mini_pos=[p.x(), p.y()])

    # ── security actions (Qt thread: ask, then hand off) ─────────────────────

    def _ask(self, title: str, label: str, default: str = "") -> str:
        text, ok = QInputDialog.getText(self, title, label, text=default)
        return text.strip() if ok else ""

    def _file(self, title: str) -> str:
        path, _ = QFileDialog.getOpenFileName(self, title)
        return path or ""

    def _act_scan_lan(self) -> None:
        self._run({"action": "recon", "target": _local_subnet()}, "Network scan")

    def _act_scan_host(self) -> None:
        t = self._ask("Scan a host", "Host or IP (must be yours or authorised):")
        if t:
            self._run({"action": "recon", "target": t}, f"Scan {t}")

    def _act_vuln(self) -> None:
        t = self._ask("Vulnerability scan", "Host or IP (must be yours or authorised):")
        if t:
            self._run({"action": "vuln_scan", "target": t}, f"Vuln scan {t}")

    def _act_re(self) -> None:
        f = self._file("Choose a binary or file to reverse-engineer")
        if f:
            self._run({"action": "analyze_binary", "path": f}, "Reverse engineering")

    def _act_debug(self) -> None:
        f = self._file("Choose the program or script that fails")
        if f:
            args = self._ask("Debug", "Arguments (optional):")
            self._run({"action": "debug", "path": f, "args": args}, "Debug")

    def _act_web(self) -> None:
        t = self._ask("Web audit", "Website URL:", "https://")
        if t and t != "https://":
            self._run({"action": "web_audit", "target": t}, f"Web audit {t}")

    def _act_cve(self) -> None:
        t = self._ask("CVE lookup", "Product and version (e.g. openssh 8.9):")
        if t:
            self._run({"action": "cve", "query": t}, f"CVEs {t}")

    def _act_hash(self) -> None:
        t = self._ask("Hash", "Paste a hash to identify (leave empty to hash a file):")
        if t:
            self._run({"action": "hash", "query": t}, "Hash")
        else:
            f = self._file("Choose a file to hash")
            if f:
                self._run({"action": "hash", "path": f}, "Hash")

    def _act_scope(self) -> None:
        t = self._ask("Authorise target",
                      "Host/IP/network you OWN or have written permission to test:")
        if t:
            self._run({"action": "scope_add", "target": t}, "Scope")

    def _run(self, params: dict, label: str) -> None:
        self.run_security.emit(params, label)

    def _start_security(self, params: dict, label: str) -> None:
        self._add("SEC", f"{label} …")
        player = self._player

        def work():
            try:
                import importlib
                mod = importlib.import_module("plugins.security_ops")
                reply = mod.run(dict(params), player=player)
            except Exception as e:
                reply = f"Security tool failed: {e}"
            if player is not None:
                try:
                    player.write_log(f"SYS: [Security] {reply}")
                except Exception:
                    pass

        threading.Thread(target=work, daemon=True, name="mini-security").start()


def _esc(s: str) -> str:
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace("\n", "<br>"))


def _local_subnet() -> str:
    """This machine's LAN as a /24, e.g. 192.168.1.0/24. No packet is sent."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
    except Exception:
        ip = "127.0.0.1"
    parts = ip.split(".")
    return ".".join(parts[:3]) + ".0/24" if len(parts) == 4 else "127.0.0.1"
