from flask import Flask, render_template, request, jsonify, send_file, redirect, url_for, flash
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
import cv2
import numpy as np
from insightface.app import FaceAnalysis
from scipy.spatial.distance import cosine
import os
import pickle
import psycopg2
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import json
from datetime import datetime, timedelta
import csv
import io
from threading import Thread, Lock
import shutil
from werkzeug.security import generate_password_hash, check_password_hash
import hashlib
import hmac
import base64
from config import Config

# Import RTSP handler
from rtsp_handler import rtsp_manager

app = Flask(__name__)
app.config.from_object(Config)

# Initialize Flask-Login
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'
login_manager.login_message_category = 'info'

# Initialize face recognition models with different detection sizes
try:
    # Model for generating embeddings (training) - 640x640
    face_app_embedding = FaceAnalysis(name='buffalo_l', providers=['CPUExecutionProvider'])
    face_app_embedding.prepare(ctx_id=0, det_size=(640, 640))
    
    # Model for attendance recognition - 1280x1280
    face_app_attendance = FaceAnalysis(name='buffalo_l', providers=['CPUExecutionProvider'])
    face_app_attendance.prepare(ctx_id=0, det_size=(1280, 1280))
    
    print("Face recognition models loaded successfully")
    print("Embedding model det_size: 640x640")
    print("Attendance model det_size: 1280x1280")
except Exception as e:
    print(f"Error loading face recognition models: {e}")
    face_app_embedding = None
    face_app_attendance = None

# Thread-safe session tracking
session_lock = Lock()
marked_students_this_session = {}

def log_activity(action_type, table_name, record_id, old_data=None, new_data=None, ip_address=None):
    """Log activity with digital signature for immutability"""
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        
        # Create activity data
        activity_data = {
            'action_type': action_type,
            'table_name': table_name,
            'record_id': record_id,
            'old_data': old_data,
            'new_data': new_data,
            'timestamp': datetime.now().isoformat(),
            'user_id': current_user.id,
            'ip_address': ip_address or request.remote_addr
        }
        
        # Generate digital signature
        signature = generate_digital_signature(activity_data)
        
        # Insert into activity log
        cur.execute("""
            INSERT INTO activity_log 
            (user_id, action_type, table_name, record_id, old_data, new_data, digital_signature, ip_address)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        """, (current_user.id, action_type, table_name, record_id, 
              json.dumps(old_data) if old_data else None,
              json.dumps(new_data) if new_data else None,
              signature, ip_address or request.remote_addr))
        
        conn.commit()
        cur.close()
        conn.close()
        return True
    except Exception as e:
        print(f"Error logging activity: {e}")
        return False

def get_activity_log(limit=50):
    """Get recent activity log"""
    conn = get_db_connection()
    cur = conn.cursor()
    
    cur.execute("""
        SELECT al.*, u.email as user_email, 
               al.timestamp as activity_time
        FROM activity_log al
        JOIN users u ON al.user_id = u.id
        ORDER BY al.timestamp DESC
        LIMIT %s
    """, (limit,))
    
    activities = cur.fetchall()
    cur.close()
    conn.close()
    return activities

@app.route('/admin/edit_student/<int:student_id>', methods=['GET', 'POST'])
@login_required
def edit_student(student_id):
    if current_user.user_type != 'admin':
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    if request.method == 'POST':
        try:
            # Get current student data for logging
            cur.execute("SELECT * FROM students WHERE id = %s", (student_id,))
            old_student_data = cur.fetchone()
            
            name = request.form['name']
            surname = request.form['surname']
            email = request.form['email']
            module_ids = request.form.getlist('modules')
            
            # Update student
            cur.execute("""
                UPDATE students 
                SET name = %s, surname = %s, email = %s, updated_at = CURRENT_TIMESTAMP
                WHERE id = %s
            """, (name, surname, email, student_id))
            
            # Update student modules
            cur.execute("DELETE FROM student_modules WHERE student_id = %s", (student_id,))
            for module_id in module_ids:
                cur.execute(
                    "INSERT INTO student_modules (student_id, module_id) VALUES (%s, %s)",
                    (student_id, module_id)
                )
            
            # Log the activity
            old_data = {
                'name': old_student_data[1],
                'surname': old_student_data[2],
                'email': old_student_data[4]
            } if old_student_data else None
            
            new_data = {
                'name': name,
                'surname': surname,
                'email': email,
                'modules': module_ids
            }
            
            log_activity('UPDATE', 'students', student_id, old_data, new_data)
            
            conn.commit()
            flash('Student updated successfully!', 'success')
            
        except Exception as e:
            conn.rollback()
            flash(f'Error updating student: {str(e)}', 'danger')
        
        return redirect(url_for('add_student'))
    
    # GET request - load student data
    cur.execute("SELECT * FROM students WHERE id = %s", (student_id,))
    student = cur.fetchone()
    
    cur.execute("SELECT module_id FROM student_modules WHERE student_id = %s", (student_id,))
    student_modules = [row[0] for row in cur.fetchall()]
    
    cur.execute("SELECT * FROM modules ORDER BY name")
    modules = cur.fetchall()
    
    cur.close()
    conn.close()
    
    if not student:
        flash('Student not found!', 'danger')
        return redirect(url_for('add_student'))
    
    return render_template('admin/edit_student.html', 
                         student=student, 
                         modules=modules, 
                         student_modules=student_modules)

@app.route('/admin/edit_module/<int:module_id>', methods=['GET', 'POST'])
@login_required
def edit_module(module_id):
    if current_user.user_type != 'admin':
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    if request.method == 'POST':
        try:
            # Get current module data for logging
            cur.execute("SELECT * FROM modules WHERE id = %s", (module_id,))
            old_module_data = cur.fetchone()
            
            # Debug: Print form data
            print("Form data received:", request.form)
            
            name = request.form.get('name')
            code = request.form.get('code')
            dp_percentage = request.form.get('dp_percentage')
            
            # Validate form data
            if not name or not code or not dp_percentage:
                flash('All fields are required!', 'danger')
                return redirect(url_for('edit_module', module_id=module_id))
            
            try:
                dp_percentage = float(dp_percentage)
            except ValueError:
                flash('DP percentage must be a valid number!', 'danger')
                return redirect(url_for('edit_module', module_id=module_id))
            
            # Update module
            cur.execute("""
                UPDATE modules 
                SET name = %s, dp_percentage = %s, updated_at = CURRENT_TIMESTAMP
                WHERE id = %s
            """, (name, dp_percentage, module_id))
            
            # Log the activity
            old_data = {
                'name': old_module_data[1],
                'code': old_module_data[2],
                'dp_percentage': old_module_data[3]
            } if old_module_data else None
            
            new_data = {
                'name': name,
                'code': code,  # Note: code is not updated, just for logging
                'dp_percentage': dp_percentage
            }
            
            log_activity('UPDATE', 'modules', module_id, old_data, new_data)
            
            conn.commit()
            flash('Module updated successfully!', 'success')
            
        except Exception as e:
            conn.rollback()
            print(f"Error updating module: {str(e)}")  # Debug print
            flash(f'Error updating module: {str(e)}', 'danger')
        
        return redirect(url_for('add_module'))
    
    # GET request - load module data
    cur.execute("SELECT * FROM modules WHERE id = %s", (module_id,))
    module = cur.fetchone()
    
    cur.close()
    conn.close()
    
    if not module:
        flash('Module not found!', 'danger')
        return redirect(url_for('add_module'))
    
    return render_template('admin/edit_module.html', module=module)


@app.route('/admin/edit_venue/<int:venue_id>', methods=['GET', 'POST'])
@login_required
def edit_venue(venue_id):
    if current_user.user_type != 'admin':
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    if request.method == 'POST':
        try:
            # Get current venue data for logging
            cur.execute("SELECT * FROM venues WHERE id = %s", (venue_id,))
            old_venue_data = cur.fetchone()
            
            name = request.form['name']
            capacity = int(request.form['capacity'])
            camera1_url = request.form['camera1_url']
            camera2_url = request.form['camera2_url']
            camera3_url = request.form['camera3_url']
            
            # Update venue
            cur.execute("""
                UPDATE venues 
                SET name = %s, capacity = %s, camera1_url = %s, 
                    camera2_url = %s, camera3_url = %s, updated_at = CURRENT_TIMESTAMP
                WHERE id = %s
            """, (name, capacity, camera1_url, camera2_url, camera3_url, venue_id))
            
            # Log the activity
            old_data = {
                'name': old_venue_data[1],
                'capacity': old_venue_data[2],
                'cameras': [old_venue_data[3], old_venue_data[4], old_venue_data[5]]
            } if old_venue_data else None
            
            new_data = {
                'name': name,
                'capacity': capacity,
                'cameras': [camera1_url, camera2_url, camera3_url]
            }
            
            log_activity('UPDATE', 'venues', venue_id, old_data, new_data)
            
            conn.commit()
            flash('Venue updated successfully!', 'success')
            
        except Exception as e:
            conn.rollback()
            flash(f'Error updating venue: {str(e)}', 'danger')
        
        return redirect(url_for('view_venues'))
    
    # GET request - load venue data
    cur.execute("SELECT * FROM venues WHERE id = %s", (venue_id,))
    venue = cur.fetchone()
    
    cur.close()
    conn.close()
    
    if not venue:
        flash('Venue not found!', 'danger')
        return redirect(url_for('view_venues'))
    
    return render_template('admin/edit_venue.html', venue=venue)

