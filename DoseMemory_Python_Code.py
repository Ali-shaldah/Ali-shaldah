"""DoseMemory educational air-only prototype dashboard.
Automatic CSV capture and manual/automatic device control.
"""
import csv
import shutil
import os
import re
import serial
from serial.tools import list_ports
from datetime import datetime
import time
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox

BASE = Path(__file__).resolve().parent
CSV_PATH = BASE / 'DoseMemory_Records.csv'
AUDIT_PATH = BASE / 'DoseMemory_Edit_Audit.csv'
NAVY = '#153B63'
BLUE = '#1578C7'
PALE = '#EAF5FF'
BG = '#F3F8FC'
WHITE = '#FFFFFF'
MUTED = '#61788D'
BORDER = '#DCE8F1'

root = tk.Tk()
root.title('DoseMemory | Medical Dashboard — Final')
root.geometry('1060x600')
root.minsize(850, 500)
root.configure(bg=BG)

style = ttk.Style(root)
style.theme_use('clam')
style.configure('Medical.Treeview', background=WHITE, fieldbackground=WHITE,
                foreground=NAVY, rowheight=32, borderwidth=0, font=('Segoe UI', 10))
style.configure('Medical.Treeview.Heading', background=PALE, foreground=NAVY,
                font=('Segoe UI', 10, 'bold'), padding=10, borderwidth=0)
style.map('Medical.Treeview', background=[('selected', '#CDE9FC')], foreground=[('selected', NAVY)])

patient_var = tk.StringVar()
drug_var = tk.StringVar()
feedback_var = tk.StringVar(value='Arduino is not connected. Connect COM3 to read the last saved operation.')
connection_var = tk.StringVar(value='Disconnected')
volume_var = tk.StringVar(value='— mL')
port_var = tk.StringVar(value='COM3')
serial_device = None
read_lines = []
rx_buffer = bytearray()
connected_at = 0.0
last_record = None
auto_pending = False
auto_pending_since = 0.0
auto_read_sent = False
auto_capture_enabled = True
sent_patient = ''
sent_drug = ''
reset_pending = False
clock_var = tk.StringVar()
count_var = tk.StringVar(value='0')
live_var = tk.StringVar(value='0.00 mL')
target_var = tk.StringVar(value='4.50')
mode_var = tk.StringVar(value='Unknown')
operation_var = tk.StringVar(value='Disconnected')
temperature_var = tk.StringVar(value='— °C')
humidity_var = tk.StringVar(value='— %')
confirmed_target = None
pending_target = None
target_request_id = 0



def label(parent, text, size=10, color=NAVY, bold=False, **kwargs):
    return tk.Label(parent, text=text, bg=parent.cget('bg'), fg=color,
                    font=('Segoe UI', size, 'bold' if bold else 'normal'), **kwargs)


def panel(parent, **pack_kwargs):
    f = tk.Frame(parent, bg=WHITE, highlightbackground=BORDER, highlightthickness=1)
    f.pack(**pack_kwargs)
    return f

header = tk.Frame(root, bg=WHITE, height=72, highlightbackground=BORDER, highlightthickness=1)
header.pack(fill='x')
header.pack_propagate(False)
brand = tk.Frame(header, bg=WHITE)
brand.pack(side='left', padx=20, pady=8)
tk.Label(brand, text='✚', bg=PALE, fg=BLUE, font=('Segoe UI', 25, 'bold'), width=3).pack(side='left', padx=(0, 15))
heading = tk.Frame(brand, bg=WHITE)
heading.pack(side='left')
label(heading, 'DoseMemory', 24, NAVY, True).pack(anchor='w')
tk.Button(header, text='View saved history', command=lambda: open_history_window(), bg=BLUE, fg=WHITE,
          font=('Segoe UI', 11, 'bold'), relief='flat', padx=16, pady=10,
          cursor='hand2').pack(side='right', padx=(0, 22))
tk.Label(header, text='●  EDUCATIONAL PROTOTYPE', bg=PALE, fg=BLUE,
         font=('Segoe UI', 10, 'bold'), padx=15, pady=9).pack(side='right', padx=30)

footer = tk.Frame(root, bg=WHITE, highlightbackground=BORDER, highlightthickness=1)
footer.pack(fill='x', side='bottom')
tk.Label(footer, textvariable=feedback_var, bg=WHITE, fg=MUTED,
         font=('Segoe UI', 9), anchor='w', wraplength=650).pack(side='left', fill='x', expand=True, padx=12, pady=4)
tk.Label(footer, text='Eng:ali-shaldah', bg=WHITE, fg=NAVY, font=('Segoe UI', 9, 'italic')).pack(side='right', padx=22)


content = tk.Frame(root, bg=BG)
content.pack(fill='both', expand=True, padx=16, pady=8)
overview = tk.Frame(content, bg=BG)
overview.pack(fill='x', pady=(0, 6))
label(overview, 'Device overview', 16, NAVY, True).place(relx=0, rely=0.5, anchor='w')
status_panel = tk.Frame(overview, bg=PALE, highlightbackground=BORDER, highlightthickness=1)
status_panel.pack(anchor='center', ipadx=20)
for caption, variable in [('TEMPERATURE', temperature_var), ('HUMIDITY', humidity_var)]:
    cell = tk.Frame(status_panel, bg=PALE)
    cell.pack(side='left', padx=12)
    label(cell, caption, 10, NAVY, True).pack(pady=(3, 0))
    tk.Label(cell, textvariable=variable, bg=PALE, fg=BLUE,
             font=('Segoe UI', 19, 'bold'), width=9).pack(pady=(0, 3))

cards = tk.Frame(content, bg=BG)
cards.pack(fill='x', pady=(0, 8))
for i in range(4):
    cards.grid_columnconfigure(i, weight=1, uniform='cards')

