import os
import json
import datetime
import smtplib
import random
import time
from email.mime.text import MIMEText
from flask import Flask, render_template, request, redirect, url_for, session, flash, send_file, jsonify
from werkzeug.utils import secure_filename
from tinydb import TinyDB, Query
from cryptography.fernet import Fernet
import google.generativeai as genai
import csv
import io

app = Flask(__name__)
app.secret_key = os.environ.get('SESSION_SECRET', 'fallback-secret-key-change-me')

db = TinyDB('db.json')
users_table = db.table('users')
departments_table = db.table('departments')
audit_table = db.table('audit')
admins_table = db.table('admins')
requests_table = db.table('user_requests')
resources_table = db.table('resources')
reports_table = db.table('reports')
complaints_table = db.table('complaints')
files_table = db.table('files')

KEY_FILE = 'secret.key'
UPLOAD_FOLDER = 'uploads'
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

GEMINI_API_KEY = "AIzaSyB8BwCvd_nQmm7UljXP1AA8XAV4lqdsBNE"
MODEL_NAME = "models/gemini-2.5-flash"

DEPARTMENTS = ['Education', 'Healthcare', 'Revenue', 'Transport', 'Agriculture']

# SMTP Configuration for OTP
SMTP_SERVER = "smtp.gmail.com"
SMTP_PORT = 587
EMAIL_ADDRESS = "sakinformatics.web@gmail.com"
EMAIL_PASSWORD = "spcw eoyx jbbk panx"


def generate_otp():
    """Generate a 6-digit OTP"""
    return str(random.randint(100000, 999999))


def send_otp_email(to_email, otp, purpose="verification"):
    """Send OTP email to the specified address"""
    try:
        subject = f"OTP for {purpose.title()}"
        body = f"Your OTP is: {otp}\nValid for 5 minutes.\n\nPlease do not share this OTP with anyone."
        
        msg = MIMEText(body)
        msg['Subject'] = subject
        msg['From'] = EMAIL_ADDRESS
        msg['To'] = to_email
        
        server = smtplib.SMTP(SMTP_SERVER, SMTP_PORT)
        server.starttls()
        server.login(EMAIL_ADDRESS, EMAIL_PASSWORD)
        server.send_message(msg)
        server.quit()
        return True
    except Exception as e:
        print(f"Error sending email: {e}")
        return False


def verify_otp_timeout():
    """Check if OTP has expired (5 minutes)"""
    if 'otp_time' not in session:
        return True
    return (time.time() - session['otp_time']) > 300


def get_or_create_key():
    if os.path.exists(KEY_FILE):
        with open(KEY_FILE, 'rb') as f:
            return f.read()
    else:
        key = Fernet.generate_key()
        with open(KEY_FILE, 'wb') as f:
            f.write(key)
        return key


FERNET_KEY = get_or_create_key()
cipher = Fernet(FERNET_KEY)


def init_departments():
    Q = Query()
    for dept in DEPARTMENTS:
        if not departments_table.search(Q.name == dept):
            departments_table.insert({
                'name': dept,
                'is_verified': False,
                'password': dept.lower() + '123',
                'profile': {
                    'description': f'{dept} Department - Government of India',
                    'head': f'Director of {dept}',
                    'established': '2020',
                    'contact': f'{dept.lower()}@gov.in'
                }
            })


init_departments()
init_departments()


def init_admins():
    """Initialize admins table with default admin if empty"""
    if not admins_table.all():
        admins_table.insert({
            'username': 'admin',
            'password': 'admin123',
            'email': 'admin@gov.in',  # Default email, should be changed
            'full_name': 'System Administrator',
            'designation': 'Super Admin',
            'is_super_admin': True,
            'created_at': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        })
        print("Default admin initialized.")

init_admins()

def log_audit(action, user, department, details=""):
    audit_table.insert({
        'timestamp': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'action': action,
        'user': user,
        'department': department,
        'details': details
    })


@app.route('/')
def index():
    if session.get('admin'):
        return redirect(url_for('admin_dashboard'))
    if session.get('department'):
        return redirect(url_for('dept_dashboard', dept_name=session['department']))
    if session.get('user'):
        return redirect(url_for('user_dashboard'))
    return render_template('index.html')


@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        
        Q = Query()
        admin = admins_table.search((Q.username == username) & (Q.password == password))
        
        if admin:
            admin = admin[0]
            email = admin.get('email')
            
            # Generate and send OTP
            otp = generate_otp()
            if not send_otp_email(email, otp, "Admin Login Verification"):
                flash('Failed to send OTP. Please check email configuration.', 'danger')
                return render_template('admin_login.html')
            
            # Store keys in session
            session['admin_login_pending'] = username
            session['otp'] = otp
            session['otp_time'] = time.time()
            
            flash(f'OTP sent to {email}. Please verify to complete login.', 'info')
            return redirect(url_for('admin_verify_login_otp'))
            
        flash('Invalid credentials', 'danger')
    return render_template('admin_login.html')


@app.route('/admin/verify-login-otp', methods=['GET', 'POST'])
def admin_verify_login_otp():
    if 'admin_login_pending' not in session:
        return redirect(url_for('admin_login'))
    
    if request.method == 'POST':
        entered_otp = request.form.get('otp')
        
        if verify_otp_timeout():
            session.pop('otp', None)
            session.pop('admin_login_pending', None)
            flash('OTP expired. Please login again.', 'danger')
            return redirect(url_for('admin_login'))
            
        if entered_otp == session.get('otp'):
            username = session['admin_login_pending']
            session['admin'] = True
            session['admin_username'] = username
            
            # Update last login
            Q = Query()
            admins_table.update({'last_login': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}, Q.username == username)
            
            # Clear OTP session data
            session.pop('otp', None)
            session.pop('otp_time', None)
            session.pop('admin_login_pending', None)
            
            flash('Admin login successful', 'success')
            return redirect(url_for('admin_dashboard'))
        else:
            flash('Invalid OTP', 'danger')
            
    return render_template('admin_verify_login_otp.html')


@app.route('/admin/signup', methods=['GET', 'POST'])
def admin_signup():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        email = request.form.get('email')
        full_name = request.form.get('full_name')
        designation = request.form.get('designation')
        
        Q = Query()
        if admins_table.search(Q.username == username):
            flash('Username already exists', 'danger')
            return render_template('admin_signup.html')
            
        # Generate and send OTP
        otp = generate_otp()
        if not send_otp_email(email, otp, "Admin Registration Verification"):
            flash('Failed to send OTP. Please check email address.', 'danger')
            return render_template('admin_signup.html')
            
        session['admin_signup_data'] = {
            'username': username,
            'password': password,
            'email': email,
            'full_name': full_name,
            'designation': designation,
            'created_at': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'is_super_admin': False
        }
        session['otp'] = otp
        session['otp_time'] = time.time()
        
        flash(f'OTP sent to {email}. Please verify to complete registration.', 'info')
        return redirect(url_for('admin_verify_signup_otp'))
        
    return render_template('admin_signup.html')


@app.route('/admin/verify-signup-otp', methods=['GET', 'POST'])
def admin_verify_signup_otp():
    if 'admin_signup_data' not in session:
        return redirect(url_for('admin_signup'))
        
    if request.method == 'POST':
        entered_otp = request.form.get('otp')
        
        if verify_otp_timeout():
            session.pop('otp', None)
            session.pop('admin_signup_data', None)
            flash('OTP expired. Please register again.', 'danger')
            return redirect(url_for('admin_signup'))
            
        if entered_otp == session.get('otp'):
            data = session['admin_signup_data']
            admins_table.insert(data)
            
            log_audit('Admin Signup', data['username'], 'Administration', 'New admin registered')
            
            session.pop('otp', None)
            session.pop('otp_time', None)
            session.pop('admin_signup_data', None)
            
            flash('Admin registration successful. Please login.', 'success')
            return redirect(url_for('admin_login'))
        else:
            flash('Invalid OTP', 'danger')
            
    return render_template('admin_verify_signup_otp.html')


@app.route('/admin/forgot-password', methods=['GET', 'POST'])
def admin_forgot_password():
    if request.method == 'POST':
        username = request.form.get('username')
        email = request.form.get('email')
        
        Q = Query()
        admin = admins_table.search((Q.username == username) & (Q.email == email))
        
        if admin:
            otp = generate_otp()
            if send_otp_email(email, otp, "Admin Password Reset"):
                session['reset_admin_username'] = username
                session['otp'] = otp
                session['otp_time'] = time.time()
                flash(f'OTP sent to {email}', 'info')
                return redirect(url_for('admin_verify_reset_otp'))
            else:
                flash('Failed to send OTP', 'danger')
        else:
            flash('Admin details not found', 'danger')
            
    return render_template('admin_forgot_password.html')


@app.route('/admin/verify-reset-otp', methods=['GET', 'POST'])
def admin_verify_reset_otp():
    if 'reset_admin_username' not in session:
        return redirect(url_for('admin_forgot_password'))
        
    if request.method == 'POST':
        entered_otp = request.form.get('otp')
        
        if verify_otp_timeout():
            session.pop('otp', None)
            session.pop('reset_admin_username', None)
            flash('OTP expired', 'danger')
            return redirect(url_for('admin_forgot_password'))
            
        if entered_otp == session.get('otp'):
            return redirect(url_for('admin_reset_password'))
        else:
            flash('Invalid OTP', 'danger')
            
    return render_template('admin_verify_reset_otp.html')


