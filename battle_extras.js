/* Battle Analyzer Pro — módulos extras. Carregar depois do script principal. */
(() => {
  "use strict";
  const $x = id => document.getElementById(id);
  const fmtX = n => (Number(n) || 0).toLocaleString("pt-BR");
  const safeX = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const style = document.createElement("style");
  style.textContent = `
    .ba-extra-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
    .ba-extra-box{background:#0c1428;border:1px solid #303b5c;border-radius:12px;padding:12px;min-width:0}
    .ba-extra-box small{color:#94a3b8}.ba-extra-value{font-size:22px;font-weight:bold;margin-top:6px;overflow-wrap:anywhere}
    .ba-extra-actions{display:flex;gap:7px;flex-wrap:wrap}.ba-extra-actions button{flex:1}
    #baChart{width:100%;height:190px;display:block;background:#0c1428;border-radius:10px}
    .ba-progress{height:12px;background:#334155;border-radius:20px;overflow:hidden;margin:10px 0}
    .ba-progress>div{height:100%;width:0;background:#8b5cf6;transition:width .3s}
    .ba-switch{display:flex;align-items:center;gap:8px;color:#c4b5fd;font-size:13px;margin:10px 0}
    @media(max-width:360px){.ba-extra-grid{grid-template-columns:1fr}}
  `;
  document.head.appendChild(style);

  function card(title, id, body) {
    const el = document.createElement("section");
    el.className = "card";
    el.innerHTML = `<h3>${title}</h3>${body}`;
    el.id = id;
    const footer = document.querySelector("footer");
    document.body.insertBefore(el, footer || null);
  }

  card("📈 Evolução e previsão", "baAnalytics", `
    <div class="ba-extra-grid">
      <div class="ba-extra-box"><small>Ritmo estimado — meu lado</small><div class="ba-extra-value" id="baRateMine">—</div><small>pontos por minuto</small></div>
      <div class="ba-extra-box"><small>Previsão ao fim de 5 min</small><div class="ba-extra-value" id="baForecast">—</div><small>estimativa baseada no ritmo observado</small></div>
    </div>
    <p class="small" id="baForecastNote">Aguardando dados da batalha.</p>
    <canvas id="baChart" width="700" height="220" aria-label="Gráfico de evolução do placar"></canvas>
  `);

  card("🎯 Meta de moedas da LIVE", "baGoal", `
    <label for="baGoalInput">Defina sua meta de moedas</label>
    <div class="row"><input id="baGoalInput" type="number" min="1" placeholder="Ex.: 5000"><button id="baGoalSave" class="green">Salvar meta</button></div>
    <div class="ba-progress"><div id="baGoalBar"></div></div>
    <p id="baGoalText" class="muted">Defina uma meta para acompanhar o progresso.</p>
  `);

  card("👑 Ranking VIP e apoiadores recorrentes", "baVip", `
    <div class="ba-extra-grid">
      <div class="ba-extra-box"><small>Novos apoiadores nesta sessão</small><div class="ba-extra-value" id="baNewSupporters">0</div></div>
      <div class="ba-extra-box"><small>Apoiadores recorrentes</small><div class="ba-extra-value" id="baRepeatSupporters">0</div></div>
    </div>
    <div id="baVipList"><p class="muted">Aguardando presentes...</p></div>
  `);

  card("🔊 Alertas e relatório", "baTools", `
    <label class="ba-switch"><input type="checkbox" id="baSound"> Ativar som para alertas importantes</label>
    <div class="ba-extra-actions">
      <button class="secondary" id="baReport">⬇ Exportar relatório CSV</button>
      <button class="secondary" id="baResetChart">Zerar gráfico desta sessão</button>
    </div>
    <p class="small" id="baSoundNote">O som só toca depois de ser ativado por você.</p>
  `);

  const goalKey = "battleAnalyzerGoal";
  const soundKey = "battleAnalyzerSound";
  let goal = Number(localStorage.getItem(goalKey)) || 0;
  let soundOn = localStorage.getItem(soundKey) === "1";
  let snapshots = [];
  let previousAlertCount = 0;
  let lastSampleAt = 0;
  let audioCtx = null;

  const goalInput = $x("baGoalInput");
  goalInput.value = goal || "";
  $x("baSound").checked = soundOn;

  $x("baGoalSave").addEventListener("click", () => {
    const n = Math.floor(Number(goalInput.value));
    if (!Number.isFinite(n) || n <= 0) return alert("Informe uma meta maior que zero.");
    goal = n;
    localStorage.setItem(goalKey, String(goal));
    renderGoal();
  });

  $x("baSound").addEventListener("change", e => {
    soundOn = e.target.checked;
    localStorage.setItem(soundKey, soundOn ? "1" : "0");
    if (soundOn) beep();
    $x("baSoundNote").textContent = soundOn ? "Som ativado." : "Som desativado.";
  });

  function beep() {
    if (!soundOn) return;
    try {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return;
      audioCtx = audioCtx || new AC();
      if (audioCtx.state === "suspended") audioCtx.resume();
      const osc = audioCtx.createOscillator();
      const gain = audioCtx.createGain();
      osc.connect(gain); gain.connect(audioCtx.destination);
      osc.frequency.value = 880;
      gain.gain.setValueAtTime(0.0001, audioCtx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.12, audioCtx.currentTime + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, audioCtx.currentTime + 0.25);
      osc.start(); osc.stop(audioCtx.currentTime + 0.26);
    } catch (_) {}
  }

  function currentScores() {
    const a = Number($x("s1")?.textContent?.replace(/\D/g, "")) || 0;
    const b = Number($x("s2")?.textContent?.replace(/\D/g, "")) || 0;
    const giftCoins = Number($x("totalMoedas")?.textContent?.replace(/\D/g, "")) || 0;
    return {a,b,giftCoins};
  }

  function renderGoal() {
    const coins = currentScores().giftCoins;
    const pct = goal ? Math.min(100, coins / goal * 100) : 0;
    $x("baGoalBar").style.width = pct + "%";
    $x("baGoalText").textContent = goal
      ? `${fmtX(coins)} / ${fmtX(goal)} moedas • ${pct.toFixed(1).replace(".", ",")}% da meta${coins >= goal ? " • META ALCANÇADA!" : ""}`
      : "Defina uma meta para acompanhar o progresso.";
  }

  function drawChart() {
    const c = $x("baChart"), ctx = c.getContext("2d");
    const w = c.width, h = c.height;
    ctx.clearRect(0,0,w,h);
    ctx.strokeStyle = "#334155"; ctx.lineWidth = 1;
    for(let i=1;i<=4;i++){const y=i*h/5;ctx.beginPath();ctx.moveTo(35,y);ctx.lineTo(w-12,y);ctx.stroke();}
    if (snapshots.length < 2) {
      ctx.fillStyle="#94a3b8";ctx.font="14px Arial";ctx.fillText("O gráfico será formado conforme os pontos forem atualizados.",45, h/2);
      return;
    }
    const max = Math.max(1,...snapshots.flatMap(p=>[p.a,p.b]));
    const xAt = i => 38 + i*(w-55)/(snapshots.length-1);
    const yAt = v => h-18-(v/max)*(h-42);
    [[ "a","#4ade80" ],["b","#facc15"]].forEach(([key,color])=>{
      ctx.strokeStyle=color;ctx.lineWidth=3;ctx.beginPath();
      snapshots.forEach((p,i)=>{const x=xAt(i),y=yAt(p[key]);if(i===0)ctx.moveTo(x,y);else ctx.lineTo(x,y);});
      ctx.stroke();
    });
    ctx.fillStyle="#4ade80";ctx.fillText("Meu lado",40,16);
    ctx.fillStyle="#facc15";ctx.fillText("Adversário",130,16);
  }

  function renderVip(list) {
    const gifts = list.filter(e => e && e.type === "gift");
    const stats = new Map();
    gifts.forEach(e => {
      const name = String(e.user || "Usuário");
      const old = stats.get(name) || {points:0,gifts:0,coins:0};
      old.points += Number(e.points) || 0;
      old.gifts += Number(e.count) || 0;
      old.coins += (Number(e.coins)||0) * (Number(e.count)||0);
      stats.set(name,old);
    });
    const sorted = [...stats.entries()].sort((a,b)=>b[1].points-a[1].points);
    $x("baNewSupporters").textContent = fmtX(sorted.filter(x=>x[1].gifts === 1).length);
    $x("baRepeatSupporters").textContent = fmtX(sorted.filter(x=>x[1].gifts > 1).length);
    $x("baVipList").innerHTML = sorted.length ? sorted.slice(0,10).map(([name,v],i)=>
      `<div class="top-user"><span>${i+1}. ${i===0?"👑":"🏅"} ${safeX(name)}<br><small>${fmtX(v.gifts)} presentes • ${fmtX(v.coins)} moedas</small></span><b>${fmtX(v.points)} pts</b></div>`
    ).join("") : '<p class="muted">Ainda não há apoiadores nesta sessão.</p>';
  }

  function updateExtras() {
    const now = Date.now();
    const s = currentScores();
    if (now-lastSampleAt >= 4000) {
      snapshots.push({t:now,a:s.a,b:s.b});
      if (snapshots.length>120) snapshots.shift();
      lastSampleAt = now;
      drawChart();
    }
    let rate = 0, forecast = "—";
    if (snapshots.length >= 2) {
      const first=snapshots[0], last=snapshots[snapshots.length-1];
      const minutes=(last.t-first.t)/60000;
      if(minutes>0) rate=Math.max(0,(last.a-first.a)/minutes);
      const remaining=300/60;
      forecast=fmtX(Math.round(s.a+rate*remaining))+" pts";
      $x("baForecastNote").textContent = `Estimativa simples: ${fmtX(Math.round(rate))} pontos/minuto observados. Não considera mudanças futuras no ritmo nem duração real restante.`;
    }
    $x("baRateMine").textContent = snapshots.length>=2 ? fmtX(Math.round(rate)) : "—";
    $x("baForecast").textContent = forecast;
    renderGoal();
    const list = Array.isArray(window.eventosCache) ? window.eventosCache : [];
    renderVip(list);
    const alerts=list.filter(e=>e.type==="alert");
    if(alerts.length>previousAlertCount && alerts.slice(previousAlertCount).some(e=>["turnaround","big_gift"].includes(e.alert_type))) beep();
    previousAlertCount=alerts.length;
  }

  $x("baResetChart").addEventListener("click",()=>{snapshots=[];lastSampleAt=0;drawChart();$x("baRateMine").textContent="—";$x("baForecast").textContent="—";});
  $x("baReport").addEventListener("click",()=>{
    const list=Array.isArray(window.eventosCache)?window.eventosCache:[];
    const gifts=list.filter(e=>e.type==="gift");
    const rows=[["tipo","usuario","presente_comentario","quantidade","moedas_unitarias","pontos","data"]];
    list.forEach(e=>rows.push([e.type||"",e.user||"",e.gift||e.comment||e.message||"",e.count||"",e.coins||"",e.points||"",e.timestamp||""]));
    const csv=rows.map(r=>r.map(v=>'"'+String(v??"").replace(/"/g,'""')+'"').join(";")).join("\r\n");
    const blob=new Blob(["\uFEFF"+csv],{type:"text/csv;charset=utf-8"});
    const url=URL.createObjectURL(blob),a=document.createElement("a");
    a.href=url;a.download="battle-analyzer-relatorio-"+new Date().toISOString().slice(0,10)+".csv";
    document.body.appendChild(a);a.click();a.remove();URL.revokeObjectURL(url);
  });

  drawChart();
  updateExtras();
  setInterval(updateExtras,4000);
})();