def info_card(index, title, value, subtitle, accent=False, dynamic=None):
    outer = tk.Frame(cards, bg=WHITE, highlightbackground=BORDER, highlightthickness=1)
    outer.grid(row=0, column=index, sticky='nsew', padx=(0, 10 if index < 3 else 0))
    label(outer, title.upper(), 9, MUTED, True).pack(anchor='w', padx=17, pady=(6, 3))
    if dynamic is not None:
        tk.Label(outer, textvariable=dynamic, bg=WHITE, fg=BLUE if accent else NAVY,
                 font=('Segoe UI', 18, 'bold')).pack(anchor='w', padx=17)
    else:
        label(outer, value, 18, BLUE if accent else NAVY, True).pack(anchor='w', padx=17)
    label(outer, subtitle, 9, MUTED).pack(anchor='w', padx=17, pady=(3, 6))

info_card(0, 'Connection', '', 'USB serial • 9600 baud', dynamic=connection_var)
info_card(1, 'Last volume', '', 'Last EEPROM record', dynamic=volume_var)
info_card(2, 'Local time', '', 'Computer clock', dynamic=clock_var)
info_card(3, 'Local records', '', 'Saved on this laptop', accent=True, dynamic=count_var)

middle = tk.Frame(content, bg=BG)
middle.pack(fill='x', pady=(0, 8))
left = panel(middle, side='left', fill='both', expand=True, padx=(0, 14))
right = panel(middle, side='left', fill='both', expand=True)

label(left, 'Patient & medication', 15, NAVY, True).pack(anchor='w', padx=21, pady=(7, 3))
label(left, 'Use fictional names for demonstration only.', 9, MUTED).pack(anchor='w', padx=21, pady=(0, 5))

for title, var in [('Patient (demo name)', patient_var), ('Drug (demo name)', drug_var)]:
    label(left, title, 10, NAVY, True).pack(anchor='w', padx=21, pady=(0, 5))
    field = tk.Entry(left, textvariable=var, font=('Segoe UI', 12), bg='#F8FBFE', fg=NAVY,
                     relief='solid', bd=1, highlightthickness=1, highlightbackground=BORDER,
                     highlightcolor=BLUE)
    field.pack(fill='x', padx=21, ipady=3, pady=(0, 5))


def save_demo():
    p, d = patient_var.get().strip(), drug_var.get().strip()
    if not p or not d:
        messagebox.showwarning('Missing information', 'Enter both demo names first.')
        return
    if len(p) > 100 or len(d) > 100:
        messagebox.showwarning('Too long', 'Keep each name under 100 characters.')
        return
    # Prevent spreadsheet formula interpretation when opened in Excel.
    def safe(s):
        return "'" + s if s.lstrip().startswith(('=', '+', '-', '@', '\t', '\r')) else s
    fresh = not CSV_PATH.exists() or CSV_PATH.stat().st_size == 0
    try:
        with CSV_PATH.open('a', newline='', encoding='utf-8-sig') as f:
            w = csv.writer(f)
            if fresh:
                w.writerow(['Saved at (computer)', 'Patient', 'Drug', 'Volume (mL)', 'Device status'])
            w.writerow([datetime.now().strftime('%Y-%m-%d %I:%M:%S %p'), safe(p), safe(d), '', 'OFFLINE DEMO'])
    except OSError as e:
        messagebox.showerror('Save failed', str(e))
        return
    feedback_var.set('Demo entry saved to DoseMemory_Records.csv. Not a device operation.')
    refresh()
    messagebox.showinfo('Saved', 'Demo record saved on this laptop.\nThis is NOT a device operation record.')

save_btn = tk.Button(left, text='＋  Save demo record', command=save_demo,
                     bg=BLUE, fg=WHITE, activebackground='#0C5C9E', activeforeground=WHITE,
                     font=('Segoe UI', 11, 'bold'), relief='flat', cursor='hand2', padx=15, pady=10)
# Demo save remains available in history window only.

label(right, 'Arduino USB connection', 15, NAVY, True).pack(anchor='w', padx=21, pady=(7, 5))
port_line = tk.Frame(right, bg=WHITE)
port_line.pack(fill='x', padx=21, pady=(0, 10))
label(port_line, 'Port:', 10, NAVY, True).pack(side='left')
port_entry = tk.Entry(port_line, textvariable=port_var, width=8, font=('Segoe UI', 11))
port_entry.pack(side='left', padx=8)
connect_btn = tk.Button(port_line, text='Connect', bg=BLUE, fg=WHITE, relief='flat',
                        font=('Segoe UI', 10, 'bold'), padx=14, pady=7)
connect_btn.pack(side='left')

def send_command(value):
    if serial_device is None or not serial_device.is_open:
        messagebox.showwarning('Not connected', 'Connect to the Arduino first.')
        return False
    try:
        serial_device.write((value + '\n').encode('ascii'))
        return True
    except (serial.SerialException, OSError) as e:
        feedback_var.set(f'Serial send error: {e}')
        return False

def send_names():
    global sent_patient, sent_drug
    if time.monotonic() - connected_at < 3:
        messagebox.showinfo('Please wait', 'Wait 3 seconds after connecting, then try again.')
        return
    p, d = patient_var.get().strip(), drug_var.get().strip()
    if not p or not d:
        messagebox.showwarning('Missing names', 'Enter both demo names first.')
        return
    if len(p) > 7 or len(d) > 10 or not all(32 <= ord(c) <= 126 for c in p+d):
        messagebox.showwarning('Arduino limits', 'Patient: max 7 ASCII characters. Drug: max 10 ASCII characters. Use English letters.')
        return
    if send_command('PATIENT=' + p) and send_command('DRUG=' + d):
        sent_patient, sent_drug = p, d
        feedback_var.set('Names sent to Arduino for this session (not saved as an operation).')

def request_read():
    global read_lines
    if time.monotonic() - connected_at < 3:
        messagebox.showinfo('Please wait', 'Wait 3 seconds after connecting, then try again.')
        return
    read_lines = []
    if send_command('READ'):
        feedback_var.set('Reading the last saved EEPROM operation...')

