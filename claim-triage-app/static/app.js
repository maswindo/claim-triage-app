const ticketsBody = document.querySelector("#tickets-body");
const emptyState = document.querySelector("#empty-state");
const createDialog = document.querySelector("#create-dialog");
const detailDialog = document.querySelector("#detail-dialog");
const createForm = document.querySelector("#create-form");
const detailForm = document.querySelector("#detail-form");
const toast = document.querySelector("#toast");
let activeTicketId = null;
let searchTimer;
let toastTimer;

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (character) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[character]);
}

function slug(value) {
  return value.toLowerCase().replaceAll(" ", "-");
}

function formatDate(value) {
  if (!value) return "—";
  const [year, month, day] = value.slice(0, 10).split("-").map(Number);
  return new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", year: "numeric" })
    .format(new Date(year, month - 1, day));
}

function formatTimestamp(value) {
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium", timeStyle: "short",
  }).format(new Date(value));
}

function showToast(message) {
  toast.textContent = message;
  toast.classList.add("visible");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove("visible"), 3000);
}

function errorText(detail) {
  if (Array.isArray(detail)) {
    return detail.map((item) => {
      const location = Array.isArray(item.loc) ? item.loc[item.loc.length - 1] : "";
      return `${location ? `${location}: ` : ""}${item.msg}`;
    }).join(" ");
  }
  return detail || "The request could not be completed.";
}

async function request(url, options) {
  const response = await fetch(url, options);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(errorText(body.detail) || `Request failed (${response.status})`);
  }
  if (response.status === 204) return null;
  return response.json();
}

function filters() {
  const query = new URLSearchParams();
  const entries = [
    ["status", document.querySelector("#status-filter").value],
    ["priority", document.querySelector("#priority-filter").value],
    ["category", document.querySelector("#category-filter").value],
    ["search", document.querySelector("#search-filter").value.trim()],
    ["overdue_only", document.querySelector("#overdue-filter").checked ? "true" : ""],
    ["sort", document.querySelector("#sort-filter").value],
  ];
  for (const [key, value] of entries) {
    if (value) query.set(key, value);
  }
  return query;
}

function renderTicket(ticket) {
  return `<tr>
    <td>${escapeHtml(ticket.ticket_number)}</td>
    <td><span class="ticket-title" title="${escapeHtml(ticket.title)}">${escapeHtml(ticket.title)}</span><span class="ticket-requester">${escapeHtml(ticket.requester_name)}</span></td>
    <td>${escapeHtml(ticket.category)}</td>
    <td><span class="priority-badge priority-${slug(ticket.priority)}">${escapeHtml(ticket.priority)}</span></td>
    <td><span class="status-badge status-${slug(ticket.status)}">${escapeHtml(ticket.status)}</span></td>
    <td>${escapeHtml(ticket.assignee || "Unassigned")}</td>
    <td><span class="due-date${ticket.is_overdue ? " overdue" : ""}">${escapeHtml(formatDate(ticket.due_date))}${ticket.is_overdue ? " · Overdue" : ""}</span></td>
    <td><button class="row-action" type="button" data-open-ticket="${ticket.id}">Quick view</button></td>
  </tr>`;
}

async function loadTickets() {
  const query = filters();
  ticketsBody.innerHTML = '<tr><td class="table-message" colspan="8">Loading tickets…</td></tr>';
  emptyState.hidden = true;
  try {
    const tickets = await request(`/api/tickets?${query}`);
    document.querySelector("#result-count").textContent =
      `${tickets.length} ${tickets.length === 1 ? "ticket" : "tickets"}`;
    if (!tickets.length) {
      ticketsBody.innerHTML = "";
      emptyState.hidden = false;
      return;
    }
    ticketsBody.innerHTML = tickets.map(renderTicket).join("");
  } catch (error) {
    ticketsBody.innerHTML = `<tr><td class="table-message" colspan="8">${escapeHtml(error.message)} <button class="row-action" id="retry-tickets" type="button">Retry</button></td></tr>`;
    document.querySelector("#retry-tickets").addEventListener("click", refreshDashboard);
  }
}

async function loadMetrics() {
  const metrics = await request("/api/metrics");
  document.querySelector("#metric-total").textContent = metrics.total;
  document.querySelector("#metric-open").textContent = metrics.open;
  document.querySelector("#metric-overdue").textContent = metrics.overdue;
  document.querySelector("#metric-critical").textContent = metrics.critical_open;
  document.querySelector("#overdue-card").classList.toggle("attention", metrics.overdue > 0);
}

async function refreshDashboard() {
  try {
    await Promise.all([loadMetrics(), loadTickets()]);
  } catch (error) {
    showToast(`Could not load dashboard: ${error.message}`);
  }
}

function openCreateDialog() {
  document.querySelector("#create-error").textContent = "";
  createDialog.showModal();
}

function auditDescription(entry) {
  if (entry.action === "Created") return "Ticket created";
  if (entry.action === "Status Changed") return `Status changed from ${entry.old_value} to ${entry.new_value}`;
  if (entry.action === "Priority Changed") return `Priority changed from ${entry.old_value} to ${entry.new_value}`;
  if (entry.action === "Assigned") {
    return entry.new_value
      ? `Assigned to ${entry.new_value}${entry.old_value ? ` (previously ${entry.old_value})` : ""}`
      : `Assignment removed${entry.old_value ? ` from ${entry.old_value}` : ""}`;
  }
  if (entry.field_name) {
    return `${entry.field_name.replaceAll("_", " ")} updated${entry.new_value ? ` to ${entry.new_value}` : ""}`;
  }
  return entry.action;
}