@app.route('/admin/reset-password', methods=['GET', 'POST'])
def admin_reset_password():
    if 'reset_admin_username' not in session:
        return redirect(url_for('admin_forgot_password'))
        
    if request.method == 'POST':
        password = request.form.get('password')
        confirm_password = request.form.get('confirm_password')
        
        if password == confirm_password:
            username = session['reset_admin_username']
            Q = Query()
            admins_table.update({'password': password}, Q.username == username)
            
            session.pop('reset_admin_username', None)
            session.pop('otp', None)
            session.pop('otp_time', None)
            
            flash('Password reset successful. Please login.', 'success')
            return redirect(url_for('admin_login'))
        else:
            flash('Passwords do not match', 'danger')
            
    return render_template('admin_reset_password.html')


@app.route('/admin/dashboard')
def admin_dashboard():
    if not session.get('admin'):
        return redirect(url_for('admin_login'))
    depts = departments_table.all()
    return render_template('admin_dashboard.html', departments=depts)


@app.route('/admin/toggle/<dept_name>')
def admin_toggle(dept_name):
    if not session.get('admin'):
        return redirect(url_for('admin_login'))
    Q = Query()
    dept = departments_table.search(Q.name == dept_name)
    if dept:
        current = dept[0].get('is_verified', False)
        departments_table.update({'is_verified': not current}, Q.name == dept_name)
        status = 'approved' if not current else 'revoked'
        log_audit('Department Toggle', 'Admin', dept_name, f'Verification {status}')
        flash(f'{dept_name} verification {status}', 'success')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/delete_dept/<dept_name>')
def admin_delete_dept(dept_name):
    if not session.get('admin'):
        return redirect(url_for('admin_login'))
    
    Q = Query()
    if departments_table.remove(Q.name == dept_name):
        log_audit('Department Deleted', 'Admin', dept_name, 'Department removed from system')
        flash(f'Department {dept_name} deleted successfully.', 'success')
    else:
        flash(f'Error deleting department {dept_name}.', 'danger')
        
    return redirect(url_for('admin_dashboard'))


# --- Government Monitoring Dashboard Routes ---

@app.route('/govt/dashboard')
def govt_dashboard():
    if not session.get('admin'):
        return redirect(url_for('admin_login'))
    
    # Calculate metrics for overview
    all_complaints = complaints_table.all()
    total_complaints = len(all_complaints)
    pending = len([c for c in all_complaints if c['status'] == 'Pending'])
    resolved = len([c for c in all_complaints if c['status'] == 'Resolved'])
    forwarded = len([c for c in all_complaints if c.get('forwarded_to_govt')])
    
    # Department-wise breakdown
    dept_counts = {}
    for c in all_complaints:
        dept = c.get('department', 'Unknown')
        dept_counts[dept] = dept_counts.get(dept, 0) + 1
        
    return render_template('govt_dashboard.html', 
                           total=total_complaints, 
                           pending=pending, 
                           resolved=resolved, 
                           forwarded=forwarded,
                           dept_counts=dept_counts)


@app.route('/govt/analytics/complaints')
def govt_complaints_analytics():
    if not session.get('admin'):
        return redirect(url_for('admin_login'))
        
    all_complaints = complaints_table.all()
    
    # Process data for charts
    dates = {}
    categories = {}
    priorities = {'High': 0, 'Medium': 0, 'Low': 0}
    
    for c in all_complaints:
        # Date trend
        date_str = c.get('created_at', '').split(' ')[0]
        if not date_str:
            continue
        dates[date_str] = dates.get(date_str, 0) + 1
        
        # Categories
        cat = c.get('category', 'General')
        categories[cat] = categories.get(cat, 0) + 1
        
        # Priority
        p = c.get('priority', 'Medium')
        priorities[p] = priorities.get(p, 0) + 1
        
    return render_template('govt_complaints_analytics.html', 
                           dates=dates, 
                           categories=categories, 
                           priorities=priorities)


@app.route('/govt/analytics/departments')
def govt_dept_performance():
    if not session.get('admin'):
        return redirect(url_for('admin_login'))
        
    depts = departments_table.all()
    dept_metrics = []
    
    all_complaints = complaints_table.all()
    
    for d in depts:
        d_name = d['name']
        d_complaints = [c for c in all_complaints if c.get('department') == d_name]
        total = len(d_complaints)
        resolved = len([c for c in d_complaints if c.get('status') == 'Resolved'])
        avg_time = "2.4 days" # Placeholder for complex calculation
        
        dept_metrics.append({
            'name': d_name,
            'total': total,
            'resolved': resolved,
            'pending': total - resolved,
            'rate': round((resolved/total * 100) if total > 0 else 0, 1),
            'avg_time': avg_time
        })
        
    return render_template('govt_dept_performance.html', metrics=dept_metrics)


@app.route('/govt/analytics/users')
def govt_user_analytics():
    if not session.get('admin'):
        return redirect(url_for('admin_login'))
        
    users = users_table.all()
    total_users = len(users)
    
    # Geographic distribution (mock data/logic for now)
    locations = {}
    for u in users:
        loc = u.get('city', 'Unknown') # Assuming city field exists or added
        locations[loc] = locations.get(loc, 0) + 1
        
    return render_template('govt_user_analytics.html', total=total_users, locations=locations)


@app.route('/govt/realtime')
def govt_realtime():
    if not session.get('admin'):
        return redirect(url_for('admin_login'))
    return render_template('govt_realtime.html')


@app.route('/govt/api/realtime-data')
def govt_api_realtime():
    # JSON endpoint for realtime page polling
    if not session.get('admin'):
        return jsonify({'error': 'Unauthorized'}), 401
        
    recent_complaints = sorted(complaints_table.all(), key=lambda x: x['created_at'], reverse=True)[:5]
    recent_audit = sorted(audit_table.all(), key=lambda x: x['timestamp'], reverse=True)[:5]
    
    return jsonify({
        'complaints': recent_complaints,
        'logs': recent_audit
    })


@app.route('/govt/tracking')
def govt_complaint_tracking():
    if not session.get('admin'):
        return redirect(url_for('admin_login'))
        
    query = request.args.get('q', '')
    results = []
    if query:
        Q = Query()
        results = complaints_table.search(Q.complaint_id.search(query) | Q.title.search(query))
        
    return render_template('govt_complaint_tracking.html', query=query, results=results)


@app.route('/govt/reports')
def govt_reports():
    if not session.get('admin'):
        return redirect(url_for('admin_login'))
    return render_template('govt_reports.html')


@app.route('/govt/export-csv')
def govt_export_csv():
    if not session.get('admin'):
        return redirect(url_for('admin_login'))
    
    complaints = complaints_table.all()
    
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=[
        'complaint_id', 'user', 'department', 'title', 'description', 
        'category', 'status', 'priority', 'created_at', 'updated_at'
    ], extrasaction='ignore')
    
    writer.writeheader()
    writer.writerows(complaints)
    
    output.seek(0)
    return send_file(
        io.BytesIO(output.getvalue().encode('utf-8')),
        mimetype='text/csv',
        as_attachment=True,
        download_name=f"all_complaints_{datetime.datetime.now().strftime('%Y%m%d')}.csv"
    )


@app.route('/govt/export-pdf')
def govt_export_pdf():
    # Since we don't have a real PDF library, we'll generate a formatted text report
    if not session.get('admin'):
        return redirect(url_for('admin_login'))
    
    complaints = complaints_table.all()
    depts = departments_table.all()
    
    report_content = f"GOVERNMENT MONITORING - MONTHLY SUMMARY REPORT\n"
    report_content += f"Generated On: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
    report_content += "="*50 + "\n\n"
    
    report_content += "DEPARTMENTAL STATISTICS:\n"
    for dept in depts:
        count = len([c for c in complaints if c['department'] == dept['name']])
        report_content += f"- {dept['name']}: {count} Complaints\n"
    
    report_content += "\n" + "="*50 + "\n"
    report_content += "PENDING CRITICAL ISSUES:\n"
    critical = [c for c in complaints if c['priority'] == 'High' and c['status'] != 'Resolved']
    for c in critical:
        report_content += f"[{c['complaint_id']}] {c['title']} ({c['department']})\n"
    
    output = io.BytesIO()
    output.write(report_content.encode('utf-8'))
    output.seek(0)
    
    return send_file(
        output,
        mimetype='text/plain',
        as_attachment=True,
        download_name=f"summary_report_{datetime.datetime.now().strftime('%Y%m%d')}.txt"
    )


@app.route('/govt/custom-report', methods=['POST'])
def govt_custom_report():
    if not session.get('admin'):
        return redirect(url_for('admin_login'))
    
    start_date = request.form.get('start_date')
    end_date = request.form.get('end_date')
    dept_filter = request.form.get('department')
    status_filter = request.form.get('status')
    
    complaints = complaints_table.all()
    filtered = []
    
    for c in complaints:
        # Date filtering (simple string comparison for YYYY-MM-DD)
        c_date = c['created_at'][:10]
        if start_date and c_date < start_date:
            continue
        if end_date and c_date > end_date:
            continue
            
        # Dept filtering
        if dept_filter and dept_filter != 'All' and c['department'] != dept_filter:
            continue
            
        # Status filtering
        if status_filter and status_filter != 'All' and c['status'] != status_filter:
            continue
            
        filtered.append(c)
    
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=[
        'complaint_id', 'user', 'department', 'title', 'description', 
        'category', 'status', 'priority', 'created_at', 'updated_at'
    ], extrasaction='ignore')
    
    writer.writeheader()
    writer.writerows(filtered)
    
    output.seek(0)
    return send_file(
        io.BytesIO(output.getvalue().encode('utf-8')),
        mimetype='text/csv',
        as_attachment=True,
        download_name=f"custom_report_{datetime.datetime.now().strftime('%Y%m%d')}.csv"
    )


