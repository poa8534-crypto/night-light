#!/usr/bin/python3
"""Night Light: warm the screen to cut down blue light.

nightlight.py            open the window
nightlight.py --hidden   start in the panel only (used at login)
nightlight.py --toggle   switch on or off
nightlight.py --quit     restore normal colours and close
"""

import os
import signal
import sys
import time
import traceback

from PyQt5.QtCore import QLockFile, QPointF, QRectF, QSocketNotifier, QStandardPaths, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import (QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient,
                         QSessionManager)
from PyQt5.QtNetwork import QLocalServer, QLocalSocket
from PyQt5.QtWidgets import (QAbstractButton, QApplication, QCheckBox, QFrame, QHBoxLayout, QLabel,
                             QMenu, QPushButton, QSlider, QStyle, QStyleOptionSlider, QSystemTrayIcon,
                             QVBoxLayout, QWidget)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import settings  # noqa: E402
from gamma import NEUTRAL, Screen, ScreenError, white_point  # noqa: E402

ACCENT, BG, CARD, TEXT, DIM = "#ff8a3d", "#101216", "#191c22", "#e8eaf0", "#8b92a3"
SERVER = f"night-light-{os.getuid()}"
PRESETS = (("Mild", 5000), ("Medium", 4000), ("Strong", 3000))
STYLE = f"""
QWidget {{ background: {BG}; color: {TEXT}; font-size: 13px; }}
QFrame#card {{ background: {CARD}; border: 1px solid #262a33; border-radius: 14px; }}
QFrame#card QWidget {{ background: transparent; }}
QPushButton {{ background: #252a33; border: 1px solid #323845; border-radius: 8px; padding: 8px 12px; }}
QPushButton:hover, QPushButton:focus {{ border-color: {ACCENT}; }}
QFrame#card QPushButton {{ background: #252a33; }}
QFrame#card QPushButton:checked {{ background: {ACCENT}; border-color: {ACCENT}; color: #14100e; font-weight: bold; }}
QSlider::groove:horizontal {{ height: 10px; border-radius: 5px;
  background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #dfe9ff, stop:0.45 #ffd29a, stop:1 #ff7a18); }}
QSlider::handle:horizontal {{ width: 18px; height: 18px; margin: -6px 0; border-radius: 11px;
  background: white; border: 2px solid {BG}; }}
QSlider::handle:horizontal:focus {{ border-color: {ACCENT}; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 15px; height: 15px; border-radius: 4px; border: 1px solid #4a5162; background: #12141a; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; image: url("{HERE}/tick.svg"); }}
QMenu {{ background: {CARD}; border: 1px solid #323845; padding: 4px; }}
QMenu::item {{ padding: 6px 22px; }}
QMenu::item:selected {{ background: #323845; }}
"""


def label(text="", color=TEXT, size=13, bold=False):
    widget = QLabel(text)
    widget.setStyleSheet(f"color:{color}; font-size:{size}px; font-weight:{'bold' if bold else 'normal'};"
                         "background: transparent;")
    return widget


def moon(painter, center, radius, color):
    """A crescent: one circle with a second one bitten out of it."""
    full, bite = QPainterPath(), QPainterPath()
    full.addEllipse(center, radius, radius)
    bite.addEllipse(center + QPointF(radius * 0.55, -radius * 0.4), radius * 0.85, radius * 0.85)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(color))
    painter.drawPath(full.subtracted(bite))


def moon_icon(on):
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.Antialiasing)
    moon(p, QPointF(32, 32), 28, ACCENT if on else "#9aa1b1")
    p.end()
    return QIcon(pixmap)


class Switch(QAbstractButton):
    def __init__(self):
        super().__init__()
        self.setCheckable(True)
        self.setFixedSize(76, 40)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName("Night Light on or off")

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        on = self.isChecked()
        track = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        p.setPen(QPen(QColor(TEXT), 1) if self.hasFocus() else Qt.NoPen)
        p.setBrush(QColor(ACCENT if on else "#353b48"))
        p.drawRoundedRect(track, 18, 18)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("white"))
        p.drawEllipse(QPointF(56 if on else 20, 20), 14, 14)


