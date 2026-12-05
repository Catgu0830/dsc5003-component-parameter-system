
// ========================================
// API Request Module
// Backend: Flask + SQLite
// ========================================

const API_BASE_URL = window.COMPONENT_API_BASE_URL ||
    (['5500', '5501'].includes(window.location.port)
        ? window.location.protocol + '//' + window.location.hostname + ':5000'
        : window.location.origin);

// ------------------------------------
// Category Display Labels
// Keep backend category values unchanged.
// Only translate the text shown in dropdowns.
// ------------------------------------

function getCategoryDisplayName(category) {

    const raw = String(category ?? "").trim();
    const normalized = raw.toLowerCase().replace(/[\s_-]+/g, "");

    const labels = {
        // Resistor
        "电阻": "Resistor",
        "电阻器": "Resistor",
        "resistor": "Resistor",
        "resistors": "Resistor",

        // Capacitor
        "电容": "Capacitor",
        "电容器": "Capacitor",
        "capacitor": "Capacitor",
        "capacitors": "Capacitor",

        // Diode
        "二极管": "Diode",
        "diode": "Diode",
        "diodes": "Diode",

        // Transistor
        "三极管": "Transistor",
        "晶体管": "Transistor",
        "transistor": "Transistor",
        "transistors": "Transistor",

        // Integrated circuit
        "芯片": "Integrated Circuit",
        "集成电路": "Integrated Circuit",
        "ic": "Integrated Circuit",
        "integratedcircuit": "Integrated Circuit",
        "integratedcircuits": "Integrated Circuit",

        // Inductor
        "电感": "Inductor",
        "电感器": "Inductor",
        "inductor": "Inductor",
        "inductors": "Inductor",

        // MOSFET / connector / crystal / sensor
        "mosfet": "MOSFET",
        "场效应管": "MOSFET",
        "连接器": "Connector",
        "connector": "Connector",
        "connectors": "Connector",
        "晶振": "Crystal",
        "crystal": "Crystal",
        "crystals": "Crystal",
        "传感器": "Sensor",
        "sensor": "Sensor",
        "sensors": "Sensor",

        // Other
        "其他": "Other",
        "其它": "Other",
        "other": "Other"
    };

    return labels[normalized] || raw;
}

// ------------------------------------
// Value / Unit Display Helpers
// Keep backend values unchanged; avoid printing "10 kΩ Ω".
// ------------------------------------

function valueContainsUnit(value, unit) {
    const text = String(value ?? "").trim().toLowerCase();
    const suffix = String(unit ?? "").trim().toLowerCase();
    return Boolean(text && suffix && text.includes(suffix));
}

function stripUnit(value, unit) {
    let text = String(value ?? "").trim();
    const suffix = String(unit ?? "").trim();
    if (suffix && text.toLowerCase().endsWith(` ${suffix.toLowerCase()}`)) {
        text = text.slice(0, -(suffix.length + 1)).trim();
    }
    return text;
}

const ENGINEERING_UNITS = {
    Hz: [[1e9, "GHz"], [1e6, "MHz"], [1e3, "kHz"], [1, "Hz"]],
    "Ω": [[1e6, "MΩ"], [1e3, "kΩ"], [1, "Ω"]],
    F: [[1, "F"], [1e-3, "mF"], [1e-6, "µF"], [1e-9, "nF"], [1e-12, "pF"]],
    V: [[1e3, "kV"], [1, "V"], [1e-3, "mV"]],
    A: [[1, "A"], [1e-3, "mA"], [1e-6, "µA"], [1e-9, "nA"]],
    W: [[1e3, "kW"], [1, "W"], [1e-3, "mW"]],
    H: [[1, "H"], [1e-3, "mH"], [1e-6, "µH"], [1e-9, "nH"]]
};

