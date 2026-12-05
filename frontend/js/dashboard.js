// Role-aware dashboard: overview, role KPIs, quick actions and recent tasks.

document.addEventListener("DOMContentLoaded", async () => {

    if (!getToken()) {
        window.location.href = "../login.html";
        return;
    }

    const userName = document.getElementById("userName");
    const welcomeTitle = document.getElementById("welcomeTitle");
    const welcomeDescription = document.getElementById("welcomeDescription");
    const welcomeSubtitle = document.getElementById("welcomeSubtitle");
    const healthChips = document.getElementById("healthChips");
    const kpiGrid = document.getElementById("kpiGrid");
    const quickActions = document.getElementById("quickActions");
    const quickActionsDescription = document.getElementById("quickActionsDescription");
    const recentTasksBody = document.getElementById("recentTasksBody");
    const recentTasksDescription = document.getElementById("recentTasksDescription");
    const viewAllTasks = document.getElementById("viewAllTasks");
    const logoutButton = document.getElementById("logoutButton");

    const roleNames = {
        admin: "Administrator",
        auditor: "Auditor",
        user: "User"
    };

    async function safeData(path) {
        try {
            const result = await apiRequest(path);
            return result.data ?? null;
        } catch (error) {
            return null;
        }
    }

    function totalOf(data) {
        const value = Number(data?.total);
        return Number.isFinite(value) ? value : "-";
    }

    function renderHealth(health) {
        healthChips.replaceChildren();
        const add = (label, state = "") => {
            const chip = document.createElement("span");
            chip.className = "health-chip" + (state ? " " + state : "");
            chip.textContent = label;
            healthChips.appendChild(chip);
        };

        if (!health) {
            add("API unavailable", "health-bad");
            return;
        }

        add(health.status === "ok" ? "API OK" : "API degraded", health.status === "ok" ? "health-good" : "health-bad");
        add(health.database === "sqlite" ? "SQLite" : (health.database || "Database"), "health-good");
        add(health.schema || "Schema unknown", "health-neutral");
        add(
            health.pdf_extraction_mode === "rag" ? "PDF: RAG" : `PDF: ${health.pdf_extraction_mode || "unknown"}`,
            "health-neutral"
        );
    }

    function renderKpis(items) {
        kpiGrid.replaceChildren();
        items.forEach(item => {
            const card = document.createElement("div");
            card.className = "stat-card dashboard-kpi";
            const label = document.createElement("p");
            label.textContent = item.label;
            const value = document.createElement("h2");
            value.textContent = item.value;
            card.append(label, value);
            if (item.hint) {
                const hint = document.createElement("span");
                hint.className = "dashboard-kpi-hint";
                hint.textContent = item.hint;
                card.appendChild(hint);
            }
            kpiGrid.appendChild(card);
        });
    }

    function renderQuickActions(items) {
        quickActions.replaceChildren();
        items.forEach(item => {
            const link = document.createElement("a");
            link.className = "quick-action";
            link.href = item.href;
            const title = document.createElement("strong");
            title.textContent = item.label;
            const description = document.createElement("span");
            description.textContent = item.description;
            link.append(title, description);
            quickActions.appendChild(link);
        });
    }

    const statusLabels = {
        pending: "Pending",
        processing: "Processing",
        success: "Successful",
        failed: "Failed",
        paused: "Paused",
        cancelled: "Cancelled"
    };

    const reviewLabels = {
        empty: "No Parameters",
        pending: "Pending Review",
        partial: "Partially Reviewed",
        reviewed: "Reviewed"
    };

    const stageLabels = {
        queued: "Queued",
        checking_database: "Checking database",
        using_database: "Using database",
        preparing_rag: "Preparing RAG",
        checking_index: "Checking index",
        parsing_pdf: "Parsing PDF",
        building_index: "Building index",
        embedding_pdf: "Embedding PDF",
        saving_index: "Saving index",
        index_ready: "Index ready",
        extracting: "Extracting",
        finalizing: "Finalizing",
        done: "Completed",
        failed: "Failed"
    };

    const sourceLabels = {
        manual: "Manual",
        url: "URL",
        pdf: "PDF",
        csv: "CSV",
        excel: "Excel",
        xlsx: "Excel"
    };

    function renderRecentTasks(data) {
        const items = data?.items || [];
        recentTasksBody.replaceChildren();

        if (!items.length) {
            const row = document.createElement("tr");
            const cell = document.createElement("td");
            cell.colSpan = 7;
            cell.textContent = "No extraction tasks yet.";
            row.appendChild(cell);
            recentTasksBody.appendChild(row);
            return;
        }

        items.forEach(task => {
            const row = document.createElement("tr");

            const idCell = document.createElement("td");
            const link = document.createElement("a");
            link.href = "tasks.html";
            link.textContent = `#${task.task_id ?? task.id}`;
            idCell.appendChild(link);
            row.appendChild(idCell);

            const source = document.createElement("td");
            source.textContent = sourceLabels[task.source_type] || task.source_type || "-";
            row.appendChild(source);

            const model = document.createElement("td");
            model.textContent = task.extracted_model || task.model || "-";
            row.appendChild(model);

            const status = document.createElement("td");
            const badge = document.createElement("span");
            badge.className = "status-badge status-" + (task.status || "unknown");
            badge.textContent = statusLabels[task.status] || task.status || "-";
            status.appendChild(badge);
            row.appendChild(status);

            const review = document.createElement("td");
            review.textContent = reviewLabels[task.review_state] || task.review_state || "-";
            row.appendChild(review);

            const progress = document.createElement("td");
            const current = Number(task.progress_current || 0);
            const total = Number(task.progress_total || 0);
            progress.textContent = total > 0
                ? `${current} / ${total}`
                : (stageLabels[task.progress_stage] || task.progress_stage || "-");
            row.appendChild(progress);

            const created = document.createElement("td");
            created.textContent = formatHongKongTime(task.created_time);
            row.appendChild(created);

            recentTasksBody.appendChild(row);
        });
    }

    async function loadDashboard() {
        const [meResult, health] = await Promise.all([
            safeData("/api/auth/me"),
            safeData("/api/health")
        ]);

        const user = meResult?.user || meResult;
        if (!user?.role) {
            clearAuth();
            window.location.href = "../login.html";
            return;
        }

        userName.textContent = `Welcome, ${user.username || "User"}`;
        welcomeTitle.textContent = `Welcome, ${user.username || "User"}`;
        welcomeSubtitle.textContent = `${roleNames[user.role] || user.role} workspace`;
        renderHealth(health);

        const components = await safeData("/api/components?page=1&page_size=1");
        const componentTotal = totalOf(components);

        if (user.role === "user") {
            const [allTasks, processing, pending] = await Promise.all([
                safeData("/api/tasks?page=1&page_size=1"),
                safeData("/api/tasks?status=processing&page_size=1"),
                safeData("/api/tasks?review_state=pending&page_size=1")
            ]);
            welcomeDescription.textContent =
                "Track your extraction tasks, view results before review, and jump into the next action.";
            renderKpis([
                { label: "My Tasks", value: totalOf(allTasks), hint: "Tasks created by you" },
                { label: "Processing", value: totalOf(processing), hint: "Currently running" },
                { label: "Pending Review", value: totalOf(pending), hint: "Results awaiting audit" },
                { label: "Components", value: componentTotal, hint: "In the component library" }
            ]);
            quickActionsDescription.textContent = "Start an extraction or review your own results.";
            renderQuickActions([
                { href: "extraction.html", label: "Upload Datasheet", description: "Create a PDF, URL or manual extraction task." },
                { href: "tasks.html", label: "My Results", description: "View pending and approved extraction results." },
                { href: "comparison.html", label: "Compare Components", description: "Compare published parameters." }
            ]);
            recentTasksDescription.textContent = "Your latest extraction tasks and their current stage.";
            viewAllTasks.textContent = "View My Results";
            viewAllTasks.href = "tasks.html";
        } else if (user.role === "auditor") {
            const [pendingFiles, pendingParams, history] = await Promise.all([
                safeData("/api/audit/tasks?page=1&page_size=1"),
                safeData("/api/audit/params?page=1&page_size=1"),
                safeData("/api/audit/files/history?page_size=1")
            ]);
            welcomeDescription.textContent =
                "Review extracted parameters, keep published values correct, and clear the audit queue.";
            renderKpis([
                { label: "Pending Files", value: totalOf(pendingFiles), hint: "Files with pending parameters" },
                { label: "Pending Parameters", value: totalOf(pendingParams), hint: "Rows waiting for audit" },
                { label: "Reviewed Files", value: totalOf(history), hint: "Approved or rejected files" },
                { label: "Components", value: componentTotal, hint: "In the component library" }
            ]);
            quickActionsDescription.textContent = "Go straight to the audit queue or review history.";
            renderQuickActions([
                { href: "audit.html", label: "Open Audit Queue", description: "Review pending extracted parameters." },
                { href: "tasks.html", label: "Task Management", description: "Inspect task status and extraction results." },
                { href: "components.html", label: "Browse Components", description: "Inspect published components and parameters." }
            ]);
            recentTasksDescription.textContent = "Latest extraction tasks available for review.";
            viewAllTasks.textContent = "View Tasks";
            viewAllTasks.href = "tasks.html";
        } else {
            const [users, allTasks, failed] = await Promise.all([
                safeData("/api/users?page=1&page_size=1"),
                safeData("/api/tasks?page=1&page_size=1"),
                safeData("/api/tasks?status=failed&page_size=1")
            ]);
            welcomeDescription.textContent =
                "Monitor system activity, manage the component library, and keep the extraction pipeline healthy.";
            renderKpis([
                { label: "Users", value: totalOf(users), hint: "Registered accounts" },
                { label: "Components", value: componentTotal, hint: "In the component library" },
                { label: "Failed Tasks", value: totalOf(failed), hint: "Need attention or retry" },
                { label: "All Tasks", value: totalOf(allTasks), hint: "Across all users" }
            ]);
            quickActionsDescription.textContent = "Administrative shortcuts and system maintenance.";
            renderQuickActions([
                { href: "components-admin.html", label: "Component Management", description: "Create, edit or delete component identities." },
                { href: "users.html", label: "User Management", description: "Manage accounts, roles and activation." },
                { href: "logs.html", label: "Operation Logs", description: "Inspect login, upload, audit and delete activity." }
            ]);
            recentTasksDescription.textContent = "Latest extraction tasks across all users.";
            viewAllTasks.textContent = "View All Tasks";
            viewAllTasks.href = "tasks.html";
        }

        const recent = await safeData("/api/tasks?page=1&page_size=6");
        renderRecentTasks(recent);
    }

    logoutButton.addEventListener("click", async () => {
        logoutButton.disabled = true;
        logoutButton.textContent = "Logging out...";
        try {
            await apiRequest("/api/auth/logout", { method: "POST" });
        } catch (error) {
            console.error("Logout error:", error);
        } finally {
            clearAuth();
            window.location.href = "../login.html";
        }
    });

    try {
        await loadDashboard();
    } catch (error) {
        console.error("Dashboard error:", error);
        if (String(error.message || "").includes("401")) {
            clearAuth();
            window.location.href = "../login.html";
            return;
        }
        welcomeDescription.textContent = "Unable to load dashboard data.";
        healthChips.replaceChildren();
        const chip = document.createElement("span");
        chip.className = "health-chip health-bad";
        chip.textContent = "Dashboard unavailable";
        healthChips.appendChild(chip);
        recentTasksBody.innerHTML = '<tr><td colspan="7">Unable to load recent tasks.</td></tr>';
    }
});
