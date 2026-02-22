import sys
import os
import cv2
import numpy as np
import asyncio
import threading
import websockets
import json
from PyQt6.QtWidgets import (
    QApplication, QLabel, QMainWindow, QVBoxLayout, QHBoxLayout, QWidget, QPushButton, QCheckBox, QMessageBox, QSizePolicy, QFileDialog
)
from PyQt6.QtGui import QImage, QPixmap, QIcon, QPainter, QColor, QPen
from PyQt6.QtCore import Qt, QThread, pyqtSignal, QUrl, QRect
from PyQt6.QtMultimedia import QSoundEffect

# import QPoint
from PyQt6.QtCore import QPoint

class FrameCaptureThread(QThread):
    frameCaptured = pyqtSignal(np.ndarray)
    connectionStatus = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.websocket = None
        self.running = True

    async def connect_to_server(self):
        while self.running:
            try:
                self.websocket = await websockets.connect("ws://localhost:8765")
                self.connectionStatus.emit("Connected to server")
                await self.receive_frames()
            except Exception as e:
                self.connectionStatus.emit(f"Failed to connect: {e}")
                await asyncio.sleep(5)  # Wait before attempting to reconnect

    async def receive_frames(self):
        while self.running:
            try:
                frame_data = await self.websocket.recv()
                np_data = np.frombuffer(frame_data, dtype=np.uint8)
                frame = cv2.imdecode(np_data, cv2.IMREAD_COLOR)
                self.frameCaptured.emit(frame)
            except Exception as e:
                self.connectionStatus.emit(f"Failed to receive frame: {e}")
                break  # Exit the loop to reconnect

    def run(self):
        asyncio.run(self.connect_to_server())

    def stop(self):
        self.running = False
        if self.websocket:
            asyncio.run(self.websocket.close())

class VideoWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("RTSP Stream")
        self.setGeometry(100, 100, 1280, 720)

        icon_path = os.path.abspath("mousetrap_icon.ico")
        self.setWindowIcon(QIcon(icon_path))

        self.central_widget = QWidget(self)
        self.setCentralWidget(self.central_widget)
        self.layout = QVBoxLayout()
        self.central_widget.setLayout(self.layout)

        self.label = QLabel(self)
        self.label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.layout.addWidget(self.label)

        self.connection_status_label = QLabel("Server not connected")
        self.layout.addWidget(self.connection_status_label)

        self.options_layout = QHBoxLayout()
        self.layout.addLayout(self.options_layout)

        self.toggle_motion_detection_btn = QPushButton("Toggle Motion Detection")
        self.toggle_motion_detection_btn.setCheckable(True)
        self.toggle_motion_detection_btn.setChecked(True)
        self.toggle_motion_detection_btn.clicked.connect(self.toggle_motion_detection)
        self.options_layout.addWidget(self.toggle_motion_detection_btn)

        self.adjust_sensitivity_btn = QPushButton("Adjust Sensitivity")
        self.adjust_sensitivity_btn.clicked.connect(lambda: self.show_message_box("Adjust Sensitivity"))
        self.options_layout.addWidget(self.adjust_sensitivity_btn)

        self.start_stop_recording_btn = QPushButton("Start/Stop Recording")
        self.start_stop_recording_btn.clicked.connect(self.start_stop_recording)
        self.options_layout.addWidget(self.start_stop_recording_btn)

        self.change_directory_btn = QPushButton("Change Recording Directory")
        self.change_directory_btn.clicked.connect(self.change_recording_directory)
        self.options_layout.addWidget(self.change_directory_btn)

        self.select_motion_area_btn = QPushButton("Select Motion Detection Area")
        self.select_motion_area_btn.setCheckable(True)
        self.select_motion_area_btn.clicked.connect(self.toggle_motion_area_selection)
        self.options_layout.addWidget(self.select_motion_area_btn)

        for button in [self.toggle_motion_detection_btn, self.adjust_sensitivity_btn, self.start_stop_recording_btn, self.change_directory_btn, self.select_motion_area_btn]:
            button.setFixedHeight(40)
            button.setStyleSheet("QPushButton:checked { background-color: #00FF00; }")

        self.frame = None
        self.lock = threading.Lock()
        self.recording_directory = os.path.abspath("recordings")
        self.motion_detection_enabled = True

        self.capture_thread = FrameCaptureThread(parent=self)
        self.capture_thread.frameCaptured.connect(self.update_frame)
        self.capture_thread.connectionStatus.connect(self.update_connection_status)
        self.capture_thread.start()

        self.sound_effect = QSoundEffect()
        self.sound_effect.setSource(QUrl.fromLocalFile(os.path.abspath("start_recording.wav")))

        self.selecting_area = False
        self.start_point = None
        self.end_point = None
        self.selection_rect = None
        
        self.load_settings()

    def closeEvent(self, event):
        self.save_settings()
        self.capture_thread.stop()
        self.capture_thread.quit()
        self.capture_thread.wait()
        super().closeEvent(event)
        
    def save_settings(self):
        settings = {
            "motion_detection_area": self.selection_rect
        }
        with open("settings.json", "w") as f:
            json.dump(settings, f)

    def load_settings(self):
        if os.path.exists("settings.json"):
            with open("settings.json", "r") as f:
                settings = json.load(f)
                self.selection_rect = tuple(settings.get("motion_detection_area", (0, 0, 0, 0)))

    def toggle_motion_detection(self):
        self.motion_detection_enabled = not self.motion_detection_enabled
        self.update_toggle_button()
        command = {"command": "toggle_motion_detection", "enabled": self.motion_detection_enabled}
        asyncio.run(self.send_command_to_server(command))

    def update_toggle_button(self):
        if self.motion_detection_enabled:
            self.toggle_motion_detection_btn.setText("Motion Detection: ON")
        else:
            self.toggle_motion_detection_btn.setText("Motion Detection: OFF")

    def start_stop_recording(self):
        command = {"command": "start_recording" if self.toggle_motion_detection_btn.isChecked() else "stop_recording"}
        asyncio.run(self.send_command_to_server(command))

    def change_recording_directory(self):
        directory = QFileDialog.getExistingDirectory(self, "Select Recording Directory", self.recording_directory)
        if directory:
            self.recording_directory = directory
            command = {"command": "change_directory", "directory": self.recording_directory}
            asyncio.run(self.send_command_to_server(command))

    def show_message_box(self, message):
        msg_box = QMessageBox(self)
        msg_box.setText(message)
        msg_box.exec()

    async def send_command_to_server(self, command):
        try:
            async with websockets.connect("ws://localhost:8765") as websocket:
                await websocket.send(json.dumps(command))
        except Exception as e:
            print(f"Failed to send command: {e}")

    def update_frame(self, frame):
        if frame is None or frame.size == 0:
            return

        if self.selection_rect is not None:
            x1, y1, x2, y2 = self.selection_rect
            cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 255, 0), 2)

        frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        h, w, ch = frame_rgb.shape
        bytes_per_line = ch * w
        qt_image = QImage(frame_rgb.data, w, h, bytes_per_line, QImage.Format.Format_RGB888)
        self.label.setPixmap(QPixmap.fromImage(qt_image))

    def update_connection_status(self, status):
        self.connection_status_label.setText(status)

    def toggle_motion_area_selection(self):
        self.selecting_area = not self.selecting_area
        if self.selecting_area:
            self.select_motion_area_btn.setText("Cancel Selection")
        else:
            self.select_motion_area_btn.setText("Select Motion Detection Area")
            self.selection_rect = None
            self.update()

    def mousePressEvent(self, event):
        if self.selecting_area and event.button() == Qt.MouseButton.LeftButton:
            self.start_point = event.pos()

    def mouseMoveEvent(self, event):
        if self.selecting_area and self.start_point:
            self.end_point = event.pos()
            self.update()

    def mouseReleaseEvent(self, event):
        if self.selecting_area and event.button() == Qt.MouseButton.LeftButton:
            self.end_point = event.pos()
            self.selection_rect = (self.start_point.x(), self.start_point.y(), self.end_point.x(), self.end_point.y())
            self.selecting_area = False
            self.select_motion_area_btn.setText("Select Motion Detection Area")
            self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.selecting_area and self.start_point and self.end_point:
            painter = QPainter(self)
            pen = QPen(QColor(0, 255, 0), 2, Qt.PenStyle.SolidLine)
            painter.setPen(pen)
            painter.drawRect(QRect(self.start_point, self.end_point))
        elif self.selection_rect:
            painter = QPainter(self)
            pen = QPen(QColor(0, 255, 0), 2, Qt.PenStyle.SolidLine)
            painter.setPen(pen)
            painter.drawRect(QRect(QPoint(self.selection_rect[0], self.selection_rect[1]), QPoint(self.selection_rect[2], self.selection_rect[3])))

if __name__ == "__main__":
    app = QApplication(sys.argv)
    video_window = VideoWindow()
    video_window.show()
    sys.exit(app.exec())
