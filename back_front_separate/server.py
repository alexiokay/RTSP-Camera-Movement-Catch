import os
import cv2
import numpy as np
import threading
import sys
from datetime import datetime
import asyncio
import websockets
import json
from ultralytics import YOLO
import torch
import logging
import queue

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

# WebSocket server address
WEBSOCKET_SERVER = "localhost"
WEBSOCKET_PORT = 8765

# Recording settings
recording = False
recording_directory = os.path.abspath("recordings")
os.makedirs(recording_directory, exist_ok=True)
out = None

# Motion detection settings
motion_detected = False
motion_frames_threshold = 5  # Number of consecutive frames with motion to start recording
motion_frame_count = 0

def is_low_light(frame):
    gray_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    brightness = np.mean(gray_frame)
    return brightness < brightness_threshold

def enhance_frame(frame):
    gray_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    equalized_frame = cv2.equalizeHist(gray_frame)
    enhanced_frame = cv2.cvtColor(equalized_frame, cv2.COLOR_GRAY2BGR)
    return enhanced_frame

def detect_motion(frame):
    fg_mask = backSub.apply(frame)
    
    # Use morphological operations to reduce noise in the mask
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    fg_mask = cv2.morphologyEx(fg_mask, cv2.MORPH_OPEN, kernel)
    
    # Find contours in the mask
    contours, _ = cv2.findContours(fg_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    
    motion_detected = False
    for contour in contours:
        if cv2.contourArea(contour) > 500:  # You can adjust the contour area threshold as needed
            # Verify the contour with YOLO
            x, y, w, h = cv2.boundingRect(contour)
            roi = frame[y:y+h, x:x+w]
            results = model(roi)
            for result in results:
                if result.boxes is not None:
                    for box in result.boxes:
                        box_data = box.xyxy[0].cpu().numpy()
                        if len(box_data) == 4:
                            x1, y1, x2, y2 = box_data
                            conf = 1.0
                        elif len(box_data) == 5:
                            x1, y1, x2, y2, conf = box_data
                        else:
                            continue
                        if conf > 0.5:
                            cv2.rectangle(frame, (int(x1) + x, int(y1) + y), (int(x2) + x, int(y2) + y), (0, 255, 0), 2)
                            motion_detected = True
    return motion_detected

class FrameCaptureThread(threading.Thread):
    def __init__(self, cap, frame_queue):
        threading.Thread.__init__(self)
        self.cap = cap
        self.frame_queue = frame_queue
        self.running = True

    def run(self):
        while self.running:
            ret, frame = self.cap.read()
            if not ret:
                print("Error: Could not read frame. Attempting to reinitialize stream.")
                self.cap.release()
                self.cap.open(rtsp_stream)
                continue
            try:
                self.frame_queue.put_nowait(frame)
            except queue.Full:
                pass

    def stop(self):
        self.running = False

class FrameProcessingThread(threading.Thread):
    def __init__(self, frame_queue, processed_frame_queue):
        threading.Thread.__init__(self)
        self.frame_queue = frame_queue
        self.processed_frame_queue = processed_frame_queue
        self.running = True

    def run(self):
        while self.running:
            try:
                frame = self.frame_queue.get_nowait()
            except queue.Empty:
                continue

            # Process frame
            if is_low_light(frame):
                frame = enhance_frame(frame)
            
            motion_detected = detect_motion(frame)

            try:
                self.processed_frame_queue.put_nowait((frame, motion_detected))
            except queue.Full:
                pass

    def stop(self):
        self.running = False

async def video_stream(websocket, path):
    global recording, out, motion_detected, motion_frame_count
    print("Client connected")
    try:
        while True:
            try:
                frame, motion_detected_now = processed_frame_queue.get_nowait()
            except queue.Empty:
                await asyncio.sleep(0.01)  # Slight delay to prevent busy-waiting
                continue

            if motion_detected_now:
                motion_frame_count += 1
                if motion_frame_count >= motion_frames_threshold:
                    if not recording:
                        print("Motion detected! Starting recording...")
                        now = datetime.now()
                        filename = os.path.join(recording_directory, now.strftime("%Y%m%d_%H%M%S_yolo") + ".avi")
                        fourcc = cv2.VideoWriter_fourcc(*'XVID')
                        out = cv2.VideoWriter(filename, fourcc, 20.0, (frame_width, frame_height))
                        recording = True
            else:
                if motion_frame_count > 0:
                    motion_frame_count -= 1
                if motion_frame_count == 0 and recording:
                    print("No motion detected. Stopping recording...")
                    out.release()
                    recording = False

            if recording and out is not None:
                out.write(frame)

            _, buffer = cv2.imencode('.jpg', frame)
            frame_data = buffer.tobytes()
            await websocket.send(frame_data)

            await asyncio.sleep(0.03)  # Adjust based on your frame rate requirements

    except websockets.ConnectionClosed:
        print("Client disconnected")

async def shutdown():
    frame_capture_thread.stop()
    frame_processing_thread.stop()
    frame_capture_thread.join()
    frame_processing_thread.join()
    print("Shutdown complete.")

# Frame queues
frame_queue = queue.Queue(maxsize=10)
processed_frame_queue = queue.Queue(maxsize=10)

# Start frame capture and processing threads
frame_capture_thread = FrameCaptureThread(cap, frame_queue)
frame_processing_thread = FrameProcessingThread(frame_queue, processed_frame_queue)
frame_capture_thread.start()
frame_processing_thread.start()

# Start WebSocket server
start_server = websockets.serve(video_stream, WEBSOCKET_SERVER, WEBSOCKET_PORT)

loop = asyncio.get_event_loop()
loop.run_until_complete(start_server)
print(f"Server started at ws://{WEBSOCKET_SERVER}:{WEBSOCKET_PORT}")

try:
    loop.run_forever()
except KeyboardInterrupt:
    print("KeyboardInterrupt received, shutting down...")
    loop.run_until_complete(shutdown())
finally:
    loop.close()
