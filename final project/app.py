import os, random, threading, time
from datetime import datetime, timezone
from queue import Queue, Empty
import tkinter as tk
from tkinter import ttk

try:
    from influxdb_client import InfluxDBClient, Point, WritePrecision
    from influxdb_client.client.write_api import SYNCHRONOUS
except ImportError:
    InfluxDBClient = Point = WritePrecision = SYNCHRONOUS = None

INFLUX_URL = os.getenv('INFLUX_URL', 'http://localhost:8086')
INFLUX_TOKEN = os.getenv('INFLUX_TOKEN', 'srh-pencil-token')
INFLUX_ORG = os.getenv('INFLUX_ORG', 'srh')
INFLUX_BUCKET = os.getenv('INFLUX_BUCKET', 'pencil_production')
CYCLE_SECONDS = float(os.getenv('CYCLE_SECONDS', '2.0'))
PRODUCT_DEFECT_PROBABILITY = float(os.getenv('PRODUCT_DEFECT_PROBABILITY', '0.12'))
MACHINE_FAULT_PROBABILITY = float(os.getenv('MACHINE_FAULT_PROBABILITY', '0.002'))
STATION_DELAY = 0.12

STATIONS = [
    ('1. Component Feeding', 'Feed pencil body, graphite core, eraser and holder.'),
    ('2. Graphite Insertion', 'Insert and align the graphite core in the pencil body.'),
    ('3. Ferrule and Eraser Assembly', 'Fit the metal holder and attach the eraser.'),
    ('4. Quality Control', 'Check component presence, alignment and visible damage.'),
    ('5. Final Inspection', 'Confirm the completed pencil and record its quality result.'),
]
DEFECT_REASONS = ['Graphite core missing', 'Eraser missing', 'Eraser holder incorrectly fitted', 'Pencil body damaged']