@app.route('/admin/edit_lecturer/<int:lecturer_id>', methods=['GET', 'POST'])
@login_required
def edit_lecturer(lecturer_id):
    if current_user.user_type != 'admin':
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    if request.method == 'POST':
        try:
            # Get current lecturer data for logging
            cur.execute("SELECT * FROM lecturers WHERE id = %s", (lecturer_id,))
            old_lecturer_data = cur.fetchone()
            
            name = request.form['name']
            surname = request.form['surname']
            email = request.form['email']
            module_ids = request.form.getlist('modules')
            
            # Update lecturer
            cur.execute("""
                UPDATE lecturers 
                SET name = %s, surname = %s, email = %s, updated_at = CURRENT_TIMESTAMP
                WHERE id = %s
            """, (name, surname, email, lecturer_id))
            
            # Update lecturer modules
            cur.execute("DELETE FROM lecturer_modules WHERE lecturer_id = %s", (lecturer_id,))
            for module_id in module_ids:
                cur.execute(
                    "INSERT INTO lecturer_modules (lecturer_id, module_id) VALUES (%s, %s)",
                    (lecturer_id, module_id)
                )
            
            # Log the activity
            old_data = {
                'name': old_lecturer_data[2],
                'surname': old_lecturer_data[3],
                'email': old_lecturer_data[4]
            } if old_lecturer_data else None
            
            new_data = {
                'name': name,
                'surname': surname,
                'email': email,
                'modules': module_ids
            }
            
            log_activity('UPDATE', 'lecturers', lecturer_id, old_data, new_data)
            
            conn.commit()
            flash('Lecturer updated successfully!', 'success')
            
        except Exception as e:
            conn.rollback()
            flash(f'Error updating lecturer: {str(e)}', 'danger')
        
        return redirect(url_for('manage_lecturers'))
    
    # GET request - load lecturer data
    cur.execute("SELECT * FROM lecturers WHERE id = %s", (lecturer_id,))
    lecturer = cur.fetchone()
    
    cur.execute("SELECT module_id FROM lecturer_modules WHERE lecturer_id = %s", (lecturer_id,))
    lecturer_modules = [row[0] for row in cur.fetchall()]
    
    cur.execute("SELECT * FROM modules ORDER BY name")
    modules = cur.fetchall()
    
    cur.close()
    conn.close()
    
    if not lecturer:
        flash('Lecturer not found!', 'danger')
        return redirect(url_for('manage_lecturers'))
    
    return render_template('admin/edit_lecturer.html', 
                         lecturer=lecturer, 
                         modules=modules, 
                         lecturer_modules=lecturer_modules)

@app.route('/admin/activity_log')
@login_required
def activity_log():
    if current_user.user_type != 'admin':
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))
    
    activities = get_activity_log(100)
    return render_template('admin/activity_log.html', activities=activities)

# Create necessary directories
def create_directories():
    os.makedirs('dataset', exist_ok=True)
    os.makedirs('static/uploads', exist_ok=True)

create_directories()

# Database connection
def get_db_connection():
    try:
        conn = psycopg2.connect(
            host=Config.DB_HOST,
            port=Config.DB_PORT,
            database=Config.DB_NAME,
            user=Config.DB_USER,
            password=Config.DB_PASSWORD
        )
        return conn
    except Exception as e:
        print(f"Database connection error: {e}")
        raise

# Digital signature functions for immutable records
def generate_digital_signature(data):
    """Generate digital signature for data integrity"""
    message = str(data).encode('utf-8')
    signature = hmac.new(
        Config.DIGITAL_SIGNATURE_SECRET.encode('utf-8'),
        message,
        hashlib.sha256
    ).hexdigest()
    return signature

# User class for Flask-Login
class User(UserMixin):
    def __init__(self, id, email, user_type):
        self.id = id
        self.email = email
        self.user_type = user_type

@login_manager.user_loader
def load_user(user_id):
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute('SELECT id, email, user_type FROM users WHERE id = %s', (user_id,))
    user_data = cur.fetchone()
    cur.close()
    conn.close()
    
    if user_data:
        return User(user_data[0], user_data[1], user_data[2])
    return None

# Routes
@app.route('/')
def index():
    if current_user.is_authenticated:
        if current_user.user_type == 'admin':
            return redirect(url_for('admin_dashboard'))
        else:
            return redirect(url_for('lecturer_dashboard'))
    return redirect(url_for('login'))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    
    if request.method == 'POST':
        email = request.form['email']
        password = request.form['password']
        
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute('SELECT id, email, password_hash, user_type FROM users WHERE email = %s', (email,))
        user_data = cur.fetchone()
        cur.close()
        conn.close()
        
        if user_data and check_password_hash(user_data[2], password):
            user = User(user_data[0], user_data[1], user_data[3])
            login_user(user)
            next_page = request.args.get('next')
            return redirect(next_page) if next_page else redirect(url_for('index'))
        else:
            flash('Login failed. Check your email and password.', 'danger')
    
    return render_template('login.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('login'))

# Admin Routes
@app.route('/admin/dashboard')
@login_required
def admin_dashboard():
    if current_user.user_type != 'admin':
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    # Get counts for dashboard
    cur.execute('SELECT COUNT(*) FROM students WHERE active = TRUE')
    student_count = cur.fetchone()[0]
    
    cur.execute('SELECT COUNT(*) FROM lecturers')
    lecturer_count = cur.fetchone()[0]
    
    cur.execute('SELECT COUNT(*) FROM modules')
    module_count = cur.fetchone()[0]
    
    cur.execute('SELECT COUNT(*) FROM venues WHERE active = TRUE')
    venue_count = cur.fetchone()[0]
    
    cur.close()
    conn.close()
    
    return render_template('admin/dashboard.html', 
                         student_count=student_count,
                         lecturer_count=lecturer_count,
                         module_count=module_count,
                         venue_count=venue_count)

@app.route('/admin/add_module', methods=['GET', 'POST'])
@login_required
def add_module():
    if current_user.user_type != 'admin':
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    if request.method == 'POST':
        name = request.form['name']
        code = request.form['code']
        dp_percentage = float(request.form['dp_percentage'])
        
        try:
            cur.execute("INSERT INTO modules (name, code, dp_percentage) VALUES (%s, %s, %s)",
                       (name, code, dp_percentage))
            conn.commit()
            
            # LOG ACTIVITY - Add this after commit
            cur.execute("SELECT id FROM modules WHERE code = %s", (code,))
            module_id = cur.fetchone()[0]
            log_activity('CREATE', 'modules', module_id, None, {
                'name': name,
                'code': code,
                'dp_percentage': dp_percentage
            })
            
            flash('Module added successfully!', 'success')
        except psycopg2.IntegrityError:
            flash('Module code already exists!', 'danger')
        
        return redirect(url_for('add_module'))
    
    # Get all modules for display
    cur.execute("SELECT * FROM modules ORDER BY name")
    modules = cur.fetchall()
    cur.close()
    conn.close()
    
    return render_template('admin/add_module.html', modules=modules)

@app.route('/admin/delete_module/<int:module_id>')
@login_required
def delete_module(module_id):
    if current_user.user_type != 'admin':
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    try:
        # LOG ACTIVITY - Add this before delete
        cur.execute("SELECT name, code, dp_percentage FROM modules WHERE id = %s", (module_id,))
        module_data = cur.fetchone()
        if module_data:
            log_activity('DELETE', 'modules', module_id, {
                'name': module_data[0],
                'code': module_data[1],
                'dp_percentage': module_data[2]
            }, None)
        
        cur.execute("DELETE FROM modules WHERE id = %s", (module_id,))
        conn.commit()
        flash('Module deleted successfully!', 'success')
    except Exception as e:
        flash(f'Error deleting module: {str(e)}', 'danger')
    
    cur.close()
    conn.close()
    return redirect(url_for('add_module'))

@app.route('/admin/add_student', methods=['GET', 'POST'])
@login_required
def add_student():
    if current_user.user_type != 'admin':
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    if request.method == 'POST':
        name = request.form['name']
        surname = request.form['surname']
        student_number = request.form['student_number'].strip()
        email = request.form['email'].strip()
        module_ids = request.form.getlist('modules')
        
        try:
            # Generate unique student ID
            cur.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM students")
            new_student_id = cur.fetchone()[0]
            
            # Check if student number already exists
            cur.execute("SELECT id FROM students WHERE student_number = %s", (student_number,))
            existing_student = cur.fetchone()
            
            if existing_student:
                flash('Student number already exists!', 'danger')
                return redirect(url_for('add_student'))
            
            # Check if email already exists
            cur.execute("SELECT id FROM students WHERE email = %s", (email,))
            existing_email = cur.fetchone()
            
            if existing_email:
                flash('Email already exists!', 'danger')
                return redirect(url_for('add_student'))
            
            # Add student with explicit ID
            cur.execute(
                "INSERT INTO students (id, name, surname, student_number, email) VALUES (%s, %s, %s, %s, %s)",
                (new_student_id, name, surname, student_number, email)
            )
            
            # Add student modules
            for module_id in module_ids:
                cur.execute(
                    "INSERT INTO student_modules (student_id, module_id) VALUES (%s, %s)",
                    (new_student_id, module_id)
                )
            
            conn.commit()

            # LOG ACTIVITY - Fixed syntax
            log_activity('CREATE', 'students', new_student_id, None, {
                'name': name,
                'surname': surname,
                'student_number': student_number,
                'email': email,
                'modules': module_ids
            })

            # Handle image uploads - Use embedding model (640x640)
            if 'images' in request.files:
                images = request.files.getlist('images')
                student_dataset_dir = os.path.join('dataset', student_number)
                os.makedirs(student_dataset_dir, exist_ok=True)
                
                image_count = 0
                valid_images=0

                for i, image in enumerate(images):
                    if image.filename and image.filename != '':
                        if '.' in image.filename and image.filename.rsplit('.', 1)[1].lower() in {'jpg', 'jpeg', 'png', 'gif'}:
                                                    filename = f"image_{i+1:02d}.jpg"
                        image_path = os.path.join(student_dataset_dir, filename)
                        image.save(image_path)
                        image_count += 1

                        if face_app_embedding:  # Use embedding model here
                            img = cv2.imread(image_path)
                            faces = face_app_embedding.get(img)
                            if len(faces) > 0:
                                valid_images += 1
                            print(f"    Saved image: {filename}, Faces detected: {len(faces)}")
                        else:
                            print(f"    Saved image: {filename}, No faces detected")
                
                print(f"Saved {image_count} images for student {student_number}")
            
            # Get module names for email
            module_names = []
            for module_id in module_ids:
                cur.execute("SELECT name FROM modules WHERE id = %s", (module_id,))
                result = cur.fetchone()
                if result:
                    module_names.append(result[0])
            
            # Send email
            email_body = f"""
<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <style>
        body {{
            font-family: 'Arial', sans-serif;
            line-height: 1.6;
            color: #333;
            max-width: 600px;
            margin: 0 auto;
            background-color: #f5f5f5;
            padding: 20px;
        }}
        .container {{
            background: white;
            border-radius: 8px;
            box-shadow: 0 2px 10px rgba(0,0,0,0.1);
            overflow: hidden;
        }}
        .header {{
            background: #2c3e50;
            color: white;
            padding: 25px;
            text-align: center;
            border-bottom: 4px solid #3498db;
        }}
        .content {{
            padding: 30px;
        }}
        .student-info {{
            background: #f8f9fa;
            padding: 20px;
            border-radius: 6px;
            margin: 20px 0;
            border-left: 4px solid #3498db;
        }}
        .info-row {{
            margin: 8px 0;
            display: flex;
        }}
        .info-label {{
            font-weight: 600;
            min-width: 140px;
            color: #2c3e50;
        }}
        .modules {{
            margin: 25px 0;
        }}
        .module-item {{
            padding: 8px 0;
            border-bottom: 1px solid #eee;
        }}
        .module-item:last-child {{
            border-bottom: none;
        }}
        .note {{
            background: #e8f4fd;
            padding: 15px;
            border-radius: 6px;
            margin: 20px 0;
            font-size: 14px;
        }}
        .footer {{
            background: #34495e;
            color: white;
            text-align: center;
            padding: 20px;
            font-size: 14px;
        }}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h2>UKZN EECE Registration Confirmation</h2>
        </div>
        
        <div class="content">
            <p>Dear <strong>{name} {surname}</strong>,</p>
            
            <p>You have been successfully registered in the UKZN EECE attendance system.</p>
            
            <div class="student-info">
                <div class="info-row">
                    <span class="info-label">Student Number:</span>
                    <span>{student_number}</span>
                </div>
                <div class="info-row">
                    <span class="info-label">Email:</span>
                    <span>{email}</span>
                </div>
            </div>
            
            <div class="modules">
                <p><strong>Registered Modules:</strong></p>
                {"".join(f'<div class="module-item">• {module}</div>' for module in module_names)}
            </div>
            
            <div class="note">
                <strong>Note:</strong> Please ensure regular attendance to maintain your Duty Performance percentage requirements for each module.
            </div>
            
            <p>The face recognition system will automatically mark your attendance in registered classes.</p>
        </div>
        
        <div class="footer">
            <p>UKZN EECE Department<br>University of KwaZulu-Natal</p>
        </div>
    </div>
</body>
</html>
"""

            if send_email(email, "UKZN EECE Registration Confirmation", email_body):
                flash('Student added successfully! Email sent.', 'success')
            else:
                flash('Student added successfully! But email failed to send.', 'warning')
            
        except psycopg2.IntegrityError as e:
            conn.rollback()
            flash('Student number or email already exists!', 'danger')
        except Exception as e:
            conn.rollback()
            flash(f'Error adding student: {str(e)}', 'danger')
        
        return redirect(url_for('add_student'))
    
    # Get modules for the form and students for display
    cur.execute("SELECT * FROM modules ORDER BY name")
    modules = cur.fetchall()
    
    cur.execute("SELECT * FROM students ORDER BY id")
    students = cur.fetchall()
    
    cur.close()
    conn.close()
    
    return render_template('admin/add_student.html', modules=modules, students=students)

@app.route('/admin/delete_student/<int:student_id>')
@login_required
def delete_student(student_id):
    if current_user.user_type != 'admin':
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    try:
        # Get student info before deletion
        cur.execute("SELECT student_number, name, surname FROM students WHERE id = %s", (student_id,))
        student = cur.fetchone()
        
        if student:
            student_number = student[0]
            
            # LOG ACTIVITY - Add this before commit
            log_activity('DELETE', 'students', student_id, {
                'name': student[1],
                'surname': student[2],
                'student_number': student_number
            }, None)
            
            # Soft delete - mark as inactive instead of deleting
            cur.execute("UPDATE students SET active = FALSE WHERE id = %s", (student_id,))
            
            # Archive student directory
            student_dir = os.path.join('dataset', student_number)
            archived_dir = os.path.join('dataset', f"archived_{student_number}")
            if os.path.exists(student_dir):
                os.rename(student_dir, archived_dir)
            
            conn.commit()
            flash(f'Student {student[1]} {student[2]} archived successfully! Attendance records preserved.', 'success')
        else:
            flash('Student not found!', 'danger')
    
    except Exception as e:
        conn.rollback()
        flash(f'Error archiving student: {str(e)}', 'danger')
    
    cur.close()
    conn.close()
    return redirect(url_for('add_student'))

@app.route('/admin/add_venue', methods=['GET', 'POST'])
@login_required
def add_venue():
    if current_user.user_type != 'admin':
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    if request.method == 'POST':
        name = request.form['name']
        capacity = int(request.form['capacity'])
        camera1_url = request.form['camera1_url']
        camera2_url = request.form['camera2_url']
        camera3_url = request.form['camera3_url']
        
        try:
            cur.execute("""
                INSERT INTO venues (name, capacity, camera1_url, camera2_url, camera3_url) 
                VALUES (%s, %s, %s, %s, %s)
            """, (name, capacity, camera1_url, camera2_url, camera3_url))
            conn.commit()
            
            # LOG ACTIVITY - Add this after commit
            cur.execute("SELECT id FROM venues WHERE name = %s", (name,))
            venue_id = cur.fetchone()[0]
            log_activity('CREATE', 'venues', venue_id, None, {
                'name': name,
                'capacity': capacity,
                'cameras': [camera1_url, camera2_url, camera3_url]
            })
            
            flash('Venue added successfully!', 'success')
        except Exception as e:
            flash(f'Error adding venue: {str(e)}', 'danger')
        
        return redirect(url_for('add_venue'))
    
    # Get all venues for display
    cur.execute("SELECT * FROM venues ORDER BY name")
    venues = cur.fetchall()
    cur.close()
    conn.close()
    
    return render_template('admin/add_venue.html', venues=venues)

@app.route('/admin/view_venues')
@login_required
def view_venues():
    if current_user.user_type != 'admin':
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))
    
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM venues ORDER BY name")
    venues = cur.fetchall()
    cur.close()
    conn.close()
    
    return render_template('admin/view_venues.html', venues=venues)

