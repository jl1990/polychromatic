# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only, bounded presentation of depth samples supplied by OpenRazer."""

from PyQt6.QtWidgets import QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout, QWidget


class DepthMonitor(QWidget):
    """Show up to six live channels and their observed range, never a key history."""

    def __init__(self, translate):
        super().__init__()
        self._ = translate
        panel = QVBoxLayout(self)
        panel.setContentsMargins(0, 0, 0, 0)
        self.bars = QHBoxLayout()
        panel.addLayout(self.bars)
        self.meters = {}
        self.ranges = {}
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setToolTip(self._('Fast pairs may be intentional. Dead zone counts samples inside the configured dead zone.'))
        self.last_stats = None
        self.reset = QPushButton(self._('Reset range'))
        self.reset.setToolTip(self._('Clear observed minima and maxima only. Keyboard settings stay unchanged.'))
        self.reset.clicked.connect(self.reset_range)
        footer = QHBoxLayout()
        footer.addWidget(self.summary, 1)
        footer.addWidget(self.reset)
        panel.addLayout(footer)
        self.set_active(False)

    def set_keys(self, keys):
        keys = keys[:6]
        if keys != list(self.meters):
            for bar in self.meters.values():
                self.bars.removeWidget(bar)
                bar.deleteLater()
            self.meters.clear()
            for key in keys:
                bar = QProgressBar()
                bar.setRange(0, 255)
                bar.setValue(0)
                self.meters[key] = bar
                self.bars.addWidget(bar)
        self.reset_range()

    def reset_range(self):
        self.ranges.clear()
        for key, bar in self.meters.items():
            bar.setFormat(key + '   %v')

    def set_active(self, active):
        self.reset.setEnabled(active)
        if active:
            self.last_stats = None
        else:
            for bar in self.meters.values():
                bar.setValue(0)
            if self.last_stats:
                self.summary.setText(self._('Last session') + '  ·  ' + self.last_stats)
            else:
                self.summary.setText(self._('Live depth (0–255) and observed range for the first six keys.'))

    def update_sample(self, depths, stats, latency, statistics):
        for key, bar in self.meters.items():
            depth = depths.get(key, 0)
            low, high = self.ranges.get(key, (depth, depth))
            low, high = self.ranges[key] = min(low, depth), max(high, depth)
            bar.setValue(depth)
            bar.setFormat(f'{key}   %v   [{low}–{high}]')
        details = []
        if statistics:
            details.append(self._('Presses {0}  ·  Pairs under 40 ms {1}').format(
                stats.get('presses', 0), stats.get('fast_pairs', 0)))
        details.append(self._('Peak {0}  ·  Dead zone {1} of {2} reports').format(
            *(stats.get(key, 0) for key in ('peak', 'noise', 'reports'))))
        if latency.get('samples'):
            details.append(self._('Processing {0:.1f} µs mean, {1:.1f} µs max').format(
                latency['mean_us'], latency['max_us']))
        self.last_stats = '  ·  '.join(details)
        self.summary.setText(self.last_stats)