class JumpSlider(QSlider):
    """Clicking anywhere on the track goes straight there, and can be dragged on from."""

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            option = QStyleOptionSlider()
            self.initStyleOption(option)
            handle = self.style().subControlRect(QStyle.CC_Slider, option, QStyle.SC_SliderHandle, self)
            if not handle.contains(event.pos()):
                self.setValue(QStyle.sliderValueFromPosition(
                    self.minimum(), self.maximum(), event.x() - handle.width() // 2,
                    self.width() - handle.width()))
        super().mousePressEvent(event)  # the handle is now under the pointer, so this starts a drag


class Orb(QWidget):
    """A moon whose glow shows the colour white takes on at the chosen warmth."""

    def __init__(self):
        super().__init__()
        self.on, self.kelvin = False, NEUTRAL
        self.setFixedHeight(150)

    def show_state(self, on, kelvin):
        self.on, self.kelvin = on, kelvin
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        center = QPointF(self.width() / 2, self.height() / 2)
        if self.on:
            tint = QColor.fromRgbF(*white_point(self.kelvin))
            glow = QRadialGradient(center, 75)
            tint.setAlpha(120)
            glow.setColorAt(0.35, tint)
            tint.setAlpha(0)
            glow.setColorAt(1, tint)
            p.setPen(Qt.NoPen)
            p.setBrush(glow)
            p.drawEllipse(center, 75, 75)
            tint.setAlpha(255)
        else:
            tint = QColor("#4a5162")
        moon(p, center, 40, tint)


class Window(QWidget):
    toggle_requested = pyqtSignal()
    warmth_chosen = pyqtSignal(int)  # kelvin
    quit_requested = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Night Light")
        self.hide_on_close = lambda: False

        page = QVBoxLayout(self)
        page.setContentsMargins(18, 16, 18, 14)
        page.setSpacing(12)

        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(0)
        titles.addWidget(label("NIGHT LIGHT", ACCENT, 21, True))
        self.state = label("", DIM)
        titles.addWidget(self.state)
        head.addLayout(titles)
        head.addStretch()
        self.switch = Switch()
        self.switch.clicked.connect(self.toggle_requested)
        head.addWidget(self.switch)
        page.addLayout(head)

        self.orb = Orb()
        page.addWidget(self.orb)

        card = QFrame()
        card.setObjectName("card")
        box = QVBoxLayout(card)
        box.setContentsMargins(16, 14, 16, 14)
        box.setSpacing(10)
        top = QHBoxLayout()
        top.addWidget(label("Warmth", TEXT, 15, True))
        top.addStretch()
        self.value = label("", ACCENT, 15, True)
        top.addWidget(self.value)
        box.addLayout(top)
        self.slider = JumpSlider(Qt.Horizontal)
        self.slider.setRange(0, 100)
        self.slider.setPageStep(10)
        self.slider.setFixedHeight(26)
        self.slider.setAccessibleName("Warmth")
        self.slider.valueChanged.connect(lambda percent: self.warmth_chosen.emit(settings.to_kelvin(percent)))
        box.addWidget(self.slider)
        ends = QHBoxLayout()
        ends.addWidget(label("Normal", DIM, 11))
        ends.addStretch()
        ends.addWidget(label("Warmest", DIM, 11))
        box.addLayout(ends)
        presets = QHBoxLayout()
        self.presets = {}
        for name, kelvin in PRESETS:
            button = QPushButton(name)
            button.setCheckable(True)
            button.clicked.connect(lambda _, k=kelvin: self.warmth_chosen.emit(k))
            presets.addWidget(button)
            self.presets[kelvin] = button
        box.addLayout(presets)
        page.addWidget(card)

        self.autostart = QCheckBox("Start with my computer")
        self.autostart.setChecked(settings.autostart_enabled())
        page.addWidget(self.autostart)

        foot = QHBoxLayout()
        self.hint = label("", DIM, 11)
        self.hint.setWordWrap(True)
        foot.addWidget(self.hint, 1)
        quit_button = QPushButton("Quit")
        quit_button.setToolTip("Restore normal colours and close Night Light")
        quit_button.clicked.connect(self.quit_requested)
        foot.addWidget(quit_button)
        page.addLayout(foot)
        self.setFixedWidth(360)

    def show_state(self, on, kelvin, problem=""):
        percent = settings.to_percent(kelvin)
        self.switch.setChecked(on)
        self.switch.update()
        self.state.setText("On: your screen is warmer" if on else "Off: normal colours")
        self.orb.show_state(on, kelvin)
        self.value.setText(f"{percent} %  ·  {kelvin} K")
        # Do not fight the user's hand, or move a slider that already means this value.
        if settings.to_kelvin(self.slider.value()) != kelvin:
            self.slider.blockSignals(True)
            self.slider.setValue(percent)
            self.slider.blockSignals(False)
        for preset, button in self.presets.items():
            button.setChecked(preset == kelvin)
        self.hint.setText(problem or "Closing this window keeps Night Light running in the panel.")
        self.hint.setStyleSheet(f"color:{'#ff4d6d' if problem else DIM}; font-size:11px; background:transparent;")

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.close()

    def closeEvent(self, event):
        event.ignore()
        if self.hide_on_close():
            self.hide()
        else:
            self.showMinimized()  # no panel tray to hide in, so stay reachable