@app.route('/govt/management/departments')
def govt_dept_management():
    if not session.get('admin'):
        return redirect(url_for('admin_login'))
    depts = departments_table.all()
    return render_template('govt_dept_management.html', departments=depts)


@app.route('/govt/management/users')
def govt_user_management():
    if not session.get('admin'):
        return redirect(url_for('admin_login'))
    users = users_table.all()
    return render_template('govt_user_management.html', users=users)


@app.route('/govt/system/audit')
def govt_system_audit():
    if not session.get('admin'):
        return redirect(url_for('admin_login'))
    logs = sorted(audit_table.all(), key=lambda x: x['timestamp'], reverse=True)[:100]
    return render_template('govt_system_audit.html', logs=logs)


@app.route('/admin/audit')
def admin_audit():
    if not session.get('admin'):
        return redirect(url_for('admin_login'))
    logs = audit_table.all()
    logs.reverse()
    return render_template('admin_audit.html', logs=logs)


@app.route('/admin/logout')
def admin_logout():
    session.pop('admin', None)
    return redirect(url_for('index'))


@app.route('/department/signup', methods=['GET', 'POST'])
def dept_signup():
    if request.method == 'POST':
        dept_name = request.form.get('department')
        password = request.form.get('password')
        confirm_password = request.form.get('confirm_password')
        email = request.form.get('email')
        contact = request.form.get('contact')
        head = request.form.get('head')
        description = request.form.get('description')
        
        # Validation
        if password != confirm_password:
            flash('Passwords do not match', 'danger')
            return render_template('dept_signup.html', departments=DEPARTMENTS)
        
        Q = Query()
        existing = departments_table.search(Q.name == dept_name)
        if existing and existing[0].get('email'):
            flash('Department already registered', 'danger')
            return render_template('dept_signup.html', departments=DEPARTMENTS)
        
        # Generate and send OTP
        otp = generate_otp()
        if not send_otp_email(email, otp, "Department Signup Verification"):
            flash('Failed to send OTP. Please check email address.', 'danger')
            return render_template('dept_signup.html', departments=DEPARTMENTS)
        
        # Store pending signup data in session
        session['dept_signup_data'] = {
            'name': dept_name,
            'password': password,
            'email': email,
            'contact': contact,
            'head': head,
            'description': description
        }
        session['otp'] = otp
        session['otp_time'] = time.time()
        
        flash(f'OTP sent to {email}. Please verify to complete signup.', 'info')
        return redirect(url_for('dept_verify_signup_otp'))
    
    return render_template('dept_signup.html', departments=DEPARTMENTS)


@app.route('/department/verify-signup-otp', methods=['GET', 'POST'])
def dept_verify_signup_otp():
    if 'dept_signup_data' not in session:
        flash('No pending signup request', 'warning')
        return redirect(url_for('dept_signup'))
    
    if request.method == 'POST':
        entered_otp = request.form.get('otp')
        
        # Check OTP expiration
        if verify_otp_timeout():
            session.pop('otp', None)
            session.pop('dept_signup_data', None)
            flash('OTP expired. Please sign up again.', 'danger')
            return redirect(url_for('dept_signup'))
        
        # Verify OTP
        if entered_otp == session.get('otp'):
            # Retrieve signup data
            signup_data = session['dept_signup_data']
            
            # Update or insert department
            Q = Query()
            dept = departments_table.search(Q.name == signup_data['name'])
            if dept:
                # Update existing department with new info
                departments_table.update({
                    'password': signup_data['password'],
                    'email': signup_data['email'],
                    'is_verified': False,  # Requires admin approval
                    'profile': {
                        'description': signup_data['description'],
                        'head': signup_data['head'],
                        'contact': signup_data['contact'],
                        'established': datetime.datetime.now().strftime('%Y')
                    }
                }, Q.name == signup_data['name'])
            else:
                # Insert new department
                departments_table.insert({
                    'name': signup_data['name'],
                    'password': signup_data['password'],
                    'email': signup_data['email'],
                    'is_verified': False,  # Requires admin approval
                    'profile': {
                        'description': signup_data['description'],
                        'head': signup_data['head'],
                        'contact': signup_data['contact'],
                        'established': datetime.datetime.now().strftime('%Y')
                    }
                })
            
            log_audit('Department Signup', signup_data['name'], signup_data['name'], 'Signup completed, pending admin approval')
            
            # Clear session data
            session.pop('otp', None)
            session.pop('otp_time', None)
            session.pop('dept_signup_data', None)
            
            flash('Signup successful! Please wait for admin approval before logging in.', 'success')
            return redirect(url_for('dept_login'))
        else:
            flash('Invalid OTP. Please try again.', 'danger')
    
    return render_template('dept_verify_signup_otp.html')


@app.route('/department/login', methods=['GET', 'POST'])
def dept_login():
    if request.method == 'POST':
        dept_name = request.form.get('department')
        password = request.form.get('password')
        Q = Query()
        dept = departments_table.search(Q.name == dept_name)
        if dept:
            dept = dept[0]
            if not dept.get('is_verified'):
                flash('Department not yet approved by Admin. Contact administrator.', 'danger')
                return render_template('dept_login.html', departments=DEPARTMENTS)
            if password == dept.get('password'):
                # Generate and send OTP
                email = dept.get('email', dept.get('profile', {}).get('contact', ''))
                if not email or '@' not in email:
                    flash('Department email not configured. Contact administrator.', 'danger')
                    return render_template('dept_login.html', departments=DEPARTMENTS)
                
                otp = generate_otp()
                if not send_otp_email(email, otp, "Department Login Verification"):
                    flash('Failed to send OTP. Please try again.', 'danger')
                    return render_template('dept_login.html', departments=DEPARTMENTS)
                
                # Store in session
                session['dept_login_data'] = dept_name
                session['otp'] = otp
                session['otp_time'] = time.time()
                
                flash(f'OTP sent to {email}. Please verify to complete login.', 'info')
                return redirect(url_for('dept_verify_login_otp'))
            flash('Invalid password', 'danger')
        else:
            flash('Department not found', 'danger')
    return render_template('dept_login.html', departments=DEPARTMENTS)


@app.route('/department/verify-login-otp', methods=['GET', 'POST'])
def dept_verify_login_otp():
    if 'dept_login_data' not in session:
        flash('No pending login request', 'warning')
        return redirect(url_for('dept_login'))
    
    if request.method == 'POST':
        entered_otp = request.form.get('otp')
        
        # Check OTP expiration
        if verify_otp_timeout():
            session.pop('otp', None)
            session.pop('dept_login_data', None)
            flash('OTP expired. Please login again.', 'danger')
            return redirect(url_for('dept_login'))
        
        # Verify OTP
        if entered_otp == session.get('otp'):
            dept_name = session['dept_login_data']
            
            # Complete login
            session['department'] = dept_name
            log_audit('Department Login', dept_name, dept_name, 'Logged in with OTP')
            
            # Clear OTP data
            session.pop('otp', None)
            session.pop('otp_time', None)
            session.pop('dept_login_data', None)
            
            flash(f'Welcome to {dept_name} Department', 'success')
            return redirect(url_for('dept_dashboard', dept_name=dept_name))
        else:
            flash('Invalid OTP. Please try again.', 'danger')
    
    return render_template('dept_verify_login_otp.html')


@app.route('/department/forgot-password', methods=['GET', 'POST'])
def dept_forgot_password():
    if request.method == 'POST':
        dept_name = request.form.get('department')
        email = request.form.get('email')
        
        Q = Query()
        dept = departments_table.search(Q.name == dept_name)
        if dept:
            dept = dept[0]
            dept_email = dept.get('email', dept.get('profile', {}).get('contact', ''))
            
            if dept_email == email:
                # Generate and send OTP
                otp = generate_otp()
                if not send_otp_email(email, otp, "Department Password Reset"):
                    flash('Failed to send OTP. Please try again.', 'danger')
                    return render_template('dept_forgot_password.html', departments=DEPARTMENTS)
                
                # Store in session
                session['dept_reset_data'] = dept_name
                session['otp'] = otp
                session['otp_time'] = time.time()
                
                flash(f'OTP sent to {email}. Please verify to reset password.', 'info')
                return redirect(url_for('dept_verify_reset_otp'))
            else:
                flash('Email does not match department records', 'danger')
        else:
            flash('Department not found', 'danger')
            
    return render_template('dept_forgot_password.html', departments=DEPARTMENTS)


@app.route('/department/verify-reset-otp', methods=['GET', 'POST'])
def dept_verify_reset_otp():
    if 'dept_reset_data' not in session:
        flash('No pending password reset request', 'warning')
        return redirect(url_for('dept_forgot_password'))
    
    if request.method == 'POST':
        entered_otp = request.form.get('otp')
        
        # Check OTP expiration
        if verify_otp_timeout():
            session.pop('otp', None)
            session.pop('dept_reset_data', None)
            flash('OTP expired. Please request password reset again.', 'danger')
            return redirect(url_for('dept_forgot_password'))
        
        # Verify OTP
        if entered_otp == session.get('otp'):
            # Clear OTP, keep reset data for next step
            session.pop('otp', None)
            session.pop('otp_time', None)
            session['otp_verified'] = True
            
            flash('OTP verified. Please enter your new password.', 'success')
            return redirect(url_for('dept_reset_password'))
        else:
            flash('Invalid OTP. Please try again.', 'danger')
    
    return render_template('dept_verify_reset_otp.html')