def record_key(record):
    return (record['patient'], record['drug'], record['volume'],
            record['date'], record['time'])


def names_for_record(record):
    # Prefer names actually returned by Arduino. If its EEPROM contains blank
    # names, use names confirmed as sent during this connected session.
    copy = dict(record)
    if not copy['patient'].strip() and sent_patient:
        copy['patient'] = sent_patient
    if not copy['drug'].strip() and sent_drug:
        copy['drug'] = sent_drug
    return copy


def save_automatic_record(record):
    """Append only once for an identical device record, across restarts."""
    record = names_for_record(record)
    status = 'AUTO EEPROM ' + record['date'] + ' ' + record['time'] + ' | ' + record.get('result', 'Unknown (legacy)')
    try:
        if CSV_PATH.exists():
            with CSV_PATH.open('r', newline='', encoding='utf-8-sig') as f:
                for row in csv.DictReader(f):
                    if (row.get('Patient') == record['patient'] and
                        row.get('Drug') == record['drug'] and
                        row.get('Volume (mL)') == record['volume'] and
                        row.get('Device status') == status):
                        feedback_var.set('Automatic record already exists in CSV; skipped duplicate.')
                        return
        fresh = not CSV_PATH.exists() or CSV_PATH.stat().st_size == 0
        def safe(v):
            return "'" + v if v.lstrip().startswith(('=', '+', '-', '@', '\t', '\r')) else v
        with CSV_PATH.open('a', newline='', encoding='utf-8-sig') as f:
            writer = csv.writer(f)
            if fresh:
                writer.writerow(['Saved at (computer)', 'Patient', 'Drug', 'Volume (mL)', 'Device status'])
            writer.writerow([datetime.now().strftime('%Y-%m-%d %I:%M:%S %p'),
                             safe(record['patient']), safe(record['drug']),
                             record['volume'], status])
        refresh()
        feedback_var.set('New EEPROM operation automatically saved to CSV.')
    except (OSError, csv.Error) as exc:
        feedback_var.set(f'Automatic CSV save failed: {exc}')
        # Keep serial polling active; the footer reports the save error.


def save_last_device():
    if last_record is None:
        messagebox.showwarning('No device record', 'Press Read last operation first. Nothing has been saved.')
        return
    record = names_for_record(last_record)
    # Device stores only its most recent operation; user explicitly saves the read result.
    fresh = not CSV_PATH.exists() or CSV_PATH.stat().st_size == 0
    def safe(v):
        return "'" + v if v.lstrip().startswith(('=', '+', '-', '@', '\t', '\r')) else v
    try:
        with CSV_PATH.open('a', newline='', encoding='utf-8-sig') as f:
            writer = csv.writer(f)
            if fresh:
                writer.writerow(['Saved at (computer)', 'Patient', 'Drug', 'Volume (mL)', 'Device status'])
            writer.writerow([datetime.now().strftime('%Y-%m-%d %I:%M:%S %p'),
                             safe(record['patient']), safe(record['drug']),
                             record['volume'], 'DEVICE EEPROM ' + record['date'] + ' ' + record['time'] + ' | ' + record.get('result', 'Unknown (legacy)')])
    except OSError as e:
        messagebox.showerror('Save failed', str(e))
        return
    refresh()
    feedback_var.set('Last EEPROM record saved to CSV. Check for duplicates before saving again.')
    messagebox.showinfo('Saved', 'The last EEPROM record was copied to this laptop.\nThis is an educational air-only prototype.')

def new_operation():
    global reset_pending
    if reset_pending or auto_pending or pending_target is not None:
        messagebox.showinfo('Please wait', 'Wait for the current operation or save to finish.')
        return
    if time.monotonic() - connected_at < 3:
        return
    if send_command('NEW_OPERATION'):
        reset_pending = True
        feedback_var.set('Waiting for Arduino to confirm reset...')
        root.after(5000, reset_timeout)


def reset_timeout():
    global reset_pending
    if reset_pending:
        reset_pending = False
        feedback_var.set('Reset not confirmed. Names retained. Check device and retry.')


def clear_history():
    if auto_pending or reset_pending:
        messagebox.showinfo('Please wait', 'Wait for the pending operation to finish.')
        return
    if not messagebox.askyesno('Clear history', 'Clear all local records? A backup will be kept. Arduino EEPROM and edit audit are not erased.'):
        return
    if auto_pending or reset_pending:
        return
    try:
        if CSV_PATH.exists():
            backup = CSV_PATH.with_name('DoseMemory_Records_before_clear_' + datetime.now().strftime('%Y%m%d_%H%M%S_%f') + '.csv')
            shutil.copy2(CSV_PATH, backup)
            CSV_PATH.unlink()
        refresh()
        feedback_var.set('Local history cleared. EEPROM and backup retained.')
    except OSError as exc:
        messagebox.showerror('Clear failed', str(exc))


actions = tk.Frame(right, bg=WHITE)
actions.pack(fill='x', padx=21, pady=(0, 9))
for caption, fn in [('Send names', send_names), ('Read last operation', request_read), ('Save read record', save_last_device)]:
    tk.Button(actions, text=caption, command=fn, bg=PALE, fg=NAVY, relief='flat',
              font=('Segoe UI', 9, 'bold'), padx=7, pady=8).pack(side='left', padx=(0, 5))
extra_actions = tk.Frame(right, bg=WHITE)
extra_actions.pack(fill='x', padx=21, pady=(0, 5))
for caption, fn in [('New operation', new_operation),]:
    tk.Button(extra_actions, text=caption, command=fn, bg=PALE, fg=NAVY, relief='flat', padx=10, pady=6).pack(side='left', padx=(0, 5))
last_label = tk.StringVar(value='No EEPROM record read yet.')
# Keep last_label for internal record handling; display it only in the control-side panel.

