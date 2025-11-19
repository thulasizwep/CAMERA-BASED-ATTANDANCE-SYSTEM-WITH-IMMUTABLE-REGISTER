// Global utility functions for UKZN EECE Attendance System

// Show loading state on button
function showLoading(button, text = 'Loading...') {
    const originalText = button.innerHTML;
    button.innerHTML = `<i class="fas fa-spinner fa-spin"></i> ${text}`;
    button.disabled = true;
    return originalText;
}

// Hide loading state on button
function hideLoading(button, originalText) {
    button.innerHTML = originalText;
    button.disabled = false;
}

// Show alert message
function showAlert(message, type = 'info') {
    const alertDiv = document.createElement('div');
    alertDiv.className = `alert alert-${type} alert-dismissible fade show`;
    alertDiv.innerHTML = `
        ${message}
        <button type="button" class="btn-close" data-bs-dismiss="alert"></button>
    `;
    
    const container = document.querySelector('.container');
    container.insertBefore(alertDiv, container.firstChild);
    
    // Auto remove after 5 seconds
    setTimeout(() => {
        if (alertDiv.parentNode) {
            alertDiv.remove();
        }
    }, 5000);
}

// Camera utility functions
async function startCameraPreview(videoElement, cameraUrl = null) {
    try {
        let stream;
        
        if (cameraUrl === '0' || cameraUrl === '1' || cameraUrl === '2') {
            // Local camera by index
            const devices = await navigator.mediaDevices.enumerateDevices();
            const videoDevices = devices.filter(device => device.kind === 'videoinput');
            
            if (videoDevices.length > parseInt(cameraUrl)) {
                stream = await navigator.mediaDevices.getUserMedia({
                    video: { deviceId: videoDevices[parseInt(cameraUrl)].deviceId }
                });
            } else {
                throw new Error(`Camera ${cameraUrl} not available`);
            }
        } else if (cameraUrl && cameraUrl.startsWith('http')) {
            // IP camera - set video source directly
            videoElement.src = cameraUrl;
            return null;
        } else {
            // Default camera
            stream = await navigator.mediaDevices.getUserMedia({ 
                video: { 
                    width: { ideal: 640 },
                    height: { ideal: 480 }
                } 
            });
        }
        
        videoElement.srcObject = stream;
        return stream;
        
    } catch (error) {
        console.error('Error starting camera:', error);
        throw error;
    }
}

function stopCameraPreview(videoElement) {
    if (videoElement.srcObject) {
        videoElement.srcObject.getTracks().forEach(track => track.stop());
        videoElement.srcObject = null;
    } else if (videoElement.src) {
        videoElement.src = '';
    }
}

// Form validation
function validateEmail(email) {
    const re = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
    return re.test(email);
}

function validateStudentNumber(number) {
    return /^[0-9]{9}$/.test(number);
}

// Date utilities
function formatDate(date) {
    return new Date(date).toLocaleDateString('en-ZA', {
        year: 'numeric',
        month: '2-digit',
        day: '2-digit'
    });
}

function formatDateTime(date) {
    return new Date(date).toLocaleString('en-ZA', {
        year: 'numeric',
        month: '2-digit',
        day: '2-digit',
        hour: '2-digit',
        minute: '2-digit'
    });
}

// API utilities
async function apiCall(url, options = {}) {
    try {
        const response = await fetch(url, {
            headers: {
                'Content-Type': 'application/json',
                ...options.headers
            },
            ...options
        });
        
        if (!response.ok) {
            throw new Error(`HTTP error! status: ${response.status}`);
        }
        
        return await response.json();
    } catch (error) {
        console.error('API call failed:', error);
        throw error;
    }
}

// File utilities
function readFileAsDataURL(file) {
    return new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result);
        reader.onerror = reject;
        reader.readAsDataURL(file);
    });
}

function downloadCSV(data, filename) {
    const blob = new Blob([data], { type: 'text/csv' });
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    window.URL.revokeObjectURL(url);
}

