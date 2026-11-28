"use strict";

const state = { page: "overview", genePage: 1, geneQuery: "", classRows: [], searchTimer: null };
const byId = (id) => document.getElementById(id);

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  })[char]);
}

async function api(path) {
  const response = await fetch(path, { headers: { Accept: "application/json" } });
  let payload;
  try {
    payload = await response.json();
  } catch {
    throw new Error("The server returned an unreadable response.");
  }
  if (!response.ok) throw new Error(payload.error || `Request failed (${response.status}).`);
  return payload;
}

function showMessage(message) {
  const node = byId("app-message");
  node.textContent = message;
  node.hidden = false;
}

function clearMessage() {
  byId("app-message").hidden = true;
  byId("app-message").textContent = "";
}

function formatNumber(value) {
  return value == null ? "—" : new Intl.NumberFormat().format(value);
}

function setPage(page) {
  state.page = page;
  document.querySelectorAll(".page-section").forEach((section) => {
    section.classList.toggle("active", section.id === `page-${page}`);
  });
  document.querySelectorAll(".nav-link").forEach((button) => {
    button.classList.toggle("active", button.dataset.page === page);
  });
  const labels = { overview: "Overview", genes: "Gene explorer", classes: "Resistance classes", analytics: "Analytics", search: "Search" };
  byId("current-section").textContent = labels[page] || "Overview";
  byId("sidebar").classList.remove("open");
  if (page === "genes") loadGenes();
  if (page === "classes" && !state.classRows.length) loadClasses();
  if (page === "analytics") loadAnalytics();
}

function renderClasses(items, available = true) {
  const contents = !available
    ? '<span class="muted-cell">Relationship schema unavailable</span>'
    : items.length
      ? items.slice(0, 4).map((item) => `<span class="class-pill">${escapeHtml(item)}</span>`).join("")
      : '<span class="muted-cell">No class links recorded</span>';
  return `<div class="class-pills">${contents}</div>`;
}

function renderGeneRows(rows, targetId) {
  const target = byId(targetId);
  if (!rows.length) {
    target.innerHTML = '<tr><td colspan="5"><div class="empty-state">No matching gene families were found.</div></td></tr>';
    return;
  }
  target.innerHTML = rows.map((gene) => `<tr>
    <td><span class="gene-symbol">${escapeHtml(gene.gene_symbol || "Not recorded")}</span></td>
    <td><span class="gene-name">${escapeHtml(gene.gene_name || "Not recorded")}</span></td>
    <td><span class="mechanism-cell">${escapeHtml(gene.mechanism || "Not recorded")}</span></td>
    <td>${renderClasses(gene.resistance_classes || [], gene.association_schema_available !== false)}</td>
    <td><button class="detail-link" data-gene-id="${escapeHtml(gene.gene_id)}">Details ↗</button></td>
  </tr>`).join("");
}

async function loadStats() {
  try {
    const data = await api("/api/stats");
    byId("stat-references").textContent = formatNumber(data.total_reference_records);
    byId("stat-families").textContent = formatNumber(data.total_resistance_gene_families);
    byId("stat-classes").textContent = formatNumber(data.total_resistance_classes);
    byId("stat-relationships").textContent = formatNumber(data.total_gene_class_relationships);
    clearMessage();
  } catch (error) {
    showMessage(`${error.message} Add your MySQL connection values to .env; see .env.example.`);
  }
}

async function loadGenes() {
  const query = state.geneQuery ? `&q=${encodeURIComponent(state.geneQuery)}` : "";
  try {
    const data = await api(`/api/genes?page=${state.genePage}&per_page=25${query}`);
    renderGeneRows(data.genes, "gene-table-body");
    const pages = Math.max(1, Math.ceil(data.total / data.per_page));
    byId("gene-result-count").textContent = `${formatNumber(data.total)} gene families`;
    byId("gene-page-label").textContent = `Page ${data.page} of ${pages}`;
    byId("gene-prev").disabled = data.page <= 1;
    byId("gene-next").disabled = data.page >= pages;
  } catch (error) {
    byId("gene-table-body").innerHTML = `<tr><td colspan="5"><div class="empty-state">${escapeHtml(error.message)}</div></td></tr>`;
    byId("gene-result-count").textContent = "Catalogue data unavailable";
    showMessage(error.message);
  }
}