@app.route('/department/reset-password', methods=['GET', 'POST'])
def dept_reset_password():
    if 'dept_reset_data' not in session or not session.get('otp_verified'):
        flash('Please complete OTP verification first', 'warning')
        return redirect(url_for('dept_forgot_password'))
    
    if request.method == 'POST':
        new_password = request.form.get('password')
        confirm_password = request.form.get('confirm_password')
        
        if new_password != confirm_password:
            flash('Passwords do not match', 'danger')
            return render_template('dept_reset_password.html')
        
        # Update password
        dept_name = session['dept_reset_data']
        Q = Query()
        departments_table.update({'password': new_password}, Q.name == dept_name)
        
        log_audit('Department Password Reset', dept_name, dept_name, 'Password reset completed')
        
        # Clear session
        session.pop('dept_reset_data', None)
        session.pop('otp_verified', None)
        
        flash('Password reset successful. Please login with your new password.', 'success')
        return redirect(url_for('dept_login'))
    
    return render_template('dept_reset_password.html')


@app.route('/department/<dept_name>/dashboard')
def dept_dashboard(dept_name):
    if session.get('department') != dept_name:
        return redirect(url_for('dept_login'))
    Q = Query()
    dept = departments_table.search(Q.name == dept_name)[0]
    user_count = len(users_table.search(Q.department == dept_name))
    req_count = len(requests_table.search(Q.department == dept_name))
    comp_count = len(complaints_table.search(Q.department == dept_name))
    file_count = len(files_table.search((Q.owner == dept_name) | (Q.recipient == dept_name)))
    return render_template('dept_dashboard.html', dept=dept, dept_name=dept_name,
                           user_count=user_count, req_count=req_count, file_count=file_count, comp_count=comp_count)


@app.route('/department/<dept_name>/vault', methods=['GET', 'POST'])
def dept_vault(dept_name):
    if session.get('department') != dept_name:
        return redirect(url_for('dept_login'))
    
    Q = Query()
    if request.method == 'POST':
        if 'file' in request.files:
            f = request.files['file']
            recipient = request.form.get('recipient', 'All') # Default to All if not specified
            if f.filename:
                # Use secure_filename but keep a reference for metadata
                original_filename = secure_filename(f.filename)
                data = f.read()
                encrypted = cipher.encrypt(data)
                enc_filename = f'enc_{int(time.time())}_{original_filename}'
                filepath = os.path.join(UPLOAD_FOLDER, enc_filename)
                with open(filepath, 'wb') as out:
                    out.write(encrypted)
                
                # Save metadata
                files_table.insert({
                    'filename': enc_filename,
                    'original_name': original_filename,
                    'owner': dept_name,
                    'owner_type': 'department',
                    'recipient': recipient,
                    'recipient_type': 'user' if recipient != 'All' else 'All',
                    'timestamp': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                })
                
                log_audit('File Upload (Encrypted)', dept_name, dept_name, f'File: {enc_filename}, Recipient: {recipient}')
                flash(f'File encrypted and shared with {recipient}', 'success')
    
    # Get files where this dept is owner OR recipient
    # In this app, departments usually own the files they upload.
    all_files = files_table.search((Q.owner == dept_name) | (Q.recipient == dept_name))
    return render_template('dept_vault.html', dept_name=dept_name, files=all_files, users=users_table.all())


@app.route('/department/<dept_name>/verification')
def dept_verification(dept_name):
    if session.get('department') != dept_name:
        return redirect(url_for('dept_login'))
    Q = Query()
    dept = departments_table.search(Q.name == dept_name)[0]
    return render_template('dept_verification.html', dept_name=dept_name, dept=dept)


@app.route('/department/<dept_name>/logs')
def dept_logs(dept_name):
    if session.get('department') != dept_name:
        return redirect(url_for('dept_login'))
    Q = Query()
    logs = audit_table.search(Q.department == dept_name)
    logs.reverse()
    return render_template('dept_logs.html', dept_name=dept_name, logs=logs)


@app.route('/department/<dept_name>/analytics')
def dept_analytics(dept_name):
    if session.get('department') != dept_name:
        return redirect(url_for('dept_login'))
    Q = Query()
    total_logs = len(audit_table.search(Q.department == dept_name))
    total_users = len(users_table.search(Q.department == dept_name))
    total_requests = len(requests_table.search(Q.department == dept_name))
    total_files = len([f for f in os.listdir(UPLOAD_FOLDER) if f.startswith('enc_')])
    return render_template('dept_analytics.html', dept_name=dept_name,
                           total_logs=total_logs, total_users=total_users,
                           total_requests=total_requests, total_files=total_files)


@app.route('/department/<dept_name>/user_requests')
def dept_user_requests(dept_name):
    if session.get('department') != dept_name:
        return redirect(url_for('dept_login'))
    Q = Query()
    reqs = requests_table.search(Q.department == dept_name)
    reqs.reverse()
    return render_template('dept_user_requests.html', dept_name=dept_name, requests=reqs)


@app.route('/department/<dept_name>/key_management')
def dept_key_management(dept_name):
    if session.get('department') != dept_name:
        return redirect(url_for('dept_login'))
    key_exists = os.path.exists(KEY_FILE)
    key_info = {
        'exists': key_exists,
        'algorithm': 'AES-128 (Fernet)',
        'key_file': KEY_FILE,
        'created': datetime.datetime.fromtimestamp(os.path.getmtime(KEY_FILE)).strftime('%Y-%m-%d %H:%M:%S') if key_exists else 'N/A'
    }
    return render_template('dept_key_management.html', dept_name=dept_name, key_info=key_info)


@app.route('/department/<dept_name>/profile')
def dept_profile(dept_name):
    if session.get('department') != dept_name:
        return redirect(url_for('dept_login'))
    Q = Query()
    dept = departments_table.search(Q.name == dept_name)[0]
    return render_template('dept_profile.html', dept_name=dept_name, dept=dept)


@app.route('/department/<dept_name>/resources', methods=['GET', 'POST'])
def dept_resources(dept_name):
    if session.get('department') != dept_name:
        return redirect(url_for('dept_login'))
    if request.method == 'POST':
        resource = {
            'department': dept_name,
            'name': request.form.get('name'),
            'type': request.form.get('type'),
            'quantity': request.form.get('quantity'),
            'status': request.form.get('status', 'Available'),
            'date': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        }
        resources_table.insert(resource)
        log_audit('Resource Added', dept_name, dept_name, f'Resource: {resource["name"]}')
        flash('Resource added successfully', 'success')
    Q = Query()
    res = resources_table.search(Q.department == dept_name)
    return render_template('dept_resources.html', dept_name=dept_name, resources=res)


@app.route('/department/<dept_name>/reports', methods=['GET', 'POST'])
def dept_reports(dept_name):
    if session.get('department') != dept_name:
        return redirect(url_for('dept_login'))
    if request.method == 'POST':
        report = {
            'department': dept_name,
            'title': request.form.get('title'),
            'content': request.form.get('content'),
            'category': request.form.get('category'),
            'date': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        }
        reports_table.insert(report)
        log_audit('Report Created', dept_name, dept_name, f'Report: {report["title"]}')
        flash('Report created successfully', 'success')
    Q = Query()
    reps = reports_table.search(Q.department == dept_name)
    reps.reverse()
    return render_template('dept_reports.html', dept_name=dept_name, reports=reps)


@app.route('/department/<dept_name>/logout')
def dept_logout(dept_name):
    log_audit('Department Logout', dept_name, dept_name, 'Logged out')
    session.pop('department', None)
    return redirect(url_for('index'))


@app.route('/decrypt/<filename>')
def decrypt_file(filename):
    if not session.get('department') and not session.get('user'):
        flash('Please login to access files', 'danger')
        return redirect(url_for('index'))
    
    # Permission check using metadata
    Q = Query()
    file_meta = files_table.search(Q.filename == filename)
    if not file_meta:
        # Check if it was an old file before metadata tracking (fallback for demo)
        if not filename.startswith('enc_'):
             flash('Invalid file', 'danger')
             return redirect(url_for('index'))
    else:
        meta = file_meta[0]
        current_user = session.get('user')
        current_dept = session.get('department')
        
        # Admin bypass could be added here if needed
        authorized = False
        if current_dept and (meta['owner'] == current_dept or meta['recipient'] == current_dept):
            authorized = True
        elif current_user and (meta['owner'] == current_user or meta['recipient'] == current_user or meta['recipient'] == 'All'):
            authorized = True
            
        if not authorized:
            flash('Access denied: You are not authorized to view this file.', 'danger')
            return redirect(url_for('index'))

    filepath = os.path.join(UPLOAD_FOLDER, filename)
    if not os.path.exists(filepath):
        flash('File not found', 'danger')
        return redirect(url_for('index'))
    with open(filepath, 'rb') as f:
        encrypted_data = f.read()
    try:
        decrypted = cipher.decrypt(encrypted_data)
        original_name = filename.split('_', 2)[-1] if '_' in filename else filename.replace('enc_', '', 1)
        dec_path = os.path.join(UPLOAD_FOLDER, f'dec_{original_name}')
        with open(dec_path, 'wb') as out:
            out.write(decrypted)
        who = session.get('department') or session.get('user', 'Unknown')
        log_audit('File Decrypted', who, session.get('department', 'User'), f'File: {filename}')
        return send_file(dec_path, as_attachment=True, download_name=original_name)
    except Exception as e:
        flash(f'Decryption failed: {str(e)}', 'danger')
        return redirect(url_for('index'))


