import psycopg2
import os
import sys
from werkzeug.security import generate_password_hash

# Add the parent directory to Python path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Database configuration - UPDATE THESE VALUES TO MATCH YOUR .env FILE
DB_CONFIG = {
    'host': 'localhost',
    'port': '5432',
    'database': 'attendance_system',
    'user': 'postgres',
    'password': 'Electrical23'  # Change this to your actual password
}

def init_database():
    try:
        # Connect to PostgreSQL
        conn = psycopg2.connect(**DB_CONFIG)
        cur = conn.cursor()
        
        print("✅ Connected to PostgreSQL successfully!")
        
        # Drop existing tables
        print("🗑️  Dropping existing tables...")
        tables = [
            'attendance', 'attendance_sessions', 'student_modules', 
            'lecturer_modules', 'students', 'lecturers', 'users', 
            'modules', 'venues'
        ]
        
        for table in tables:
            try:
                cur.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
                print(f"   Dropped table: {table}")
            except Exception as e:
                print(f"   Warning: Could not drop {table}: {e}")
        
        # Create tables
        print("📊 Creating tables...")
        
        # Users table for authentication
        cur.execute('''
            CREATE TABLE users (
                id SERIAL PRIMARY KEY,
                email VARCHAR(255) UNIQUE NOT NULL,
                password_hash VARCHAR(255) NOT NULL,
                user_type VARCHAR(20) NOT NULL CHECK (user_type IN ('admin', 'lecturer')),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        print("   Created table: users")
        
        # Lecturers table
        cur.execute('''
            CREATE TABLE lecturers (
                id SERIAL PRIMARY KEY,
                user_id INTEGER REFERENCES users(id),
                name VARCHAR(100) NOT NULL,
                surname VARCHAR(100) NOT NULL,
                email VARCHAR(255) UNIQUE NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        print("   Created table: lecturers")
        
        # Modules table
        cur.execute('''
            CREATE TABLE modules (
                id SERIAL PRIMARY KEY,
                name VARCHAR(255) NOT NULL,
                code VARCHAR(50) UNIQUE NOT NULL,
                dp_percentage DECIMAL(5,2) NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        print("   Created table: modules")
        
        # Venues table
        cur.execute('''
            CREATE TABLE venues (
                id SERIAL PRIMARY KEY,
                name VARCHAR(255) NOT NULL,
                capacity INTEGER NOT NULL,
                camera1_url VARCHAR(500),
                camera2_url VARCHAR(500),
                camera3_url VARCHAR(500),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        print("   Created table: venues")
        
        # Students table
        cur.execute('''
            CREATE TABLE students (
                id SERIAL PRIMARY KEY,
                name VARCHAR(100) NOT NULL,
                surname VARCHAR(100) NOT NULL,
                student_number VARCHAR(50) UNIQUE NOT NULL,
                email VARCHAR(255) NOT NULL,
                trained BOOLEAN DEFAULT FALSE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        print("   Created table: students")
        
        # Student modules junction table
        cur.execute('''
            CREATE TABLE student_modules (
                id SERIAL PRIMARY KEY,
                student_id INTEGER REFERENCES students(id) ON DELETE CASCADE,
                module_id INTEGER REFERENCES modules(id) ON DELETE CASCADE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(student_id, module_id)
            )
        ''')
        print("   Created table: student_modules")
        
        # Lecturer modules junction table
        cur.execute('''
            CREATE TABLE lecturer_modules (
                id SERIAL PRIMARY KEY,
                lecturer_id INTEGER REFERENCES lecturers(id) ON DELETE CASCADE,
                module_id INTEGER REFERENCES modules(id) ON DELETE CASCADE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(lecturer_id, module_id)
            )
        ''')
        print("   Created table: lecturer_modules")
        
        # Attendance sessions table
        cur.execute('''
            CREATE TABLE attendance_sessions (
                id SERIAL PRIMARY KEY,
                module_id INTEGER REFERENCES modules(id),
                venue_id INTEGER REFERENCES venues(id),
                lecturer_id INTEGER REFERENCES lecturers(id),
                session_start TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                session_end TIMESTAMP,
                is_active BOOLEAN DEFAULT TRUE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        print("   Created table: attendance_sessions")
        
        # Attendance records table
        cur.execute('''
            CREATE TABLE attendance (
                id SERIAL PRIMARY KEY,
                student_id INTEGER REFERENCES students(id) ON DELETE CASCADE,
                module_id INTEGER REFERENCES modules(id),
                session_id INTEGER REFERENCES attendance_sessions(id),
                timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(student_id, session_id)
            )
        ''')
        print("   Created table: attendance")
        
        # Create default admin user
        admin_password_hash = generate_password_hash('admin123', method='pbkdf2:sha256')
        
        cur.execute('''
            INSERT INTO users (email, password_hash, user_type) 
            VALUES (%s, %s, %s)
        ''', ('admin@ukzn.ac.za', admin_password_hash, 'admin'))
        print("   Created default admin user")
        
        conn.commit()
        cur.close()
        conn.close()
        
        print("🎉 Database initialized successfully!")
        print("🔐 Default admin login:")
        print("   Email: admin@ukzn.ac.za")
        print("   Password: admin123")
        
    except psycopg2.OperationalError as e:
        print(f"❌ Database connection failed: {e}")
        print("\n💡 Troubleshooting tips:")
        print("1. Make sure PostgreSQL is running")
        print("2. Check your database credentials in the DB_CONFIG above")
        print("3. Verify the database 'attendance_system' exists")
        print("4. Check if your PostgreSQL password is correct")
    except Exception as e:
        print(f"❌ Error during initialization: {e}")

if __name__ == '__main__':
    print("🚀 Starting database initialization...")
    print("📝 Current database configuration:")
    print(f"   Host: {DB_CONFIG['host']}")
    print(f"   Port: {DB_CONFIG['port']}")
    print(f"   Database: {DB_CONFIG['database']}")
    print(f"   User: {DB_CONFIG['user']}")
    init_database()