async function loadClasses() {
  try {
    const data = await api("/api/classes");
    state.classRows = data.classes;
    const select = byId("class-select");
    select.innerHTML = `<option value="">Select a resistance class…</option>${data.classes.map((item) => `<option value="${escapeHtml(item.resistance_class_id)}">${escapeHtml(item.resistance_class)}</option>`).join("")}`;
    byId("class-list-grid").innerHTML = data.classes.slice(0, 12).map((item) => `<button class="class-card" data-class-id="${escapeHtml(item.resistance_class_id)}"><strong>${escapeHtml(item.resistance_class)}</strong><span>${formatNumber(item.gene_family_count)} associated gene families</span></button>`).join("");
    if (!data.classes.length) byId("class-list-grid").innerHTML = '<div class="empty-state">Resistance class records are unavailable.</div>';
  } catch (error) {
    byId("class-select").innerHTML = `<option value="">${escapeHtml(error.message)}</option>`;
    showMessage(error.message);
  }
}

async function loadGenesForClass(classId, className) {
  if (!classId) {
    byId("class-result-title").textContent = "Resistance gene families";
    byId("class-result-count").textContent = "Choose a resistance class to begin";
    byId("class-gene-table-body").innerHTML = '<tr><td colspan="5"><div class="empty-state">Select a resistance class above to explore associated gene families.</div></td></tr>';
    return;
  }
  byId("class-result-title").textContent = className || "Resistance gene families";
  byId("class-result-count").textContent = "Loading associated gene families…";
  try {
    const data = await api(`/api/genes?class_id=${encodeURIComponent(classId)}&per_page=100`);
    renderGeneRows(data.genes, "class-gene-table-body");
    byId("class-result-count").textContent = `${formatNumber(data.total)} associated gene families`;
  } catch (error) {
    byId("class-result-count").textContent = "Catalogue data unavailable";
    byId("class-gene-table-body").innerHTML = `<tr><td colspan="5"><div class="empty-state">${escapeHtml(error.message)}</div></td></tr>`;
    showMessage(error.message);
  }
}

function drawBars(canvasId, emptyId, labels, values, options = {}) {
  const canvas = byId(canvasId);
  const empty = byId(emptyId);
  if (!labels.length || !values.length) {
    canvas.hidden = true;
    empty.hidden = false;
    empty.textContent = options.emptyText || "No relationship analytics are available for the current database schema.";
    return;
  }
  canvas.hidden = false;
  empty.hidden = true;
  const rect = canvas.getBoundingClientRect();
  const ratio = window.devicePixelRatio || 1;
  const width = Math.max(260, rect.width);
  const height = Math.max(180, rect.height);
  canvas.width = width * ratio;
  canvas.height = height * ratio;
  const context = canvas.getContext("2d");
  context.scale(ratio, ratio);
  context.clearRect(0, 0, width, height);
  const horizontal = options.horizontal === true;
  const pad = horizontal ? { top: 8, right: 31, bottom: 8, left: Math.min(135, width * .42) } : { top: 12, right: 10, bottom: 34, left: 34 };
  const plotWidth = width - pad.left - pad.right;
  const plotHeight = height - pad.top - pad.bottom;
  const max = Math.max(...values, 1);
  const gridLines = 4;
  context.font = "9px DM Sans, sans-serif";
  context.textBaseline = "middle";
  context.strokeStyle = "rgba(151,177,190,.12)";
  context.fillStyle = "#718893";
  if (horizontal) {
    for (let i = 0; i <= gridLines; i += 1) {
      const x = pad.left + plotWidth * i / gridLines;
      context.beginPath(); context.moveTo(x, pad.top); context.lineTo(x, height - pad.bottom); context.stroke();
      context.textAlign = "center"; context.fillText(String(Math.round(max * i / gridLines)), x, height - 4);
    }
    const step = plotHeight / labels.length;
    const barHeight = Math.min(14, step * .58);
    labels.forEach((label, index) => {
      const y = pad.top + step * index + step / 2;
      context.textAlign = "right";
      context.fillStyle = "#91a6b0";
      const shortened = label.length > 23 ? `${label.slice(0, 21)}…` : label;
      context.fillText(shortened, pad.left - 8, y);
      const barWidth = plotWidth * values[index] / max;
      const gradient = context.createLinearGradient(pad.left, y, pad.left + Math.max(barWidth, 1), y);
      gradient.addColorStop(0, "#2db9aa"); gradient.addColorStop(1, "#55d9c0");
      context.fillStyle = gradient;
      context.beginPath(); context.roundRect(pad.left, y - barHeight / 2, Math.max(barWidth, 1), barHeight, 3); context.fill();
      context.fillStyle = "#a9bdc5"; context.textAlign = "left";
      context.fillText(String(values[index]), Math.min(pad.left + barWidth + 5, width - 18), y);
    });
  } else {
    for (let i = 0; i <= gridLines; i += 1) {
      const y = pad.top + plotHeight * i / gridLines;
      context.beginPath(); context.moveTo(pad.left, y); context.lineTo(width - pad.right, y); context.stroke();
      context.textAlign = "right"; context.fillStyle = "#718893";
      context.fillText(String(Math.round(max * (gridLines - i) / gridLines)), pad.left - 7, y);
    }
    const step = plotWidth / labels.length;
    const barWidth = Math.min(22, step * .6);
    labels.forEach((label, index) => {
      const barHeight = plotHeight * values[index] / max;
      const x = pad.left + step * index + (step - barWidth) / 2;
      const gradient = context.createLinearGradient(0, height - pad.bottom - barHeight, 0, height - pad.bottom);
      gradient.addColorStop(0, "#59d7c1"); gradient.addColorStop(1, "#208d91");
      context.fillStyle = gradient;
      context.beginPath(); context.roundRect(x, height - pad.bottom - barHeight, barWidth, barHeight, 3); context.fill();
      context.save(); context.translate(x + barWidth / 2, height - pad.bottom + 11); context.rotate(-.43);
      context.fillStyle = "#8299a4"; context.textAlign = "right";
      const shortened = label.length > 14 ? `${label.slice(0, 12)}…` : label;
      context.fillText(shortened, 0, 0); context.restore();
    });
  }
}