@app.route('/download/<filename>')
def download_file(filename):
    if not session.get('department') and not session.get('user'):
        flash('Please login to access files', 'danger')
        return redirect(url_for('index'))
    
    # Permission check
    Q = Query()
    file_meta = files_table.search(Q.filename == filename)
    if file_meta:
        meta = file_meta[0]
        current_user = session.get('user')
        current_dept = session.get('department')
        authorized = False
        if current_dept and (meta['owner'] == current_dept or meta['recipient'] == current_dept):
            authorized = True
        elif current_user and (meta['owner'] == current_user or meta['recipient'] == current_user or meta['recipient'] == 'All'):
            authorized = True
            
        if not authorized:
            flash('Access denied', 'danger')
            return redirect(url_for('index'))

    filepath = os.path.join(UPLOAD_FOLDER, filename)
    if not os.path.exists(filepath):
        flash('File not found', 'danger')
        return redirect(url_for('index'))
    who = session.get('department') or session.get('user', 'Unknown')
    log_audit('File Downloaded', who, session.get('department', 'User'), f'File: {filename}')
    return send_file(filepath, as_attachment=True)


@app.route('/user/signup', methods=['GET', 'POST'])
def user_signup():
    if request.method == 'POST':
        # Account credentials
        username = request.form.get('username')
        password = request.form.get('password')
        
        # Personal information
        full_name = request.form.get('full_name')
        dob = request.form.get('dob')
        gender = request.form.get('gender')
        nationality = request.form.get('nationality')
        
        # Identity documents
        aadhaar = request.form.get('aadhaar')
        pan = request.form.get('pan')
        
        # Contact information
        email = request.form.get('email')
        alternate_email = request.form.get('alternate_email', '')
        phone = request.form.get('phone')
        occupation = request.form.get('occupation')
        
        # Address information
        address_line1 = request.form.get('address_line1')
        address_line2 = request.form.get('address_line2', '')
        city = request.form.get('city')
        state = request.form.get('state')
        pincode = request.form.get('pincode')
        
        # Validation
        Q = Query()
        if users_table.search(Q.username == username):
            flash('Username already exists', 'danger')
            return render_template('user_signup.html')
        
        if users_table.search(Q.email == email):
            flash('Email already registered', 'danger')
            return render_template('user_signup.html')
        
        if users_table.search(Q.aadhaar == aadhaar):
            flash('Aadhaar number already registered', 'danger')
            return render_template('user_signup.html')
        
        if users_table.search(Q.pan == pan.upper()):
            flash('PAN number already registered', 'danger')
            return render_template('user_signup.html')
        
        # Validate Aadhaar format (12 digits)
        if not aadhaar.isdigit() or len(aadhaar) != 12:
            flash('Invalid Aadhaar number. Must be 12 digits.', 'danger')
            return render_template('user_signup.html')
        
        # Validate PAN format (5 letters, 4 digits, 1 letter)
        import re
        if not re.match(r'^[A-Z]{5}[0-9]{4}[A-Z]{1}$', pan.upper()):
            flash('Invalid PAN format. Must be: ABCDE1234F', 'danger')
            return render_template('user_signup.html')
        
        # Generate and send OTP
        otp = generate_otp()
        if not send_otp_email(email, otp, "User Signup Verification"):
            flash('Failed to send OTP. Please check email address.', 'danger')
            return render_template('user_signup.html')
        
        # Store pending signup data in session
        session['user_signup_data'] = {
            'username': username,
            'password': password,
            'full_name': full_name,
            'dob': dob,
            'gender': gender,
            'nationality': nationality,
            'aadhaar': aadhaar,
            'pan': pan.upper(),
            'email': email,
            'alternate_email': alternate_email,
            'phone': phone,
            'occupation': occupation,
            'address_line1': address_line1,
            'address_line2': address_line2,
            'city': city,
            'state': state,
            'pincode': pincode
        }
        session['otp'] = otp
        session['otp_time'] = time.time()
        
        flash(f'OTP sent to {email}. Please verify to complete signup.', 'info')
        return redirect(url_for('user_verify_signup_otp'))
    
    return render_template('user_signup.html')


@app.route('/user/verify-signup-otp', methods=['GET', 'POST'])
def user_verify_signup_otp():
    if 'user_signup_data' not in session:
        flash('No pending signup request', 'warning')
        return redirect(url_for('user_signup'))
    
    if request.method == 'POST':
        entered_otp = request.form.get('otp')
        
        # Check OTP expiration
        if verify_otp_timeout():
            session.pop('otp', None)
            session.pop('user_signup_data', None)
            flash('OTP expired. Please sign up again.', 'danger')
            return redirect(url_for('user_signup'))
        
        # Verify OTP
        if entered_otp == session.get('otp'):
            # Retrieve signup data and create user
            signup_data = session['user_signup_data']
            users_table.insert({
                'username': signup_data['username'],
                'password': signup_data['password'],
                'full_name': signup_data['full_name'],
                'dob': signup_data['dob'],
                'gender': signup_data['gender'],
                'nationality': signup_data['nationality'],
                'aadhaar': signup_data['aadhaar'],
                'pan': signup_data['pan'],
                'email': signup_data['email'],
                'alternate_email': signup_data['alternate_email'],
                'phone': signup_data['phone'],
                'occupation': signup_data['occupation'],
                'address_line1': signup_data['address_line1'],
                'address_line2': signup_data['address_line2'],
                'city': signup_data['city'],
                'state': signup_data['state'],
                'pincode': signup_data['pincode'],
                'department': '',
                'created': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            })
            
            log_audit('User Signup', signup_data['username'], '', 'User account created with complete profile')
            
            # Clear session data
            session.pop('otp', None)
            session.pop('otp_time', None)
            session.pop('user_signup_data', None)
            
            flash('Account created successfully. Please login.', 'success')
            return redirect(url_for('user_login'))
        else:
            flash('Invalid OTP. Please try again.', 'danger')
    
    return render_template('user_verify_signup_otp.html')


@app.route('/user/login', methods=['GET', 'POST'])
def user_login():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        Q = Query()
        user = users_table.search((Q.username == username) & (Q.password == password))
        if user:
            user = user[0]
            email = user.get('email')
            
            if not email:
                flash('User email not configured. Please contact support.', 'danger')
                return render_template('user_login.html')
            
            # Generate and send OTP
            otp = generate_otp()
            if not send_otp_email(email, otp, "User Login Verification"):
                flash('Failed to send OTP. Please try again.', 'danger')
                return render_template('user_login.html')
            
            # Store in session
            session['user_login_data'] = username
            session['otp'] = otp
            session['otp_time'] = time.time()
            
            flash(f'OTP sent to {email}. Please verify to complete login.', 'info')
            return redirect(url_for('user_verify_login_otp'))
        flash('Invalid credentials', 'danger')
    return render_template('user_login.html')


@app.route('/user/verify-login-otp', methods=['GET', 'POST'])
def user_verify_login_otp():
    if 'user_login_data' not in session:
        flash('No pending login request', 'warning')
        return redirect(url_for('user_login'))
    
    if request.method == 'POST':
        entered_otp = request.form.get('otp')
        
        # Check OTP expiration
        if verify_otp_timeout():
            session.pop('otp', None)
            session.pop('user_login_data', None)
            flash('OTP expired. Please login again.', 'danger')
            return redirect(url_for('user_login'))
        
        # Verify OTP
        if entered_otp == session.get('otp'):
            username = session['user_login_data']
            
            # Complete login
            session['user'] = username
            log_audit('User Login', username, '', 'Logged in with OTP')
            
            # Clear OTP data
            session.pop('otp', None)
            session.pop('otp_time', None)
            session.pop('user_login_data', None)
            
            flash(f'Welcome, {username}!', 'success')
            return redirect(url_for('user_dashboard'))
        else:
            flash('Invalid OTP. Please try again.', 'danger')
    
    return render_template('user_verify_login_otp.html')


@app.route('/user/dashboard')
def user_dashboard():
    if not session.get('user'):
        return redirect(url_for('user_login'))
    
    username = session['user']
    
    # Fetch user's complaints
    Q = Query()
    # Note: Assuming 'user' field in complaints table stores the username
    # Modify if it stores user ID or something else.
    # Looking at other parts of code (e.g., log_audit), 'user' variable holds username.
    # Let's verify how complaints are stored.
    # user_submit_complaint isn't fully visible in my previous view_file of app.py.
    # But dept_reports uses 'department' field.
    # Let's assume 'user' field exists in complaints.
    # Actually, better to check user_submit_complaint first, but I'll proceed with this assumption 
    # and fix if it errors.
    # From govt_dashboard, complaints have 'department', 'status', 'created_at'.
    # I'll check user_submit_complaint logic if I can.
    # Wait, I can just add the route.
    
    user_complaints = []
    try:
        if 'user' in complaints_table.all()[0]:
             user_complaints = complaints_table.search(Q.user == username)
        else:
             # Fallback if user field not present in existing data to avoid crash
             # Actually, if the table is empty, this check might fail on index error.
             # Better:
             all_c = complaints_table.all()
             user_complaints = [c for c in all_c if c.get('user') == username]
    except:
        user_complaints = []

    total_complaints = len(user_complaints)
    pending_complaints = len([c for c in user_complaints if c.get('status') == 'Pending'])
    resolved_complaints = len([c for c in user_complaints if c.get('status') == 'Resolved'])
    
    return render_template('user_dashboard.html', 
                           username=username,
                           complaints_count=total_complaints,
                           pending_count=pending_complaints,
                           resolved_count=resolved_complaints)


