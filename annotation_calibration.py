"""Screen calibration for tablet annotation.

The toolbox draws targets on the Windows screen that spacedesk shows on the tablet. While the
receiver is in calibration mode it reports each tablet tap instead of executing it. A least-squares
affine map from tablet coordinates to screen coordinates absorbs letterboxing, status bars and
scaling. One extra target then measures the remaining error before the map is used.
"""
import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QWidget


# Spread over the screen but clear of the tablet tool dock in the top-right corner.
TARGETS = ((0.1, 0.1), (0.6, 0.12), (0.9, 0.9), (0.1, 0.9), (0.5, 0.5))
CHECK = (0.32, 0.64)
# A fit whose mean residual exceeds this share of the screen diagonal is treated as a mis-tap.
MAX_MEAN_ERROR = 0.02
TIMEOUT_MS = 120000


def solve_affine(pairs):
    """Least-squares (a, b, c, d, e, f) with x = a·u + b·v + c and y = d·u + e·v + f."""
    if len(pairs) < 3:
        raise ValueError('至少需要 3 个校准点')
    source = np.array([[u, v, 1.0] for (u, v), _ in pairs], dtype=float)
    target = np.array([point for _, point in pairs], dtype=float)
    solution, _, rank, _ = np.linalg.lstsq(source, target, rcond=None)
    a, d = solution[0]
    b, e = solution[1]
    c, f = solution[2]
    values = (float(a), float(b), float(c), float(d), float(e), float(f))
    if rank < 3 or not all(math.isfinite(value) and abs(value) <= 100 for value in values) or abs(a * e - b * d) < 1e-4:
        raise ValueError('校准点位过于集中，请逐个点击十字中心')
    return values


def apply_affine(mapping, u, v):
    a, b, c, d, e, f = mapping
    return a * u + b * v + c, d * u + e * v + f


def residuals(mapping, pairs, width, height):
    """Distance in screen pixels between each mapped tap and its target."""
    errors = []
    for (u, v), (tx, ty) in pairs:
        x, y = apply_affine(mapping, u, v)
        errors.append(math.hypot((x - tx) * width, (y - ty) * height))
    return errors


def format_mapping(mapping):
    return ' '.join(f'{value:.6f}' for value in mapping)


def parse_mapping(text):
    try:
        values = tuple(float(part) for part in text.split())
    except (AttributeError, ValueError):
        return None
    if len(values) != 6 or not all(math.isfinite(value) and abs(value) <= 100 for value in values):
        return None
    a, b, _, d, e, _ = values
    return values if abs(a * e - b * d) >= 1e-4 else None


class CalibrationWindow(QWidget):
    """Full-screen target window on the screen shown by spacedesk."""
    finished = Signal(object)  # dict(key, mapping, mean, check) or None when cancelled

    def __init__(self, screen, key, size):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle('平板画面校准')
        self.key = key
        self.size_px = size
        self.pairs = []
        self.mapping = None
        self.mean = None
        self.check = None
        self.result = None
        self.note = ''
        self.done = False
        self.reported = False
        self.setGeometry(screen.geometry())
        self.timeout = QTimer(self, singleShot=True, interval=TIMEOUT_MS)
        self.timeout.timeout.connect(self.close)
        self.timeout.start()

    # Progress --------------------------------------------------------------
    @property
    def stage(self):
        if self.done:
            return 'done'
        return 'check' if self.mapping is not None else 'collect'

    def target(self):
        if self.stage == 'collect':
            return TARGETS[len(self.pairs)]
        return CHECK if self.stage == 'check' else None

    def add_point(self, u, v, key):
        if self.done:
            return
        if key != self.key:
            self.pairs.clear()
            self.mapping = None
            self.key = key
            self.note = '平板画面尺寸已变化，校准已重新开始'
        elif self.stage == 'collect':
            self.pairs.append(((u, v), TARGETS[len(self.pairs)]))
            self.note = ''
            if len(self.pairs) == len(TARGETS):
                self.solve()
        else:
            x, y = apply_affine(self.mapping, u, v)
            width, height = self.size_px
            self.check = math.hypot((x - CHECK[0]) * width, (y - CHECK[1]) * height)
            limit = MAX_MEAN_ERROR * math.hypot(width, height)
            if self.check > max(limit, 12):
                self.note = f'验证点偏差 {self.check:.0f} px，请重新校准并逐个点准十字中心'
                self.pairs.clear()
                self.mapping = None
                self.check = None
            else:
                self.done = True
                self.result = {'key': self.key, 'mapping': self.mapping, 'mean': self.mean, 'check': self.check}
                QTimer.singleShot(1400, self.close)
        self.update()

    def solve(self):
        width, height = self.size_px
        try:
            mapping = solve_affine(self.pairs)
        except ValueError as exc:
            self.note = str(exc)
            self.pairs.clear()
            return
        errors = residuals(mapping, self.pairs, width, height)
        mean = sum(errors) / len(errors)
        if mean > MAX_MEAN_ERROR * math.hypot(width, height):
            self.note = f'平均偏差 {mean:.0f} px，可能点错了位置，请重新校准'
            self.pairs.clear()
            return
        self.mapping, self.mean = mapping, mean

    # Window ----------------------------------------------------------------
    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event):
        self.timeout.stop()
        if not self.reported:
            self.reported = True
            result, self.result = self.result, None
            self.finished.emit(result)
        super().closeEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor(17, 24, 33))
        width, height = self.width(), self.height()
        painter.setPen(QColor(236, 241, 246))
        title = QFont(self.font())
        title.setPixelSize(max(18, height // 32))
        title.setBold(True)
        painter.setFont(title)
        if self.stage == 'collect':
            text = f'画面校准 {len(self.pairs) + 1}/{len(TARGETS)}：在平板上点击十字中心'
        elif self.stage == 'check':
            text = f'验证：再点一次十字中心（平均偏差 {self.mean:.1f} px）'
        else:
            text = f'校准完成 · 平均偏差 {self.mean:.1f} px · 验证偏差 {self.check:.1f} px'
        painter.drawText(QRectF(0, height * 0.36, width, height * 0.08), Qt.AlignmentFlag.AlignCenter, text)
        body = QFont(self.font())
        body.setPixelSize(max(13, height // 56))
        painter.setFont(body)
        painter.setPen(QColor(255, 196, 120) if self.note else QColor(160, 175, 192))
        hint = self.note or '校准期间平板点按只记录位置，不会点击电脑。按 Esc 取消。'
        painter.drawText(QRectF(0, height * 0.44, width, height * 0.06), Qt.AlignmentFlag.AlignCenter, hint)
        painter.setPen(QPen(QColor(120, 200, 140), 2))
        for _, (tx, ty) in self.pairs:
            painter.drawEllipse(QPointF(tx * (width - 1), ty * (height - 1)), 5, 5)
        target = self.target()
        if target is not None:
            x, y = target[0] * (width - 1), target[1] * (height - 1)
            arm = max(18, min(width, height) // 30)
            painter.setPen(QPen(QColor(255, 255, 255), 3))
            painter.drawLine(QPointF(x - arm, y), QPointF(x + arm, y))
            painter.drawLine(QPointF(x, y - arm), QPointF(x, y + arm))
            painter.setPen(QPen(QColor(255, 140, 60), 2))
            painter.drawEllipse(QPointF(x, y), arm * 0.55, arm * 0.55)
        painter.end()