function renderAnalytics(data) {
  const classes = data.gene_families_by_class || [];
  const classLabels = classes.map((row) => row.resistance_class);
  const classValues = classes.map((row) => Number(row.gene_family_count));
  ["class-chart", "analytics-class-chart"].forEach((id, index) => {
    drawBars(id, index ? "analytics-class-chart-empty" : "class-chart-empty", classLabels.slice(0, index ? 12 : 8), classValues.slice(0, index ? 12 : 8), { horizontal: true });
  });
  const distribution = data.relationship_distribution || [];
  const distLabels = distribution.map((row) => `${row.resistance_class_count} class${Number(row.resistance_class_count) === 1 ? "" : "es"}`);
  const distValues = distribution.map((row) => Number(row.gene_family_count));
  ["distribution-chart", "analytics-distribution-chart"].forEach((id, index) => {
    drawBars(id, index ? "analytics-distribution-chart-empty" : "distribution-chart-empty", distLabels, distValues, { horizontal: !index });
  });
  const top = data.top_gene_families || [];
  byId("top-genes-body").innerHTML = top.length ? top.map((row) => `<tr><td><span class="gene-symbol">${escapeHtml(row.gene_label)}</span></td><td>${formatNumber(row.resistance_class_count)}</td></tr>`).join("") : '<tr><td colspan="2"><div class="empty-state">No relationship analytics are available for this schema.</div></td></tr>';
}

async function loadAnalytics() {
  try {
    renderAnalytics(await api("/api/analytics"));
  } catch (error) {
    ["class-chart-empty", "distribution-chart-empty", "analytics-class-chart-empty", "analytics-distribution-chart-empty"].forEach((id) => {
      byId(id).hidden = false;
      byId(id).textContent = error.message;
    });
    byId("top-genes-body").innerHTML = `<tr><td colspan="2"><div class="empty-state">${escapeHtml(error.message)}</div></td></tr>`;
    showMessage(error.message);
  }
}

async function performSearch(value) {
  const query = value.trim();
  if (!query) return;
  clearMessage();
  setPage("search");
  byId("search-summary").textContent = `Searching the catalogue for “${query}”…`;
  byId("search-gene-body").innerHTML = '<tr><td colspan="5"><div class="loading-state"><span class="spinner"></span>Searching catalogue</div></td></tr>';
  try {
    const data = await api(`/api/search?q=${encodeURIComponent(query)}`);
    byId("search-summary").textContent = `Results for “${data.query}”`;
    byId("search-gene-count").textContent = `${formatNumber(data.genes.length)} matching gene families`;
    renderGeneRows(data.genes, "search-gene-body");
    byId("search-class-count").textContent = `${formatNumber(data.classes.length)} matching resistance classes`;
    byId("search-class-body").innerHTML = data.classes.length ? data.classes.map((item) => `<tr><td>${escapeHtml(item.resistance_class)}</td><td>${formatNumber(item.gene_family_count)} gene families</td></tr>`).join("") : '<tr><td colspan="2"><div class="empty-state">No matching resistance classes.</div></td></tr>';
  } catch (error) {
    byId("search-summary").textContent = "Search could not be completed.";
    byId("search-gene-body").innerHTML = `<tr><td colspan="5"><div class="empty-state">${escapeHtml(error.message)}</div></td></tr>`;
    showMessage(error.message);
  }
}