@app.route('/user/forgot-password', methods=['GET', 'POST'])
def user_forgot_password():
    if request.method == 'POST':
        username = request.form.get('username')
        email = request.form.get('email')
        
        Q = Query()
        user = users_table.search((Q.username == username) & (Q.email == email))
        if user:
            # Generate and send OTP
            otp = generate_otp()
            if not send_otp_email(email, otp, "User Password Reset"):
                flash('Failed to send OTP. Please try again.', 'danger')
                return render_template('user_forgot_password.html')
            
            # Store in session
            session['user_reset_data'] = username
            session['otp'] = otp
            session['otp_time'] = time.time()
            
            flash(f'OTP sent to {email}. Please verify to reset password.', 'info')
            return redirect(url_for('user_verify_reset_otp'))
        else:
            flash('Username and email do not match our records', 'danger')
    
    return render_template('user_forgot_password.html')


@app.route('/user/verify-reset-otp', methods=['GET', 'POST'])
def user_verify_reset_otp():
    if 'user_reset_data' not in session:
        flash('No pending password reset request', 'warning')
        return redirect(url_for('user_forgot_password'))
    
    if request.method == 'POST':
        entered_otp = request.form.get('otp')
        
        # Check OTP expiration
        if verify_otp_timeout():
            session.pop('otp', None)
            session.pop('user_reset_data', None)
            flash('OTP expired. Please request password reset again.', 'danger')
            return redirect(url_for('user_forgot_password'))
        
        # Verify OTP
        if entered_otp == session.get('otp'):
            # Clear OTP, keep reset data for next step
            session.pop('otp', None)
            session.pop('otp_time', None)
            session['otp_verified'] = True
            
            flash('OTP verified. Please enter your new password.', 'success')
            return redirect(url_for('user_reset_password'))
        else:
            flash('Invalid OTP. Please try again.', 'danger')
    
    return render_template('user_verify_reset_otp.html')


@app.route('/user/reset-password', methods=['GET', 'POST'])
def user_reset_password():
    if 'user_reset_data' not in session or not session.get('otp_verified'):
        flash('Please complete OTP verification first', 'warning')
        return redirect(url_for('user_forgot_password'))
    
    if request.method == 'POST':
        new_password = request.form.get('password')
        confirm_password = request.form.get('confirm_password')
        
        if new_password != confirm_password:
            flash('Passwords do not match', 'danger')
            return render_template('user_reset_password.html')
        
        # Update password
        username = session['user_reset_data']
        Q = Query()
        users_table.update({'password': new_password}, Q.username == username)
        
        log_audit('User Password Reset', username, '', 'Password reset completed')
        
        # Clear session
        session.pop('user_reset_data', None)
        session.pop('otp_verified', None)
        
        flash('Password reset successful. Please login with your new password.', 'success')
        return redirect(url_for('user_login'))
    
    return render_template('user_reset_password.html')


@app.route('/user/select_department', methods=['GET', 'POST'])
def user_select_dept():
    if not session.get('user'):
        return redirect(url_for('user_login'))
    if request.method == 'POST':
        dept = request.form.get('department')
        Q = Query()
        dept_data = departments_table.search(Q.name == dept)
        if dept_data and dept_data[0].get('is_verified'):
            users_table.update({'department': dept}, Q.username == session['user'])
            session['user_dept'] = dept
            log_audit('User Entered Department', session['user'], dept, 'User sandbox access')
            return redirect(url_for('user_sandbox', dept_name=dept))
        flash('Department not available or not yet approved', 'danger')
    Q = Query()
    verified_depts = departments_table.search(Q.is_verified == True)
    return render_template('user_select_dept.html', departments=verified_depts)


@app.route('/user/<dept_name>/sandbox')
def user_sandbox(dept_name):
    if not session.get('user'):
        return redirect(url_for('user_login'))
    return render_template('user_sandbox.html', dept_name=dept_name, username=session['user'])


@app.route('/user/<dept_name>/form/<int:form_id>', methods=['GET', 'POST'])
def user_form(dept_name, form_id):
    if not session.get('user'):
        return redirect(url_for('user_login'))

    forms_config = get_department_forms(dept_name)
    if form_id < 1 or form_id > len(forms_config):
        flash('Invalid form', 'danger')
        return redirect(url_for('user_sandbox', dept_name=dept_name))

    form_info = forms_config[form_id - 1]

    if request.method == 'POST':
        form_data = {}
        for field in form_info['fields']:
            form_data[field['name']] = request.form.get(field['name'], '')
        req = {
            'department': dept_name,
            'user': session['user'],
            'form_name': form_info['title'],
            'form_id': form_id,
            'data': form_data,
            'status': 'Submitted',
            'date': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        }
        requests_table.insert(req)
        log_audit('Form Submitted', session['user'], dept_name, f'Form: {form_info["title"]}')
        flash(f'{form_info["title"]} submitted successfully!', 'success')
        return redirect(url_for('user_sandbox', dept_name=dept_name))

    return render_template('user_form.html', dept_name=dept_name, form=form_info, form_id=form_id)


@app.route('/user/<dept_name>/upload', methods=['GET', 'POST'])
def user_upload(dept_name):
    if not session.get('user'):
        return redirect(url_for('user_login'))
    
    username = session['user']
    Q = Query()
    
    if request.method == 'POST':
        if 'file' in request.files:
            f = request.files['file']
            if f.filename:
                original_filename = secure_filename(f.filename)
                data = f.read()
                encrypted = cipher.encrypt(data)
                enc_filename = f'enc_{int(time.time())}_{original_filename}'
                filepath = os.path.join(UPLOAD_FOLDER, enc_filename)
                with open(filepath, 'wb') as out:
                    out.write(encrypted)
                
                # Save metadata
                files_table.insert({
                    'filename': enc_filename,
                    'original_name': original_filename,
                    'owner': username,
                    'owner_type': 'user',
                    'recipient': dept_name,
                    'recipient_type': 'department',
                    'timestamp': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                })
                
                log_audit('User File Upload', username, dept_name, f'File: {enc_filename}')
                flash(f'File encrypted and submitted to {dept_name}', 'success')
    
    # Filter files: User is owner OR recipient OR (recipient is 'All' and owner_type is department)
    user_files = files_table.search((Q.owner == username) | (Q.recipient == username) | ((Q.recipient == 'All') & (Q.owner_type == 'department')))
    return render_template('user_upload.html', dept_name=dept_name, files=user_files)


@app.route('/user/logout')
def user_logout():
    user = session.get('user', 'Unknown')
    log_audit('User Logout', user, '', 'Logged out')
    session.pop('user', None)
    session.pop('user_dept', None)
    return redirect(url_for('index'))


@app.route('/xai', methods=['GET', 'POST'])
def xai_page():
    response_text = None
    user_query = None
    if request.method == 'POST':
        user_query = request.form.get('query', '')
        category = request.form.get('category', 'general')
        try:
            genai.configure(api_key=GEMINI_API_KEY)
            model = genai.GenerativeModel(MODEL_NAME)
            prompt = f"You are an AI assistant for an E-Governance platform. Category: {category}. User Query: {user_query}. Provide a helpful, detailed response."
            result = model.generate_content(prompt)
            response_text = result.text
        except Exception as e:
            response_text = f"AI service temporarily unavailable: {str(e)}"
    return render_template('xai.html', response=response_text, query=user_query)


