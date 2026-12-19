(() => {
  const STATIONS = [
    'Component feeding', 'Graphite insertion', 'Eraser assembly', 'Quality control', 'Final inspection'
  ];
  const DEFECTS = [
    'Graphite core missing', 'Eraser missing',
    'Eraser holder incorrectly fitted', 'Pencil body damaged'
  ];
  const state = { running:false, busy:false, total:0, good:0, defective:0, currentStation:-1,
    productNumber:0, events:[], records:[], buckets:[], lastDefect:null, timer:null, cycleTimer:null };
  const $ = id => document.getElementById(id);
  const els = {
    start:$('startBtn'), stop:$('stopBtn'), reset:$('resetBtn'), total:$('totalCount'), good:$('goodCount'),
    defective:$('defectCount'), rate:$('qualityRate'), qualityBar:$('qualityBar'), machine:$('machineState'),
    sideState:$('sideState'), sideDot:$('sideDot'), pulse:$('mainPulse'), station:$('activeStation'),
    current:$('currentProduct'), progress:$('processProgress'), progressText:$('progressText'),
    faultBox:$('faultBox'), faultTitle:$('faultTitle'), faultMessage:$('faultMessage'),
    events:$('eventList'), eventCount:$('eventCount'), toast:$('toast'), canvas:$('outputChart')
  };
  const ctx = els.canvas.getContext('2d');
  const nowTime = () => new Date().toLocaleTimeString([], {hour:'2-digit',minute:'2-digit',second:'2-digit'});
  const pct = (n,d) => d ? Math.round(n/d*100) : 0;
  const wait = ms => new Promise(resolve => setTimeout(resolve,ms));

  function notify(message) {
    els.toast.textContent = message; els.toast.classList.add('show');
    clearTimeout(notify.timeout); notify.timeout = setTimeout(()=>els.toast.classList.remove('show'),2300);
  }
  function log(message,type='info') {
    state.events.unshift({time:nowTime(),message,type}); state.events = state.events.slice(0,60); renderEvents();
  }
  function renderEvents() {
    if (!state.events.length) {
      els.events.innerHTML = '<div class="empty-events"><span>≋</span><b>No events recorded yet</b><small>Start the production line to see activity.</small></div>';
    } else {
      els.events.innerHTML = state.events.map(e=>`<div class="event-row ${e.type}"><span class="event-time">${e.time}</span><i class="event-mark"></i><span class="event-message">${escapeHtml(e.message)}</span></div>`).join('');
    }
    els.eventCount.textContent = `${state.events.length} EVENTS`;
  }
  function escapeHtml(s){return String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
  function setRunning(on) {
    state.running=on;
    els.machine.textContent=on?'RUNNING':'STOPPED'; els.sideState.textContent=on?'SYSTEM RUNNING':(state.total?'SYSTEM STOPPED':'SYSTEM READY');
    els.sideDot.classList.toggle('running',on); els.pulse.classList.toggle('running',on);
    els.start.disabled=on; els.start.innerHTML=on?'<span>●</span> Production running':'<span>▶</span> Start production';
    els.stop.disabled=!on;
  }
  function renderMetrics() {
    const rate=pct(state.good,state.total), defectRate=pct(state.defective,state.total);
    els.total.textContent=state.total; els.good.textContent=state.good; els.defective.textContent=state.defective;
    els.rate.textContent=state.total?rate:'—'; els.qualityBar.style.width=rate+'%';
    $('donutRate').textContent=state.total?rate+'%':'—%';
    $('goodShare').textContent=`${state.good} units · ${state.total?rate:0}%`;
    $('defectShare').textContent=`${state.defective} units · ${state.total?defectRate:0}%`;
    $('qualityDonut').style.background=`conic-gradient(#329a70 0 ${rate}%, #d66b61 ${rate}% ${rate+defectRate}%, #e9edf0 ${rate+defectRate}% 100%)`;
    $('qualityBadge').textContent=state.total?(rate>=90?'ON TARGET':'REVIEW'):'NO DATA';
    $('chartTotal').textContent=`${state.total} units`;
    drawChart();
  }
  function setStation(index,progress) {
    state.currentStation=index;
    document.querySelectorAll('.station').forEach((el,i)=>{
      el.classList.toggle('active',i===index); el.classList.toggle('complete',i<index);
      el.querySelector('.station-state').textContent=i===index?'IN PROCESS':(i<index?'DONE':'IDLE');
    });
    els.station.textContent=index>=0?STATIONS[index]:'Waiting for start';
    els.progress.style.width=(progress||0)+'%'; els.progressText.textContent=(progress||0)+'%';
  }
  async function produceOne() {
    if (!state.running || state.busy) return;
    state.busy=true; state.productNumber++; const id=`P-${String(state.productNumber).padStart(4,'0')}`;
    els.current.textContent=id; log(`<b>${id}</b> entered the production line.`,'info');
    for(let i=0;i<STATIONS.length;i++) {
      if(!state.running){state.busy=false;setStation(-1,0);return;}
      setStation(i,Math.round((i/STATIONS.length)*100));
      await wait(340);
    }
    if(!state.running){state.busy=false;setStation(-1,0);return;}
    setStation(4,100);
    const defective=Math.random()<0.12; const reason=defective?DEFECTS[Math.floor(Math.random()*DEFECTS.length)]:null;
    state.total++;
    if(defective){state.defective++;state.lastDefect={id,reason};log(`<b>${id}</b> rejected — ${reason}.`,'bad');
      els.faultBox.classList.add('alert');$('faultTitle').textContent=`${id} rejected`; $('faultMessage').textContent=reason;
    } else {state.good++;log(`<b>${id}</b> passed quality inspection.`,'good');}
    state.records.push({timestamp:new Date().toISOString(),product_id:id,status:defective?'DEFECTIVE':'GOOD',defect_reason:reason||'',total:state.total,good:state.good,defective:state.defective});
    state.buckets.push({good:state.good,defective:state.defective}); state.buckets=state.buckets.slice(-12);
    renderMetrics();
    await wait(160);
    if(state.running){setStation(-1,0);}
    state.busy=false;
  }
  async function start() {
    if(state.running)return;
    setRunning(true); log('Production started by operator.','good');
    while(state.running){await produceOne();if(state.running)await wait(850);}
  }
  function stop(){if(!state.running)return;setRunning(false);log('Production stopped by operator.','info');}
  function reset(){stop();state.total=state.good=state.defective=0;state.productNumber=0;state.records=[];state.buckets=[];state.lastDefect=null;state.busy=false;els.current.textContent='—';setStation(-1,0);els.faultBox.classList.remove('alert');$('faultTitle').textContent='No active quality alerts';$('faultMessage').textContent='The inspection system is ready.';renderMetrics();log('System reset. Production counters cleared.','info');els.sideState.textContent='SYSTEM READY';notify('Production counters have been reset.');}
  function drawChart(){
    const rect=els.canvas.getBoundingClientRect(), dpr=window.devicePixelRatio||1;
    const w=Math.max(280,rect.width),h=Math.max(170,rect.height);
    els.canvas.width=w*dpr;els.canvas.height=h*dpr;ctx.setTransform(dpr,0,0,dpr,0,0);ctx.clearRect(0,0,w,h);
    const pad={l:30,r:9,t:12,b:25}, cw=w-pad.l-pad.r,ch=h-pad.t-pad.b;
    ctx.font='9px DM Mono, monospace';ctx.fillStyle='#a1abb4';ctx.strokeStyle='#edf0f2';ctx.lineWidth=1;
    for(let i=0;i<=4;i++){let y=pad.t+ch*i/4;ctx.beginPath();ctx.moveTo(pad.l,y);ctx.lineTo(w-pad.r,y);ctx.stroke();ctx.fillText(String(4-i),4,y+3);}
    const points=state.buckets.length?state.buckets:[{good:0,defective:0}];
    const max=Math.max(4,...points.map(p=>p.good+p.defective));
    const step=cw/Math.max(4,points.length);const barW=Math.min(18,step*.55);
    points.forEach((p,i)=>{const x=pad.l+(i+.5)*step;const gh=(p.good/max)*ch,dh=(p.defective/max)*ch;
      ctx.fillStyle='#329a70';ctx.fillRect(x-barW/2,pad.t+ch-gh,barW,gh);
      ctx.fillStyle='#d66b61';ctx.fillRect(x-barW/2,pad.t+ch-gh-dh,barW,dh);
    });
    ctx.fillStyle='#a1abb4';ctx.textAlign='center';['-11','-9','-7','-5','-3','NOW'].forEach((label,i)=>{if(i<6)ctx.fillText(label,pad.l+cw*i/5,h-5);});ctx.textAlign='left';
    $('chartEmpty').style.display=state.total?'none':'grid';
  }
  function exportCsv(){
    if(!state.records.length){notify('No production records to export yet.');return;}
    const headers=['timestamp','product_id','status','defect_reason','total','good','defective'];
    const rows=state.records.map(r=>headers.map(k=>'"'+String(r[k]).replace(/"/g,'""')+'"').join(','));
    const blob=new Blob([[headers.join(','),...rows].join('\n')],{type:'text/csv;charset=utf-8;'});
    const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='pencil-production-records.csv';a.click();URL.revokeObjectURL(url);notify('Production data exported.');
  }
  els.start.addEventListener('click',start);els.stop.addEventListener('click',stop);els.reset.addEventListener('click',reset);
  $('exportBtn').addEventListener('click',exportCsv);$('clearLogBtn').addEventListener('click',()=>{state.events=[];renderEvents();notify('Event log cleared.');});
  window.addEventListener('resize',drawChart);
  $('todayLabel').textContent=new Date().toLocaleDateString(undefined,{day:'2-digit',month:'short',year:'numeric'}).toUpperCase();
  setRunning(false);setStation(-1,0);renderMetrics();renderEvents();
  log('System initialized. Ready to start production.','info');
})();