function engineeringDisplay(value, unit) {
    const text = String(value ?? "").trim();
    const suffix = String(unit ?? "").trim();
    const number = Number(text.replace(/,/g, ""));
    const scales = ENGINEERING_UNITS[suffix];
    if (!Number.isFinite(number) || !scales) {
        return { value: text, unit: suffix };
    }
    for (const [factor, label] of scales) {
        if (Math.abs(number) >= factor) {
            const scaled = number / factor;
            const rendered = Number.isInteger(scaled)
                ? String(scaled)
                : parseFloat(scaled.toFixed(6)).toString();
            return { value: rendered, unit: label };
        }
    }
    return { value: text, unit: suffix };
}

function formatValueWithUnit(value, unit, fallback = "-") {
    const text = stripUnit(value, unit);
    if (!text) {
        return fallback;
    }
    const display = engineeringDisplay(text, unit);
    if (!display.unit || valueContainsUnit(display.value, display.unit)) {
        return display.value;
    }
    return `${display.value} ${display.unit}`;
}

function getDisplayValue(value, unit) {
    return engineeringDisplay(stripUnit(value, unit), unit).value;
}

function getUnitDisplay(value, unit) {
    const display = engineeringDisplay(stripUnit(value, unit), unit);
    if (!display.unit || valueContainsUnit(display.value, display.unit)) {
        return "";
    }
    return display.unit;
}

function canViewConfidence() {
    try {
        const user = JSON.parse(localStorage.getItem("currentUser") || "{}");
        return user.role === "admin" || user.role === "auditor";
    } catch {
        return false;
    }
}

function confirmDialog(message, title = "Confirm action", confirmLabel = "Confirm") {
    return new Promise(resolve => {
        const overlay = document.createElement("div");
        overlay.className = "app-confirm-overlay";

        const dialog = document.createElement("div");
        dialog.className = "app-confirm-dialog";
        dialog.setAttribute("role", "dialog");
        dialog.setAttribute("aria-modal", "true");

        const heading = document.createElement("h3");
        heading.textContent = title;
        const body = document.createElement("p");
        body.textContent = message;

        const actions = document.createElement("div");
        actions.className = "app-confirm-actions";
        const cancel = document.createElement("button");
        cancel.type = "button";
        cancel.className = "secondary-button";
        cancel.textContent = "Cancel";
        const confirm = document.createElement("button");
        confirm.type = "button";
        confirm.className = "danger-button";
        confirm.textContent = confirmLabel;

        const close = value => {
            overlay.remove();
            document.removeEventListener("keydown", onKeyDown);
            resolve(value);
        };
        const onKeyDown = event => {
            if (event.key === "Escape") close(false);
        };
        cancel.addEventListener("click", () => close(false));
        confirm.addEventListener("click", () => close(true));
        document.addEventListener("keydown", onKeyDown);

        actions.append(cancel, confirm);
        dialog.append(heading, body, actions);
        overlay.appendChild(dialog);
        document.body.appendChild(overlay);
        cancel.focus();
    });
}

// ------------------------------------
// Authentication Token Management
// ------------------------------------

// Get current authentication token
function getToken() {
    return localStorage.getItem("token");
}

// Save authentication token
function saveToken(token) {
    localStorage.setItem("token", token);
}

// Clear authentication information
function clearAuth() {
    localStorage.removeItem("token");
    localStorage.removeItem("currentUser");
}

// ------------------------------------
// API Error Handling
// ------------------------------------

function getEnglishErrorMessage(result, status) {

    const fallback = `Request failed (HTTP ${status}). Please try again.`;

    if (typeof result === "object" && result !== null) {

        const message = String(result.message || "");

        // Preserve already-English server messages
        if (message && !/[\u4e00-\u9fff]/.test(message)) {
            return message;
        }

        // Use an English fallback for Chinese server messages
        if (message) {
            return fallback;
        }

    }

    if (typeof result === "string" && result.trim()) {

        if (!/[\u4e00-\u9fff]/.test(result)) {
            return result;
        }

    }

    return fallback;
}

// ------------------------------------
// Unified API Request Function
// ------------------------------------

