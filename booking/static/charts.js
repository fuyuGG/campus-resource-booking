const charts = JSON.parse(document.getElementById("chart-source").textContent);
const colours = ["#176658", "#ba6439", "#4975ae", "#aa8734", "#805d93", "#568051"];
for (const panel of document.querySelectorAll("[data-chart-index]")) {
  const canvas = panel.querySelector("canvas");
  if (!canvas) continue;
  const spec = charts[Number(panel.dataset.chartIndex)];
  const round = ["pie", "doughnut"].includes(spec.kind);
  const horizontal = spec.kind === "bar";
  const datasets = spec.series.map((series, i) => ({
    label: series.name, data: series.values,
    borderColor: round ? "#fff" : colours[i], borderWidth: spec.kind === "line" ? 2.5 : 1,
    backgroundColor: round ? colours : colours[i], pointRadius: spec.labels.length > 50 ? 0 : 3,
    pointStyle: i === 0 ? "circle" : "rectRot", borderDash: i === 0 ? [] : [6, 3]
  }));
  new Chart(canvas, {
    type: spec.kind, data: {labels: spec.labels, datasets},
    options: {
      locale: "en-GB", responsive: true, maintainAspectRatio: false, animation: false,
      indexAxis: horizontal ? "y" : "x",
      interaction: {mode: round ? "nearest" : "index", intersect: false},
      scales: round ? {} : {
        [horizontal ? "x" : "y"]: {beginAtZero:true, ticks:{precision:0}},
        [horizontal ? "y" : "x"]: {grid:{display:false}, ticks:{
          autoSkip: !horizontal, maxRotation: 35,
          callback: function(value) {
            const label = this.getLabelForValue(value);
            return horizontal && label.length > 16 ? label.split(" · ")[0] : label;
          }
        }}
      },
      plugins: {legend:{display:round || datasets.length > 1, position:"bottom",labels:{usePointStyle:true}}}
    }
  });
}