class ProductionLine:
    """Thread-safe production simulation; UI updates are passed through a queue."""
    def __init__(self, event_queue):
        self.events = event_queue
        self.lock = threading.RLock()
        self.running = self.faulted = False
        self.total = self.good = self.defective = 0
        self.product_seq = 0  # not cleared by Reset, so product IDs stay unique during one program run
        self.thread = None
        self.stop_event = threading.Event()
        self.influx_client = self.write_api = None
        self.write_queue = Queue()
        self.writer_thread = None
        self.influx_status = 'Not connected'
        self._connect_influx()

    def emit(self, event, value): self.events.put((event, value))

    def _connect_influx(self):
        if InfluxDBClient is None:
            self.influx_status = 'Package missing — install requirements.txt'; return
        client = None
        try:
            client = InfluxDBClient(url=INFLUX_URL, token=INFLUX_TOKEN, org=INFLUX_ORG, timeout=2500)
            client.health()
            self.influx_client = client
            self.write_api = client.write_api(write_options=SYNCHRONOUS)
            self.influx_status = 'Connected'
            self.writer_thread = threading.Thread(target=self._writer_loop, daemon=True)
            self.writer_thread.start()
        except Exception as exc:
            self.influx_status = f'Unavailable: {type(exc).__name__}'
            if client: client.close()

    def _submit_point(self, point):
        if self.write_api: self.write_queue.put(point)

    def _writer_loop(self):
        """Background writer: a slow or offline database never delays the production cycle."""
        while True:
            point = self.write_queue.get()
            if point is None: break
            try: self.write_api.write(bucket=INFLUX_BUCKET, org=INFLUX_ORG, record=point)
            except Exception as exc: self.emit('log', f'InfluxDB write failed: {exc}')

    def _write_measurement(self, product_id, status, reason, temperature):
        if not self.write_api: return
        try:
            with self.lock: counts = (self.total, self.good, self.defective)
            point = (Point('production').tag('product', 'pencil').tag('product_id', product_id)
                .tag('status', status.lower()).tag('station', 'Final Inspection')
                .tag('defect_reason', reason or 'none')
                .field('total', counts[0]).field('good', counts[1]).field('defective', counts[2])
                .field('temperature_c', float(temperature))
                .time(datetime.now(timezone.utc), WritePrecision.NS))
            self._submit_point(point)
        except Exception as exc: self.emit('log', f'InfluxDB write failed: {exc}')

    def start(self):
        with self.lock:
            if self.faulted:
                self.emit('log', 'Start rejected: clear the machine fault using Reset.'); return
            if self.running: return
            self.running = True
            self.stop_event.clear()
            run_stop_event = threading.Event()
            self.stop_event = run_stop_event
            self.thread = threading.Thread(target=self._production_loop, args=(run_stop_event,), daemon=True)
            self.thread.start()
        self.emit('state', 'RUNNING'); self.emit('log', 'Production started.')

    def stop(self):
        with self.lock:
            was_running = self.running
            self.running = False
            self.stop_event.set()
        if was_running:
            self.emit('state', 'STOPPED'); self.emit('log', 'Production stopped by operator.')

    def _write_machine_event(self, station, reason):
        if not self.write_api: return
        try:
            point = (Point('machine_event').tag('event_type', 'fault')
                .tag('station', station).field('fault', 1)
                .field('description', str(reason))
                .time(datetime.now(timezone.utc), WritePrecision.NS))
            self._submit_point(point)
        except Exception as exc:
            self.emit('log', f'InfluxDB fault-event write failed: {exc}')

    def trigger_machine_fault(self, station='Graphite Insertion', reason='Simulated station malfunction'):
        with self.lock:
            if self.faulted: return
            self.faulted = True; self.running = False; self.stop_event.set()
        message = f'MACHINE FAULT at {station}: {reason}. Press Reset to acknowledge.'
        self._write_machine_event(station, reason)
        self.emit('state', 'FAULT'); self.emit('fault', message); self.emit('log', message)

    def reset(self):
        self.stop()
        with self.lock:
            self.faulted = False; self.total = self.good = self.defective = 0
        self.emit('counts', (0, 0, 0)); self.emit('state', 'READY')
        self.emit('fault', 'No active machine fault'); self.emit('station', 'Waiting for production...')
        self.emit('log', 'System reset. Counters cleared and fault acknowledged.')

    def _production_loop(self, run_stop_event):
        while not run_stop_event.wait(CYCLE_SECONDS):
            with self.lock:
                if not self.running or self.faulted: break
                product_id = f'P-{self.product_seq + 1:04d}'
            failed_station = None
            reason = None
            for station, description in STATIONS:
                if run_stop_event.wait(STATION_DELAY): return
                self.emit('station', f'{station} — {description}')
                if random.random() < MACHINE_FAULT_PROBABILITY:
                    failed_station = station; break
                if station.startswith('4.') and random.random() < PRODUCT_DEFECT_PROBABILITY:
                    reason = random.choice(DEFECT_REASONS)  # defect found at Quality Control
            if failed_station:
                self.trigger_machine_fault(failed_station, 'Station failed during the production cycle'); break
            status = 'DEFECTIVE' if reason else 'GOOD'
            with self.lock:
                # Prevent a product being committed after Stop or Reset.
                if run_stop_event.is_set() or not self.running: return
                self.product_seq += 1
                self.total += 1
                if reason: self.defective += 1
                else: self.good += 1
                counts = (self.total, self.good, self.defective)
            self.emit('counts', counts)
            if reason:
                self.emit('product_defect', f'{product_id}: {reason}')
                self.emit('log', f'{product_id} rejected: {reason}')
            else: self.emit('log', f'{product_id} passed quality inspection.')
            # Illustrative simulated value; it is not measured factory temperature.
            self._write_measurement(product_id, status, reason, round(random.uniform(21, 27), 2))
        with self.lock:
            if self.running and not self.faulted:
                self.running = False; self.emit('state', 'STOPPED')

    def close(self):
        self.stop()
        if self.thread and self.thread.is_alive(): self.thread.join(timeout=1)
        if self.writer_thread:
            self.write_queue.put(None); self.writer_thread.join(timeout=5)
        if self.influx_client: self.influx_client.close()