def disconnect():
    global confirmed_target, pending_target
    confirmed_target = pending_target = None
    global serial_device, auto_pending, auto_read_sent, sent_patient, sent_drug, reset_pending
    reset_pending = False
    sent_patient, sent_drug = '', ''
    if serial_device is not None:
        try:
            serial_device.close()
        except (OSError, serial.SerialException):
            pass
    serial_device = None
    auto_pending = False
    auto_read_sent = False
    rx_buffer.clear()
    mode_var.set('Unknown'); live_var.set('— mL'); operation_var.set('Disconnected')
    temperature_var.set('— °C'); humidity_var.set('— %')
    connection_var.set('Disconnected')
    connect_btn.config(text='Connect')
    feedback_var.set('Arduino disconnected.')

def toggle_connection():
    global serial_device, read_lines, connected_at, rx_buffer
    if serial_device is not None and serial_device.is_open:
        disconnect()
        return
    try:
        serial_device = serial.Serial(port_var.get().strip(), baudrate=9600, timeout=0, write_timeout=1)
    except (serial.SerialException, OSError, ValueError) as e:
        serial_device = None
        messagebox.showerror('Connection failed', f'Could not open {port_var.get()}:\n{e}\n\nClose Arduino Serial Monitor if open.')
        return
    read_lines = []
    rx_buffer.clear()
    connected_at = time.monotonic()
    connection_var.set('Connected')
    connect_btn.config(text='Disconnect')
    root.after(3000, lambda: send_command('STATUS') if serial_device is not None and serial_device.is_open else None)
    feedback_var.set('Connected. Arduino UNO may restart when USB serial opens. Wait 2 seconds before reading.')

connect_btn.config(command=toggle_connection)

def process_line(line):
    global confirmed_target, pending_target
    global last_record, read_lines, auto_pending, auto_read_sent, auto_pending_since, reset_pending, sent_patient, sent_drug
    if not line:
        return
    if line.startswith('ENV='):
        try:
            t, h = map(float, line[4:].split(','))
            if not (-40 <= t <= 80 and 0 <= h <= 100):
                raise ValueError()
            temperature_var.set(f'{t:.1f} °C')
            humidity_var.set(f'{h:.1f} %')
        except ValueError:
            temperature_var.set('— °C'); humidity_var.set('— %')
        return
    if line.startswith('STATE='):
        operation_var.set(line[6:])
        return
    if line.startswith('LIVE='):
        try: live_var.set(f'{int(line[5:])/100:.2f} mL')
        except ValueError: pass
        return
    if line.startswith('TARGET_OK='):
        try:
            confirmed = int(line[len("TARGET_OK="):])
        except ValueError:
            return
        if not 0 <= confirmed <= 500:
            return
        if pending_target is not None and confirmed != pending_target:
            return
        confirmed_target = confirmed
        pending_target = None
        mode_var.set('Manual' if confirmed == 0 else 'Automatic')
        if confirmed:
            target_var.set(f'{confirmed/100:.2f}')
        feedback_var.set('Arduino confirmed mode: ' + mode_var.get())
        return
    if line in ('TARGET_REJECTED', 'START_REJECTED', 'BUSY'):
        if line == 'BUSY' and reset_pending:
            reset_pending = False
        if pending_target is not None:
            pending_target = None
            confirmed_target = None
            mode_var.set('Unknown')
            feedback_var.set('Target rejected. Check remaining travel and current volume.')
        feedback_var.set('Arduino rejected command: ' + line)
        return
    if line == 'NEW_OPERATION_OK':
        confirmed_target = 0
        pending_target = None
        mode_var.set('Manual'); live_var.set('0.00 mL')
        reset_pending = False
        patient_var.set(''); drug_var.set('')
        target_var.set('')
        sent_patient = ''; sent_drug = ''
        last_record = None; read_lines = []
        volume_var.set('0.00 mL')
        last_label.set('Ready for a new operation. Previous EEPROM record retained.')
        feedback_var.set('New operation ready. Check mechanical position before START.')
        return
    if line == 'NEW_OPERATION_REJECTED':
        reset_pending = False
        feedback_var.set('Reset rejected: stop motion, release buttons and check hardware.')
        return
    if line.startswith('Patient: '):
        read_lines = [line]
    elif read_lines and line.startswith(('Drug: ', 'Volume: ', 'Date: ', 'Result: ', 'Time: ')):
        read_lines.append(line)
        if line.startswith('Time: '):
            parts = {k.strip(): v.strip() for k, v in (item.split(': ', 1) for item in read_lines if ': ' in item)}
            if all(k in parts for k in ('Patient', 'Drug', 'Volume', 'Date', 'Time')):
                match = re.fullmatch(r'(\d+(?:\.\d+)?) mL', parts['Volume'])
                if match:
                    last_record = {'patient': parts['Patient'], 'drug': parts['Drug'],
                                   'volume': match.group(1), 'date': parts['Date'], 'time': parts['Time'], 'result': parts.get('Result', 'Unknown (legacy)')}
                    volume_var.set(parts['Volume'])
                    last_label.set(f"{parts['Patient']}  •  {parts['Drug']}\n{parts['Volume']}  •  {parts['Date']}  {parts['Time']}")
                    if auto_pending and auto_read_sent:
                        auto_pending = False
                        auto_read_sent = False
                        save_automatic_record(last_record)
                    else:
                        feedback_var.set('Last EEPROM operation received. Save manually if desired.')
            read_lines = []
    elif line == 'Last operation saved to EEPROM':
        if auto_capture_enabled:
            auto_pending = True
            auto_read_sent = False
            auto_pending_since = time.monotonic()
            feedback_var.set('New operation saved on Arduino. Waiting to read EEPROM...')
    elif line.startswith('Saved for this session: '):
        feedback_var.set('Arduino confirmed: ' + line)
    elif line == 'No saved operation':
        read_lines = []
        auto_pending = False
        auto_read_sent = False
        feedback_var.set('No operation is saved in Arduino EEPROM.')
    elif line.startswith(('START', 'STOP:', 'COMPLETED:', 'REVERSE', 'Last operation saved', 'RTC invalid', 'Display bus fault', 'DoseMemory ready', 'Check hardware', 'Command too long', 'Max characters')):
        feedback_var.set('Arduino: ' + line)

