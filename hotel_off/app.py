from flask import Flask, render_template, request, redirect, url_for, session, jsonify, flash
import psycopg2
from psycopg2.extras import RealDictCursor
from datetime import datetime

app = Flask(__name__)
app.secret_key = 'hotel_secret_key_123'

# Database Connection Configuration
DB_HOST = "localhost"
DB_NAME = "test_db" # Change to your actual DB name in pgAdmin
DB_USER = "postgres" # Change to your DB username
DB_PASS = "Pai@1234" # Change to your DB password

def get_db_connection():
    conn = psycopg2.connect(host=DB_HOST, database=DB_NAME, user=DB_USER, password=DB_PASS)
    return conn

# --- USER ROUTES ---

@app.route('/')
def home():
    # Fetch rooms to showcase on the landing page
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute("SELECT * FROM rooms LIMIT 3;")
    featured_rooms = cur.fetchall()
    cur.close()
    conn.close()
    return render_template('index.html', rooms=featured_rooms)

@app.route('/rooms', methods=['GET', 'POST'])
def view_rooms():
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    
    rooms = []
    check_in = request.form.get('check_in')
    check_out = request.form.get('check_out')
    
    if request.method == 'POST' and check_in and check_out:
        # Fetch only available rooms that do NOT conflict with the selected dates
        query = """
            SELECT * FROM rooms WHERE id NOT IN (
                SELECT room_id FROM bookings 
                WHERE NOT (check_out <= %s OR check_in >= %s)
            )
        """
        cur.execute(query, (check_in, check_out))
        rooms = cur.fetchall()
    else:
        # Default view: show all rooms
        cur.execute("SELECT * FROM rooms")
        rooms = cur.fetchall()
        
    cur.close()
    conn.close()
    return render_template('rooms.html', rooms=rooms, check_in=check_in, check_out=check_out)

@app.route('/book/<int:room_id>', methods=['POST'])
def book_room(room_id):
    name = request.form.get('name')
    phone = request.form.get('phone')
    email = request.form.get('email').strip().lower()
    check_in = request.form.get('check_in')
    check_out = request.form.get('check_out')

    if not all([name, phone, email, check_in, check_out]):
        return jsonify({'status': 'error', 'message': 'All fields are required!'})

    conn = get_db_connection()
    cur = conn.cursor()

    # Double Booking Prevention check right before committing
    check_query = """
        SELECT COUNT(*) FROM bookings 
        WHERE room_id = %s AND NOT (check_out <= %s OR check_in >= %s)
    """
    cur.execute(check_query, (room_id, check_in, check_out))
    if cur.fetchone()[0] > 0:
        cur.close()
        conn.close()
        return jsonify({'status': 'error', 'message': 'Sorry, this room was just booked by someone else for these dates!'})

    # Upsert User (get existing ID if email exists, or create new)
    cur.execute("SELECT id FROM users WHERE email = %s", (email,))
    user = cur.fetchone()
    if user:
        user_id = user[0]
    else:
        cur.execute("INSERT INTO users (name, phone, email) VALUES (%s, %s, %s) RETURNING id", (name, phone, email))
        user_id = cur.fetchone()[0]

    # Insert Booking
    cur.execute("INSERT INTO bookings (user_id, room_id, check_in, check_out) VALUES (%s, %s, %s, %s)",
                (user_id, room_id, check_in, check_out))
    conn.commit()
    cur.close()
    conn.close()

    # Log user in instantly using their email
    session['user_email'] = email
    return jsonify({'status': 'success', 'message': 'Booking Confirmed Successfully!'})

@app.route('/login', methods=['GET', 'POST'])
def user_login():
    if request.method == 'POST':
        email = request.form.get('email').strip().lower()
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT * FROM users WHERE email = %s", (email,))
        user = cur.fetchone()
        cur.close()
        conn.close()

        if user:
            session['user_email'] = email
            return redirect(url_for('my_bookings'))
        else:
            flash('No bookings found with this email address.', 'danger')
    return render_template('login.html')

