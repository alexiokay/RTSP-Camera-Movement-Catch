import os
import cv2
import numpy as np
import threading
import sys
from datetime import datetime
from PyQt6.QtWidgets import (
    QApplication, QLabel, QMainWindow, QVBoxLayout, QHBoxLayout, QWidget, QPushButton, QCheckBox, QMessageBox, QSizePolicy, QFileDialog
)
from PyQt6.QtGui import QImage, QPixmap, QIcon
from PyQt6.QtCore import Qt, QThread, pyqtSignal, QUrl
from PyQt6.QtMultimedia import QSoundEffect
import logging
from ultralytics import YOLO
import torch

# Suppress logging
logging.getLogger().setLevel(logging.WARNING)

# Initialize parameters
rtsp_stream = "rtsp://admin:JRPYIP@192.168.178.221:554"
frame_width = 1920  # Full HD width
frame_height = 1080  # Full HD height
brightness_threshold = 60  # Brightness threshold to determine low-light conditions

# Initialize YOLOv8 model with GPU support if available
device = "cuda" if torch.cuda.is_available() else "cpu"
model = YOLO("yolov8n.pt").to(device)
model.overrides['verbose'] = False  # Suppress model verbose logging

# Open RTSP stream with additional parameters for error handling
cap = cv2.VideoCapture(rtsp_stream, cv2.CAP_FFMPEG)

# Check if the camera opened successfully
if not cap.isOpened():
    print("Error: Could not open RTSP stream.")
    exit()

# Initialize background subtractor
backSub = cv2.createBackgroundSubtractorMOG2()

class FrameCaptureThread(QThread):
    frameCaptured = pyqtSignal(np.ndarray)

    def run(self):
        while True:
            ret, frame = cap.read()
            if not ret:
                print("Error: Could not read frame. Attempting to reinitialize stream.")
                cap.release()
                cap.open(rtsp_stream)
                continue
            self.frameCaptured.emit(frame)

class FrameProcessingThread(QThread):
    frameProcessed = pyqtSignal(np.ndarray)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.frame = None
        self.lock = threading.Lock()
        self.parent = parent

    def run(self):
        while True:
            if self.frame is not None:
                with self.lock:
                    frame = self.frame.copy()
                self.process_frame(frame)

    def process_frame(self, frame):
        if frame is None or frame.size == 0:
            return
        
        # Apply contrast adjustment only if brightness is below the threshold
        if self.parent.is_low_light(frame):
            frame = self.parent.enhance_frame(frame)

        # Detect motion
        motion_detected = self.parent.detect_motion(frame)

        if motion_detected:
            self.parent.no_motion_duration = 0
            if not self.parent.recording:
                print("Motion detected! Starting recording...")
                self.parent.start_recording()
                self.parent.play_sound_effect()
        else:
            self.parent.no_motion_duration += 1
            if self.parent.recording and self.parent.no_motion_duration > self.parent.max_no_motion_duration:
                print("No motion detected for a while. Stopping recording...")
                self.parent.stop_recording()

        if self.parent.recording:
            self.parent.record_frame(frame)

        self.frameProcessed.emit(frame)

    def update_frame(self, frame):
        with self.lock:
            self.frame = frame

class VideoWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("RTSP Stream")
        self.setGeometry(100, 100, 1280, 720)  # Initial window size

        # Set the window icon using an absolute path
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

        # Add a horizontal layout for program options
        self.options_layout = QHBoxLayout()
        self.layout.addLayout(self.options_layout)

        # Add placeholder buttons for various settings
        self.toggle_motion_detection_btn = QPushButton("Toggle Motion Detection")
        self.toggle_motion_detection_btn.setCheckable(True)
        self.toggle_motion_detection_btn.setChecked(True)
        self.toggle_motion_detection_btn.clicked.connect(self.toggle_motion_detection)
        self.options_layout.addWidget(self.toggle_motion_detection_btn)

        self.adjust_sensitivity_btn = QPushButton("Adjust Sensitivity")
        self.adjust_sensitivity_btn.clicked.connect(lambda: self.show_message_box("Adjust Sensitivity"))
        self.options_layout.addWidget(self.adjust_sensitivity_btn)

        self.start_stop_recording_btn = QPushButton("Start/Stop Recording")
        self.start_stop_recording_btn.clicked.connect(lambda: self.show_message_box("Start/Stop Recording"))
        self.options_layout.addWidget(self.start_stop_recording_btn)

        self.change_directory_btn = QPushButton("Change Recording Directory")
        self.change_directory_btn.clicked.connect(self.change_recording_directory)
        self.options_layout.addWidget(self.change_directory_btn)

        # Set button height
        for button in [self.toggle_motion_detection_btn, self.adjust_sensitivity_btn, self.start_stop_recording_btn, self.change_directory_btn]:
            button.setFixedHeight(40)
            button.setStyleSheet("QPushButton:checked { background-color: #00FF00; }")

        self.frame = None
        self.lock = threading.Lock()
        self.out = None
        self.no_motion_duration = 0
        self.max_no_motion_duration = 120  # in frames (approx 1 second at 30 fps)
        self.recording = False
        self.motion_detection_enabled = True
        self.recording_directory = os.path.abspath("recordings_v2")

        self.capture_thread = FrameCaptureThread()
        self.capture_thread.frameCaptured.connect(self.handle_frame)
        self.capture_thread.start()

        self.processing_thread = FrameProcessingThread(parent=self)
        self.processing_thread.frameProcessed.connect(self.update_frame)
        self.processing_thread.start()

        # Load sound effect
        self.sound_effect = QSoundEffect()
        self.sound_effect.setSource(QUrl.fromLocalFile(os.path.abspath("start_recording.wav")))

    def closeEvent(self, event):
        self.capture_thread.quit()
        self.capture_thread.wait()
        self.processing_thread.quit()
        self.processing_thread.wait()
        super().closeEvent(event)

    def handle_frame(self, frame):
        self.processing_thread.update_frame(frame)

    def is_low_light(self, frame):
        # Convert to grayscale
        gray_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        # Calculate the mean brightness
        brightness = np.mean(gray_frame)
        return brightness < brightness_threshold

    def enhance_frame(self, frame):
        # Convert to grayscale
        gray_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        # Apply histogram equalization
        equalized_frame = cv2.equalizeHist(gray_frame)
        # Convert back to BGR
        enhanced_frame = cv2.cvtColor(equalized_frame, cv2.COLOR_GRAY2BGR)
        return enhanced_frame

    def detect_motion(self, frame):
        if not self.motion_detection_enabled:
            return False

        # Apply background subtraction to get the foreground mask
        fg_mask = backSub.apply(frame)
        
        # Use morphological operations to reduce noise in the mask
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        fg_mask = cv2.morphologyEx(fg_mask, cv2.MORPH_OPEN, kernel)
        
        # Find contours in the mask
        contours, _ = cv2.findContours(fg_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        
        # Check if any significant contour is detected
        for contour in contours:
            if cv2.contourArea(contour) > 500:  # You can adjust the contour area threshold as needed
                return True
        
        return False

    def update_frame(self, frame):
        if frame is None or frame.size == 0:
            return

        frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        h, w, ch = frame_rgb.shape
        bytes_per_line = ch * w
        qt_image = QImage(frame_rgb.data, w, h, bytes_per_line, QImage.Format.Format_RGB888)
        self.label.setPixmap(QPixmap.fromImage(qt_image))
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)  # Center the image

    def resizeEvent(self, event):
        self.update_frame(self.frame)
        super().resizeEvent(event)

    def start_recording(self):
        if not self.recording:
            now = datetime.now()
            # Use the selected recording directory
            os.makedirs(self.recording_directory, exist_ok=True)
            filename = os.path.join(self.recording_directory, now.strftime("%Y%m%d_%H%M%S_yolo") + ".avi")
            fourcc = cv2.VideoWriter_fourcc(*'XVID')
            self.out = cv2.VideoWriter(filename, fourcc, 20.0, (frame_width, frame_height))
            self.recording = True

    def stop_recording(self):
        if self.recording:
            self.out.release()
            self.recording = False

    def record_frame(self, frame):
        if self.out:
            self.out.write(frame)

    def play_sound_effect(self):
        self.sound_effect.play()

    def toggle_motion_detection(self):
        self.motion_detection_enabled = not self.motion_detection_enabled
        self.update_toggle_button()

    def show(self):
        super().show()
        self.update_toggle_button()  # Ensure button text reflects the current state
        
    def update_toggle_button(self):
        if self.motion_detection_enabled:
            self.toggle_motion_detection_btn.setText("Motion Detection: ON")
        else:
            self.toggle_motion_detection_btn.setText("Motion Detection: OFF")
            
    def change_recording_directory(self):
        directory = QFileDialog.getExistingDirectory(self, "Select Recording Directory", self.recording_directory)
        if directory:
            self.recording_directory = directory
            self.show_message_box("Recording directory changed to: " + self.recording_directory)

    def show_message_box(self, message):
        msg_box = QMessageBox(self)
        msg_box.setText(str(message))
        msg_box.exec()

if __name__ == "__main__":
    app = QApplication(sys.argv)
    video_window = VideoWindow()
    video_window.show()
    sys.exit(app.exec())
