const byId = id => document.getElementById(id);
const money = amount => new Intl.NumberFormat("es-PE", {style:"currency", currency:"PEN", maximumFractionDigits:0}).format(amount);
// Invented fixtures. Public edition has no network dependency or client uploads.
const periods = ["Abril", "Mayo", "Junio"];
const tariffs = [0.48, 0.50, 0.54];
const volumes = [41000, 39400, 39800];
const groups = [
  ["Climatización", [["Bomba de circulación", .17], ["Unidad de frío", .34]]],
  ["Iluminación", [["Sala de ventas", .22], ["Almacén", .11]]],
  ["Servicios", [["Cajas", .10], ["Oficinas", .06]]],
];
function render() {
  const siteScale = byId("site").selectedIndex === 0 ? 1 : .76;
  const month = byId("period").selectedIndex;
  const total = volumes[month] * siteScale;
  const bills = volumes.map((v,i) => v*siteScale*tariffs[i] + 900);
  const night = total * .11;
  const rate = tariffs[month];
  const share = Number(byId("pct").value) / 100;
  const stores = Math.max(1, Math.min(300, Number(byId("stores").value) || 1));
  const change = month ? bills[month]-bills[month-1] : 0;
  const explanation = month ? `La factura ${change>=0?"subió":"bajó"} ${money(Math.abs(change))} respecto de ${periods[month-1].toLowerCase()}. La tarifa pasó de S/ ${tariffs[month-1].toFixed(2)} a S/ ${rate.toFixed(2)} por kWh.` : "Primer período de la serie de demostración.";
  byId("bill").textContent = money(bills[month]);
  byId("comparison").textContent = explanation;
  byId("history").replaceChildren(...bills.map((bill,i) => {
    const button = document.createElement("button");
    button.setAttribute("aria-pressed", String(i === month));
    const bar = document.createElement("i");
    bar.style.width = 100*bill/Math.max(...bills)+"%";
    button.append(periods[i], bar, money(bill));
    button.onclick = () => { byId("period").selectedIndex=i; render(); };
    return button;
  }));
  const opportunities = [["Programar el apagado nocturno", "Revisar la iluminación que queda activa al cierre.", .7], ["Revisar horarios de climatización","Ajustar el encendido al horario de apertura.", .3]];
  byId("opportunities").replaceChildren(...opportunities.map(([title,description,fraction]) => {
    const row = document.createElement("div"); row.className="op";
    const info = document.createElement("div"), label=document.createElement("b"), note=document.createElement("span"), cost=document.createElement("strong");
    label.textContent=title; note.textContent=description; cost.textContent=money(night*rate*fraction)+"/mes";
    info.append(label,note); row.append(info,cost); return row;
  }));
  const chart = document.querySelector("zeia-circuit-map");
  const context = siteScale+"-"+month;
  if (chart.dataset.context !== context) {
    chart.dataset.context=context;
    chart.circuits=groups.flatMap(([name,children],i) => {
      const parent="tablero-"+i;
      return [{circuit_id:parent,level:"feeder",friendly_name:name,dwg_code:"T-"+(i+1)},...children.map(([label,f],j)=>({parent_id:parent,circuit_id:parent+"-"+j,friendly_name:label,area_negocio:name,dwg_code:"D-"+(i+1)+"."+(j+1),total_kwh:total*f}))];
    });
  }
  byId("pctLabel").textContent=Math.round(share*100)+" %";
  byId("annual").textContent=money(night*rate*share*stores*12);
  byId("assumption").textContent=`${Math.round(night)} kWh evitables al mes × S/ ${rate.toFixed(2)}/kWh × ${Math.round(share*100)} % × ${stores} sede(s) × 12 meses.`;
  byId("answer").textContent=[explanation,"La iluminación representa el 70 % de la oportunidad nocturna ficticia. Revisa el horario de la sala de ventas.",byId("assumption").textContent][byId("question").selectedIndex];
}
for (const id of ["period","site","question","pct","stores"]) byId(id).addEventListener("input",render);
byId("ask").onclick=()=>byId("chat").showModal();
byId("voice").onclick=()=>{speechSynthesis.cancel();const line=new SpeechSynthesisUtterance(byId("bill").textContent+". "+byId("comparison").textContent);line.lang="es-PE";speechSynthesis.speak(line);};
byId("voice").disabled=!("speechSynthesis" in window);
render();
