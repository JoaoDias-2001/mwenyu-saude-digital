(function () {
  "use strict";

  const root = document.getElementById("mw-epidemio-charts-root");
  if (!root || typeof window.Chart === "undefined") {
    return;
  }

  const apiUrl = root.getAttribute("data-api-url");
  if (!apiUrl) {
    return;
  }

  function renderBreakdownChart(canvasId, breakdown, chartType, barColor) {
    const canvas = document.getElementById(canvasId);
    if (!canvas || !breakdown || !Array.isArray(breakdown.items) || breakdown.items.length === 0) {
      return;
    }

    const labels = breakdown.items.map(function (item) {
      return item.suppressed ? item.label + " (" + item.display + ")" : item.label;
    });
    const values = breakdown.items.map(function (item) {
      return item.suppressed ? null : item.count;
    });
    const displays = breakdown.items.map(function (item) {
      return item.display;
    });

    new window.Chart(canvas.getContext("2d"), {
      type: chartType,
      data: {
        labels: labels,
        datasets: [
          {
            label: breakdown.title + " (Dados Protegidos)",
            data: values,
            backgroundColor: barColor,
            borderColor: "#0F6B5B",
            borderWidth: 2,
            tension: 0.2,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: true,
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: function (ctx) {
                const idx = ctx.dataIndex;
                return "Valor protegido: " + (displays[idx] || "Suprimido");
              },
            },
          },
        },
        scales: {
          y: {
            beginAtZero: true,
            ticks: { precision: 0 },
          },
        },
      },
    });
  }

  fetch(apiUrl, { credentials: "same-origin", headers: { Accept: "application/json" } })
    .then(function (resp) {
      if (!resp.ok) {
        throw new Error("HTTP " + resp.status);
      }
      return resp.json();
    })
    .then(function (data) {
      renderBreakdownChart("chart-temporal", data.temporal_series, "line", "rgba(15, 107, 91, 0.25)");
      renderBreakdownChart("chart-origin", data.origin_breakdown, "bar", "#0F6B5B");
      renderBreakdownChart("chart-geo", data.geographic_breakdown, "bar", "#1D4E89");
      renderBreakdownChart("chart-age", data.age_group_breakdown, "bar", "#0B4F43");
    })
    .catch(function () {
      // Tabelas acessíveis permanecem sempre visíveis como alternativa integral
    });
})();
