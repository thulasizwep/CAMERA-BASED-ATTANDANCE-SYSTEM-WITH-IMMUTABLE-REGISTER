
---

# **UKZN EECE Attendance System**

A camera-based, AI-powered attendance management system designed for the University of KwaZulu-Natal Electrical, Electronic & Computer Engineering department. The system uses real-time face recognition, supports multiple camera types, and generates immutable attendance records for academic integrity.

---

## 🚀 **Features**

* **Face Recognition Attendance** – Automated, real-time attendance marking
* **Multi-Camera Support** – Up to **3 cameras per venue**

  * RTSP IP Cameras (Hikvision / Dahua / Uniview etc.)
  * HTTP Android IP Cameras (IP Webcam, DroidCam, etc.)
  * USB Webcams (`0` for default, `1/2/3` for external)
* **Accuracy Above 80%** using InsightFace
* **Live Monitoring Dashboard** for admins and lecturers
* **DP Percentage Tracking** (Duty Performance)
* **Email Alerts** for attendance notifications
* **Immutable Attendance Records** using digital signatures
* **Role-Based Access Control** (Admin & Lecturer portals)
* **Automatic CSV Report Generation**

---

## 🛠️ **Installation Instructions**

Follow these steps carefully to set up the system.

---

### **1️⃣ Clone the Repository**

```bash
git clone (https://github.com/thulasizwep/CAMERA-BASED-ATTANDANCE-SYSTEM-WITH-IMMUTABLE-REGISTER.git)
cd CAMERA-BASED-ATTANDANCE-SYSTEM-WITH-IMMUTABLE-REGISTER
```

---

### **2️⃣ Install Dependencies**

```bash
pip install -r requirements.txt
```

---

### **3️⃣ Configure Environment Variables**

Inside the project root, open **`.env`** and update:

```
EMAILADDRESS=your_email_here
APPPASSWORD=your_app_password_here   # e.g. Gmail or Outlook app password
```

---

### **4️⃣ Update `config.py`**

Open `config.py` and update the following:

```python
EMAIL_ADDRESS = "your_email_here"
APP_PASSWORD = "your_app_password_here"
```

Also update the PostgreSQL database password:

```python
DATABASE_PASSWORD = "your_postgresql_password"
```

---

### **5️⃣ Create PostgreSQL Database**

Open pgAdmin or terminal and run:

```sql
CREATE DATABASE attendance_system;
```

---

### **6️⃣ Run the Application (Creates Tables Automatically)**

```bash
python app.py
```

On first launch, the system will automatically:

✔ Create all required tables
✔ Insert default admin account

**Default Admin Login:**

* **Email:** `admin@ukzn.ac.za`
* **Password:** `admin123`

---

## 📸 **Camera Options Supported**

You can use **any** of the following:

### ✔ RTSP Cameras

Example:

```
rtsp://username:password@camera_ip:554/stream1
```

### ✔ HTTP / Android IP Cameras

Example:

```
http://phone_ip:8080/video
```

### ✔ USB Webcams

```
0  # default laptop webcam
1  # first external webcam
2  # second external webcam
3  # third external webcam
```

Maximum of **3 cameras per venue**.

---

## 📊 **System Accuracy**

* The system achieves **80%+ recognition accuracy**
* Uses InsightFace (SCRFD + ArcFace) for high-quality embeddings
* Real-time face detection and recognition

---


---

## 📜 **License**

MIT License.

