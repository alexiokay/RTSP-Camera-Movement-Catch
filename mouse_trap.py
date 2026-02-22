import os
import cv2
import numpy as np
import threading
import sys
from datetime import datetime
from PyQt6.QtWidgets import QApplication, QLabel, QMainWindow, QVBoxLayout, QWidget
from PyQt6.QtGui import QImage, QPixmap, QIcon
from PyQt6.QtCore import Qt, QTimer
import logging

# Suppress logging
logging.getLogger().setLevel(logging.WARNING)

# Initialize parameters
rtsp_stream = "rtsp://admin:JRPYIP@192.168.178.221:554"
frame_width = 1920  # Full HD width
frame_height = 1080  # Full HD height
recording = False
motion_detected = False
no_motion_duration = 0
max_no_motion_duration = 150  # in frames (approx 1 second at 30 fps)
brightness_threshold = 60  # Brightness threshold to determine low-light conditions

# Initialize background subtractor for motion detection
backSub = cv2.createBackgroundSubtractorMOG2(history=500, varThreshold=50, detectShadows=True)

# Open RTSP stream with additional parameters for error handling
cap = cv2.VideoCapture(rtsp_stream, cv2.CAP_FFMPEG)

# Check if the camera opened successfully
if not cap.isOpened():
    print("Error: Could not open RTSP stream.")
    exit()

class VideoWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("RTSP Stream")
        self.setGeometry(100, 100, 1280, 720)  # Initial smaller window size

        # Set the window icon using an absolute path
        icon_path = os.path.abspath("mousetrap_icon.ico")
        self.setWindowIcon(QIcon(icon_path))

        self.central_widget = QWidget(self)
        self.setCentralWidget(self.central_widget)
        self.layout = QVBoxLayout()
        self.central_widget.setLayout(self.layout)

        self.label = QLabel(self)
        self.layout.addWidget(self.label)

        self.timer = QTimer()
        self.timer.timeout.connect(self.update_frame)
        self.timer.start(30)

        self.frame = None
        self.lock = threading.Lock()
        self.out = None

        self.capture_thread = threading.Thread(target=self.capture_frames, daemon=True)
        self.capture_thread.start()

    def capture_frames(self):
        global recording, motion_detected, no_motion_duration
        while True:
            ret, new_frame = cap.read()
            if not ret:
                print("Error: Could not read frame. Attempting to reinitialize stream.")
                cap.release()
                cap.open(rtsp_stream)
                continue

            # Apply contrast adjustment only if brightness is below the threshold
            if self.is_low_light(new_frame):
                new_frame = self.enhance_frame(new_frame)

            with self.lock:
                self.frame = new_frame

            # Detect motion
            motion_detected = self.detect_motion(new_frame)

            if motion_detected:
                no_motion_duration = 0
                if not recording:
                    print("Motion detected! Starting recording...")
                    self.start_recording()
            else:
                no_motion_duration += 1
                if recording and no_motion_duration > max_no_motion_duration:
                    print("No motion detected for a while. Stopping recording...")
                    self.stop_recording()

            if recording:
                self.record_frame(new_frame)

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
        fg_mask = backSub.apply(frame)

        # Remove shadows (shadows are detected as gray in fg_mask)
        _, fg_mask = cv2.threshold(fg_mask, 200, 255, cv2.THRESH_BINARY)

        # Apply morphological operations to remove noise and fill gaps
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        fg_mask = cv2.morphologyEx(fg_mask, cv2.MORPH_OPEN, kernel, iterations=2)
        fg_mask = cv2.morphologyEx(fg_mask, cv2.MORPH_CLOSE, kernel, iterations=2)

        # Find contours of moving objects
        contours, _ = cv2.findContours(fg_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        motion_detected = False

        for contour in contours:
            if cv2.contourArea(contour) > 1500:  # Adjusted contour area threshold
                x, y, w, h = cv2.boundingRect(contour)
                cv2.rectangle(frame, (x, y), (x + w, y + h), (0, 255, 0), 2)
                motion_detected = True

        return motion_detected

    def process_frame(self, frame, window_width, window_height):
        # Resize the frame to Full HD
        frame = cv2.resize(frame, (frame_width, frame_height))

        # Resize the frame to fit the window while maintaining aspect ratio
        aspect_ratio = frame_width / frame_height
        if window_width / window_height > aspect_ratio:
            new_height = window_height
            new_width = int(new_height * aspect_ratio)
        else:
            new_width = window_width
            new_height = int(new_width / aspect_ratio)

        resized_frame = cv2.resize(frame, (new_width, new_height))
        return resized_frame

    def update_frame(self):
        window_width = self.label.width()
        window_height = self.label.height()
        
        with self.lock:
            if self.frame is not None:
                processed_frame = self.process_frame(self.frame, window_width, window_height)
                frame_rgb = cv2.cvtColor(processed_frame, cv2.COLOR_BGR2RGB)
                h, w, ch = frame_rgb.shape
                bytes_per_line = ch * w
                qt_image = QImage(frame_rgb.data, w, h, bytes_per_line, QImage.Format.Format_RGB888)
                self.label.setPixmap(QPixmap.fromImage(qt_image))
                self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)  # Center the image

    def resizeEvent(self, event):
        self.update_frame()
        super().resizeEvent(event)

    def start_recording(self):
        global recording
        if not recording:
            now = datetime.now()
            # Use an absolute path for the output directory
            output_dir = os.path.abspath("recordings")
            os.makedirs(output_dir, exist_ok=True)
            filename = os.path.join(output_dir, now.strftime("%Y%m%d_%H%M%S") + ".avi")
            fourcc = cv2.VideoWriter_fourcc(*'XVID')
            self.out = cv2.VideoWriter(filename, fourcc, 20.0, (frame_width, frame_height))
            recording = True

    def stop_recording(self):
        global recording
        if recording:
            self.out.release()
            recording = False

    def record_frame(self, frame):
        if self.out:
            self.out.write(frame)

if __name__ == "__main__":
    app = QApplication(sys.argv)
    video_window = VideoWindow()
    video_window.show()
    sys.exit(app.exec())