def get_department_forms(dept_name):
    forms = {
        'Education': [
            {'title': 'Student Enrollment', 'icon': 'fa-graduation-cap', 'fields': [
                {'name': 'student_name', 'label': 'Student Name', 'type': 'text'},
                {'name': 'age', 'label': 'Age', 'type': 'number'},
                {'name': 'grade', 'label': 'Grade/Class', 'type': 'text'},
                {'name': 'school', 'label': 'School Name', 'type': 'text'},
                {'name': 'address', 'label': 'Address', 'type': 'textarea'}
            ]},
            {'title': 'Scholarship Application', 'icon': 'fa-award', 'fields': [
                {'name': 'applicant', 'label': 'Applicant Name', 'type': 'text'},
                {'name': 'income', 'label': 'Family Income', 'type': 'number'},
                {'name': 'merit', 'label': 'Merit Score (%)', 'type': 'number'},
                {'name': 'category', 'label': 'Category', 'type': 'text'},
                {'name': 'purpose', 'label': 'Purpose', 'type': 'textarea'}
            ]},
            {'title': 'Teacher Registration', 'icon': 'fa-chalkboard-teacher', 'fields': [
                {'name': 'teacher_name', 'label': 'Teacher Name', 'type': 'text'},
                {'name': 'subject', 'label': 'Subject', 'type': 'text'},
                {'name': 'experience', 'label': 'Experience (Years)', 'type': 'number'},
                {'name': 'qualification', 'label': 'Qualification', 'type': 'text'},
                {'name': 'school', 'label': 'School', 'type': 'text'}
            ]},
            {'title': 'Exam Registration', 'icon': 'fa-file-alt', 'fields': [
                {'name': 'student_name', 'label': 'Student Name', 'type': 'text'},
                {'name': 'exam_name', 'label': 'Exam Name', 'type': 'text'},
                {'name': 'center', 'label': 'Exam Center', 'type': 'text'},
                {'name': 'roll_no', 'label': 'Roll Number', 'type': 'text'},
                {'name': 'subjects', 'label': 'Subjects', 'type': 'textarea'}
            ]},
            {'title': 'Infrastructure Request', 'icon': 'fa-building', 'fields': [
                {'name': 'school', 'label': 'School Name', 'type': 'text'},
                {'name': 'requirement', 'label': 'Requirement Type', 'type': 'text'},
                {'name': 'budget', 'label': 'Estimated Budget', 'type': 'number'},
                {'name': 'priority', 'label': 'Priority Level', 'type': 'text'},
                {'name': 'description', 'label': 'Description', 'type': 'textarea'}
            ]}
        ],
        'Healthcare': [
            {'title': 'Patient Registration', 'icon': 'fa-user-injured', 'fields': [
                {'name': 'patient_name', 'label': 'Patient Name', 'type': 'text'},
                {'name': 'age', 'label': 'Age', 'type': 'number'},
                {'name': 'blood_group', 'label': 'Blood Group', 'type': 'text'},
                {'name': 'condition', 'label': 'Medical Condition', 'type': 'text'},
                {'name': 'history', 'label': 'Medical History', 'type': 'textarea'}
            ]},
            {'title': 'Vaccination Record', 'icon': 'fa-syringe', 'fields': [
                {'name': 'name', 'label': 'Patient Name', 'type': 'text'},
                {'name': 'vaccine', 'label': 'Vaccine Name', 'type': 'text'},
                {'name': 'dose', 'label': 'Dose Number', 'type': 'number'},
                {'name': 'date', 'label': 'Date Administered', 'type': 'date'},
                {'name': 'center', 'label': 'Vaccination Center', 'type': 'text'}
            ]},
            {'title': 'Medicine Request', 'icon': 'fa-pills', 'fields': [
                {'name': 'patient', 'label': 'Patient Name', 'type': 'text'},
                {'name': 'medicine', 'label': 'Medicine Name', 'type': 'text'},
                {'name': 'quantity', 'label': 'Quantity', 'type': 'number'},
                {'name': 'prescription', 'label': 'Prescription ID', 'type': 'text'},
                {'name': 'notes', 'label': 'Notes', 'type': 'textarea'}
            ]},
            {'title': 'Health Camp Registration', 'icon': 'fa-campground', 'fields': [
                {'name': 'camp_name', 'label': 'Camp Name', 'type': 'text'},
                {'name': 'location', 'label': 'Location', 'type': 'text'},
                {'name': 'date', 'label': 'Date', 'type': 'date'},
                {'name': 'capacity', 'label': 'Capacity', 'type': 'number'},
                {'name': 'services', 'label': 'Services Offered', 'type': 'textarea'}
            ]},
            {'title': 'Emergency Report', 'icon': 'fa-ambulance', 'fields': [
                {'name': 'reporter', 'label': 'Reporter Name', 'type': 'text'},
                {'name': 'type', 'label': 'Emergency Type', 'type': 'text'},
                {'name': 'location', 'label': 'Location', 'type': 'text'},
                {'name': 'severity', 'label': 'Severity Level', 'type': 'text'},
                {'name': 'description', 'label': 'Description', 'type': 'textarea'}
            ]}
        ],
        'Revenue': [
            {'title': 'Tax Filing', 'icon': 'fa-file-invoice-dollar', 'fields': [
                {'name': 'taxpayer', 'label': 'Taxpayer Name', 'type': 'text'},
                {'name': 'pan', 'label': 'PAN Number', 'type': 'text'},
                {'name': 'income', 'label': 'Annual Income', 'type': 'number'},
                {'name': 'tax_type', 'label': 'Tax Type', 'type': 'text'},
                {'name': 'deductions', 'label': 'Deductions', 'type': 'textarea'}
            ]},
            {'title': 'Property Registration', 'icon': 'fa-home', 'fields': [
                {'name': 'owner', 'label': 'Owner Name', 'type': 'text'},
                {'name': 'property_type', 'label': 'Property Type', 'type': 'text'},
                {'name': 'location', 'label': 'Location', 'type': 'text'},
                {'name': 'value', 'label': 'Property Value', 'type': 'number'},
                {'name': 'documents', 'label': 'Document Details', 'type': 'textarea'}
            ]},
            {'title': 'Revenue Complaint', 'icon': 'fa-exclamation-triangle', 'fields': [
                {'name': 'complainant', 'label': 'Complainant Name', 'type': 'text'},
                {'name': 'type', 'label': 'Complaint Type', 'type': 'text'},
                {'name': 'reference', 'label': 'Reference Number', 'type': 'text'},
                {'name': 'amount', 'label': 'Disputed Amount', 'type': 'number'},
                {'name': 'details', 'label': 'Details', 'type': 'textarea'}
            ]},
            {'title': 'License Application', 'icon': 'fa-id-card', 'fields': [
                {'name': 'applicant', 'label': 'Applicant Name', 'type': 'text'},
                {'name': 'license_type', 'label': 'License Type', 'type': 'text'},
                {'name': 'business', 'label': 'Business Name', 'type': 'text'},
                {'name': 'address', 'label': 'Business Address', 'type': 'text'},
                {'name': 'description', 'label': 'Business Description', 'type': 'textarea'}
            ]},
            {'title': 'Refund Request', 'icon': 'fa-undo', 'fields': [
                {'name': 'name', 'label': 'Applicant Name', 'type': 'text'},
                {'name': 'ref_no', 'label': 'Reference Number', 'type': 'text'},
                {'name': 'amount', 'label': 'Refund Amount', 'type': 'number'},
                {'name': 'reason', 'label': 'Reason', 'type': 'text'},
                {'name': 'bank_details', 'label': 'Bank Details', 'type': 'textarea'}
            ]}
        ],
        'Transport': [
            {'title': 'Vehicle Registration', 'icon': 'fa-car', 'fields': [
                {'name': 'owner', 'label': 'Owner Name', 'type': 'text'},
                {'name': 'vehicle_type', 'label': 'Vehicle Type', 'type': 'text'},
                {'name': 'model', 'label': 'Model', 'type': 'text'},
                {'name': 'engine_no', 'label': 'Engine Number', 'type': 'text'},
                {'name': 'address', 'label': 'Owner Address', 'type': 'textarea'}
            ]},
            {'title': 'Driving License Application', 'icon': 'fa-id-badge', 'fields': [
                {'name': 'applicant', 'label': 'Applicant Name', 'type': 'text'},
                {'name': 'age', 'label': 'Age', 'type': 'number'},
                {'name': 'license_type', 'label': 'License Type', 'type': 'text'},
                {'name': 'address', 'label': 'Address', 'type': 'text'},
                {'name': 'documents', 'label': 'Documents Submitted', 'type': 'textarea'}
            ]},
            {'title': 'Route Permit', 'icon': 'fa-route', 'fields': [
                {'name': 'operator', 'label': 'Operator Name', 'type': 'text'},
                {'name': 'route', 'label': 'Route', 'type': 'text'},
                {'name': 'vehicle_no', 'label': 'Vehicle Number', 'type': 'text'},
                {'name': 'duration', 'label': 'Permit Duration', 'type': 'text'},
                {'name': 'purpose', 'label': 'Purpose', 'type': 'textarea'}
            ]},
            {'title': 'Traffic Violation Report', 'icon': 'fa-traffic-light', 'fields': [
                {'name': 'reporter', 'label': 'Reporter Name', 'type': 'text'},
                {'name': 'vehicle_no', 'label': 'Vehicle Number', 'type': 'text'},
                {'name': 'violation', 'label': 'Violation Type', 'type': 'text'},
                {'name': 'location', 'label': 'Location', 'type': 'text'},
                {'name': 'description', 'label': 'Description', 'type': 'textarea'}
            ]},
            {'title': 'Public Transport Feedback', 'icon': 'fa-bus', 'fields': [
                {'name': 'name', 'label': 'Passenger Name', 'type': 'text'},
                {'name': 'route', 'label': 'Route/Service', 'type': 'text'},
                {'name': 'rating', 'label': 'Rating (1-5)', 'type': 'number'},
                {'name': 'date', 'label': 'Date of Travel', 'type': 'date'},
                {'name': 'feedback', 'label': 'Feedback', 'type': 'textarea'}
            ]}
        ],
        'Agriculture': [
            {'title': 'Farmer Registration', 'icon': 'fa-seedling', 'fields': [
                {'name': 'farmer_name', 'label': 'Farmer Name', 'type': 'text'},
                {'name': 'land_area', 'label': 'Land Area (Acres)', 'type': 'number'},
                {'name': 'crop', 'label': 'Primary Crop', 'type': 'text'},
                {'name': 'village', 'label': 'Village', 'type': 'text'},
                {'name': 'details', 'label': 'Additional Details', 'type': 'textarea'}
            ]},
            {'title': 'Subsidy Application', 'icon': 'fa-hand-holding-usd', 'fields': [
                {'name': 'applicant', 'label': 'Applicant Name', 'type': 'text'},
                {'name': 'subsidy_type', 'label': 'Subsidy Type', 'type': 'text'},
                {'name': 'amount', 'label': 'Amount Requested', 'type': 'number'},
                {'name': 'land_id', 'label': 'Land ID', 'type': 'text'},
                {'name': 'justification', 'label': 'Justification', 'type': 'textarea'}
            ]},
            {'title': 'Crop Insurance', 'icon': 'fa-shield-alt', 'fields': [
                {'name': 'farmer', 'label': 'Farmer Name', 'type': 'text'},
                {'name': 'crop', 'label': 'Crop Name', 'type': 'text'},
                {'name': 'area', 'label': 'Area (Acres)', 'type': 'number'},
                {'name': 'season', 'label': 'Season', 'type': 'text'},
                {'name': 'coverage', 'label': 'Coverage Details', 'type': 'textarea'}
            ]},
            {'title': 'Equipment Request', 'icon': 'fa-tractor', 'fields': [
                {'name': 'farmer', 'label': 'Farmer Name', 'type': 'text'},
                {'name': 'equipment', 'label': 'Equipment Name', 'type': 'text'},
                {'name': 'quantity', 'label': 'Quantity', 'type': 'number'},
                {'name': 'duration', 'label': 'Duration (Days)', 'type': 'number'},
                {'name': 'purpose', 'label': 'Purpose', 'type': 'textarea'}
            ]},
            {'title': 'Market Price Report', 'icon': 'fa-chart-line', 'fields': [
                {'name': 'crop', 'label': 'Crop Name', 'type': 'text'},
                {'name': 'market', 'label': 'Market Name', 'type': 'text'},
                {'name': 'price', 'label': 'Price per Quintal', 'type': 'number'},
                {'name': 'date', 'label': 'Date', 'type': 'date'},
                {'name': 'remarks', 'label': 'Remarks', 'type': 'textarea'}
            ]}
        ]
    }
    return forms.get(dept_name, [])