@app.route('/admin/delete_venue/<int:venue_id>')
@login_required
def delete_venue(venue_id):
    if current_user.user_type != 'admin':
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    try:
        # Get venue name
        cur.execute("SELECT name FROM venues WHERE id = %s", (venue_id,))
        venue_name = cur.fetchone()[0]
        
        # LOG ACTIVITY - Add this before update
        cur.execute("SELECT name, capacity, camera1_url, camera2_url, camera3_url FROM venues WHERE id = %s", (venue_id,))
        venue_data = cur.fetchone()
        if venue_data:
            log_activity('DELETE', 'venues', venue_id, {
                'name': venue_data[0],
                'capacity': venue_data[1],
                'cameras': [venue_data[2], venue_data[3], venue_data[4]]
            }, None)
        
        # Mark venue as inactive instead of deleting
        cur.execute("UPDATE venues SET active = FALSE WHERE id = %s", (venue_id,))
        conn.commit()
        
        flash(f'Venue "{venue_name}" marked as inactive. All attendance records preserved.', 'success')
            
    except Exception as e:
        conn.rollback()
        flash(f'Error deleting venue: {str(e)}', 'danger')
    
    finally:
        cur.close()
        conn.close()
    
    return redirect(url_for('add_venue'))

@app.route('/admin/manage_sessions')
@login_required
def manage_sessions():
    if current_user.user_type != 'admin':
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    # Get all active sessions with details
    cur.execute("""
        SELECT s.id, m.name as module_name, v.name as venue_name, 
               l.name || ' ' || l.surname as lecturer_name,
               s.session_start, s.is_active,
               COUNT(a.id) as attendance_count
        FROM attendance_sessions s
        JOIN modules m ON s.module_id = m.id
        JOIN venues v ON s.venue_id = v.id
        JOIN lecturers l ON s.lecturer_id = l.id
        LEFT JOIN attendance a ON s.id = a.session_id
        GROUP BY s.id, m.name, v.name, l.name, l.surname, s.session_start, s.is_active
        ORDER BY s.session_start DESC
    """)
    sessions = cur.fetchall()
    
    cur.close()
    conn.close()
    
    return render_template('admin/manage_sessions.html', sessions=sessions)

@app.route('/admin/force_stop_session/<int:session_id>')
@login_required
def force_stop_session(session_id):
    if current_user.user_type != 'admin':
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    try:
        cur.execute("""
            UPDATE attendance_sessions 
            SET is_active = FALSE, session_end = CURRENT_TIMESTAMP 
            WHERE id = %s
        """, (session_id,))
        conn.commit()
        
        # Clear session memory
        clear_session_memory(session_id)
        
        flash('Session stopped successfully!', 'success')
    except Exception as e:
        flash(f'Error stopping session: {str(e)}', 'danger')
    
    cur.close()
    conn.close()
    return redirect(url_for('manage_sessions'))

@app.route('/admin/add_lecturer', methods=['GET', 'POST'])
@login_required
def add_lecturer():
    if current_user.user_type != 'admin':
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    if request.method == 'POST':
        name = request.form['name']
        surname = request.form['surname']
        email = request.form['email'].strip()
        password = request.form['password']
        confirm_password = request.form['confirm_password']
        module_ids = request.form.getlist('modules')
        
        if password != confirm_password:
            flash('Passwords do not match!', 'danger')
            return redirect(url_for('add_lecturer'))
        
        try:
            # Check if email already exists
            cur.execute("SELECT id FROM users WHERE email = %s", (email,))
            existing_user = cur.fetchone()
            
            if existing_user:
                flash('Email already exists!', 'danger')
                return redirect(url_for('add_lecturer'))
            
            # Create user account
            password_hash = generate_password_hash(password, method='pbkdf2:sha256')
            cur.execute(
                "INSERT INTO users (email, password_hash, user_type) VALUES (%s, %s, %s) RETURNING id",
                (email, password_hash, 'lecturer')
            )
            user_id = cur.fetchone()[0]
            
            # Create lecturer profile
            cur.execute(
                "INSERT INTO lecturers (user_id, name, surname, email) VALUES (%s, %s, %s, %s) RETURNING id",
                (user_id, name, surname, email)
            )
            lecturer_id = cur.fetchone()[0]
            
            # Assign modules
            for module_id in module_ids:
                cur.execute(
                    "INSERT INTO lecturer_modules (lecturer_id, module_id) VALUES (%s, %s)",
                    (lecturer_id, module_id)
                )
            
            conn.commit()
            
            # LOG ACTIVITY - Add this after commit
            log_activity('CREATE', 'lecturers', lecturer_id, None, {
                'name': name,
                'surname': surname,
                'email': email,
                'modules': module_ids
            })
            
            flash('Lecturer added successfully!', 'success')
            
        except psycopg2.IntegrityError as e:
            conn.rollback()
            flash('Email already exists!', 'danger')
        except Exception as e:
            conn.rollback()
            flash(f'Error adding lecturer: {str(e)}', 'danger')
        
        return redirect(url_for('add_lecturer'))
    
    # Get modules for the form and lecturers for display
    cur.execute("SELECT * FROM modules ORDER BY name")
    modules = cur.fetchall()
    
    cur.execute("""
        SELECT l.*, u.email 
        FROM lecturers l 
        JOIN users u ON l.user_id = u.id 
        ORDER BY l.surname, l.name
    """)
    lecturers = cur.fetchall()
    
    cur.close()
    conn.close()
    
    return render_template('admin/add_lecturer.html', modules=modules, lecturers=lecturers)