class App:
    def __init__(self, screen):
        self.screen = screen
        self.values = settings.load()
        self.problem = ""  # trouble changing the colours
        self.file_problem = ""  # trouble saving; must not be wiped by the colour check
        self.touched = False  # have we tinted the screen this run?
        self.window = Window()
        self.window.toggle_requested.connect(self.toggle)
        self.window.warmth_chosen.connect(self.choose)
        self.window.quit_requested.connect(self.quit)
        self.window.autostart.toggled.connect(self.set_autostart)
        self.window.hide_on_close = QSystemTrayIcon.isSystemTrayAvailable

        self.tray = QSystemTrayIcon()
        menu = self.menu = QMenu()
        self.toggle_action = menu.addAction("", self.toggle)
        menu.addAction("Open Night Light", self.show)
        menu.addSeparator()
        menu.addAction("Quit (restore colours)", self.quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self.tray_clicked)

        # Saving waits until a slider drag settles.
        self.saver = QTimer()
        self.saver.setSingleShot(True)
        self.saver.setInterval(400)
        self.saver.timeout.connect(self.save)
        # Screen sleep, resolution changes and other programs can reset the colours.
        self.keeper = QTimer()
        self.keeper.timeout.connect(self.keep)
        self.keeper.start(2000)

        if self.values["on"]:
            self.apply()
        else:
            self.refresh()  # off: leave the screen as it is (it may carry a colour profile)
        self.tray.show()

    def apply(self, only_if_changed=False):
        kelvin = self.values["kelvin"] if self.values["on"] else NEUTRAL
        self.touched = self.touched or self.values["on"]
        before = self.problem
        done, found = self.screen.apply(kelvin, only_if_changed)
        self.problem = "" if found and done == found else "Could not change the screen colours."
        if not (only_if_changed and self.problem == before):  # the two-second check is usually a no-op
            self.refresh()

    def keep(self):
        if self.values["on"]:  # when off, leave the screen alone
            self.apply(only_if_changed=True)

    def refresh(self):
        on, kelvin = self.values["on"], self.values["kelvin"]
        self.window.show_state(on, kelvin, self.problem or self.file_problem)
        icon = moon_icon(on)
        self.tray.setIcon(icon)
        self.tray.setToolTip(f"Night Light: {'on, ' + str(settings.to_percent(kelvin)) + ' %' if on else 'off'}")
        self.toggle_action.setText("Turn off" if on else "Turn on")

    def toggle(self):
        self.values["on"] = not self.values["on"]
        self.apply()
        self.save()

    def choose(self, kelvin):
        self.values.update(on=True, kelvin=kelvin)  # picking a warmth shows it straight away
        self.apply()
        self.saver.start()

    def save(self):
        self.saver.stop()
        try:
            settings.save(self.values)
            self.file_problem = ""
        except OSError as e:
            self.file_problem = f"Could not save your settings: {e.strerror}"
        self.refresh()

    def set_autostart(self, enabled):
        try:
            settings.set_autostart(enabled)
        except OSError as e:
            self.file_problem = f"Could not change autostart: {e.strerror}"
            self.refresh()
            box = self.window.autostart
            box.blockSignals(True)
            box.setChecked(settings.autostart_enabled())
            box.blockSignals(False)

    def tray_clicked(self, reason):
        if reason == QSystemTrayIcon.MiddleClick:
            self.toggle()
        elif reason == QSystemTrayIcon.Trigger:
            if self.window.isVisible() and not self.window.isMinimized():
                self.window.hide()
            else:
                self.show()

    def show(self):
        self.window.showNormal()
        self.window.raise_()
        self.window.activateWindow()

    def command(self, word):
        if word == "show":
            self.show()
        elif word == "toggle":
            self.toggle()
        elif word == "quit":
            self.quit()

    def quit(self):
        """Put the colours back. The on/off choice is kept for next time."""
        self.keeper.stop()
        self.save()
        if self.touched:
            self.screen.apply(NEUTRAL)
        self.tray.hide()
        QApplication.quit()