// Face detection utilities
function drawFaceBox(canvas, face, color = '#28a745') {
    const ctx = canvas.getContext('2d');
    const { bbox } = face;
    
    if (!bbox) return;
    
    const [x1, y1, x2, y2] = bbox;
    const width = x2 - x1;
    const height = y2 - y1;
    
    // Draw bounding box
    ctx.strokeStyle = color;
    ctx.lineWidth = 2;
    ctx.strokeRect(x1, y1, width, height);
    
    // Draw label background
    ctx.fillStyle = color;
    const label = face.name || 'Unknown';
    const confidence = face.confidence ? ` (${(face.confidence * 100).toFixed(1)}%)` : '';
    const text = `${label}${confidence}`;
    const textWidth = ctx.measureText(text).width;
    ctx.fillRect(x1, y1 - 20, textWidth + 10, 20);
    
    // Draw label text
    ctx.fillStyle = 'white';
    ctx.font = '12px Arial';
    ctx.fillText(text, x1 + 5, y1 - 5);
}

function clearCanvas(canvas) {
    const ctx = canvas.getContext('2d');
    ctx.clearRect(0, 0, canvas.width, canvas.height);
}

// Session management
class SessionManager {
    constructor() {
        this.currentSession = null;
        this.recognizedStudents = new Set();
    }
    
    startSession(sessionId) {
        this.currentSession = sessionId;
        this.recognizedStudents.clear();
        console.log(`Session ${sessionId} started`);
    }
    
    stopSession() {
        this.currentSession = null;
        this.recognizedStudents.clear();
        console.log('Session stopped');
    }
    
    isStudentRecognized(studentNumber) {
        return this.recognizedStudents.has(studentNumber);
    }
    
    markStudentRecognized(studentNumber) {
        this.recognizedStudents.add(studentNumber);
    }
    
    getSessionStats() {
        return {
            sessionId: this.currentSession,
            recognizedCount: this.recognizedStudents.size
        };
    }
}

// Initialize session manager
const sessionManager = new SessionManager();

// Export for use in other modules
if (typeof module !== 'undefined' && module.exports) {
    module.exports = {
        showLoading,
        hideLoading,
        showAlert,
        startCameraPreview,
        stopCameraPreview,
        validateEmail,
        validateStudentNumber,
        formatDate,
        formatDateTime,
        apiCall,
        readFileAsDataURL,
        downloadCSV,
        drawFaceBox,
        clearCanvas,
        sessionManager
    };
}

// Face Recognition Processing Functions
function processRecognitionResults(faces, isTestMode = false) {
    const resultsContainer = document.getElementById('recognitionResults');
    if (!resultsContainer) return;
    
    resultsContainer.innerHTML = '';
    
    faces.forEach(face => {
        const faceElement = document.createElement('div');
        faceElement.className = 'face-result';
        
        // Determine if attendance can be marked
        let canMarkAttendance = false;
        let statusMessage = '';
        let statusClass = '';
        
        if (isTestMode) {
            // Test mode - show info but don't allow marking
            statusMessage = 'Test Mode - Display Only';
            statusClass = 'test-mode';
        } else {
            // Attendance mode - check registration status
            if (face.already_marked) {
                statusMessage = 'Already marked for attendance';
                statusClass = 'already-marked';
            } else if (!face.is_registered) {
                statusMessage = `Not registered for ${face.current_module?.name || 'this module'}`;
                statusClass = 'not-registered';
                canMarkAttendance = false;
            } else {
                statusMessage = 'Ready to mark attendance';
                statusClass = 'ready-to-mark';
                canMarkAttendance = true;
            }
        }
        
        faceElement.innerHTML = `
            <div class="face-info ${statusClass}">
                <div class="face-header">
                    <h4>${face.name} ${face.surname}</h4>
                    <span class="confidence">${(face.confidence * 100).toFixed(1)}%</span>
                </div>
                <div class="face-details">
                    <p><strong>Student No:</strong> ${face.student_number}</p>
                    <p><strong>Email:</strong> ${face.email}</p>
                    <p><strong>Status:</strong> <span class="status-${statusClass.replace(' ', '-')}">${statusMessage}</span></p>
                    
                    ${face.modules && face.modules.length > 0 ? `
                        <div class="modules-list">
                            <strong>Registered Modules:</strong>
                            <ul>
                                ${face.modules.map(module => 
                                    `<li>${module.name} (${module.code})</li>`
                                ).join('')}
                            </ul>
                        </div>
                    ` : ''}
                    
                    ${!isTestMode && canMarkAttendance ? `
                        <button class="btn btn-success btn-sm mark-attendance-btn" 
                                onclick="markAttendance('${face.student_number}')"
                                data-student="${face.student_number}">
                            Mark Attendance
                        </button>
                    ` : ''}
                    
                    ${!isTestMode && !canMarkAttendance ? `
                        <button class="btn btn-secondary btn-sm" disabled>
                            Cannot Mark
                        </button>
                    ` : ''}
                </div>
            </div>
        `;
        
        resultsContainer.appendChild(faceElement);
    });
}