def poll_serial():
    global auto_pending, auto_read_sent
    # Nonblocking serial reads must be accumulated until a full newline.
    # readline() with timeout=0 can return incomplete fragments.
    if serial_device is not None and serial_device.is_open:
        try:
            available = serial_device.in_waiting
            if available:
                rx_buffer.extend(serial_device.read(min(available, 8192)))
            # Drain complete lines before checking the incomplete tail.
            while b'\n' in rx_buffer:
                raw, _, remainder = rx_buffer.partition(b'\n')
                rx_buffer[:] = remainder
                process_line(raw.decode('ascii', errors='replace').strip())
            if len(rx_buffer) > 2048:
                rx_buffer.clear()
                feedback_var.set('Invalid serial line discarded; request STATUS again.')
        except (serial.SerialException, OSError) as e:
            disconnect()
            feedback_var.set(f'Connection lost: {e}')
    if auto_pending and serial_device is not None and serial_device.is_open:
        elapsed = time.monotonic() - auto_pending_since
        if not auto_read_sent and elapsed >= 0.4:
            read_lines.clear()
            if send_command('READ'):
                auto_read_sent = True
            else:
                auto_pending = False
        elif elapsed > 8:
            auto_pending = False
            auto_read_sent = False
            feedback_var.set('Auto-read timed out. Use Read last operation manually.')
    root.after(60, poll_serial)

def on_close():
    disconnect()
    root.destroy()
root.protocol('WM_DELETE_WINDOW', on_close)

label(right, 'Safety: air-only educational tests. No clinical use.', 9, BLUE).pack(anchor='w', padx=21, pady=(3, 5))


control = tk.Frame(content, bg=WHITE, highlightbackground=BORDER, highlightthickness=1)
control.pack(side='bottom', fill='x', pady=(0, 4))
# Reserve control space before the middle panel in Tk's packing order.
control.pack_configure(before=middle)
record_panel = tk.Frame(control, bg=PALE, highlightbackground=BORDER, highlightthickness=1)
record_panel.pack(side='right', fill='y', padx=(5, 12), pady=8)
label(record_panel, 'Last device record', 10, NAVY, True).pack(anchor='w', padx=12, pady=(5, 3))
tk.Label(record_panel, textvariable=last_label, bg=PALE, fg=MUTED, justify='left',
         wraplength=235, font=('Segoe UI', 9), width=30, anchor='w').pack(fill='both', expand=True, padx=12, pady=(0, 5))
# Display-only progress, based on the confirmed target and reported estimate.
progress_panel = tk.Frame(control, bg=WHITE)
progress_panel.pack(side='right', fill='both', expand=True, padx=(5, 8), pady=8)
label(progress_panel, 'Volume progress', 10, NAVY, True).pack(pady=(2, 0))
progress_text = tk.Label(progress_panel, text='—', bg=WHITE, fg=BLUE, font=('Segoe UI', 18, 'bold'))
progress_text.pack()
progress_bar = ttk.Progressbar(progress_panel, orient='horizontal', mode='determinate', maximum=100, length=100)
progress_bar.pack(fill='x', padx=5, pady=3)
progress_detail = tk.Label(progress_panel, bg=WHITE, fg=MUTED, font=('Segoe UI', 8), justify='center')
progress_detail.pack()

def refresh_volume_progress():
    try:
        current = float(live_var.get().split()[0])
    except (ValueError, IndexError):
        current = None
    target = confirmed_target / 100 if mode_var.get() == 'Automatic' and confirmed_target else None
    if current is not None and target:
        percent = max(0, min(100, current / target * 100))
        progress_text.config(text=f'{percent:.0f}%')
        progress_bar['value'] = percent
        progress_detail.config(text=f'Est. {current:.2f} / {target:.2f} mL')
    else:
        progress_text.config(text=f'{current:.2f} mL' if current is not None and mode_var.get() == 'Manual' else '—')
        progress_bar['value'] = 0
        progress_detail.config(text='Manual • estimated' if mode_var.get() == 'Manual' else 'No confirmed target')
    root.after(150, refresh_volume_progress)

root.after(150, refresh_volume_progress)
controls_left = tk.Frame(control, bg=WHITE)
controls_left.pack(side='left', fill='y', before=progress_panel)
label(controls_left, 'Device control • Air only', 15, NAVY, True).pack(anchor='w', padx=21, pady=(5, 3))
line = tk.Frame(controls_left, bg=WHITE); line.pack(fill='x', padx=21, pady=5)
label(line, 'Current volume:', 11, NAVY, True).pack(side='left')
tk.Label(line, textvariable=live_var, bg=WHITE, fg=BLUE, font=('Segoe UI', 20, 'bold')).pack(side='left', padx=12)
label(line, 'Mode:', 10).pack(side='left', padx=(15, 3))
tk.Label(line, textvariable=mode_var, bg=WHITE, fg=NAVY).pack(side='left')
line2 = tk.Frame(controls_left, bg=WHITE); line2.pack(fill='x', padx=21, pady=(3, 5))
label(line2, 'Target (mL):', 10, NAVY, True).pack(side='left')
tk.Entry(line2, textvariable=target_var, width=7, font=('Segoe UI', 11)).pack(side='left', padx=5)
def target_timeout(request_id):
    global pending_target, confirmed_target
    if request_id == target_request_id and pending_target is not None:
        pending_target = confirmed_target = None
        mode_var.set('Unknown')
        feedback_var.set('No target confirmation. START blocked. Select mode again.')

