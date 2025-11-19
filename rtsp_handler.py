# rtsp_handler.py
import cv2
import threading
import time
import queue
import logging
from datetime import datetime

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class RTSPStream:
    def __init__(self, rtsp_url, stream_id=0, buffer_size=64, timeout=10):
        self.rtsp_url = rtsp_url
        self.stream_id = stream_id
        self.timeout = timeout
        self.capture = None
        self.frame = None
        self.running = False
        self.thread = None
        self.last_frame_time = None
        self.frame_queue = queue.Queue(maxsize=buffer_size)
        self.logger = logging.getLogger(f'RTSPStream_{stream_id}')
        
    def start(self):
        """Start the RTSP stream capture thread"""
        if self.running:
            return True
            
        try:
            # Open RTSP stream with optimized parameters
            self.logger.info(f"Opening RTSP stream: {self.rtsp_url}")
            self.capture = cv2.VideoCapture(self.rtsp_url)
            
            # Set optimized parameters for RTSP
            self.capture.set(cv2.CAP_PROP_BUFFERSIZE, 3)
            self.capture.set(cv2.CAP_PROP_FPS, 15)
            self.capture.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*'H264'))
            self.capture.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
            self.capture.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
            
            if not self.capture.isOpened():
                self.logger.error(f"Failed to open RTSP stream: {self.rtsp_url}")
                return False
                
            self.running = True
            self.thread = threading.Thread(target=self._update_frame, daemon=True)
            self.thread.start()
            
            # Wait for first frame
            start_time = time.time()
            while self.frame is None and (time.time() - start_time) < self.timeout:
                time.sleep(0.1)
                
            if self.frame is None:
                self.logger.error("Timeout waiting for first frame")
                self.stop()
                return False
                
            self.logger.info(f"RTSP stream started successfully: {self.rtsp_url}")
            return True
            
        except Exception as e:
            self.logger.error(f"Error starting RTSP stream: {str(e)}")
            self.stop()
            return False
    
    def _update_frame(self):
        """Thread function to continuously capture frames"""
        consecutive_errors = 0
        max_errors = 5
        
        while self.running:
            try:
                ret, frame = self.capture.read()
                
                if ret and frame is not None:
                    self.frame = frame
                    self.last_frame_time = datetime.now()
                    consecutive_errors = 0
                    
                    # Add frame to queue (discard old frames if queue is full)
                    if self.frame_queue.full():
                        try:
                            self.frame_queue.get_nowait()
                        except queue.Empty:
                            pass
                    self.frame_queue.put(frame.copy())
                    
                else:
                    consecutive_errors += 1
                    self.logger.warning(f"Failed to read frame (error {consecutive_errors}/{max_errors})")
                    
                    if consecutive_errors >= max_errors:
                        self.logger.error("Max consecutive errors reached, attempting reconnection")
                        self._reconnect()
                        consecutive_errors = 0
                        
                # Small delay to prevent excessive CPU usage
                time.sleep(0.03)  # ~30 FPS
                
            except Exception as e:
                self.logger.error(f"Error in frame update: {str(e)}")
                consecutive_errors += 1
                time.sleep(1)
                
                if consecutive_errors >= max_errors:
                    self._reconnect()
                    consecutive_errors = 0
    
    def _reconnect(self):
        """Attempt to reconnect to the RTSP stream"""
        self.logger.info("Attempting to reconnect to RTSP stream...")
        
        if self.capture:
            try:
                self.capture.release()
            except:
                pass
        
        time.sleep(2)  # Wait before reconnecting
        
        try:
            self.capture = cv2.VideoCapture(self.rtsp_url)
            self.capture.set(cv2.CAP_PROP_BUFFERSIZE, 3)
            
            if not self.capture.isOpened():
                self.logger.error("Reconnection failed")
                return False
                
            self.logger.info("Reconnection successful")
            return True
            
        except Exception as e:
            self.logger.error(f"Error during reconnection: {str(e)}")
            return False
    
    def get_frame(self, timeout=1.0):
        """Get the latest frame from the stream"""
        try:
            if not self.frame_queue.empty():
                return self.frame_queue.get(timeout=timeout)
            elif self.frame is not None:
                return self.frame.copy()
            else:
                return None
        except:
            return self.frame.copy() if self.frame is not None else None
    
    def is_active(self):
        """Check if stream is active and receiving frames"""
        if not self.running or self.frame is None:
            return False
            
        # Consider stream inactive if no new frames for 30 seconds
        if self.last_frame_time and (datetime.now() - self.last_frame_time).total_seconds() > 30:
            return False
            
        return True
    
    def stop(self):
        """Stop the RTSP stream"""
        self.running = False
        
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=2.0)
            
        if self.capture:
            try:
                self.capture.release()
            except:
                pass
        
        # Clear queue
        while not self.frame_queue.empty():
            try:
                self.frame_queue.get_nowait()
            except:
                break
        
        self.frame = None
        self.logger.info("RTSP stream stopped")

# Global RTSP stream manager
class RTSPManager:
    def __init__(self):
        self.streams = {}
        self.lock = threading.Lock()
    
    def get_stream(self, rtsp_url, stream_id=0):
        """Get or create RTSP stream"""
        with self.lock:
            key = f"{rtsp_url}_{stream_id}"
            
            if key in self.streams:
                stream = self.streams[key]
                if stream.is_active():
                    return stream
                else:
                    # Restart inactive stream
                    stream.stop()
                    del self.streams[key]
            
            # Create new stream
            stream = RTSPStream(rtsp_url, stream_id)
            if stream.start():
                self.streams[key] = stream
                return stream
            else:
                return None
    
    def stop_stream(self, rtsp_url, stream_id=0):
        """Stop specific RTSP stream"""
        with self.lock:
            key = f"{rtsp_url}_{stream_id}"
            if key in self.streams:
                self.streams[key].stop()
                del self.streams[key]
    
    def stop_all(self):
        """Stop all RTSP streams"""
        with self.lock:
            for stream in self.streams.values():
                stream.stop()
            self.streams.clear()

# Global instance
rtsp_manager = RTSPManager()