function renderAudit(entry) {
  return `<li class="audit-item">
    <strong>${escapeHtml(auditDescription(entry))}</strong>
    <p>${escapeHtml(entry.actor)}${entry.note ? ` · ${escapeHtml(entry.note)}` : ""}</p>
    <time datetime="${escapeHtml(entry.timestamp)}">${escapeHtml(formatTimestamp(entry.timestamp))}</time>
  </li>`;
}

async function openTicket(ticketId) {
  activeTicketId = ticketId;
  document.querySelector("#detail-error").textContent = "";
  document.querySelector("#detail-heading").textContent = "Loading ticket…";
  document.querySelector("#audit-list").innerHTML = "";
  detailDialog.showModal();
  try {
    const ticket = await request(`/api/tickets/${ticketId}`);
    document.querySelector("#detail-number").textContent = ticket.ticket_number;
    document.querySelector("#detail-heading").textContent = ticket.title;
    document.querySelector("#detail-category").textContent = ticket.category;
    document.querySelector("#detail-due").textContent =
      `${formatDate(ticket.due_date)}${ticket.is_overdue ? " · Overdue" : ""}`;
    document.querySelector("#detail-description").textContent = ticket.description;
    document.querySelector("#detail-requester").textContent = ticket.requester_name;
    const email = document.querySelector("#detail-email");
    email.textContent = ticket.requester_email;
    email.href = `mailto:${encodeURIComponent(ticket.requester_email)}`;
    document.querySelector("#edit-status").value = ticket.status;
    document.querySelector("#edit-priority").value = ticket.priority;
    document.querySelector("#edit-assignee").value = ticket.assignee || "";
    document.querySelector("#edit-note").value = "";
    document.querySelector("#audit-count").textContent =
      `${ticket.audit_log.length} ${ticket.audit_log.length === 1 ? "event" : "events"}`;
    document.querySelector("#audit-list").innerHTML = ticket.audit_log.map(renderAudit).join("");
  } catch (error) {
    document.querySelector("#detail-error").textContent = error.message;
  }
}

document.querySelector("#new-ticket-button").addEventListener("click", openCreateDialog);
document.querySelector("#empty-new-ticket").addEventListener("click", openCreateDialog);
document.querySelectorAll("[data-close]").forEach((button) => {
  button.addEventListener("click", () => button.closest("dialog").close());
});

document.querySelector("#filter-form").addEventListener("change", loadTickets);
document.querySelector("#search-filter").addEventListener("input", () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(loadTickets, 220);
});
document.querySelector("#filter-form").addEventListener("reset", () => {
  setTimeout(loadTickets, 0);
});
document.querySelector("#tickets-body").addEventListener("click", (event) => {
  const button = event.target.closest("[data-open-ticket]");
  if (button) openTicket(button.dataset.openTicket);
});
document.querySelector("#export-button").addEventListener("click", (event) => {
  const query = filters();
  event.currentTarget.href = `/api/tickets/export/csv?${query}`;
});

createForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const errorElement = document.querySelector("#create-error");
  const submitButton = createForm.querySelector('[type="submit"]');
  errorElement.textContent = "";
  submitButton.disabled = true;
  const values = Object.fromEntries(new FormData(createForm));
  if (!values.due_date) delete values.due_date;
  if (!values.assignee) delete values.assignee;
  try {
    const ticket = await request("/api/tickets", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(values),
    });
    createDialog.close();
    createForm.reset();
    showToast(`Ticket ${ticket.ticket_number} created`);
    await refreshDashboard();
  } catch (error) {
    errorElement.textContent = error.message;
  } finally {
    submitButton.disabled = false;
  }
});

detailForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (activeTicketId === null) return;
  const errorElement = document.querySelector("#detail-error");
  const submitButton = detailForm.querySelector('[type="submit"]');
  errorElement.textContent = "";
  submitButton.disabled = true;
  const values = {
    status: document.querySelector("#edit-status").value,
    priority: document.querySelector("#edit-priority").value,
    assignee: document.querySelector("#edit-assignee").value.trim(),
    note: document.querySelector("#edit-note").value.trim(),
  };
  try {
    await request(`/api/tickets/${activeTicketId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(values),
    });
    detailDialog.close();
    showToast("Ticket changes saved");
    await refreshDashboard();
  } catch (error) {
    errorElement.textContent = error.message;
  } finally {
    submitButton.disabled = false;
  }
});

document.querySelector("#delete-ticket").addEventListener("click", async () => {
  if (activeTicketId === null) return;
  const ticketNumber = document.querySelector("#detail-number").textContent;
  if (!window.confirm(`Delete ${ticketNumber}? This also removes its audit history.`)) return;
  const button = document.querySelector("#delete-ticket");
  button.disabled = true;
  try {
    await request(`/api/tickets/${activeTicketId}`, { method: "DELETE" });
    detailDialog.close();
    showToast(`${ticketNumber} deleted`);
    await refreshDashboard();
  } catch (error) {
    document.querySelector("#detail-error").textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

refreshDashboard();