// Mark attendance with module validation
function markAttendance(studentNumber) {
    const sessionId = document.getElementById('sessionId')?.value;
    const moduleId = document.getElementById('moduleSelect')?.value;
    
    if (!sessionId || !moduleId) {
        showAlert('No active session found. Please start an attendance session first.', 'danger');
        return;
    }
    
    // Disable the button to prevent multiple clicks
    const buttons = document.querySelectorAll(`[data-student="${studentNumber}"]`);
    buttons.forEach(btn => {
        btn.disabled = true;
        btn.innerHTML = '<i class="fas fa-spinner fa-spin"></i> Marking...';
    });
    
    apiCall('/api/mark_attendance', {
        method: 'POST',
        body: JSON.stringify({
            student_number: studentNumber,
            session_id: sessionId,
            module_id: moduleId
        })
    })
    .then(data => {
        if (data.status === 'success') {
            showAlert(`Attendance marked successfully for ${studentNumber}`, 'success');
            updateAttendanceStatus(studentNumber, 'marked');
        } else if (data.status === 'info') {
            showAlert(data.message, 'info');
            updateAttendanceStatus(studentNumber, 'already-marked');
        } else {
            showAlert(`Error: ${data.message}`, 'danger');
            // Re-enable button if error
            buttons.forEach(btn => {
                btn.disabled = false;
                btn.textContent = 'Mark Attendance';
            });
        }
    })
    .catch(error => {
        console.error('Error:', error);
        showAlert('Error marking attendance', 'danger');
        // Re-enable button on error
        buttons.forEach(btn => {
            btn.disabled = false;
            btn.textContent = 'Mark Attendance';
        });
    });
}

function updateAttendanceStatus(studentNumber, status) {
    const elements = document.querySelectorAll(`[data-student="${studentNumber}"]`);
    elements.forEach(btn => {
        if (status === 'marked') {
            btn.className = 'btn btn-warning btn-sm';
            btn.innerHTML = '<i class="fas fa-check"></i> Marked';
            btn.disabled = true;
        } else if (status === 'already-marked') {
            btn.className = 'btn btn-secondary btn-sm';
            btn.innerHTML = '<i class="fas fa-info-circle"></i> Already Marked';
            btn.disabled = true;
        }
    });
}

// Enhanced face detection with module validation
function detectFacesWithValidation(imageData, sessionId = null, moduleId = null, isTestMode = false) {
    const formData = new FormData();
    formData.append('image', imageData);
    
    if (sessionId) formData.append('session_id', sessionId);
    if (moduleId) formData.append('module_id', moduleId);
    if (isTestMode) formData.append('test_mode', 'true');
    
    return fetch('/api/recognize_face', {
        method: 'POST',
        body: formData
    })
    .then(response => response.json())
    .then(data => {
        if (data.error) {
            throw new Error(data.error);
        }
        return data.faces;
    });
}

// Process captured image for attendance
function processCapturedImage(canvas, sessionId, moduleId, isTestMode = false) {
    return new Promise((resolve, reject) => {
        canvas.toBlob(async (blob) => {
            try {
                const faces = await detectFacesWithValidation(blob, sessionId, moduleId, isTestMode);
                
                // Draw face boxes on canvas
                const ctx = canvas.getContext('2d');
                faces.forEach(face => {
                    let color = '#dc3545'; // red - unknown/default
                    
                    if (face.status === 'recognized_registered') {
                        color = '#28a745'; // green - registered and can mark
                    } else if (face.status === 'recognized_not_registered') {
                        color = '#fd7e14'; // orange - recognized but not registered
                    } else if (face.status === 'already_marked') {
                        color = '#ffc107'; // yellow - already marked
                    }
                    
                    drawFaceBox(canvas, face, color);
                });
                
                // Process results for display
                processRecognitionResults(faces, isTestMode);
                resolve(faces);
            } catch (error) {
                reject(error);
            }
        }, 'image/jpeg', 0.8);
    });
}