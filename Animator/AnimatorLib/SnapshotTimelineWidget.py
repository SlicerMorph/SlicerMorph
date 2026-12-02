"""
Custom QWidget for editing a SceneSnapshotAction's keyframes.

Layout:

  [thumbnail strip — QListWidget in IconMode, horizontal scroll]
  [Time-scrub slider]               (live preview while dragging)
  [Selection details: time, label, segment mode]
  [Capture | Replace selected | Delete selected]
"""
import copy
import logging
import uuid

import qt
import ctk
import slicer

from AnimatorLib.SceneSnapshot import (
    capture_current_scene,
    capture_thumbnail,
    sorted_keyframes,
    apply_camera_state,
    evaluate_at,
    ensure_animated_roi,
)
from AnimatorLib.VolumePropertyKeyframes import snapshot_volume_property


# Module-level keyframe clipboard. Stores a deep copy of the keyframe
# data plus a freshly cloned volume-property node (the clone is owned
# by the clipboard so it survives even if the source keyframe is
# deleted). Cross-action and cross-editor: copy from one snapshot
# action's editor, paste into another.
_KEYFRAME_CLIPBOARD = None


def _release_clipboard_vp():
    """Remove the clipboard-owned VP node, if any."""
    global _KEYFRAME_CLIPBOARD
    if _KEYFRAME_CLIPBOARD is None:
        return
    vp_id = _KEYFRAME_CLIPBOARD.get('volumePropertyID')
    if vp_id:
        node = slicer.mrmlScene.GetNodeByID(vp_id)
        if node is not None:
            try:
                slicer.mrmlScene.RemoveNode(node)
            except Exception:
                pass