@app.route('/my-bookings')
def my_bookings():
    if 'user_email' not in session:
        return redirect(url_for('user_login'))
    
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    
    # Calculate total price: (check_out - check_in) * price
    query = """
        SELECT 
            b.id, 
            r.room_no, 
            r.type, 
            r.price AS nightly_rate,
            (CASE 
                WHEN (b.check_out - b.check_in) = 0 THEN 1 
                ELSE (b.check_out - b.check_in) 
             END) AS total_days,
            ((CASE 
                WHEN (b.check_out - b.check_in) = 0 THEN 1 
                ELSE (b.check_out - b.check_in) 
             END) * r.price) AS total_amount,
            b.check_in, 
            b.check_out 
        FROM bookings b
        JOIN rooms r ON b.room_id = r.id
        JOIN users u ON b.user_id = u.id
        WHERE u.email = %s
        ORDER BY b.id DESC
    """
    cur.execute(query, (session['user_email'],))
    bookings = cur.fetchall()
    cur.close()
    conn.close()
    return render_template('my_bookings.html', bookings=bookings)


# --- ADMIN ROUTES ---

@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT * FROM admins WHERE username = %s AND password = %s", (username, password))
        admin = cur.fetchone()
        cur.close()
        conn.close()

        if admin:
            session['admin'] = username
            return redirect(url_for('admin_dashboard'))
        else:
            flash('Invalid Admin Credentials', 'danger')
    return render_template('admin_login.html')

@app.route('/admin/dashboard')
def admin_dashboard():
    if 'admin' not in session:
        return redirect(url_for('admin_login'))
        
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=RealDictCursor)
    
    cur.execute("SELECT * FROM rooms ORDER BY room_no")
    rooms = cur.fetchall()
    
    query = """
        SELECT b.id, u.name, u.email, u.phone, r.room_no, b.check_in, b.check_out 
        FROM bookings b
        JOIN users u ON b.user_id = u.id
        JOIN rooms r ON b.room_id = r.id
        ORDER BY b.id DESC
    """
    cur.execute(query)
    bookings = cur.fetchall()
    
    cur.close()
    conn.close()
    return render_template('admin_dashboard.html', rooms=rooms, bookings=bookings)

@app.route('/admin/add-room', methods=['POST'])
def add_room():
    if 'admin' not in session:
        return jsonify({'status': 'error', 'message': 'Unauthorized'}), 403
        
    room_no = request.form.get('room_no')
    room_type = request.form.get('type')
    price = request.form.get('price')
    lift = request.form.get('lift') == 'true'

    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute("INSERT INTO rooms (room_no, type, price, lift_available) VALUES (%s, %s, %s, %s)",
                    (room_no, room_type, price, lift))
        conn.commit()
        status, message = 'success', 'Room added successfully!'
    except psycopg2.IntegrityError:
        conn.rollback()
        status, message = 'error', 'Room Number already exists!'
    finally:
        cur.close()
        conn.close()

    return jsonify({'status': status, 'message': message})

@app.route('/admin/delete-booking/<int:booking_id>', methods=['POST'])
def delete_booking(booking_id):
    if 'admin' not in session:
        return redirect(url_for('admin_login'))
        
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("DELETE FROM bookings WHERE id = %s", (booking_id,))
    conn.commit()
    cur.close()
    conn.close()
    flash('Booking cancelled and removed successfully.', 'success')
    return redirect(url_for('admin_dashboard'))

@app.route('/admin/logout')
def admin_logout():
    session.pop('admin', None)
    return redirect(url_for('admin_login'))

@app.route('/logout')
def logout():
    # Remove the user's email from the active session components
    session.pop('user_email', None)
    # Flash a friendly confirmation message to the user layout
    flash('You have been logged out successfully.', 'success')
    # Redirect cleanly back to the home page landing view
    return redirect(url_for('home'))

if __name__ == '__main__':
    app.run(debug=True)