@app.route('/admin/manage_lecturers')
@login_required
def manage_lecturers():
    if current_user.user_type != 'admin':
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    cur.execute("""
        SELECT l.*, u.email, 
               (SELECT COUNT(*) FROM lecturer_modules WHERE lecturer_id = l.id) as module_count,
               l.created_at
        FROM lecturers l 
        JOIN users u ON l.user_id = u.id 
        ORDER BY l.surname, l.name
    """)
    lecturers = cur.fetchall()
    
    cur.close()
    conn.close()
    
    return render_template('admin/manage_lecturers.html', lecturers=lecturers)

@app.route('/admin/delete_lecturer/<int:lecturer_id>')
@login_required
def delete_lecturer(lecturer_id):
    if current_user.user_type != 'admin':
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    try:
        # Get user_id first
        cur.execute("SELECT user_id FROM lecturers WHERE id = %s", (lecturer_id,))
        result = cur.fetchone()
        
        if result:
            user_id = result[0]
            
            # LOG ACTIVITY - Add this before deletion
            cur.execute("SELECT name, surname, email FROM lecturers WHERE id = %s", (lecturer_id,))
            lecturer_data = cur.fetchone()
            if lecturer_data:
                log_activity('DELETE', 'lecturers', lecturer_id, {
                    'name': lecturer_data[0],
                    'surname': lecturer_data[1],
                    'email': lecturer_data[2]
                }, None)
            
            cur.execute("DELETE FROM lecturer_modules WHERE lecturer_id = %s", (lecturer_id,))
            cur.execute("DELETE FROM lecturers WHERE id = %s", (lecturer_id,))
            cur.execute("DELETE FROM users WHERE id = %s", (user_id,))
            conn.commit()
            flash('Lecturer deleted successfully!', 'success')
        else:
            flash('Lecturer not found!', 'danger')
    
    except Exception as e:
        flash(f'Error deleting lecturer: {str(e)}', 'danger')
    
    cur.close()
    conn.close()
    return redirect(url_for('add_lecturer'))

# Lecturer Routes
@app.route('/lecturer/dashboard')
@login_required
def lecturer_dashboard():
    if current_user.user_type != 'lecturer':
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    # Get lecturer info
    cur.execute("SELECT id FROM lecturers WHERE user_id = %s", (current_user.id,))
    lecturer = cur.fetchone()
    
    if not lecturer:
        flash('Lecturer profile not found.', 'danger')
        return redirect(url_for('logout'))
    
    lecturer_id = lecturer[0]
    
    # Get lecturer's modules
    cur.execute("""
        SELECT m.id, m.name, m.code 
        FROM modules m 
        JOIN lecturer_modules lm ON m.id = lm.module_id 
        WHERE lm.lecturer_id = %s
    """, (lecturer_id,))
    modules = cur.fetchall()
    
    # Get recent attendance sessions
    cur.execute("""
        SELECT s.id, m.name, v.name, s.session_start, s.is_active
        FROM attendance_sessions s
        JOIN modules m ON s.module_id = m.id
        JOIN venues v ON s.venue_id = v.id
        WHERE s.lecturer_id = %s
        ORDER BY s.session_start DESC
        LIMIT 5
    """, (lecturer_id,))
    recent_sessions = cur.fetchall()
    
    cur.close()
    conn.close()
    
    return render_template('lecturer/dashboard.html', 
                         modules=modules, 
                         recent_sessions=recent_sessions)

@app.route('/lecturer/take_attendance', methods=['GET', 'POST'])
@login_required
def take_attendance():
    if current_user.user_type != 'lecturer':
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    # Get lecturer info
    cur.execute("SELECT id FROM lecturers WHERE user_id = %s", (current_user.id,))
    lecturer = cur.fetchone()
    lecturer_id = lecturer[0]
    
    # Get lecturer's modules
    cur.execute("""
        SELECT m.id, m.name, m.code 
        FROM modules m 
        JOIN lecturer_modules lm ON m.id = lm.module_id 
        WHERE lm.lecturer_id = %s
    """, (lecturer_id,))
    modules = cur.fetchall()
    
    # Get all venues with camera info
    cur.execute("SELECT id, name, camera1_url, camera2_url, camera3_url FROM venues WHERE active = TRUE ORDER BY name")
    venues_data = cur.fetchall()
    venues = [{'id': row[0], 'name': row[1], 'cameras': [row[2], row[3], row[4]]} for row in venues_data]
    
    cur.close()
    conn.close()
    
    return render_template('lecturer/take_attendance.html', modules=modules, venues=venues)

@app.route('/lecturer/attendance_details')
@login_required
def attendance_details():
    if current_user.user_type != 'lecturer':
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))
    
    return render_template('lecturer/attendance_details.html')

@app.route('/lecturer/generate_report', methods=['GET', 'POST'])
@login_required
def generate_report():
    if current_user.user_type != 'lecturer':
        flash('Access denied.', 'danger')
        return redirect(url_for('index'))
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    # Get lecturer's modules
    cur.execute("SELECT id FROM lecturers WHERE user_id = %s", (current_user.id,))
    lecturer = cur.fetchone()
    lecturer_id = lecturer[0]
    
    cur.execute("""
        SELECT m.id, m.name, m.code 
        FROM modules m 
        JOIN lecturer_modules lm ON m.id = lm.module_id 
        WHERE lm.lecturer_id = %s
    """, (lecturer_id,))
    modules = cur.fetchall()
    
    if request.method == 'POST':
        module_id = request.form['module_id']
        start_date = request.form['start_date']
        end_date = request.form['end_date']
        
        # Get module info
        cur.execute("SELECT name, code FROM modules WHERE id = %s", (module_id,))
        module_info = cur.fetchone()
        
        # Get total sessions held in the period
        cur.execute("""
            SELECT COUNT(DISTINCT id) FROM attendance_sessions 
            WHERE module_id = %s 
            AND session_start BETWEEN %s AND %s
            AND is_active = FALSE
        """, (module_id, start_date, end_date))
        total_sessions_held = cur.fetchone()[0]
        
        # Get attendance data
        query = """
        SELECT s.name, s.surname, s.student_number, COUNT(DISTINCT a.session_id) as sessions_attended
        FROM students s
        JOIN student_modules sm ON s.id = sm.student_id
        LEFT JOIN attendance a ON s.id = a.student_id AND a.module_id = %s 
        AND a.timestamp BETWEEN %s AND %s
        WHERE sm.module_id = %s AND s.active = TRUE
        GROUP BY s.id, s.name, s.surname, s.student_number
        """
        cur.execute(query, (module_id, start_date, end_date, module_id))
        attendance_data = cur.fetchall()
        
        # Calculate DP%
        cur.execute("SELECT dp_percentage FROM modules WHERE id = %s", (module_id,))
        result = cur.fetchone()
        dp_requirement = result[0] if result else 0
        
        # Create CSV
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(['UKZN EECE Attendance Report'])
        writer.writerow(['Module:', module_info[0], 'Code:', module_info[1]])
        writer.writerow(['Period:', start_date, 'to', end_date])
        writer.writerow(['Total Sessions Held:', total_sessions_held])
        writer.writerow(['DP Requirement:', f"{dp_requirement}%"])
        writer.writerow([])
        writer.writerow(['Name', 'Surname', 'Student Number', 'Sessions Attended', 'DP%'])
        
        for student in attendance_data:
            sessions_attended = student[3]
            dp_percentage = (sessions_attended / total_sessions_held * 100) if total_sessions_held > 0 else 0
            
            writer.writerow([
                student[0], student[1], student[2], 
                sessions_attended, 
                f"{dp_percentage:.2f}%",
            ])
        
        return send_file(
            io.BytesIO(output.getvalue().encode('utf-8')),
            mimetype='text/csv',
            as_attachment=True,
            download_name=f'attendance_report_{module_info[1]}_{start_date}_to_{end_date}.csv'
        )
    
    cur.close()
    conn.close()
    
    return render_template('lecturer/generate_report.html', modules=modules)

# Common Routes
@app.route('/train_system')
@login_required
def train_system():
    try:
        if not os.path.exists('dataset') or not os.listdir('dataset'):
            return jsonify({
                'status': 'error', 
                'message': 'No students registered. Please add students first.'
            })
        
        success = generate_embeddings('dataset')
        if success:
            # Update student trained status
            conn = get_db_connection()
            cur = conn.cursor()
            cur.execute("UPDATE students SET trained = TRUE WHERE active = TRUE")
            conn.commit()
            cur.close()
            conn.close()
            
            return jsonify({
                'status': 'success', 
                'message': f'System trained successfully! Processed {success} student(s).'
            })
        else:
            return jsonify({
                'status': 'error', 
                'message': 'No faces found in dataset. Please add student images.'
            })
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)})

@app.route('/test_system')
@login_required
def test_system():
    return render_template('test_system.html')

# API Routes
@app.route('/api/check_training')
@login_required
def check_training():
    """Check training status for the system"""
    trained = os.path.exists('embeddings.pkl')
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    # Count trained students
    cur.execute("SELECT COUNT(*) FROM students WHERE trained = TRUE AND active = TRUE")
    trained_count = cur.fetchone()[0]
    
    # Count total active students
    cur.execute("SELECT COUNT(*) FROM students WHERE active = TRUE")
    total_students = cur.fetchone()[0]
    
    cur.close()
    conn.close()
    
    return jsonify({
        'trained': trained,
        'trained_count': trained_count,
        'total_students': total_students
    })