class HMI(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('Pencil Manufacturing System | SRH Advanced Programming')
        self.geometry('960x700'); self.minsize(850, 620); self.configure(bg='#eef2f6')
        self.events = Queue(); self.line = ProductionLine(self.events)
        self._build_ui(); self._refresh_status(); self.after(150, self._process_events)
        self.protocol('WM_DELETE_WINDOW', self._on_close)

    def _build_ui(self):
        style = ttk.Style(self); style.theme_use('clam')
        style.configure('TButton', font=('Segoe UI', 10), padding=8)
        style.configure('Title.TLabel', font=('Segoe UI', 20, 'bold'), background='#eef2f6')
        style.configure('Card.TLabelframe', background='white', padding=12)
        style.configure('Card.TLabelframe.Label', font=('Segoe UI', 11, 'bold'))
        ttk.Label(self, text='PENCIL MANUFACTURING SYSTEM', style='Title.TLabel').pack(anchor='w', padx=22, pady=(20,2))
        ttk.Label(self, text='Five-stage production line simulation • SRH Applied Mechatronics').pack(anchor='w', padx=24, pady=(0,15))
        top = ttk.Frame(self); top.pack(fill='x', padx=20)
        self.state_var = tk.StringVar(value='READY'); self.influx_var = tk.StringVar(value=f'InfluxDB: {self.line.influx_status}')
        state = ttk.LabelFrame(top, text='Machine state', style='Card.TLabelframe'); state.pack(side='left', fill='both', expand=True, padx=(0,8))
        self.state_label = tk.Label(state, textvariable=self.state_var, font=('Segoe UI',18,'bold'), fg='#176b3a', bg='white'); self.state_label.pack(anchor='w')
        ttk.Label(state, textvariable=self.influx_var, background='white').pack(anchor='w', pady=(5,0))
        controls = ttk.LabelFrame(top, text='Operator controls', style='Card.TLabelframe'); controls.pack(side='left', fill='both', expand=True, padx=(8,0))
        row = ttk.Frame(controls); row.pack(anchor='w')
        ttk.Button(row, text='▶ Start', command=self.line.start).pack(side='left', padx=(0,4))
        ttk.Button(row, text='■ Stop', command=self.line.stop).pack(side='left', padx=4)
        ttk.Button(row, text='↻ Reset / Acknowledge', command=self.line.reset).pack(side='left', padx=4)
        ttk.Button(row, text='⚠ Simulate fault', command=self._simulate_fault).pack(side='left', padx=4)
        middle = ttk.Frame(self); middle.pack(fill='both', expand=True, padx=20, pady=14)
        counters = ttk.LabelFrame(middle, text='Production counters', style='Card.TLabelframe'); counters.pack(fill='x', pady=(0,12))
        self.counter_vars = [tk.StringVar(value='0') for _ in range(3)]
        for i,(label,color) in enumerate([('Total produced','#26364a'),('Good products','#176b3a'),('Defective products','#b42318')]):
            frame=ttk.Frame(counters); frame.pack(side='left', expand=True, fill='x', padx=10)
            tk.Label(frame,text=label,bg='white',fg='#586575',font=('Segoe UI',10)).pack()
            tk.Label(frame,textvariable=self.counter_vars[i],bg='white',fg=color,font=('Segoe UI',24,'bold')).pack()
        stations=ttk.LabelFrame(middle,text='Production stations',style='Card.TLabelframe'); stations.pack(fill='x',pady=(0,12))
        self.station_var=tk.StringVar(value='Waiting for production...')
        ttk.Label(stations,textvariable=self.station_var,background='white',font=('Segoe UI',10),wraplength=880).pack(anchor='w')
        self.progress=ttk.Progressbar(stations,mode='indeterminate',length=500); self.progress.pack(fill='x',pady=(10,0))
        quality=ttk.LabelFrame(middle,text='Quality control / machine fault',style='Card.TLabelframe'); quality.pack(fill='x',pady=(0,12))
        self.fault_var=tk.StringVar(value='No active machine fault')
        self.fault_label=tk.Label(quality,textvariable=self.fault_var,bg='white',fg='#176b3a',font=('Segoe UI',10,'bold'),wraplength=880,justify='left'); self.fault_label.pack(anchor='w')
        self.defect_var=tk.StringVar(value='No product rejected yet')
        tk.Label(quality,textvariable=self.defect_var,bg='white',fg='#b54708',font=('Segoe UI',9),wraplength=880,justify='left').pack(anchor='w',pady=(6,0))
        log_frame=ttk.LabelFrame(middle,text='Production event log',style='Card.TLabelframe'); log_frame.pack(fill='both',expand=True)
        self.log=tk.Text(log_frame,height=9,wrap='word',font=('Consolas',9),bg='#101923',fg='#dce6f1',insertbackground='white'); self.log.pack(fill='both',expand=True)
        self._add_log('System initialized. Start production or use Simulate fault to demonstrate fault handling.')
        ttk.Label(self,text='Educational simulation only — no physical machinery or sensors are connected.',foreground='#68778a',background='#eef2f6').pack(anchor='e',padx=22,pady=(0,12))

    def _simulate_fault(self): self.line.trigger_machine_fault('Graphite Insertion','Operator-triggered demonstration fault')
    def _add_log(self,message):
        self.log.insert('end',f"[{datetime.now().strftime('%H:%M:%S')}] {message}\n"); self.log.see('end')
    def _process_events(self):
        try:
            while True:
                event,value=self.events.get_nowait()
                if event=='state': self.state_var.set(value); self._refresh_status()
                elif event=='counts':
                    for var,count in zip(self.counter_vars,value): var.set(str(count))
                elif event=='station': self.station_var.set(value)
                elif event=='fault': self.fault_var.set(value); self.fault_label.configure(fg='#b42318' if value!='No active machine fault' else '#176b3a')
                elif event=='product_defect': self.defect_var.set(f'Latest product rejection: {value}')
                elif event=='log': self._add_log(value)
        except Empty: pass
        self.after(150,self._process_events)
    def _refresh_status(self):
        state=self.state_var.get(); color={'RUNNING':'#176b3a','STOPPED':'#b54708','READY':'#176b3a','FAULT':'#b42318'}.get(state,'#b42318')
        self.state_label.configure(fg=color)
        if state=='RUNNING': self.progress.start(12)
        else: self.progress.stop()
    def _on_close(self): self.line.close(); self.destroy()

if __name__=='__main__': HMI().mainloop()