def send(word):
    """Hand a command to the copy already running. False if there is none."""
    socket = QLocalSocket()
    socket.connectToServer(SERVER)
    if not socket.waitForConnected(500):
        return False
    socket.write(word.encode() + b"\n")
    socket.waitForBytesWritten(500)
    socket.disconnectFromServer()
    return True


def main(argv):
    # Arguments we do not know (such as the session manager's -session) must not open the window.
    word = {None: "show", "--hidden": "", "--toggle": "toggle", "--quit": "quit"}.get(
        argv[1] if len(argv) > 1 else None, "")
    app = QApplication(argv[:1])
    app.setApplicationName("night-light")
    app.setDesktopFileName("night-light")
    app.setQuitOnLastWindowClosed(False)
    # Closing the window only hides it; without this, that refusal would hold up logging out.
    app.setFallbackSessionManagementEnabled(False)
    app.saveStateRequest.connect(lambda manager: manager.setRestartHint(QSessionManager.RestartNever))

    # Only the copy holding the lock may run; any other passes its command on and leaves.
    runtime = QStandardPaths.writableLocation(QStandardPaths.RuntimeLocation)
    lock = QLockFile(os.path.join(runtime, SERVER + ".lock"))
    lock.setStaleLockTime(0)  # a lock is stale only when its process is gone
    if not lock.tryLock(0):
        for _ in range(30):  # the other copy may still be starting
            if send(word):
                return 0
            time.sleep(0.1)
        print("Night Light is already running but not responding.", file=sys.stderr)
        return 1
    if word == "quit":
        try:
            Screen().apply(NEUTRAL)  # nothing is running: clear a tint a crashed copy left
        except ScreenError as e:
            print(e, file=sys.stderr)
            return 1
        return 0

    # PyQt ends the program on an unhandled error, which would leave the screen tinted.
    sys.excepthook = traceback.print_exception
    app.setStyleSheet(STYLE)
    app.setWindowIcon(QIcon(os.path.join(HERE, "night-light.svg")))
    app.setFont(QFont(app.font().family()))
    try:
        screen = Screen()
    except ScreenError as e:
        print(e, file=sys.stderr)
        return 1

    server = QLocalServer()
    server.setSocketOptions(QLocalServer.UserAccessOption)
    QLocalServer.removeServer(SERVER)  # left behind if a previous copy crashed
    if not server.listen(SERVER):
        print(f"Night Light: other commands cannot reach this copy: {server.errorString()}", file=sys.stderr)
    night = App(screen)

    def receive():
        socket = server.nextPendingConnection()

        def read():
            while socket.canReadLine():
                night.command(bytes(socket.readLine()).decode(errors="ignore").strip())

        socket.readyRead.connect(read)
        socket.disconnected.connect(socket.deleteLater)
        read()  # in case it all arrived before we were listening

    server.newConnection.connect(receive)
    # Restore the colours when logged out or killed politely. Qt does not wake up for a signal by
    # itself, so Python writes to this pipe and the notifier brings us back at once.
    wake_read, wake_write = os.pipe()
    os.set_blocking(wake_write, False)
    signal.set_wakeup_fd(wake_write)
    notifier = QSocketNotifier(wake_read, QSocketNotifier.Read)
    notifier.activated.connect(lambda _: os.read(wake_read, 64))
    for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(number, lambda *_: night.quit())
    if word == "toggle":
        night.toggle()
    if word:
        night.show()
    code = app.exec_()
    server.close()
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv))