# NEW: RTSP Frame Capture API
@app.route('/api/get_rtsp_frame', methods=['POST'])
@login_required
def get_rtsp_frame():
    """Get frame from RTSP stream for face recognition"""
    data = request.get_json()
    rtsp_url = data.get('rtsp_url')
    camera_index = data.get('camera_index', 0)
    
    if not rtsp_url:
        return jsonify({'error': 'RTSP URL required'})
    
    try:
        # Get RTSP stream
        stream = rtsp_manager.get_stream(rtsp_url, camera_index)
        
        if not stream or not stream.is_active():
            return jsonify({'error': 'RTSP stream not available'})
        
        # Get frame
        frame = stream.get_frame()
        
        if frame is None:
            return jsonify({'error': 'No frame available from RTSP stream'})
        
        # Encode frame as JPEG
        ret, buffer = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
        
        if not ret:
            return jsonify({'error': 'Failed to encode frame'})
        
        # Convert to base64 for JSON response
        frame_base64 = base64.b64encode(buffer).decode('utf-8')
        
        return jsonify({
            'status': 'success',
            'frame': frame_base64,
            'timestamp': datetime.now().isoformat()
        })
        
    except Exception as e:
        return jsonify({'error': f'RTSP frame capture error: {str(e)}'})

# NEW: RTSP Face Recognition API
@app.route('/api/recognize_face_rtsp', methods=['POST'])
@login_required
def recognize_face_rtsp():
    """Recognize faces from RTSP stream frame"""
    data = request.get_json()
    rtsp_url = data.get('rtsp_url')
    session_id = data.get('session_id')
    module_id = data.get('module_id')
    camera_index = data.get('camera_index', 0)
    
    if not rtsp_url:
        return jsonify({'error': 'RTSP URL required'})
    
    if not os.path.exists('embeddings.pkl'):
        return jsonify({'error': 'System not trained. Please train first.'})
    
    if not face_app_attendance:
        return jsonify({'error': 'Face recognition model not loaded'})
    
    try:
        # Get frame from RTSP stream
        stream = rtsp_manager.get_stream(rtsp_url, camera_index)
        
        if not stream or not stream.is_active():
            return jsonify({'error': 'RTSP stream not available'})
        
        frame = stream.get_frame()
        
        if frame is None:
            return jsonify({'error': 'No frame available from RTSP stream'})
        
        # Continue with face recognition logic
        with open('embeddings.pkl', 'rb') as f:
            embeddings_data = pickle.load(f)
        
        # Detect faces
        faces = face_app_attendance.get(frame)
        results = []
        
        conn = get_db_connection()
        cur = conn.cursor()
        
        # Verify session is active and get module info
        if session_id and module_id:
            cur.execute("""
                SELECT s.is_active, m.id, m.name 
                FROM attendance_sessions s 
                JOIN modules m ON s.module_id = m.id 
                WHERE s.id = %s
            """, (session_id,))
            session_info = cur.fetchone()
            
            if not session_info or not session_info[0]:
                cur.close()
                conn.close()
                return jsonify({'error': 'Session not found or not active'})
        
        for face in faces:
            embedding = face.normed_embedding
            bbox = face.bbox.astype(int)
            
            # Find best match
            best_match = None
            best_similarity = 0
            best_student_number = None
            
            for student_number, student_data in embeddings_data.items():
                for stored_embedding in student_data['embeddings']:
                    similarity = 1 - cosine(embedding, stored_embedding)
                    if similarity > best_similarity and similarity > 0.4:
                        best_similarity = similarity
                        best_match = student_data['name']
                        best_student_number = student_number
            
            if best_match and best_student_number:
                if session_id and module_id:
                    # Attendance mode with session/module validation
                    cur.execute("""
                        SELECT s.id, s.name, s.surname, s.email,
                               EXISTS(
                                   SELECT 1 FROM student_modules sm 
                                   WHERE sm.student_id = s.id AND sm.module_id = %s
                               ) as is_registered_for_this_module,
                               EXISTS(
                                   SELECT 1 FROM attendance a 
                                   WHERE a.student_id = s.id AND a.session_id = %s
                               ) as already_marked
                        FROM students s 
                        WHERE s.student_number = %s AND s.active = TRUE
                    """, (module_id, session_id, best_student_number))
                    
                    student_info = cur.fetchone()
                    
                    if student_info:
                        student_id, name, surname, email, is_registered, already_marked = student_info
                        
                        # Get student modules
                        cur.execute("""
                            SELECT m.name, m.code 
                            FROM modules m
                            JOIN student_modules sm ON m.id = sm.module_id
                            JOIN students s ON sm.student_id = s.id
                            WHERE s.student_number = %s
                        """, (best_student_number,))
                        all_modules = cur.fetchall()
                        
                        # Determine status
                        if is_registered:
                            if already_marked:
                                box_color = "yellow"
                                status = "already_marked"
                            else:
                                box_color = "green"
                                status = "recognized_registered"
                        else:
                            box_color = "orange"
                            status = "recognized_not_registered"
                        
                        results.append({
                            'name': name,
                            'surname': surname,
                            'student_number': best_student_number,
                            'email': email,
                            'modules': [{'name': m[0], 'code': m[1]} for m in all_modules],
                            'confidence': float(best_similarity),
                            'bbox': bbox.tolist(),
                            'already_marked': already_marked,
                            'is_registered': is_registered,
                            'box_color': box_color,
                            'status': status,
                            'source': 'rtsp'
                        })
                else:
                    # Test mode - just return recognition results
                    cur.execute("""
                        SELECT s.id, s.name, s.surname, s.email 
                        FROM students s 
                        WHERE s.student_number = %s AND s.active = TRUE
                    """, (best_student_number,))
                    student_info = cur.fetchone()
                    
                    if student_info:
                        cur.execute("""
                            SELECT m.name, m.code 
                            FROM modules m
                            JOIN student_modules sm ON m.id = sm.module_id
                            JOIN students s ON sm.student_id = s.id
                            WHERE s.student_number = %s
                        """, (best_student_number,))
                        modules = cur.fetchall()
                        
                        results.append({
                            'name': student_info[1],
                            'surname': student_info[2],
                            'student_number': best_student_number,
                            'email': student_info[3],
                            'modules': [{'name': m[0], 'code': m[1]} for m in modules],
                            'confidence': float(best_similarity),
                            'bbox': bbox.tolist(),
                            'already_marked': False,
                            'is_test_mode': True,
                            'box_color': 'green',
                            'status': 'recognized_registered',
                            'source': 'rtsp'
                        })
        
        cur.close()
        conn.close()
        
        return jsonify({'faces': results})
        
    except Exception as e:
        return jsonify({'error': str(e)})