def request_target(n):
    global pending_target, confirmed_target, target_request_id
    if serial_device is None or not serial_device.is_open or time.monotonic() - connected_at < 3:
        messagebox.showwarning('Not ready', 'Connect and wait 3 seconds first.')
        return
    if pending_target is not None or reset_pending or auto_pending:
        messagebox.showinfo('Please wait', 'Wait for the pending confirmation or save.')
        return
    confirmed_target = None
    mode_var.set('Confirming...')
    pending_target = n
    target_request_id += 1
    if send_command('TARGET='+str(n)):
        root.after(4000, lambda rid=target_request_id: target_timeout(rid))
    else:
        pending_target = None
        mode_var.set('Unknown')

def parse_target():
    from decimal import Decimal, InvalidOperation
    try:
        n = Decimal(target_var.get().strip().replace(',', '.')) * 100
        if not n.is_finite() or n != n.to_integral_value() or not 1 <= n <= 500:
            raise ValueError()
        return int(n)
    except (InvalidOperation, ValueError):
        messagebox.showwarning('Invalid target', 'Enter 0.01 to 5.00 mL, at most two decimal places.')
        return None

def start_device():
    if pending_target is not None or confirmed_target is None or reset_pending or auto_pending or time.monotonic() - connected_at < 3:
        messagebox.showwarning('Not ready', 'Wait for Arduino mode confirmation and any pending save.')
        return
    if confirmed_target:
        n = parse_target()
        if n is None: return
        if n != confirmed_target:
            messagebox.showwarning('Confirm target', 'Press Automatic to confirm the changed target before START.')
            return
    send_command('START')

def set_auto():
    n = parse_target()
    if n is not None: request_target(n)

for text, fn in [('Automatic',set_auto),('Manual',lambda:request_target(0)),('START',start_device)]:
    tk.Button(line2,text=text,command=fn,bg=BLUE,fg=WHITE,relief='flat',padx=12,pady=8,font=('Segoe UI',10,'bold')).pack(side='left',padx=4)

history = tk.Frame(content, bg=WHITE) # intentionally not packed; history opens separately
top = tk.Frame(history, bg=WHITE)
top.pack(fill='x', padx=19, pady=(14, 8))
label(top, 'Saved history (demo + copied EEPROM records)', 15, NAVY, True).pack(side='left')
tk.Button(top, text='Refresh history', command=lambda: refresh(), bg=PALE, fg=BLUE,
          relief='flat', cursor='hand2', font=('Segoe UI', 10, 'bold'), padx=12, pady=7).pack(side='right')
tk.Button(top, text='Open in Excel', command=lambda: open_csv(), bg=PALE, fg=NAVY,
          relief='flat', cursor='hand2', font=('Segoe UI', 10, 'bold'), padx=12, pady=7).pack(side='right', padx=(0, 8))
tk.Button(top, text='View details', command=lambda: show_selected_details(), bg=BLUE, fg=WHITE,
          relief='flat', cursor='hand2', font=('Segoe UI', 10, 'bold'), padx=12, pady=7).pack(side='right', padx=(0, 8))

cols = ('time', 'patient', 'drug', 'volume', 'status')
table_wrap = tk.Frame(history, bg=WHITE)
table_wrap.pack(fill='both', expand=True, padx=19, pady=(0, 5))
tree = ttk.Treeview(table_wrap, columns=cols, show='headings', style='Medical.Treeview', height=5)
for key, title, width in [
    ('time', 'Saved at', 180), ('patient', 'Patient', 160), ('drug', 'Drug', 150),
    ('volume', 'Volume (mL)', 110), ('status', 'Record type', 160),
]:
    tree.heading(key, text=title)
    tree.column(key, width=width, minwidth=90, stretch=True)
scroll = ttk.Scrollbar(table_wrap, orient='vertical', command=tree.yview)
tree.configure(yscrollcommand=scroll.set)
scroll.pack(side='right', fill='y')
tree.pack(side='left', fill='both', expand=True)



def open_csv():
    """Open the saved CSV in the Windows default associated application."""
    if not CSV_PATH.is_file():
        messagebox.showinfo('No history yet', 'No CSV history has been saved yet.')
        return
    try:
        os.startfile(str(CSV_PATH))  # Windows: Excel if CSV is associated with Excel
        feedback_var.set('Opened saved CSV history in its default Windows application.')
    except (OSError, AttributeError) as exc:
        messagebox.showerror('Cannot open history', f'Could not open the CSV file:\n{exc}\n\nLocation: {CSV_PATH}')