async function apiRequest(path, options = {}) {

    const {
        method = "GET",
        body,
        auth = true,
        headers = {}
    } = options;

    const requestHeaders = { ...headers };

    // Automatically set JSON Content-Type
    if (
        body !== undefined &&
        !(body instanceof FormData)
    ) {
        requestHeaders["Content-Type"] = "application/json";
    }

    // Automatically attach authentication token
    const token = getToken();

    if (auth && token) {
        requestHeaders["Authorization"] = `Bearer ${token}`;
    }

    // Send API request
    const response = await fetch(
        `${API_BASE_URL}${path}`,
        {
            method,
            headers: requestHeaders,
            body: body === undefined
                ? undefined
                : body instanceof FormData
                    ? body
                    : JSON.stringify(body)
        }
    );

    // Parse response
    const contentType =
        response.headers.get("content-type") || "";

    let result;

    if (contentType.includes("application/json")) {

        result = await response.json();

    } else {

        result = await response.text();

    }

    // ------------------------------------
    // HTTP Error Handling
    // ------------------------------------

    if (!response.ok) {

        if (response.status === 401 && auth) {
            clearAuth();
            window.location.href = window.location.pathname.startsWith("/frontend/") ? "/frontend/login.html" : "/login.html";
        }

        console.error(
            "API Error:",
            response.status,
            result
        );

        throw new Error(
            getEnglishErrorMessage(result, response.status)
        );

    }

    // ------------------------------------
    // Application-Level Error Handling
    // ------------------------------------

    if (
        typeof result === "object" &&
        result !== null &&
        result.code !== undefined &&
        result.code !== 0
    ) {

        console.error("API Application Error:", result);

        throw new Error(
            getEnglishErrorMessage(result, response.status)
        );

    }

    // Return successful response
    return result;

}

// SQLite timestamps are UTC even when their string omits a zone.
function parseServerDate(value) {
    if (!value) return new Date(NaN);
    let text = String(value).trim();
    if (/^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:\.\d+)?$/.test(text)) text = text.replace(' ', 'T') + 'Z';
    return new Date(text);
}



function formatHongKongTime(value) {
    if (!value) return '-';
    const date = parseServerDate(value);
    if (Number.isNaN(date.getTime())) return String(value);
    return new Intl.DateTimeFormat('en-GB', {
        timeZone: 'Asia/Hong_Kong', year: 'numeric', month: '2-digit', day: '2-digit',
        hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23'
    }).format(date) + ' HKT (UTC+8)';
}

// ------------------------------------
// Role-aware sidebar
// ------------------------------------

const NAV_ROLES = {
    "extraction.html": ["admin", "user"],
    "tasks.html": ["admin", "auditor", "user"],
    "audit.html": ["auditor"],
    "components-admin.html": ["admin"],
    "users.html": ["admin"],
    "manufacturers.html": ["admin"],
    "logs.html": ["admin"]
};

async function getCurrentRole() {
    try {
        const cached = JSON.parse(localStorage.getItem("currentUser") || "{}");
        if (cached.role) return cached.role;
    } catch {
        // Fall through to /api/auth/me.
    }
    if (!getToken()) return null;
    try {
        const response = await fetch(API_BASE_URL + "/api/auth/me", {
            headers: { Authorization: "Bearer " + getToken() }
        });
        if (!response.ok) return null;
        const result = await response.json();
        const user = result.data || result;
        if (user && user.role) {
            localStorage.setItem("currentUser", JSON.stringify(user));
            return user.role;
        }
    } catch {
        // The page-level guards still protect the API.
    }
    return null;
}

async function applyRoleNavigation() {
    const role = await getCurrentRole();
    if (!role) return;

    const page = window.location.pathname.split("/").pop();
    if (NAV_ROLES[page] && !NAV_ROLES[page].includes(role)) {
        window.location.replace("dashboard.html");
        return;
    }

    document.querySelectorAll(".sidebar a[href]").forEach(link => {
        const href = link.getAttribute("href") || "";
        const target = href.split("?")[0].split("#")[0].split("/").pop();
        if (NAV_ROLES[target] && !NAV_ROLES[target].includes(role)) {
            link.remove();
        } else if (role === "user" && target === "tasks.html") {
            // Regular users see only their own tasks and extraction results.
            link.textContent = "My Results";
        }
    });
}

if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", applyRoleNavigation);
} else {
    applyRoleNavigation();
}