@app.route('/api/recognize_face', methods=['POST'])
@login_required
def recognize_face():
    """Recognize faces in uploaded image with optional module validation"""
    if 'image' not in request.files:
        return jsonify({'error': 'No image provided'})
    
    session_id = request.form.get('session_id')
    module_id = request.form.get('module_id')
    is_test_mode = request.form.get('test_mode', 'false').lower() == 'true'
    
    if not os.path.exists('embeddings.pkl'):
        return jsonify({'error': 'System not trained. Please train first.'})
    
    if not face_app_attendance:
        return jsonify({'error': 'Face recognition model not loaded'})
    
    try:
        # Load embeddings
        with open('embeddings.pkl', 'rb') as f:
            embeddings_data = pickle.load(f)
        
        # Read image
        file = request.files['image']
        img_array = np.frombuffer(file.read(), np.uint8)
        img = cv2.imdecode(img_array, cv2.IMREAD_COLOR)
        
        if img is None:
            return jsonify({'error': 'Invalid image'})
        
        # Detect faces using attendance model (1280x1280)
        faces = face_app_attendance.get(img)
        results = []
        
        conn = get_db_connection()
        cur = conn.cursor()
        
        # For test mode, skip session/module validation
        if is_test_mode:
            # Test mode - just recognize faces without session/module checks
            for face in faces:
                embedding = face.normed_embedding
                bbox = face.bbox.astype(int)
                
                # Find best match
                best_match = None
                best_similarity = 0
                best_student_number = None
                
                for student_number, student_data in embeddings_data.items():
                    for stored_embedding in student_data['embeddings']:
                        similarity = 1 - cosine(embedding, stored_embedding)
                        if similarity > best_similarity and similarity > 0.4:
                            best_similarity = similarity
                            best_match = student_data['name']
                            best_student_number = student_number
                
                if best_match and best_student_number:
                    # Get student info from database
                    cur.execute("""
                        SELECT s.id, s.name, s.surname, s.email 
                        FROM students s 
                        WHERE s.student_number = %s AND s.active = TRUE
                    """, (best_student_number,))
                    student_info = cur.fetchone()
                    
                    if student_info:
                        # Get student modules for display
                        cur.execute("""
                            SELECT m.name, m.code 
                            FROM modules m
                            JOIN student_modules sm ON m.id = sm.module_id
                            JOIN students s ON sm.student_id = s.id
                            WHERE s.student_number = %s
                        """, (best_student_number,))
                        modules = cur.fetchall()
                        
                        results.append({
                            'name': student_info[1],
                            'surname': student_info[2],
                            'student_number': best_student_number,
                            'email': student_info[3],
                            'modules': [{'name': m[0], 'code': m[1]} for m in modules],
                            'confidence': float(best_similarity),
                            'bbox': bbox.tolist(),
                            'already_marked': False,
                            'is_test_mode': True,
                            'box_color': 'green',
                            'status': 'recognized_registered'
                        })
                    else:
                        # Student not found in database
                        results.append({
                            'name': 'Not Registered',
                            'surname': '',
                            'student_number': best_student_number,
                            'email': '',
                            'modules': [],
                            'confidence': float(best_similarity),
                            'bbox': bbox.tolist(),
                            'already_marked': False,
                            'is_test_mode': True,
                            'box_color': 'orange',
                            'status': 'recognized_not_registered'
                        })
                else:
                    # Unknown face
                    results.append({
                        'name': 'Unknown',
                        'surname': '',
                        'student_number': '',
                        'email': '',
                        'modules': [],
                        'confidence': 0,
                        'bbox': bbox.tolist(),
                        'already_marked': False,
                        'is_test_mode': True,
                        'box_color': 'red',
                        'status': 'unknown'
                    })
        
        else:
            # Normal mode - with strict session/module validation
            if not session_id or not module_id:
                cur.close()
                conn.close()
                return jsonify({'error': 'Session ID and Module ID required for attendance mode'})
            
            # Verify session is active and get module info
            cur.execute("""
                SELECT s.is_active, m.id, m.name 
                FROM attendance_sessions s 
                JOIN modules m ON s.module_id = m.id 
                WHERE s.id = %s
            """, (session_id,))
            session_info = cur.fetchone()
            
            if not session_info or not session_info[0]:
                cur.close()
                conn.close()
                return jsonify({'error': 'Session not found or not active'})
            
            for face in faces:
                embedding = face.normed_embedding
                bbox = face.bbox.astype(int)
                
                # Find best match
                best_match = None
                best_similarity = 0
                best_student_number = None
                
                for student_number, student_data in embeddings_data.items():
                    for stored_embedding in student_data['embeddings']:
                        similarity = 1 - cosine(embedding, stored_embedding)
                        if similarity > best_similarity and similarity > 0.4:
                            best_similarity = similarity
                            best_match = student_data['name']
                            best_student_number = student_number
                
                if best_match and best_student_number:
                    # Check if student is registered for this specific module
                    cur.execute("""
                        SELECT s.id, s.name, s.surname, s.email,
                               EXISTS(
                                   SELECT 1 FROM student_modules sm 
                                   WHERE sm.student_id = s.id AND sm.module_id = %s
                               ) as is_registered_for_this_module,
                               EXISTS(
                                   SELECT 1 FROM attendance a 
                                   WHERE a.student_id = s.id AND a.session_id = %s
                               ) as already_marked
                        FROM students s 
                        WHERE s.student_number = %s AND s.active = TRUE
                    """, (module_id, session_id, best_student_number))
                    
                    student_info = cur.fetchone()
                    
                    if student_info:
                        student_id, name, surname, email, is_registered, already_marked = student_info
                        
                        # Get ALL student modules for display
                        cur.execute("""
                            SELECT m.name, m.code 
                            FROM modules m
                            JOIN student_modules sm ON m.id = sm.module_id
                            JOIN students s ON sm.student_id = s.id
                            WHERE s.student_number = %s
                        """, (best_student_number,))
                        all_modules = cur.fetchall()
                        
                        # Get CURRENT module info specifically
                        cur.execute("""
                            SELECT m.name, m.code 
                            FROM modules m
                            WHERE m.id = %s
                        """, (module_id,))
                        current_module_info = cur.fetchone()
                        current_module_name = current_module_info[0] if current_module_info else "Unknown Module"
                        current_module_code = current_module_info[1] if current_module_info else "Unknown"
                        
                        # Determine status and box color based on module registration
                        if is_registered:
                            if already_marked:
                                box_color = "yellow"
                                status = "already_marked"
                                message = f"Already marked for {current_module_name}"
                            else:
                                box_color = "green"
                                status = "recognized_registered"
                                message = f"Registered for {current_module_name}"
                        else:
                            box_color = "orange"
                            status = "recognized_not_registered"
                            message = f"Not registered for {current_module_name}"
                        
                        results.append({
                            'name': name,
                            'surname': surname,
                            'student_number': best_student_number,
                            'email': email,
                            'modules': [{'name': m[0], 'code': m[1]} for m in all_modules],
                            'current_module': {
                                'name': current_module_name,
                                'code': current_module_code,
                                'is_registered': is_registered
                            },
                            'confidence': float(best_similarity),
                            'bbox': bbox.tolist(),
                            'already_marked': already_marked,
                            'is_registered': is_registered,
                            'is_test_mode': False,
                            'box_color': box_color,
                            'status': status,
                            'message': message
                        })
                    else:
                        # Student not found in database but recognized
                        results.append({
                            'name': 'Not in System',
                            'surname': '',
                            'student_number': best_student_number,
                            'email': '',
                            'modules': [],
                            'current_module': {'name': '', 'code': '', 'is_registered': False},
                            'confidence': float(best_similarity),
                            'bbox': bbox.tolist(),
                            'already_marked': False,
                            'is_registered': False,
                            'is_test_mode': False,
                            'box_color': 'red',
                            'status': 'not_in_system',
                            'message': 'Student not found in system'
                        })
                else:
                    # Unknown face
                    results.append({
                        'name': 'Unknown',
                        'surname': '',
                        'student_number': '',
                        'email': '',
                        'modules': [],
                        'current_module': {'name': '', 'code': '', 'is_registered': False},
                        'confidence': 0,
                        'bbox': bbox.tolist(),
                        'already_marked': False,
                        'is_registered': False,
                        'is_test_mode': False,
                        'box_color': 'red',
                        'status': 'unknown',
                        'message': 'Face not recognized'
                    })
        
        cur.close()
        conn.close()
        
        return jsonify({'faces': results})
    
    except Exception as e:
        return jsonify({'error': str(e)})
    
@app.route('/api/get_modules')
@login_required
def get_modules():
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM modules ORDER BY name")
    modules = [{'id': row[0], 'name': row[1], 'code': row[2]} for row in cur.fetchall()]
    cur.close()
    conn.close()
    return jsonify(modules)

@app.route('/api/get_venues')
@login_required
def get_venues():
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT id, name, capacity, camera1_url, camera2_url, camera3_url FROM venues WHERE active = TRUE ORDER BY name")
    venues = [{
        'id': row[0], 
        'name': row[1], 
        'capacity': row[2],
        'cameras': [row[3], row[4], row[5]]
    } for row in cur.fetchall()]
    cur.close()
    conn.close()
    return jsonify(venues)

@app.route('/api/get_lecturer_modules')
@login_required
def get_lecturer_modules():
    if current_user.user_type != 'lecturer':
        return jsonify([])
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    cur.execute("SELECT id FROM lecturers WHERE user_id = %s", (current_user.id,))
    lecturer = cur.fetchone()
    
    if not lecturer:
        cur.close()
        conn.close()
        return jsonify([])
    
    lecturer_id = lecturer[0]
    
    cur.execute("""
        SELECT m.id, m.name, m.code 
        FROM modules m 
        JOIN lecturer_modules lm ON m.id = lm.module_id 
        WHERE lm.lecturer_id = %s
    """, (lecturer_id,))
    modules = [{'id': row[0], 'name': row[1], 'code': row[2]} for row in cur.fetchall()]
    
    cur.close()
    conn.close()
    return jsonify(modules)

@app.route('/api/start_attendance', methods=['POST'])
@login_required
def api_start_attendance():
    if current_user.user_type != 'lecturer':
        return jsonify({'status': 'error', 'message': 'Access denied'})
    
    data = request.get_json()
    module_id = data.get('module_id')
    venue_id = data.get('venue_id')
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    # Get lecturer ID
    cur.execute("SELECT id FROM lecturers WHERE user_id = %s", (current_user.id,))
    lecturer = cur.fetchone()
    lecturer_id = lecturer[0]
    
    # Start new session
    cur.execute("""
        INSERT INTO attendance_sessions (module_id, venue_id, lecturer_id, is_active) 
        VALUES (%s, %s, %s, %s) RETURNING id
    """, (module_id, venue_id, lecturer_id, True))
    session_id = cur.fetchone()[0]
    conn.commit()
    
    # Get session details
    cur.execute("""
        SELECT m.name, v.name, v.camera1_url, v.camera2_url, v.camera3_url
        FROM attendance_sessions s
        JOIN modules m ON s.module_id = m.id
        JOIN venues v ON s.venue_id = v.id
        WHERE s.id = %s
    """, (session_id,))
    session_details = cur.fetchone()
    
    cur.close()
    conn.close()
    
    # Initialize session tracking
    with session_lock:
        marked_students_this_session[session_id] = set()
    
    return jsonify({
        'status': 'success',
        'session_id': session_id,
        'module_name': session_details[0],
        'venue_name': session_details[1],
        'cameras': [session_details[2], session_details[3], session_details[4]]
    })

@app.route('/api/stop_attendance', methods=['POST'])
@login_required
def api_stop_attendance():
    if current_user.user_type != 'lecturer':
        return jsonify({'status': 'error', 'message': 'Access denied'})
    
    data = request.get_json()
    session_id = data.get('session_id')
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    # Get lecturer ID
    cur.execute("SELECT id FROM lecturers WHERE user_id = %s", (current_user.id,))
    lecturer = cur.fetchone()
    lecturer_id = lecturer[0]
    
    # Stop session
    cur.execute("""
        UPDATE attendance_sessions 
        SET is_active = FALSE, session_end = CURRENT_TIMESTAMP 
        WHERE id = %s AND lecturer_id = %s
    """, (session_id, lecturer_id))
    conn.commit()
    
    # Clear session memory and RTSP streams
    clear_session_memory(session_id)
    rtsp_manager.stop_all()
    
    cur.close()
    conn.close()
    
    return jsonify({'status': 'success', 'message': 'Attendance session stopped'})

@app.route('/api/get_attendance_stats')
@login_required
def get_attendance_stats():
    module_id = request.args.get('module_id')
    
    if not module_id:
        return jsonify({'error': 'Module ID required'})
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    try:
        # Get module DP requirement
        cur.execute("SELECT dp_percentage FROM modules WHERE id = %s", (module_id,))
        result = cur.fetchone()
        dp_requirement = result[0] if result else 75.0
        
        # Get total sessions held for this module in current month
        cur.execute("""
            SELECT COUNT(DISTINCT id) FROM attendance_sessions 
            WHERE module_id = %s 
            AND session_start >= date_trunc('month', CURRENT_DATE)
            AND is_active = FALSE
        """, (module_id,))
        total_sessions_result = cur.fetchone()
        total_sessions_held = total_sessions_result[0] if total_sessions_result else 0
        
        # Get all students registered for this module
        cur.execute("""
            SELECT s.id, s.name, s.surname, s.student_number
            FROM students s
            JOIN student_modules sm ON s.id = sm.student_id
            WHERE sm.module_id = %s AND s.active = TRUE
            ORDER BY s.surname, s.name
        """, (module_id,))
        registered_students = cur.fetchall()
        
        # Get attendance counts for each student
        attendance_stats = []
        for student in registered_students:
            student_id = student[0]
            
            cur.execute("""
                SELECT COUNT(DISTINCT a.session_id) 
                FROM attendance a
                WHERE a.student_id = %s 
                AND a.module_id = %s
                AND a.timestamp >= date_trunc('month', CURRENT_DATE)
            """, (student_id, module_id))
            
            sessions_attended = cur.fetchone()[0] or 0
            
            attendance_stats.append({
                'id': student_id,
                'name': student[1],
                'surname': student[2],
                'student_number': student[3],
                'sessions_attended': sessions_attended
            })
        
        # Format data for charts
        labels = [f"{s['name']} {s['surname']}" for s in attendance_stats]
        sessions_attended = [s['sessions_attended'] for s in attendance_stats]
        
        # Calculate percentages
        dp_percentages = []
        
        for stat in attendance_stats:
            attended = stat['sessions_attended']
            if total_sessions_held > 0:
                dp_percent = (attended / total_sessions_held) * 100
            else:
                dp_percent = 0
            
            dp_percentages.append(round(dp_percent, 1))
        
        cur.close()
        conn.close()
        
        return jsonify({
            'labels': labels,
            'sessions_attended': sessions_attended,
            'dp_percentages': dp_percentages,
            'total_sessions_held': total_sessions_held,
            'dp_requirement': dp_requirement,
            'success': True
        })
    
    except Exception as e:
        cur.close()
        conn.close()
        return jsonify({'error': str(e), 'success': False})