class _DraggableTimelineTrack(qt.QWidget):
    """Horizontal time track showing one mini-thumbnail marker per keyframe.

    Drag a marker left/right to change its time. Click a marker to select it.
    Hovering a marker emits onHover(kf_id) so the parent can cross-highlight
    the matching tile in the thumbnail strip.
    """

    THUMB_W = 56
    THUMB_H = 42
    PAD_LEFT = 36
    PAD_RIGHT = 36
    THUMB_TOP = 6           # y of thumbnail top
    TRACK_Y = 56            # y of horizontal track line (below thumbnail)
    LABEL_Y = 78            # y of tick text (below track)

    def __init__(self, onTimeChanged, onSelect, onDragLive, onHover,
                 onContextMenu=lambda kf_id, global_pos: None, parent=None):
        super().__init__(parent)
        self._keyframes = []
        self._selectedId = None
        self._hoveredId = None       # internal hover (mouse over a marker)
        self._externalHoverId = None # set by parent when tile is hovered
        self._draggingIndex = -1
        self._onTimeChanged = onTimeChanged
        self._onSelect = onSelect
        self._onDragLive = onDragLive
        self._onHover = onHover
        self._onContextMenu = onContextMenu
        self._tMin = 0.0
        self._tMax = 1.0
        self.setMinimumHeight(self.LABEL_Y + 14)
        self.setMouseTracking(True)
        self.setToolTip(
            "Drag a thumbnail left/right to change its time. "
            "Click to select. Right-click for copy / paste / delete.")

    def keyframeIdAt(self, pos):
        """Public hit-test: return the id of the keyframe under ``pos``
        (a QPoint in widget coordinates) or None."""
        idx = self._markerAt(pos)
        return self._keyframes[idx]['id'] if idx >= 0 else None

    def setKeyframes(self, keyframes, selectedId=None, minSpan=None):
        self._keyframes = list(keyframes)
        self._selectedId = selectedId
        if self._keyframes:
            self._tMin = min(0.0, min(k['time'] for k in self._keyframes))
            self._tMax = max(self._tMin + 1.0, max(k['time'] for k in self._keyframes))
        else:
            self._tMin, self._tMax = 0.0, 1.0
        # Honor the master timeline span so the track always covers the
        # full animation duration, not just where existing keyframes sit.
        if minSpan is not None and minSpan > 0:
            self._tMax = max(self._tMax, self._tMin + float(minSpan))
        # Add a small visual margin past the end.
        self._tMax = self._tMin + (self._tMax - self._tMin) * 1.05
        self.update()

    def setExternallyHovered(self, kf_id):
        """Called by parent when the user hovers a tile in the strip."""
        if self._externalHoverId != kf_id:
            self._externalHoverId = kf_id
            self.update()

    # ----- coordinate mapping -----

    def _trackRect(self):
        w = self.width
        return self.PAD_LEFT, self.TRACK_Y, max(10, w - self.PAD_LEFT - self.PAD_RIGHT), 4

    def _timeToX(self, t):
        x0, _, w, _ = self._trackRect()
        if self._tMax <= self._tMin:
            return x0
        return x0 + (t - self._tMin) / (self._tMax - self._tMin) * w

    def _xToTime(self, x):
        x0, _, w, _ = self._trackRect()
        if w <= 0:
            return self._tMin
        frac = max(0.0, min(1.0, (x - x0) / float(w)))
        return self._tMin + frac * (self._tMax - self._tMin)

    def _thumbRect(self, t):
        cx = self._timeToX(t)
        return qt.QRect(int(cx - self.THUMB_W / 2), self.THUMB_TOP, self.THUMB_W, self.THUMB_H)

    def _markerAt(self, pos):
        # Hit-test against thumbnail rect (allows clicking the image too).
        for i, kf in enumerate(self._keyframes):
            r = self._thumbRect(kf['time'])
            r.adjust(-2, -2, 2, 2)
            if r.contains(pos):
                return i
        return -1

    # ----- painting -----

    def paintEvent(self, _event):
        p = qt.QPainter(self)
        p.setRenderHint(qt.QPainter.Antialiasing, True)
        x0, y0, w, h = self._trackRect()

        # Track line
        p.setPen(qt.QPen(qt.QColor(120, 120, 120), 2))
        p.drawLine(x0, y0 + h // 2, x0 + w, y0 + h // 2)

        # Tick marks
        span = self._tMax - self._tMin
        step = 1.0
        if span > 30:
            step = 5.0
        elif span > 10:
            step = 2.0
        elif span < 2:
            step = 0.5
        p.setPen(qt.QPen(qt.QColor(140, 140, 140), 1))
        t = 0.0
        while t <= self._tMax + 1e-6:
            if t >= self._tMin - 1e-6:
                tx = self._timeToX(t)
                p.drawLine(int(tx), y0 + h // 2 - 4, int(tx), y0 + h // 2 + 4)
                p.drawText(int(tx) - 12, self.LABEL_Y, f"{t:g}s")
            t += step

        # Mini thumbnails + markers
        for kf in self._keyframes:
            cx = self._timeToX(kf['time'])
            r = self._thumbRect(kf['time'])
            selected = (kf['id'] == self._selectedId)
            hovered = (kf['id'] == self._hoveredId or kf['id'] == self._externalHoverId)

            # Border color
            if selected:
                border_col = qt.QColor(80, 160, 255)
                border_w = 3
            elif hovered:
                border_col = qt.QColor(220, 170, 60)
                border_w = 3
            else:
                border_col = qt.QColor(60, 60, 60)
                border_w = 1

            # Thumbnail (or fallback)
            path = kf.get('thumbnailPath')
            if path:
                pix = qt.QPixmap(path)
                if not pix.isNull():
                    pix = pix.scaled(self.THUMB_W, self.THUMB_H,
                                     qt.Qt.KeepAspectRatio,
                                     qt.Qt.SmoothTransformation)
                    # Center inside r
                    px = r.x() + (self.THUMB_W - pix.width()) // 2
                    py = r.y() + (self.THUMB_H - pix.height()) // 2
                    p.drawPixmap(px, py, pix)
                else:
                    p.fillRect(r, qt.QColor(80, 80, 80))
            else:
                p.fillRect(r, qt.QColor(80, 80, 80))

            # Border
            p.setPen(qt.QPen(border_col, border_w))
            p.setBrush(qt.QBrush(qt.Qt.NoBrush))
            p.drawRect(r)

            # Stem from thumbnail to track tick
            p.setPen(qt.QPen(border_col, 2))
            p.drawLine(int(cx), r.y() + r.height(), int(cx), y0 + h // 2)

    # ----- interaction -----

    def _hoverIdAt(self, pos):
        idx = self._markerAt(pos)
        return self._keyframes[idx]['id'] if idx >= 0 else None

    def mousePressEvent(self, event):
        if event.button() == qt.Qt.RightButton:
            kf_id = self.keyframeIdAt(event.pos())
            self._onContextMenu(kf_id, event.globalPos())
            return
        if event.button() != qt.Qt.LeftButton:
            return
        idx = self._markerAt(event.pos())
        if idx >= 0:
            self._draggingIndex = idx
            kf = self._keyframes[idx]
            self._selectedId = kf['id']
            self._onSelect(kf['id'])
            self.update()

    def mouseMoveEvent(self, event):
        # hover tracking
        new_hover = self._hoverIdAt(event.pos())
        if new_hover != self._hoveredId:
            self._hoveredId = new_hover
            self._onHover(new_hover)
            # Dynamic tooltip showing label / time / segment + camera mode
            if new_hover is None:
                self.setToolTip(
                    "Drag a thumbnail left/right to change its time. "
                    "Click to select. Right-click for copy / paste / delete.")
            else:
                kf = next(
                    (k for k in self._keyframes if k['id'] == new_hover), None)
                if kf is not None:
                    seg = kf.get('segmentMode', 'interpolate')
                    rot = kf.get('rotationMode', 'orbit')
                    self.setToolTip(
                        f"<b>{kf.get('label', 'Snapshot')}</b><br>"
                        f"Time: {kf.get('time', 0.0):.2f} s<br>"
                        f"After this: {seg}<br>"
                        f"Camera path: {rot}")
            self.update()
        if self._draggingIndex < 0:
            return
        kf = self._keyframes[self._draggingIndex]
        new_t = max(0.0, self._xToTime(event.pos().x()))
        kf['time'] = new_t
        self._onDragLive(new_t)
        self.update()

    def leaveEvent(self, _event):
        if self._hoveredId is not None:
            self._hoveredId = None
            self._onHover(None)
            self.update()

    def mouseReleaseEvent(self, event):
        if self._draggingIndex < 0:
            return
        kf = self._keyframes[self._draggingIndex]
        self._draggingIndex = -1
        self._onTimeChanged(kf['id'], kf['time'])


class SnapshotTimelineWidget(qt.QWidget):
    """Editor for one SceneSnapshotAction.

    Args:
      action: the action dict (mutated in place; caller persists via setAction)
      threeDView: the 3D view to capture snapshots from, or a callable that
        returns it (asked at each capture, so it can follow the viewer
        chosen in the Animator)
      onChanged: callback invoked after every mutating edit; it receives no args
      onCameraChanged: callback invoked with the new camera node ID when a
        capture switches the action to the captured view's camera
    """

    def __init__(self, action, threeDView, onChanged=lambda: None,
                 masterDuration=None, onMasterDurationChanged=None,
                 onCameraChanged=None, parent=None):
        super().__init__(parent)
        self._action = action
        self._threeDView = threeDView
        self._onCameraChanged = onCameraChanged
        self._onChanged = onChanged
        self._masterDuration = float(masterDuration) if masterDuration else None
        self._onMasterDurationChanged = onMasterDurationChanged
        # Currently-selected keyframe id (lives on the track widget too,
        # but kept here so callbacks/details can find it without
        # poking into the track's internals).
        self._selectedKfId = None
        self._buildUI()
        self._refreshTimeline()

    # ----- UI construction -----------------------------------------------

    def _buildUI(self):
        outerLayout = qt.QVBoxLayout(self)

        # Timeline span (master animation duration) — shown only when the
        # owner provided a value. Editing it propagates back to the
        # animation script when a callback is wired.
        if self._masterDuration is not None:
            spanRow = qt.QHBoxLayout()
            spanRow.addWidget(qt.QLabel("Timeline span:"))
            self.spanSpin = ctk.ctkDoubleSpinBox()
            self.spanSpin.suffix = " s"
            self.spanSpin.minimum = 0.5
            self.spanSpin.maximum = 9999.0
            self.spanSpin.singleStep = 1.0
            self.spanSpin.decimals = 2
            self.spanSpin.value = self._masterDuration
            tip = ("Total length of the master animation timeline. The "
                   "snapshot track and scrub slider span this range.")
            if self._onMasterDurationChanged is None:
                tip += (" (Read-only here — change the duration where "
                        "the animation was created.)")
                self.spanSpin.enabled = False
            else:
                self.spanSpin.connect(
                    'editingFinished()', self._onSpanChanged)
            self.spanSpin.setToolTip(tip)
            spanRow.addWidget(self.spanSpin, 1)
            outerLayout.addLayout(spanRow)
        else:
            self.spanSpin = None

        # Draggable timeline track (the only keyframe view)
        self.timelineTrack = _DraggableTimelineTrack(
            onTimeChanged=self._onMarkerReleased,
            onSelect=self._onMarkerSelected,
            onDragLive=self._onMarkerDragLive,
            onHover=lambda _kf_id: None,
            onContextMenu=self._onTrackContextMenu,
        )
        outerLayout.addWidget(self.timelineTrack)

        # Live preview (scrubber)
        scrubRow = qt.QHBoxLayout()
        scrubRow.addWidget(qt.QLabel("Time:"))
        self.scrubSlider = ctk.ctkSliderWidget()
        self.scrubSlider.singleStep = 0.01
        self.scrubSlider.decimals = 2
        self.scrubSlider.minimum = 0.0
        self.scrubSlider.maximum = 1.0
        self.scrubSlider.value = 0.0
        self.scrubSlider.setToolTip(
            "Drag to preview the animation in the 3D view at any moment.")
        self.scrubSlider.connect('valueChanged(double)', self._onScrub)
        scrubRow.addWidget(self.scrubSlider, 1)
        outerLayout.addLayout(scrubRow)

        # Selection details
        detailGroup = qt.QGroupBox("Selected keyframe")
        detailForm = qt.QFormLayout(detailGroup)

        self.labelEdit = qt.QLineEdit()
        self.labelEdit.connect('editingFinished()', self._onLabelChanged)
        detailForm.addRow("Label", self.labelEdit)

        self.timeSpin = ctk.ctkDoubleSpinBox()
        self.timeSpin.suffix = " s"
        self.timeSpin.minimum = 0.0
        self.timeSpin.maximum = 9999.0
        self.timeSpin.singleStep = 0.1
        self.timeSpin.decimals = 2
        self.timeSpin.connect('editingFinished()', self._onTimeChanged)
        detailForm.addRow("Time", self.timeSpin)

        self.segmentModeCombo = qt.QComboBox()
        self.segmentModeCombo.addItem("Interpolate to next", "interpolate")
        self.segmentModeCombo.addItem("Hold until next", "hold")
        self.segmentModeCombo.addItem("Explode models to next", "explode")
        self.segmentModeCombo.addItem("Implode models to next", "implode")
        self.segmentModeCombo.setToolTip(
            "Behavior of the segment that STARTS at this keyframe.\n"
            "  Interpolate \u2014 tween camera/VP/ROI/opacity to the next kf.\n"
            "  Hold \u2014 freeze this state until the next kf is reached.\n"
            "  Explode models \u2014 same as Interpolate, plus models in the "
            "selected folder explode outward over the segment (fully "
            "exploded at the next kf).\n"
            "  Implode models \u2014 inverse: start exploded, end at rest.")
        self.segmentModeCombo.connect(
            'currentIndexChanged(int)', self._onSegmentModeChanged)
        detailForm.addRow("After this", self.segmentModeCombo)

        # Folder + magnitude widgets, only shown when segmentMode is
        # 'explode' or 'implode'. Tucked into their own form rows so we
        # can hide them in lockstep.
        self.explodeFolderSelector = slicer.qMRMLSubjectHierarchyComboBox()
        self.explodeFolderSelector.setMRMLScene(slicer.mrmlScene)
        try:
            self.explodeFolderSelector.setLevelFilter(["Folder"])
        except Exception:
            pass
        self.explodeFolderSelector.setToolTip(
            "Subject Hierarchy folder containing the model nodes that "
            "should explode (or implode) over this segment.")
        self.explodeFolderSelector.connect(
            'currentItemChanged(vtkIdType)', self._onExplodeFolderChanged)
        self.explodeFolderLabel = qt.QLabel("Models folder")
        detailForm.addRow(self.explodeFolderLabel, self.explodeFolderSelector)

        self.explodeMagnitudeSpin = ctk.ctkDoubleSpinBox()
        self.explodeMagnitudeSpin.suffix = "x"
        self.explodeMagnitudeSpin.decimals = 1
        self.explodeMagnitudeSpin.singleStep = 0.5
        self.explodeMagnitudeSpin.minimum = 0.1
        self.explodeMagnitudeSpin.maximum = 50.0
        self.explodeMagnitudeSpin.value = 2.0
        self.explodeMagnitudeSpin.setToolTip(
            "How far each model travels outward from the folder's "
            "center at full explosion, as a multiple of its distance "
            "from that center (1.0 = doubles its distance, 2.0 = "
            "triples it).")
        self.explodeMagnitudeSpin.connect(
            'valueChanged(double)', self._onExplodeMagnitudeChanged)
        self.explodeMagnitudeLabel = qt.QLabel("Explode magnitude")
        detailForm.addRow(self.explodeMagnitudeLabel,
                          self.explodeMagnitudeSpin)

        self.rotationModeCombo = qt.QComboBox()
        self.rotationModeCombo.addItem(
            "Orbit (slerp around focal)", "orbit")
        self.rotationModeCombo.addItem(
            "Linear (chord lerp)", "linear")
        self.rotationModeCombo.setToolTip(
            "How the camera moves between this keyframe and the next.\n"
            "'Orbit' slerps the camera position around the focal point "
            "on a sphere (constant angular speed, no apparent zoom-in "
            "at the segment midpoint). Best for turntable / orbit shots.\n"
            "'Linear' uses a straight-line lerp in 3D space \u2014 cheaper "
            "and smoother for fly-throughs that are NOT on a common "
            "sphere around a fixed focal point, but produces a midpoint "
            "dolly toward the focal point on shared-focal segments.")
        self.rotationModeCombo.connect(
            'currentIndexChanged(int)', self._onRotationModeChanged)
        detailForm.addRow("Camera path", self.rotationModeCombo)

        outerLayout.addWidget(detailGroup)

        # Action buttons
        buttonRow = qt.QHBoxLayout()
        self.captureButton = qt.QPushButton("Capture current state \u2192 new keyframe")
        self.captureButton.setToolTip(
            "Set up the 3D view exactly how you want this moment to look "
            "(camera angle, volume rendering colors, etc.) then click here. "
            "The new keyframe is appended at the current end-time + 1 second.")
        self.captureButton.connect('clicked()', self._onCapture)
        buttonRow.addWidget(self.captureButton)

        self.replaceButton = qt.QPushButton("Replace selected from current state")
        self.replaceButton.connect('clicked()', self._onReplace)
        buttonRow.addWidget(self.replaceButton)

        self.deleteButton = qt.QPushButton("Delete selected")
        self.deleteButton.connect('clicked()', self._onDelete)
        buttonRow.addWidget(self.deleteButton)

        outerLayout.addLayout(buttonRow)

    # ----- helpers --------------------------------------------------------

    def _keyframes(self):
        return self._action.setdefault('keyframes', [])

    def _normalizeAndSyncBounds(self):
        """Sort keyframes by time and set action.startTime / endTime to span them."""
        kfs = sorted_keyframes(self._keyframes())
        self._action['keyframes'] = kfs
        if kfs:
            self._action['startTime'] = kfs[0]['time']
            self._action['endTime'] = kfs[-1]['time']

    def _refreshTimeline(self, selectId=None):
        self._normalizeAndSyncBounds()
        kfs = self._keyframes()

        # Update scrubber bounds. The scrubber always covers the master
        # timeline (when known), so the user can preview/scrub the full
        # animation even if keyframes only occupy part of it.
        first_t = kfs[0]['time'] if kfs else 0.0
        last_t = kfs[-1]['time'] if kfs else 0.0
        scrub_min = min(0.0, first_t)
        scrub_max = last_t
        if self._masterDuration is not None:
            scrub_max = max(scrub_max, scrub_min + self._masterDuration)
        if scrub_max <= scrub_min:
            scrub_max = scrub_min + 1.0
        self.scrubSlider.minimum = scrub_min
        self.scrubSlider.maximum = scrub_max
        self.scrubSlider.singleStep = max(
            0.01, (scrub_max - scrub_min) / 200.0)
        self.scrubSlider.enabled = len(kfs) >= 2

        # Restore selection: prefer explicit, fall back to current
        # selection if it still resolves, else first keyframe.
        if selectId is not None and any(k['id'] == selectId for k in kfs):
            self._selectedKfId = selectId
        elif self._selectedKfId is not None and any(
                k['id'] == self._selectedKfId for k in kfs):
            pass  # keep
        elif kfs:
            self._selectedKfId = kfs[0]['id']
        else:
            self._selectedKfId = None

        self._loadSelectionIntoDetails()
        self.timelineTrack.setKeyframes(
            kfs, selectedId=self._selectedKfId, minSpan=self._masterDuration)
        self._onChanged()
        # _onChanged ultimately persists via setAction, which can
        # trigger the AnimatorWidget's sequence-browser observer to call
        # act(animationNode, currentScriptTime) on every action. For
        # SceneSnapshotAction that re-applies the keyframe at the
        # current sequence index (typically t=0), snapping the live
        # camera back to the FIRST keyframe right after the user just
        # captured a different state. Re-apply the selected keyframe
        # here so the live view stays on what the user is looking at.
        self._jumpToSelected()

    def _selectedKeyframe(self):
        if self._selectedKfId is None:
            return None
        for kf in self._keyframes():
            if kf['id'] == self._selectedKfId:
                return kf
        return None

    def _loadSelectionIntoDetails(self):
        kf = self._selectedKeyframe()
        enabled = kf is not None
        self.labelEdit.enabled = enabled
        self.timeSpin.enabled = enabled
        self.segmentModeCombo.enabled = enabled
        self.rotationModeCombo.enabled = enabled
        self.replaceButton.enabled = enabled
        self.deleteButton.enabled = enabled
        if not kf:
            self.labelEdit.text = ""
            self.timeSpin.value = 0.0
            self._setExplodeRowsVisible(False)
            return
        self.labelEdit.blockSignals(True)
        self.timeSpin.blockSignals(True)
        self.segmentModeCombo.blockSignals(True)
        self.rotationModeCombo.blockSignals(True)
        self.explodeFolderSelector.blockSignals(True)
        self.explodeMagnitudeSpin.blockSignals(True)
        self.labelEdit.text = kf.get('label', '')
        self.timeSpin.value = kf.get('time', 0.0)
        mode = kf.get('segmentMode', 'interpolate')
        idx = self.segmentModeCombo.findData(mode)
        self.segmentModeCombo.currentIndex = idx if idx >= 0 else 0
        rot = kf.get('rotationMode', 'orbit')
        ridx = self.rotationModeCombo.findData(rot)
        self.rotationModeCombo.currentIndex = ridx if ridx >= 0 else 0
        fid = kf.get('explodeFolderID')
        self.explodeFolderSelector.setCurrentItem(int(fid) if fid else 0)
        self.explodeMagnitudeSpin.value = float(
            kf.get('explodeMagnitude', 2.0))
        self._setExplodeRowsVisible(mode in ('explode', 'implode'))
        self.labelEdit.blockSignals(False)
        self.timeSpin.blockSignals(False)
        self.segmentModeCombo.blockSignals(False)
        self.rotationModeCombo.blockSignals(False)
        self.explodeFolderSelector.blockSignals(False)
        self.explodeMagnitudeSpin.blockSignals(False)

    def _setExplodeRowsVisible(self, visible):
        for w in (self.explodeFolderLabel, self.explodeFolderSelector,
                  self.explodeMagnitudeLabel, self.explodeMagnitudeSpin):
            w.visible = visible

    # ----- callbacks ------------------------------------------------------

    def _jumpToSelected(self):
        """Move the 3D view to whatever the currently-selected keyframe
        looks like, by driving the scrub slider to its time."""
        kf = self._selectedKeyframe()
        if kf is None:
            return
        t = float(kf.get('time', 0.0))
        # Clamp to slider range so the signal actually fires.
        t = max(self.scrubSlider.minimum, min(self.scrubSlider.maximum, t))
        if abs(self.scrubSlider.value - t) < 1e-6:
            # Value unchanged -> valueChanged won't fire; apply directly.
            self._onScrub(t)
        else:
            # Setting the value triggers _onScrub via valueChanged.
            self.scrubSlider.value = t

    def _onLabelChanged(self):
        kf = self._selectedKeyframe()
        if kf is None:
            return
        kf['label'] = self.labelEdit.text
        self._refreshTimeline(selectId=kf['id'])

    def _onTimeChanged(self):
        kf = self._selectedKeyframe()
        if kf is None:
            return
        kf['time'] = float(self.timeSpin.value)
        self._refreshTimeline(selectId=kf['id'])

    # ----- draggable timeline callbacks -----

    def _onMarkerSelected(self, kf_id):
        self._selectedKfId = kf_id
        self._loadSelectionIntoDetails()
        self.timelineTrack.setKeyframes(
            self._keyframes(), selectedId=kf_id, minSpan=self._masterDuration)
        self._jumpToSelected()

    def _onMarkerDragLive(self, _new_t):
        # Live-update the time spinbox so user sees the value changing.
        kf = self._selectedKeyframe()
        if kf is not None:
            self.timeSpin.blockSignals(True)
            self.timeSpin.value = kf['time']
            self.timeSpin.blockSignals(False)

    def _onMarkerReleased(self, kf_id, _new_time):
        # Persist + re-sort + update everything.
        self._refreshTimeline(selectId=kf_id)

    def _onSegmentModeChanged(self, _idx):
        kf = self._selectedKeyframe()
        if kf is None:
            return
        mode = self.segmentModeCombo.itemData(
            self.segmentModeCombo.currentIndex)
        kf['segmentMode'] = mode
        self._setExplodeRowsVisible(mode in ('explode', 'implode'))
        self._onChanged()

    def _onExplodeFolderChanged(self, item_id):
        kf = self._selectedKeyframe()
        if kf is None:
            return
        kf['explodeFolderID'] = int(item_id) if item_id else None
        self._onChanged()

    def _onExplodeMagnitudeChanged(self, value):
        kf = self._selectedKeyframe()
        if kf is None:
            return
        kf['explodeMagnitude'] = float(value)
        self._onChanged()

    def _onRotationModeChanged(self, _idx):
        kf = self._selectedKeyframe()
        if kf is None:
            return
        kf['rotationMode'] = self.rotationModeCombo.itemData(
            self.rotationModeCombo.currentIndex)
        self._onChanged()

    def _onSpanChanged(self):
        """User edited the Timeline span spinbox. Push to the master
        animation duration via the supplied callback and refresh."""
        if self.spanSpin is None or self._onMasterDurationChanged is None:
            return
        new_duration = float(self.spanSpin.value)
        if new_duration <= 0:
            return
        self._masterDuration = new_duration
        try:
            self._onMasterDurationChanged(new_duration)
        except Exception:
            pass
        self._refreshTimeline()

    def setMasterDuration(self, duration):
        """Public hook so the parent can push duration changes in."""
        if duration is None or duration <= 0:
            return
        self._masterDuration = float(duration)
        if self.spanSpin is not None:
            self.spanSpin.blockSignals(True)
            self.spanSpin.value = self._masterDuration
            self.spanSpin.blockSignals(False)
        self._refreshTimeline()

    # ----- copy / paste ---------------------------------------------------

    def _onTrackContextMenu(self, kf_id, global_pos):
        menu = qt.QMenu(self.timelineTrack)
        copyAct = menu.addAction("Copy keyframe")
        pasteAct = menu.addAction("Paste keyframe")
        menu.addSeparator()
        deleteAct = menu.addAction("Delete keyframe")
        copyAct.enabled = kf_id is not None
        deleteAct.enabled = kf_id is not None
        pasteAct.enabled = _KEYFRAME_CLIPBOARD is not None
        chosen = menu.exec_(global_pos)
        if chosen is copyAct and kf_id is not None:
            self._copyKeyframe(kf_id)
        elif chosen is pasteAct:
            self._pasteKeyframe(after_kf_id=kf_id)
        elif chosen is deleteAct and kf_id is not None:
            # Select the right-clicked keyframe so _onDelete picks it.
            self._selectedKfId = kf_id
            self._onDelete()

    def _copyKeyframe(self, kf_id):
        global _KEYFRAME_CLIPBOARD
        src = next((k for k in self._keyframes() if k['id'] == kf_id), None)
        if src is None:
            return
        # Drop any previously held clipboard VP node before overwriting.
        _release_clipboard_vp()
        # Clone the source VP into a clipboard-owned node so the copy
        # survives even if the source keyframe (and its VP) get deleted.
        vp_clone_id = None
        src_vp_id = src.get('volumePropertyID')
        if src_vp_id:
            src_vp = slicer.mrmlScene.GetNodeByID(src_vp_id)
            if src_vp is not None:
                vp_clone_id = snapshot_volume_property(
                    src_vp, "AnimSnapClipboard").GetID()
        _KEYFRAME_CLIPBOARD = {
            'cameraState': copy.deepcopy(src.get('cameraState')),
            'volumePropertyID': vp_clone_id,
            'roiState': copy.deepcopy(src.get('roiState')),
            'displayState': copy.deepcopy(src.get('displayState')),
            'segmentMode': src.get('segmentMode', 'interpolate'),
            'rotationMode': src.get('rotationMode', 'orbit'),
            'explodeFolderID': src.get('explodeFolderID'),
            'explodeMagnitude': src.get('explodeMagnitude'),
            'label': src.get('label', 'Snapshot'),
            'thumbnailPath': src.get('thumbnailPath'),
        }

    def _pasteKeyframe(self, after_kf_id=None):
        if _KEYFRAME_CLIPBOARD is None:
            return
        ensure_animated_roi(self._action)
        kfs = self._keyframes()
        # Choose a time for the paste:
        #  - after a clicked keyframe: halfway to the next one (or after
        #    the last one with the usual heuristic);
        #  - on empty space: after the current last keyframe.
        new_time = self._chooseNewTime(after_kf_id)
        # Clone the clipboard VP into a fresh node so each paste owns
        # an independent VP (editing one won't affect the others).
        vp_id = None
        src_vp_id = _KEYFRAME_CLIPBOARD.get('volumePropertyID')
        if src_vp_id:
            src_vp = slicer.mrmlScene.GetNodeByID(src_vp_id)
            if src_vp is not None:
                short = (self._action.get('id', '').split('-')[0] or 'snap')
                name = f"AnimSnap_{short}_{int(round(new_time*1000))}ms_paste"
                vp_id = snapshot_volume_property(src_vp, name).GetID()
        new_kf = {
            'id': str(uuid.uuid4()),
            'time': float(new_time),
            'label': _KEYFRAME_CLIPBOARD.get('label', 'Snapshot') + ' (copy)',
            'cameraState': copy.deepcopy(_KEYFRAME_CLIPBOARD.get('cameraState')),
            'volumePropertyID': vp_id,
            'roiState': copy.deepcopy(_KEYFRAME_CLIPBOARD.get('roiState')),
            'displayState': copy.deepcopy(_KEYFRAME_CLIPBOARD.get('displayState')),
            'segmentMode': _KEYFRAME_CLIPBOARD.get('segmentMode', 'interpolate'),
            'rotationMode': _KEYFRAME_CLIPBOARD.get('rotationMode', 'orbit'),
            'explodeFolderID': _KEYFRAME_CLIPBOARD.get('explodeFolderID'),
            'explodeMagnitude': _KEYFRAME_CLIPBOARD.get('explodeMagnitude'),
            'thumbnailPath': _KEYFRAME_CLIPBOARD.get('thumbnailPath'),
        }
        kfs.append(new_kf)
        self._refreshTimeline(selectId=new_kf['id'])

    def _chooseNewTime(self, after_kf_id):
        kfs = self._keyframes()
        if not kfs:
            return 0.0
        sorted_kfs = sorted_keyframes(kfs)
        if after_kf_id is not None:
            idx = next(
                (i for i, k in enumerate(sorted_kfs) if k['id'] == after_kf_id),
                -1)
            if 0 <= idx < len(sorted_kfs) - 1:
                return (sorted_kfs[idx]['time']
                        + sorted_kfs[idx + 1]['time']) / 2.0
            if idx == len(sorted_kfs) - 1:
                t_after = sorted_kfs[idx]['time']
                if self._masterDuration and t_after < self._masterDuration:
                    return t_after + max(
                        0.5, (self._masterDuration - t_after) / 2.0)
                return t_after + 1.0
        last_t = sorted_kfs[-1]['time']
        if self._masterDuration and last_t < self._masterDuration:
            return last_t + max(0.5, (self._masterDuration - last_t) / 2.0)
        return last_t + 1.0

    def _prepareCaptureView(self):
        """Return the 3D view to capture from, and point the action at its
        camera.

        The camera state and the thumbnail must come from the same view,
        and playback must drive the camera of the view being recorded.
        If the action was bound to another view's camera (e.g. it was
        created before the user chose a different viewer), switch it.
        """
        view = self._threeDView
        if view is not None and not isinstance(view, qt.QWidget):
            view = view()
        cameraNode = view.cameraNode() if view is not None else None
        if cameraNode is not None:
            cameraID = cameraNode.GetID()
            if self._action.get('animatedCameraID') != cameraID:
                logging.info(
                    "Animator: snapshot timeline now drives camera %s "
                    "(was %s)", cameraID, self._action.get('animatedCameraID'))
                self._action['animatedCameraID'] = cameraID
                if self._onCameraChanged is not None:
                    self._onCameraChanged(cameraID)
        return view

    def _onCapture(self):
        # Make sure an animated cropping ROI exists *before* we snapshot,
        # so the very first keyframe records a real roiState. Without this,
        # if volume rendering wasn't enabled when the action was created,
        # animatedROIID stays None and every captured kf gets roiState=None
        # — then a later kf with a real ROI has nothing to interpolate from.
        ensure_animated_roi(self._action)
        view = self._prepareCaptureView()
        kfs = self._keyframes()
        if not kfs:
            new_time = 0.0
        else:
            last_t = max(kf['time'] for kf in kfs)
            if len(kfs) == 1 and self._masterDuration:
                # Second keyframe lands at the end of the master timeline
                # so the animation immediately spans the whole duration.
                new_time = max(last_t + 0.5, self._masterDuration)
            elif self._masterDuration and last_t < self._masterDuration:
                # Place new keyframe halfway between the last one and the
                # end of the master timeline.
                new_time = last_t + max(
                    0.5, (self._masterDuration - last_t) / 2.0)
            else:
                new_time = last_t + 1.0
        new_label = f"Snapshot {len(kfs) + 1}"
        new_kf = capture_current_scene(
            animated_camera_id=self._action.get('animatedCameraID'),
            animated_vp_id=self._action.get('animatedVolumePropertyID'),
            action_id=self._action.get('id', ''),
            time_seconds=new_time,
            label=new_label,
            animated_roi_id=self._action.get('animatedROIID'),
        )
        new_kf['thumbnailPath'] = capture_thumbnail(view, new_kf['id'])
        kfs.append(new_kf)
        self._refreshTimeline(selectId=new_kf['id'])

    def _onReplace(self):
        kf = self._selectedKeyframe()
        if kf is None:
            return
        # Same rationale as _onCapture: guarantee an ROI exists so the
        # replacement records a real roiState.
        ensure_animated_roi(self._action)
        view = self._prepareCaptureView()
        # Capture fresh state but keep same id and time/label/segmentMode.
        replacement = capture_current_scene(
            animated_camera_id=self._action.get('animatedCameraID'),
            animated_vp_id=self._action.get('animatedVolumePropertyID'),
            action_id=self._action.get('id', ''),
            time_seconds=kf['time'],
            label=kf['label'],
            animated_roi_id=self._action.get('animatedROIID'),
        )
        # Drop the old VP snapshot node if any
        old_vp_id = kf.get('volumePropertyID')
        if old_vp_id:
            old_vp = slicer.mrmlScene.GetNodeByID(old_vp_id)
            if old_vp is not None:
                slicer.mrmlScene.RemoveNode(old_vp)
        kf['cameraState'] = replacement['cameraState']
        kf['volumePropertyID'] = replacement['volumePropertyID']
        kf['roiState'] = replacement.get('roiState')
        kf['thumbnailPath'] = capture_thumbnail(view, kf['id'])
        self._refreshTimeline(selectId=kf['id'])

    def _onDelete(self):
        kf = self._selectedKeyframe()
        if kf is None:
            return
        # Clean up VP snapshot node and thumbnail
        old_vp_id = kf.get('volumePropertyID')
        if old_vp_id:
            old_vp = slicer.mrmlScene.GetNodeByID(old_vp_id)
            if old_vp is not None:
                slicer.mrmlScene.RemoveNode(old_vp)
        kfs = self._keyframes()
        kfs.remove(kf)
        self._refreshTimeline()

    # ----- live scrubbing -------------------------------------------------

    def _onScrub(self, t):
        cam_state = evaluate_at(self._action, float(t))
        cam_id = self._action.get('animatedCameraID')
        cam_node = slicer.mrmlScene.GetNodeByID(cam_id) if cam_id else None
        if cam_state is not None and cam_node is not None:
            apply_camera_state(cam_node, cam_state)

    def stopPlayback(self):
        """Kept as a no-op so the parent dialog's close-time hook (which
        calls stopPlayback if present) doesn't need to know that preview
        playback was removed."""
        return