async function showGeneDetails(geneId) {
  const dialog = byId("gene-dialog");
  byId("detail-gene-title").textContent = "Loading gene details…";
  byId("gene-detail-content").innerHTML = '<div class="loading-state"><span class="spinner"></span>Loading reference details</div>';
  dialog.showModal();
  try {
    const gene = await api(`/api/gene/${encodeURIComponent(geneId)}`);
    byId("detail-gene-title").textContent = gene.gene_symbol || gene.gene_name || "Gene family";
    const associations = gene.resistance_classes || [];
    byId("gene-detail-content").innerHTML = `
      <div class="detail-field"><span class="detail-label">Gene name</span><div class="detail-value">${escapeHtml(gene.gene_name || "Not recorded")}</div></div>
      <div class="detail-field"><span class="detail-label">Resistance mechanism</span><div class="detail-value">${escapeHtml(gene.mechanism || "Not recorded")}</div></div>
      <div class="detail-field"><span class="detail-label">Associated resistance classes and evidence</span>
        <div class="detail-value">${!gene.association_schema_available ? "The database relationship schema could not be resolved." : associations.length ? associations.map((item) => `<div class="detail-association"><strong>${escapeHtml(item.resistance_class)}</strong><span>${item.evidence_descriptions.length ? item.evidence_descriptions.map(escapeHtml).join("<br>") : "Evidence description not recorded in the available relationship data."}</span></div>`).join("") : "No resistance-class associations are recorded for this gene family."}</div>
      </div>`;
  } catch (error) {
    byId("detail-gene-title").textContent = "Gene details unavailable";
    byId("gene-detail-content").textContent = error.message;
  }
}

document.querySelectorAll(".nav-link").forEach((button) => button.addEventListener("click", () => {
  clearMessage();
  setPage(button.dataset.page);
}));
byId("global-search-input").addEventListener("keydown", (event) => {
  if (event.key === "Enter") performSearch(event.currentTarget.value);
});
byId("global-search-input").addEventListener("input", (event) => {
  clearTimeout(state.searchTimer);
  const value = event.currentTarget.value;
  state.searchTimer = setTimeout(() => {
    if (value.trim().length >= 2) performSearch(value);
  }, 450);
});
byId("gene-search-input").addEventListener("input", (event) => {
  clearTimeout(state.searchTimer);
  state.searchTimer = setTimeout(() => {
    state.geneQuery = event.currentTarget.value.trim();
    state.genePage = 1;
    loadGenes();
  }, 250);
});
byId("gene-prev").addEventListener("click", () => { state.genePage = Math.max(1, state.genePage - 1); loadGenes(); });
byId("gene-next").addEventListener("click", () => { state.genePage += 1; loadGenes(); });
byId("class-select").addEventListener("change", (event) => {
  const option = event.currentTarget.selectedOptions[0];
  loadGenesForClass(event.currentTarget.value, option ? option.textContent : "");
});
byId("class-list-grid").addEventListener("click", (event) => {
  const button = event.target.closest("[data-class-id]");
  if (!button) return;
  byId("class-select").value = button.dataset.classId;
  setPage("classes");
  const selected = byId("class-select").selectedOptions[0];
  loadGenesForClass(button.dataset.classId, selected ? selected.textContent : "");
});
document.body.addEventListener("click", (event) => {
  const button = event.target.closest("[data-gene-id]");
  if (button) showGeneDetails(button.dataset.geneId);
});
byId("refresh-button").addEventListener("click", () => {
  clearMessage();
  loadStats();
  loadGenes();
  loadClasses();
  loadAnalytics();
});
byId("mobile-menu").addEventListener("click", () => byId("sidebar").classList.toggle("open"));
byId("close-dialog").addEventListener("click", () => byId("gene-dialog").close());
byId("gene-dialog").addEventListener("click", (event) => {
  if (event.target === byId("gene-dialog")) byId("gene-dialog").close();
});
window.addEventListener("resize", () => {
  if (state.page === "overview" || state.page === "analytics") loadAnalytics();
});

document.addEventListener("DOMContentLoaded", () => {
  loadStats();
  loadGenes();
  loadClasses();
  loadAnalytics();
});