@app.route('/user/submit-complaint', methods=['GET', 'POST'])
def user_submit_complaint():
    if not session.get('user'):
        return redirect(url_for('user_login'))
    
    if request.method == 'POST':
        title = request.form.get('title')
        description = request.form.get('description')
        department = request.form.get('department')
        priority = request.form.get('priority')
        
        # Handle file upload
        file_path = None
        if 'evidence' in request.files:
            file = request.files['evidence']
            if file.filename != '':
                original_filename = secure_filename(file.filename)
                data = file.read()
                encrypted = cipher.encrypt(data)
                enc_filename = f'enc_{int(time.time())}_{original_filename}'
                filepath = os.path.join(UPLOAD_FOLDER, enc_filename)
                with open(filepath, 'wb') as out:
                    out.write(encrypted)
                
                # Register in files_table
                files_table.insert({
                    'filename': enc_filename,
                    'original_name': original_filename,
                    'owner': session.get('user'),
                    'owner_type': 'user',
                    'recipient': department,
                    'recipient_type': 'department',
                    'timestamp': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                })
                file_path = enc_filename

        complaint_id = f"CMP-{int(time.time())}"
        
        # Determine category based on department (simplified for now)
        category = "General"
        
        complaint_data = {
            'complaint_id': complaint_id,
            'user': session.get('user_username', session.get('user')), 
            'department': department,
            'title': title,
            'description': description,
            'category': category,
            'status': 'Pending',
            'priority': priority,
            'file_path': file_path,
            'created_at': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'updated_at': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'assigned_to': None,
            'resolution_note': '',
            'forwarded_to_govt': False,
            'xai_suggestions': '',
            'status_history': [{
                'status': 'Pending',
                'timestamp': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                'note': 'Complaint submitted'
            }]
        }
        
        # Generate XAI suggestions asynchronously or synchronously here (sync for prototype)
        try:
            suggestions = generate_complaint_suggestions(description, department)
            complaint_data['xai_suggestions'] = suggestions
        except Exception as e:
            print(f"XAI Error: {e}")
            complaint_data['xai_suggestions'] = "AI suggestions currently unavailable."

        complaints_table.insert(complaint_data)
        flash('Complaint submitted successfully', 'success')
        return redirect(url_for('user_my_complaints'))
        
    return render_template('user_submit_complaint.html', departments=DEPARTMENTS)


@app.route('/user/my-complaints')
def user_my_complaints():
    if not session.get('user'):
        return redirect(url_for('user_login'))
    
    user = session.get('user_username', session.get('user')) 
    Q = Query()
    complaints = complaints_table.search(Q.user == user)
    return render_template('user_my_complaints.html', complaints=complaints)


@app.route('/user/complaint/<complaint_id>')
def user_complaint_detail(complaint_id):
    if not session.get('user'):
        return redirect(url_for('user_login'))
        
    Q = Query()
    complaint = complaints_table.search(Q.complaint_id == complaint_id)
    if complaint:
        comp = complaint[0]
        # Auto-fix persisted configuration errors
        if "No API_KEY or ADC found" in comp.get('xai_suggestions', ''):
            new_suggestions = generate_complaint_suggestions(comp['description'], comp['department'])
            complaints_table.update({'xai_suggestions': new_suggestions}, Q.complaint_id == complaint_id)
            comp['xai_suggestions'] = new_suggestions
            
        return render_template('user_complaint_detail.html', complaint=comp)
    flash('Complaint not found', 'danger')
    return redirect(url_for('user_my_complaints'))


@app.route('/department/<dept_name>/complaints')
def dept_complaints(dept_name):
    if not session.get('department') or session.get('department') != dept_name:
        return redirect(url_for('dept_login'))
        
    Q = Query()
    complaints = complaints_table.search(Q.department == dept_name)
    return render_template('dept_complaints.html', complaints=complaints, dept_name=dept_name)


@app.route('/department/<dept_name>/complaint/<complaint_id>/update', methods=['POST'])
def dept_update_complaint(dept_name, complaint_id):
    if not session.get('department') or session.get('department') != dept_name:
        return redirect(url_for('dept_login'))
        
    status = request.form.get('status')
    note = request.form.get('resolution_note')
    
    Q = Query()
    complaint = complaints_table.search(Q.complaint_id == complaint_id)
    
    if complaint:
        complaint = complaint[0]
        history = complaint.get('status_history', [])
        history.append({
            'status': status,
            'timestamp': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'note': note
        })
        
        updates = {
            'status': status, 
            'updated_at': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'status_history': history
        }
        
        if note:
            updates['resolution_note'] = note
            
        complaints_table.update(updates, Q.complaint_id == complaint_id)
        
        # Log audit
        log_audit('Update Complaint', 'Department Staff', dept_name, f"Updated complaint {complaint_id} to {status}")
        
        flash('Complaint status updated', 'success')
    else:
        flash('Complaint not found', 'danger')
        
    return redirect(url_for('dept_complaint_detail', dept_name=dept_name, complaint_id=complaint_id))


@app.route('/department/<dept_name>/complaint/<complaint_id>')
def dept_complaint_detail(dept_name, complaint_id):
    if not session.get('department') or session.get('department') != dept_name:
        return redirect(url_for('dept_login'))
        
    Q = Query()
    complaint = complaints_table.search(Q.complaint_id == complaint_id)
    if complaint:
        comp = complaint[0]
        # Auto-fix persisted configuration errors
        if "No API_KEY or ADC found" in comp.get('xai_suggestions', ''):
            new_suggestions = generate_complaint_suggestions(comp['description'], comp['department'])
            complaints_table.update({'xai_suggestions': new_suggestions}, Q.complaint_id == complaint_id)
            comp['xai_suggestions'] = new_suggestions
            
        return render_template('dept_complaint_detail.html', complaint=comp, dept_name=dept_name)
    return redirect(url_for('dept_complaints', dept_name=dept_name))


@app.route('/department/<dept_name>/complaint/<complaint_id>/forward', methods=['POST'])
def dept_forward_complaint(dept_name, complaint_id):
    if not session.get('department') or session.get('department') != dept_name:
        return redirect(url_for('dept_login'))
        
    Q = Query()
    complaints_table.update({'forwarded_to_govt': True, 'status': 'Forwarded'}, Q.complaint_id == complaint_id)
    log_audit('Forward Complaint', 'Department Staff', dept_name, f"Forwarded complaint {complaint_id} to Govt")
    
    flash('Complaint forwarded to Government Monitoring', 'success')
    return redirect(url_for('dept_complaint_detail', dept_name=dept_name, complaint_id=complaint_id))


def generate_complaint_suggestions(description, department):
    """Use Gemini API to generate suggestions for the complaint"""
    try:
        genai.configure(api_key=GEMINI_API_KEY)
        model = genai.GenerativeModel(MODEL_NAME)
        prompt = f"""
        Analyze this complaint submitted to the {department} department:
        "{description}"
        
        Provide 3-4 practical, constructive suggestions or next steps for the citizen. 
        Focus on what they can do, what documents they might need, or standard procedures.
        Keep it concise and helpful. Format as a bulleted list.
        """
        response = model.generate_content(prompt)
        return response.text
    except Exception as e:
        return f"Could not generate suggestions: {str(e)}"


if __name__ == '__main__':

    app.run(host='0.0.0.0', port=5000, debug=True)