@app.route('/api/get_active_sessions')
@login_required
def get_active_sessions():
    conn = get_db_connection()
    cur = conn.cursor()
    
    cur.execute("""
        SELECT s.id, m.name, v.name, s.session_start
        FROM attendance_sessions s
        JOIN modules m ON s.module_id = m.id
        JOIN venues v ON s.venue_id = v.id
        WHERE s.is_active = TRUE
        ORDER BY s.session_start DESC
    """)
    active_sessions = cur.fetchall()
    
    cur.close()
    conn.close()
    
    return jsonify([{
        'id': session[0],
        'module': session[1],
        'venue': session[2],
        'start_time': session[3].strftime('%Y-%m-%d %H:%M:%S')
    } for session in active_sessions])

@app.route('/api/mark_attendance', methods=['POST'])
@login_required
def mark_attendance():
    """Mark attendance for a recognized student and send email notification"""
    data = request.json
    student_number = data.get('student_number')
    session_id = data.get('session_id')
    module_id = data.get('module_id')
    
    if not all([student_number, session_id, module_id]):
        return jsonify({'status': 'error', 'message': 'Missing required data'})
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    try:
        # FIRST CHECK: Verify student is registered for this module
        cur.execute("""
            SELECT EXISTS(
                SELECT 1 FROM student_modules sm 
                JOIN students s ON sm.student_id = s.id 
                WHERE s.student_number = %s AND sm.module_id = %s
            ) as is_registered
        """, (student_number, module_id))
        
        is_registered = cur.fetchone()[0]
        
        if not is_registered:
            return jsonify({
                'status': 'error',
                'message': 'Student is not registered for this module'
            })
        
        # SECOND CHECK: Check if student already marked in this session
        cur.execute("""
            SELECT a.id FROM attendance a
            JOIN students s ON a.student_id = s.id
            WHERE s.student_number = %s AND a.session_id = %s
        """, (student_number, session_id))
        
        existing_attendance = cur.fetchone()
        
        if existing_attendance:
            return jsonify({
                'status': 'info',
                'message': 'Attendance already marked for this session'
            })
        
        # Get student ID and info
        cur.execute("SELECT id, name, surname, email FROM students WHERE student_number = %s AND active = TRUE", (student_number,))
        student = cur.fetchone()
        
        if not student:
            return jsonify({'status': 'error', 'message': 'Student not found'})
        
        student_id, student_name, student_surname, student_email = student
        
        # Get module info
        cur.execute("SELECT name, code, dp_percentage FROM modules WHERE id = %s", (module_id,))
        module_info = cur.fetchone()
        module_name, module_code, dp_requirement = module_info
        
        # Get session info
        cur.execute("""
            SELECT v.name, l.name, l.surname 
            FROM attendance_sessions s
            JOIN venues v ON s.venue_id = v.id
            JOIN lecturers l ON s.lecturer_id = l.id
            WHERE s.id = %s
        """, (session_id,))
        session_info = cur.fetchone()
        venue_name, lecturer_name, lecturer_surname = session_info
        
        # Calculate current DP statistics
        # Generate digital signature
        attendance_data = {
            'student_id': student_id,
            'module_id': module_id,
            'session_id': session_id,
            'timestamp': datetime.now().isoformat()
        }
        signature = generate_digital_signature(attendance_data)

        # Insert attendance record
        cur.execute("""
            INSERT INTO attendance (student_id, module_id, session_id, signature) 
            VALUES (%s, %s, %s, %s)
        """, (student_id, module_id, session_id, signature))
        conn.commit()

        cur.execute("""
            SELECT COUNT(DISTINCT s.id) as total_sessions,
                   COUNT(DISTINCT a.session_id) as attended_sessions
            FROM attendance_sessions s
            LEFT JOIN attendance a ON s.id = a.session_id AND a.student_id = %s AND a.module_id = %s
            WHERE s.module_id = %s 
            AND s.session_start >= date_trunc('month', CURRENT_DATE)
            AND s.is_active = FALSE
        """, (student_id, module_id, module_id))
        
        stats = cur.fetchone()
        total_sessions = stats[0] or 0
        attended_sessions = stats[1] or 0

        # Calculate DP percentage
        if total_sessions > 0:
            dp_percentage = (attended_sessions / total_sessions) * 100
        else:
            dp_percentage = 0
        
        # Send attendance confirmation email with DP information
        email_body = f"""
<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <style>
        body {{
            font-family: 'Arial', sans-serif;
            line-height: 1.6;
            color: #333;
            max-width: 600px;
            margin: 0 auto;
            background-color: #f5f5f5;
            padding: 20px;
        }}
        .container {{
            background: white;
            border-radius: 8px;
            box-shadow: 0 2px 10px rgba(0,0,0,0.1);
            overflow: hidden;
        }}
        .header {{
            background: #27ae60;
            color: white;
            padding: 25px;
            text-align: center;
        }}
        .content {{
            padding: 30px;
        }}
        .session-info {{
            background: #f8f9fa;
            padding: 20px;
            border-radius: 6px;
            margin: 20px 0;
        }}
        .info-grid {{
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 15px;
            margin: 15px 0;
        }}
        .info-item {{
            padding: 10px 0;
        }}
        .info-label {{
            font-size: 13px;
            color: #666;
            margin-bottom: 4px;
        }}
        .info-value {{
            font-weight: 600;
            color: #2c3e50;
        }}
        .dp-status {{
            border: 1px solid #ddd;
            border-radius: 6px;
            padding: 20px;
            margin: 25px 0;
        }}
        .stats {{
            display: flex;
            justify-content: space-around;
            text-align: center;
            margin: 20px 0;
        }}
        .stat {{
            padding: 0 15px;
        }}
        .stat-value {{
            font-size: 24px;
            font-weight: 700;
            color: #27ae60;
        }}
        .stat-label {{
            font-size: 13px;
            color: #666;
        }}
        .percentage {{
            text-align: center;
            font-size: 32px;
            font-weight: 700;
            color: #2c3e50;
            margin: 15px 0;
        }}
        .requirement {{
            text-align: center;
            color: #666;
            font-size: 14px;
        }}
        .status {{
            text-align: center;
            margin: 15px 0;
            font-weight: 600;
            color: {'#27ae60' if dp_percentage >= dp_requirement else '#e74c3c'};
        }}
        .footer {{
            background: #34495e;
            color: white;
            text-align: center;
            padding: 20px;
            font-size: 14px;
        }}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h2>Attendance Confirmed</h2>
            <p>UKZN EECE Attendance System</p>
        </div>
        
        <div class="content">
            <p>Dear <strong>{student_name} {student_surname}</strong>,</p>
            
            <p>Your attendance has been successfully recorded.</p>
            
            <div class="session-info">
                <h3 style="margin-top: 0;">Session Details</h3>
                <div class="info-grid">
                    <div class="info-item">
                        <div class="info-label">Module</div>
                        <div class="info-value">{module_name}</div>
                    </div>
                    <div class="info-item">
                        <div class="info-label">Code</div>
                        <div class="info-value">{module_code}</div>
                    </div>
                    <div class="info-item">
                        <div class="info-label">Venue</div>
                        <div class="info-value">{venue_name}</div>
                    </div>
                    <div class="info-item">
                        <div class="info-label">Lecturer</div>
                        <div class="info-value">{lecturer_name} {lecturer_surname}</div>
                    </div>
                </div>
                <div class="info-item">
                    <div class="info-label">Time</div>
                    <div class="info-value">{datetime.now().strftime('%Y-%m-%d at %H:%M')}</div>
                </div>
            </div>
            
            <div class="dp-status">
                <h3 style="text-align: center; margin-top: 0;">DP Status</h3>
                
                <div class="stats">
                    <div class="stat">
                        <div class="stat-value">{attended_sessions}</div>
                        <div class="stat-label">Attended</div>
                    </div>
                    <div class="stat">
                        <div class="stat-value">{total_sessions}</div>
                        <div class="stat-label">Total</div>
                    </div>
                </div>
                
                <div class="percentage">
                    {dp_percentage:.1f}%
                </div>
                
                <div class="requirement">
                    Requirement: {dp_requirement}%
                </div>
                
                <div class="status">
                    {'✓ Meeting requirement' if dp_percentage >= dp_requirement else '✗ Needs improvement'}
                </div>
            </div>
            
            <p><em>DP percentage = (Sessions attended ÷ Total sessions) × 100%</em></p>
        </div>
        
        <div class="footer">
            <p>UKZN EECE Department<br>University of KwaZulu-Natal</p>
        </div>
    </div>
</body>
</html>
"""

        # Send email in background thread
        def send_email_thread():
            if send_email(student_email, f"Attendance Confirmation - {module_code}", email_body):
                print(f"Attendance email sent to {student_email}")
            else:
                print(f"Failed to send attendance email to {student_email}")
        
        Thread(target=send_email_thread).start()
        
        return jsonify({
            'status': 'success',
            'message': f'Attendance marked successfully for {student_name} {student_surname}',
            'dp_percentage': dp_percentage,
            'attended_sessions': attended_sessions,
            'total_sessions': total_sessions
        })
        
    except Exception as e:
        conn.rollback()
        return jsonify({'status': 'error', 'message': str(e)})
    finally:
        cur.close()
        conn.close()