def edit_selected_names(source_tree, refresh_callback):
    selection = source_tree.selection()
    if not selection:
        messagebox.showinfo('Choose a record', 'Select a saved record first.')
        return
    original = list(source_tree.item(selection[0], 'values'))
    if len(original) < 5:
        return
    dialog = tk.Toplevel(root)
    dialog.title('DoseMemory | Correct record labels')
    dialog.geometry('490x320')
    dialog.resizable(False, False)
    dialog.configure(bg=WHITE)
    dialog.transient(root)
    dialog.grab_set()
    tk.Label(dialog, text='Correct saved names', bg=WHITE, fg=NAVY,
             font=('Segoe UI', 17, 'bold')).pack(anchor='w', padx=24, pady=(22, 6))
    tk.Label(dialog, text='Volume, time and device status remain unchanged. Edits are logged.',
             bg=WHITE, fg=MUTED, wraplength=435).pack(anchor='w', padx=24, pady=(0, 15))
    pvar = tk.StringVar(value=original[1])
    dvar = tk.StringVar(value=original[2])
    for caption, var in [('Patient (demo label)', pvar), ('Drug (demo label)', dvar)]:
        tk.Label(dialog, text=caption, bg=WHITE, fg=NAVY).pack(anchor='w', padx=24)
        tk.Entry(dialog, textvariable=var, font=('Segoe UI', 11)).pack(fill='x', padx=24, pady=(3, 12), ipady=4)

    def commit():
        newp, newd = pvar.get().strip(), dvar.get().strip()
        if not newp or not newd or len(newp) > 100 or len(newd) > 100:
            messagebox.showwarning('Invalid names', 'Enter both names (max 100 characters each).', parent=dialog)
            return
        if any(x.lstrip().startswith(('=', '+', '-', '@')) for x in (newp, newd)):
            messagebox.showwarning('Invalid names', 'Names cannot begin with spreadsheet formulas.', parent=dialog)
            return
        try:
            with CSV_PATH.open('r', newline='', encoding='utf-8-sig') as f:
                reader = csv.DictReader(f)
                fields = reader.fieldnames
                rows = list(reader)
            if not fields:
                raise ValueError('History file has no header.')
            target = None
            for i, r in enumerate(rows):
                current = [r.get('Saved at (computer)', ''), r.get('Patient', ''),
                           r.get('Drug', ''), r.get('Volume (mL)', ''),
                           r.get('Device status', '')]
                if current == original:
                    target = i
                    break
            if target is None:
                messagebox.showerror('Record changed', 'This row no longer matches the CSV. Refresh and try again.', parent=dialog)
                return
            oldp, oldd = rows[target].get('Patient', ''), rows[target].get('Drug', '')
            if (oldp, oldd) == (newp, newd):
                dialog.destroy()
                return
            # Back up the original file before changing any row.
            backup = CSV_PATH.with_suffix('.backup.csv')
            shutil.copy2(CSV_PATH, backup)
            # Keep a permanent log of manual changes.
            with AUDIT_PATH.open('a', newline='', encoding='utf-8-sig') as f:
                writer = csv.writer(f)
                if f.tell() == 0:
                    writer.writerow(['Edited at', 'Saved at', 'Volume (mL)', 'Device status',
                                     'Old patient', 'New patient', 'Old drug', 'New drug'])
                writer.writerow([datetime.now().isoformat(timespec='seconds'), original[0],
                                 original[3], original[4], oldp, newp, oldd, newd])
            rows[target]['Patient'], rows[target]['Drug'] = newp, newd
            temp = CSV_PATH.with_suffix('.tmp')
            with temp.open('w', newline='', encoding='utf-8-sig') as f:
                writer = csv.DictWriter(f, fieldnames=fields)
                writer.writeheader()
                writer.writerows(rows)
            os.replace(temp, CSV_PATH)
            refresh()
            refresh_callback()
            dialog.destroy()
            messagebox.showinfo('Updated', 'Names corrected. Original CSV backed up and edit logged.')
        except (OSError, csv.Error, ValueError) as exc:
            messagebox.showerror('Edit failed', str(exc), parent=dialog)

    tk.Button(dialog, text='Save correction', command=commit, bg=BLUE, fg=WHITE,
              font=('Segoe UI', 11, 'bold'), relief='flat', padx=20, pady=8).pack(pady=5)


def show_selected_details(event=None, source_tree=None):
    active_tree = source_tree if source_tree is not None else tree
    selected = active_tree.selection()
    if not selected:
        messagebox.showinfo('Choose a record', 'Select a row in Saved history first.')
        return
    vals = active_tree.item(selected[0], 'values')
    if len(vals) < 5:
        return
    saved_at, patient, drug, volume, status = vals[:5]
    is_demo = status == 'OFFLINE DEMO'
    dialog = tk.Toplevel(root)
    dialog.title('DoseMemory | Record details')
    dialog.geometry('520x465')
    dialog.resizable(False, False)
    dialog.configure(bg=BG)
    dialog.transient(root)
    dialog.grab_set()
    heading = tk.Frame(dialog, bg=WHITE, padx=25, pady=20)
    heading.pack(fill='x')
    tk.Label(heading, text='Operation details' if not is_demo else 'Demo entry details',
             bg=WHITE, fg=NAVY, font=('Segoe UI', 19, 'bold')).pack(anchor='w')
    tk.Label(heading, text='Saved history • educational prototype', bg=WHITE, fg=MUTED,
             font=('Segoe UI', 10)).pack(anchor='w', pady=(5, 0))
    body = tk.Frame(dialog, bg=WHITE, padx=25, pady=14,
                    highlightbackground=BORDER, highlightthickness=1)
    body.pack(fill='both', expand=True, padx=20, pady=17)
    details = [
        ('Patient', patient or '—'),
        ('Drug', drug or '—'),
        ('Volume', (volume + ' mL') if volume else 'Not recorded (demo entry)'),
        ('Saved on computer', saved_at or '—'),
        ('Record type / device date', status or '—'),
    ]
    for i, (key, value) in enumerate(details):
        tk.Label(body, text=key.upper(), bg=WHITE, fg=MUTED,
                 font=('Segoe UI', 9, 'bold')).pack(anchor='w', pady=(9 if i == 0 else 11, 2))
        tk.Label(body, text=value, bg=WHITE, fg=NAVY, anchor='w', justify='left',
                 wraplength=430, font=('Segoe UI', 11)).pack(anchor='w')
    tk.Button(dialog, text='Close', command=dialog.destroy, bg=BLUE, fg=WHITE,
              font=('Segoe UI', 11, 'bold'), relief='flat', padx=26, pady=9).pack(pady=(0, 15))


