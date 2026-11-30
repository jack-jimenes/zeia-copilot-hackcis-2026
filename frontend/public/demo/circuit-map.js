// Shared viewer for an explicitly supplied electrical topology.
if (!customElements.get("zeia-circuit-map")) {
  class CircuitMap extends HTMLElement {
    set circuits(records) {
      this.records = records;
      this.render();
    }
    render() {
      const nodes = this.records || [];
      const root = this.shadowRoot || this.attachShadow({ mode: "open" });
      root.replaceChildren();
      const style = document.createElement("style");
      style.textContent = `
        :host{display:block;font:inherit;color:#19372b;text-align:left}
        details{border-left:2px solid #8cae99;margin:.65rem 0;padding-left:1rem}
        summary,button{cursor:pointer;font:inherit;color:inherit}
        summary{font-weight:650;padding:.65rem;background:#eef4ec;border-radius:.4rem}
        ul{list-style:none;padding:0 0 0 1rem;margin:.5rem 0}
        li{border-left:1px solid #bad0c0;padding:.25rem 0 .25rem .85rem}
        button{background:white;border:1px solid #ccd9cd;border-radius:.4rem;text-align:left;padding:.55rem .7rem}
        button[aria-pressed=true]{background:#daeada;border-color:#396951}
        output{display:block;background:#edf4ec;padding:.8rem 1rem;border-radius:.5rem;margin-top:1rem}
      `;
      root.append(style);
      const detail = document.createElement("output");
      detail.setAttribute("aria-live", "polite");
      detail.textContent = "Selecciona un equipo para consultar su referencia y consumo.";
      const feeders = nodes.filter(n => n.level === "feeder" && !n.parent_id);
      feeders.forEach((feeder, index) => {
        const branch = document.createElement("details");
        branch.open = index === 0;
        const title = document.createElement("summary");
        title.textContent = feeder.friendly_name + " · " + feeder.dwg_code;
        branch.append(title);
        const list = document.createElement("ul");
        nodes.filter(n => n.parent_id === feeder.circuit_id).forEach(node => {
          const row = document.createElement("li");
          const button = document.createElement("button");
          button.type = "button";
          button.textContent = node.friendly_name;
          button.setAttribute("aria-pressed", "false");
          button.onclick = () => {
            root.querySelectorAll("button").forEach(b => b.setAttribute("aria-pressed", String(b === button)));
            const kwh = Number(node.total_kwh).toLocaleString("es-PE", {maximumFractionDigits: 1});
            detail.textContent = [node.dwg_code, node.area_negocio, kwh + " kWh en el período"].join(" · ");
          };
          row.append(button);
          list.append(row);
        });
        branch.append(list);
        root.append(branch);
      });
      if (!feeders.length) detail.textContent = "No hay conexiones documentadas para esta sede.";
      root.append(detail);
    }
  }
  customElements.define("zeia-circuit-map", CircuitMap);
}