@app.route('/api/get_active_session')
@login_required
def get_active_session():
    if current_user.user_type != 'lecturer':
        return jsonify({'status': 'error', 'message': 'Access denied'})
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    # Get lecturer ID
    cur.execute("SELECT id FROM lecturers WHERE user_id = %s", (current_user.id,))
    lecturer = cur.fetchone()
    lecturer_id = lecturer[0]
    
    # Get active session
    cur.execute("""
        SELECT s.id, m.name, v.name, v.camera1_url, v.camera2_url, v.camera3_url
        FROM attendance_sessions s
        JOIN modules m ON s.module_id = m.id
        JOIN venues v ON s.venue_id = v.id
        WHERE s.lecturer_id = %s AND s.is_active = TRUE
        ORDER BY s.session_start DESC
        LIMIT 1
    """, (lecturer_id,))
    active_session = cur.fetchone()
    
    cur.close()
    conn.close()
    
    if active_session:
        return jsonify({
            'status': 'active',
            'session_id': active_session[0],
            'module_name': active_session[1],
            'venue_name': active_session[2],
            'cameras': [active_session[3], active_session[4], active_session[5]]
        })
    else:
        return jsonify({'status': 'inactive'})

# Utility Functions
def send_email(to_email, subject, body):
    try:
        if not Config.EMAIL_ADDRESS or not Config.EMAIL_PASSWORD:
            print("Email configuration missing - skipping email send")
            return False
            
        msg = MIMEMultipart()
        msg['From'] = Config.EMAIL_ADDRESS
        msg['To'] = to_email
        msg['Subject'] = subject
        
        msg.attach(MIMEText(body, 'html'))
        
        server = smtplib.SMTP(Config.SMTP_SERVER, Config.SMTP_PORT)
        server.starttls()
        server.login(Config.EMAIL_ADDRESS, Config.EMAIL_PASSWORD)
        text = msg.as_string()
        server.sendmail(Config.EMAIL_ADDRESS, to_email, text)
        server.quit()
        print(f"Email sent to {to_email}")
        return True
    except Exception as e:
        print(f"Failed to send email: {str(e)}")
        return False

def generate_embeddings(dataset_path):
    embeddings = {}
    processed_count = 0
    
    if not face_app_embedding:
        print("Face recognition model not available")
        return False
    
    for student_folder in os.listdir(dataset_path):
        student_path = os.path.join(dataset_path, student_folder)
        if os.path.isdir(student_path):
            student_embeddings = []
            images_processed = 0
            images_with_faces = 0
            
            print(f"Processing student: {student_folder}")
            
            for image_file in os.listdir(student_path):
                if image_file.lower().endswith(('.jpg', '.jpeg', '.png')):
                    image_path = os.path.join(student_path, image_file)
                    img = cv2.imread(image_path)
                    
                    if img is not None:
                        images_processed += 1
                        
                        # Preprocess image - resize if too large
                        height, width = img.shape[:2]
                        if height > 1000 or width > 1000:
                            scale = min(1000/height, 1000/width)
                            new_width = int(width * scale)
                            new_height = int(height * scale)
                            img = cv2.resize(img, (new_width, new_height))
                        
                        faces = face_app_embedding.get(img)
                        
                        if len(faces) > 0:
                            images_with_faces += 1
                            for face in faces:
                                embedding = face.normed_embedding
                                student_embeddings.append(embedding)
                            print(f"  ✓ {image_file}: {len(faces)} face(s) detected")
                        else:
                            print(f"  ✗ {image_file}: No faces detected")
                    else:
                        print(f"  ❌ Failed to load image: {image_file}")
            
            print(f"  Results: {images_with_faces}/{images_processed} images had detectable faces")
            
            if student_embeddings:
                # Get student info from database
                conn = get_db_connection()
                cur = conn.cursor()
                cur.execute("SELECT name, surname FROM students WHERE student_number = %s AND active = TRUE", (student_folder,))
                student_info = cur.fetchone()
                cur.close()
                conn.close()
                
                if student_info:
                    embeddings[student_folder] = {
                        'name': f"{student_info[0]} {student_info[1]}",
                        'embeddings': student_embeddings
                    }
                    processed_count += 1
                    print(f"  ✅ Successfully processed {len(student_embeddings)} embeddings")
                else:
                    print(f"  ⚠️ Student {student_folder} not found in database")
            else:
                print(f"  ❌ No embeddings generated for student {student_folder}")
    
    if embeddings:
        with open('embeddings.pkl', 'wb') as f:
            pickle.dump(embeddings, f)
        print(f"\n✅ Training completed! Processed {processed_count} student(s) with embeddings")
        return processed_count
    else:
        print("\n❌ No embeddings were generated from the dataset")
        return False

def clear_session_memory(session_id):
    """Clear session memory to prevent duplicate attendance marking"""
    with session_lock:
        if session_id in marked_students_this_session:
            del marked_students_this_session[session_id]

@app.route('/api/get_module_students')
@login_required
def get_module_students():
    """Get all students registered for a specific module"""
    module_id = request.args.get('module_id')
    
    if not module_id:
        return jsonify({'success': False, 'error': 'Module ID required'})
    
    conn = get_db_connection()
    cur = conn.cursor()
    
    try:
        cur.execute("""
            SELECT s.id, s.name, s.surname, s.student_number, s.email
            FROM students s
            JOIN student_modules sm ON s.id = sm.student_id
            WHERE sm.module_id = %s AND s.active = TRUE
            ORDER BY s.surname, s.name
        """, (module_id,))
        
        students = []
        for row in cur.fetchall():
            students.append({
                'id': row[0],
                'name': row[1],
                'surname': row[2],
                'student_number': row[3],
                'email': row[4]
            })
        
        return jsonify({
            'success': True,
            'students': students,
            'count': len(students)
        })
        
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})
    finally:
        cur.close()
        conn.close()
        
# Initialize database tables
def init_db():
    conn = get_db_connection()
    cur = conn.cursor()
    
    # Create tables if they don't exist
    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id SERIAL PRIMARY KEY,
            email VARCHAR(255) UNIQUE NOT NULL,
            password_hash VARCHAR(255) NOT NULL,
            user_type VARCHAR(50) NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    
    cur.execute("""
        CREATE TABLE IF NOT EXISTS modules (
            id SERIAL PRIMARY KEY,
            name VARCHAR(255) NOT NULL,
            code VARCHAR(50) UNIQUE NOT NULL,
            dp_percentage FLOAT DEFAULT 75.0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    
    cur.execute("""
        CREATE TABLE IF NOT EXISTS venues (
            id SERIAL PRIMARY KEY,
            name VARCHAR(255) NOT NULL,
            capacity INTEGER,
            camera1_url TEXT,
            camera2_url TEXT,
            camera3_url TEXT,
            active BOOLEAN DEFAULT TRUE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    
    cur.execute("""
        CREATE TABLE IF NOT EXISTS lecturers (
            id SERIAL PRIMARY KEY,
            user_id INTEGER REFERENCES users(id),
            name VARCHAR(255) NOT NULL,
            surname VARCHAR(255) NOT NULL,
            email VARCHAR(255) UNIQUE NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    
    cur.execute("""
        CREATE TABLE IF NOT EXISTS lecturer_modules (
            id SERIAL PRIMARY KEY,
            lecturer_id INTEGER REFERENCES lecturers(id),
            module_id INTEGER REFERENCES modules(id),
            UNIQUE(lecturer_id, module_id)
        )
    """)
    
    cur.execute("""
        CREATE TABLE IF NOT EXISTS students (
            id INTEGER PRIMARY KEY,
            name VARCHAR(255) NOT NULL,
            surname VARCHAR(255) NOT NULL,
            student_number VARCHAR(50) UNIQUE NOT NULL,
            email VARCHAR(255) UNIQUE NOT NULL,
            trained BOOLEAN DEFAULT FALSE,
            active BOOLEAN DEFAULT TRUE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    
    cur.execute("""
        CREATE TABLE IF NOT EXISTS student_modules (
            id SERIAL PRIMARY KEY,
            student_id INTEGER REFERENCES students(id),
            module_id INTEGER REFERENCES modules(id),
            UNIQUE(student_id, module_id)
        )
    """)
    
    cur.execute("""
        CREATE TABLE IF NOT EXISTS attendance_sessions (
            id SERIAL PRIMARY KEY,
            module_id INTEGER REFERENCES modules(id),
            venue_id INTEGER REFERENCES venues(id),
            lecturer_id INTEGER REFERENCES lecturers(id),
            session_start TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            session_end TIMESTAMP,
            is_active BOOLEAN DEFAULT TRUE
        )
    """)
    
    cur.execute("""
        CREATE TABLE IF NOT EXISTS attendance (
            id SERIAL PRIMARY KEY,
            student_id INTEGER REFERENCES students(id),
            module_id INTEGER REFERENCES modules(id),
            session_id INTEGER REFERENCES attendance_sessions(id),
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            signature VARCHAR(255) NOT NULL,
            UNIQUE(student_id, session_id)
        )
    """)
    
    # Create activity_log table
    cur.execute("""
        CREATE TABLE IF NOT EXISTS activity_log (
            id SERIAL PRIMARY KEY,
            user_id INTEGER REFERENCES users(id),
            action_type VARCHAR(100) NOT NULL,
            table_name VARCHAR(100) NOT NULL,
            record_id INTEGER NOT NULL,
            old_data JSONB,
            new_data JSONB,
            digital_signature VARCHAR(255) NOT NULL,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            ip_address VARCHAR(45)
        )
    """)
    
    # Add updated_at columns to all tables
    cur.execute("""
        ALTER TABLE students ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP;
        ALTER TABLE modules ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP;
        ALTER TABLE venues ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP;
        ALTER TABLE lecturers ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP;
    """)
    
    # Create admin user if not exists
    cur.execute("SELECT id FROM users WHERE email = 'admin@ukzn.ac.za'")
    if not cur.fetchone():
        admin_password_hash = generate_password_hash('admin123', method='pbkdf2:sha256')
        cur.execute(
            "INSERT INTO users (email, password_hash, user_type) VALUES (%s, %s, %s)",
            ('admin@ukzn.ac.za', admin_password_hash, 'admin')
        )
    
    conn.commit()
    cur.close()
    conn.close()

if __name__ == '__main__':
    init_db()
    app.run(debug=True, host='0.0.0.0', port=5000)