def open_history_window():
    """Show the entire CSV history independently of laptop screen height."""
    win = tk.Toplevel(root)
    win.title('DoseMemory | Saved history')
    win.geometry('960x540')
    win.minsize(700, 390)
    win.configure(bg=BG)
    win.transient(root)
    titlebar = tk.Frame(win, bg=WHITE, padx=20, pady=16)
    titlebar.pack(fill='x')
    tk.Label(titlebar, text='Saved history', bg=WHITE, fg=NAVY,
             font=('Segoe UI', 19, 'bold')).pack(side='left')
    area = tk.Frame(win, bg=WHITE, padx=16, pady=14)
    area.pack(fill='both', expand=True, padx=16, pady=16)
    table_area = tk.Frame(area, bg=WHITE)
    table_area.pack(fill='both', expand=True)
    history_tree = ttk.Treeview(table_area, columns=cols, show='headings',
                                style='Medical.Treeview')
    for key, title, width in [('time', 'Saved at', 180), ('patient', 'Patient', 150),
                              ('drug', 'Drug', 140), ('volume', 'Volume (mL)', 110),
                              ('status', 'Record type', 180)]:
        history_tree.heading(key, text=title)
        history_tree.column(key, width=width, minwidth=90, stretch=True)
    bar = ttk.Scrollbar(table_area, orient='vertical', command=history_tree.yview)
    history_tree.configure(yscrollcommand=bar.set)
    bar.pack(side='right', fill='y')
    history_tree.pack(side='left', fill='both', expand=True)

    displayed_rows = []

    def reload_history():
        displayed_rows.clear()
        for item in history_tree.get_children():
            history_tree.delete(item)
        try:
            if CSV_PATH.is_file():
                with CSV_PATH.open('r', newline='', encoding='utf-8-sig') as f:
                    for index, record in enumerate(csv.DictReader(f)):
                        displayed_rows.append(record)
                        history_tree.insert('', 'end', iid=str(index), values=(
                            record.get('Saved at (computer)', ''), record.get('Patient', ''),
                            record.get('Drug', ''), record.get('Volume (mL)', ''),
                            record.get('Device status', '')))
        except (OSError, csv.Error) as exc:
            messagebox.showerror('History error', str(exc), parent=win)

    def delete_selected_record():
        selected = history_tree.selection()
        if len(selected) != 1:
            messagebox.showinfo('Choose a record', 'Select exactly one record.', parent=win)
            return
        if auto_pending or reset_pending:
            messagebox.showinfo('Please wait', 'Wait for the pending operation to finish.', parent=win)
            return
        index = int(selected[0])
        snapshot = list(displayed_rows)
        if not messagebox.askyesno('Delete selected record',
                                   'Delete this one local record? A backup will be kept. Arduino EEPROM is unchanged.', parent=win):
            return
        if auto_pending or reset_pending:
            return
        temp = CSV_PATH.with_suffix('.delete.tmp')
        try:
            with CSV_PATH.open('r', newline='', encoding='utf-8-sig') as f:
                reader = csv.DictReader(f)
                fields = reader.fieldnames
                rows = list(reader)
            if not fields or rows != snapshot or not 0 <= index < len(rows):
                messagebox.showwarning('History changed', 'Refresh and select the record again.', parent=win)
                reload_history()
                return
            backup = CSV_PATH.with_name('DoseMemory_Records_before_delete_' + datetime.now().strftime('%Y%m%d_%H%M%S_%f') + '.csv')
            shutil.copy2(CSV_PATH, backup)
            del rows[index]
            with temp.open('w', newline='', encoding='utf-8-sig') as f:
                writer = csv.DictWriter(f, fieldnames=fields)
                writer.writeheader()
                writer.writerows(rows)
            os.replace(temp, CSV_PATH)
            refresh()
            reload_history()
            messagebox.showinfo('Deleted', 'Selected local record deleted. Backup retained.', parent=win)
        except (OSError, csv.Error, ValueError) as exc:
            messagebox.showerror('Delete failed', str(exc), parent=win)

    history_tree.bind('<Double-1>', lambda event: show_selected_details(event, history_tree))
    actions = tk.Frame(area, bg=WHITE)
    actions.pack(fill='x', pady=(14, 0))
    tk.Button(actions, text='View details', bg=BLUE, fg=WHITE, relief='flat',
              padx=16, pady=9, command=lambda: show_selected_details(source_tree=history_tree)).pack(side='left')
    tk.Button(actions, text='Edit names', bg=PALE, fg=NAVY, relief='flat',
              padx=16, pady=9, command=lambda: edit_selected_names(history_tree, reload_history)).pack(side='left', padx=8)
    tk.Button(actions, text='Refresh', bg=PALE, fg=NAVY, relief='flat',
              padx=16, pady=9, command=reload_history).pack(side='left', padx=8)
    tk.Button(actions, text='Open in Excel', bg=PALE, fg=NAVY, relief='flat',
              padx=16, pady=9, command=open_csv).pack(side='left')
    tk.Button(actions, text='Clear history', bg=PALE, fg=NAVY, relief='flat', padx=12, pady=9, command=lambda: (clear_history(), reload_history())).pack(side='left', padx=8)
    tk.Button(actions, text='Save demo record', bg=PALE, fg=NAVY, relief='flat', command=lambda: (save_demo(), reload_history())).pack(side='left')
    delete_actions = tk.Frame(area, bg=WHITE)
    delete_actions.pack(fill='x', pady=(8, 0))
    tk.Button(delete_actions, text='Delete selected record', bg=PALE, fg=NAVY,
              relief='flat', padx=12, pady=9, command=delete_selected_record).pack(side='left')
    reload_history()
    def follow_history():
        if win.winfo_exists():
            reload_history()
            win.after(1500, follow_history)
    # Refresh on focus, without disrupting selection during editing.
    win.bind('<FocusIn>', lambda e: reload_history() if e.widget == win else None)


tree.bind('<Double-1>', show_selected_details)

def refresh():
    for item in tree.get_children():
        tree.delete(item)
    count = 0
    try:
        if CSV_PATH.exists():
            with CSV_PATH.open('r', newline='', encoding='utf-8-sig') as f:
                for row in csv.DictReader(f):
                    tree.insert('', 'end', values=(
                        row.get('Saved at (computer)', ''), row.get('Patient', ''),
                        row.get('Drug', ''), row.get('Volume (mL)', ''),
                        row.get('Device status', '')))
                    count += 1
    except (OSError, csv.Error) as e:
        feedback_var.set(f'Could not read saved history: {e}')
    count_var.set(str(count))

def tick():
    clock_var.set(datetime.now().strftime('%I:%M %p'))
    root.after(1000, tick)

refresh()
tick()
poll_serial()
root.mainloop()
