document.addEventListener("DOMContentLoaded", () => {
    const esc = (str) =>
        String(str ?? "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");

    const safeUrl = (u) => {
        try {
            const parsed = new URL(String(u));
            return parsed.protocol === "http:" || parsed.protocol === "https:" ? parsed.href : "#";
        } catch {
            return "#";
        }
    };

    const parseJsonScript = (id) => {
        const el = document.getElementById(id);
        if (!el) return null;
        try {
            return JSON.parse(el.textContent);
        } catch {
            return null;
        }
    };

    // 1. Tab switcher
    const tabButtons = document.querySelectorAll(".tab-btn[data-tab]");
    if (tabButtons.length > 0) {
        tabButtons.forEach((btn) => {
            btn.addEventListener("click", () => {
                const target = btn.getAttribute("data-tab");
                tabButtons.forEach((b) => b.classList.remove("active"));
                document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
                btn.classList.add("active");
                const panel = document.getElementById(target);
                if (panel) panel.classList.add("active");
            });
        });
    }

    // 2. Subtle 3D tilt-on-hover effect
    const reduceMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (!reduceMotion) {
        document.querySelectorAll(".tilt-card").forEach((card) => {
            card.addEventListener("mousemove", (e) => {
                const rect = card.getBoundingClientRect();
                const x = e.clientX - rect.left;
                const y = e.clientY - rect.top;
                const midX = rect.width / 2;
                const midY = rect.height / 2;
                const rotateY = ((x - midX) / midX) * 4.5;
                const rotateX = -((y - midY) / midY) * 4.5;
                card.style.transform = `perspective(900px) rotateX(${rotateX.toFixed(2)}deg) rotateY(${rotateY.toFixed(2)}deg) translateZ(4px)`;
            });
            card.addEventListener("mouseleave", () => {
                card.style.transform = "";
            });
        });
    }

    // 3. Animated loading overlay for verification / re-verification forms
    const overlay = document.getElementById("loading-overlay");
    if (overlay) {
        const steps = overlay.querySelectorAll(".step-item");
        let stepTimer = null;

        document.querySelectorAll("form[data-verify-loading='true']").forEach((form) => {
            form.addEventListener("submit", () => {
                overlay.classList.add("active");
                let idx = 0;
                steps.forEach((s, i) => {
                    s.classList.remove("active", "done");
                    if (i === 0) s.classList.add("active");
                });
                if (stepTimer) clearInterval(stepTimer);
                stepTimer = setInterval(() => {
                    if (idx < steps.length - 1) {
                        steps[idx].classList.remove("active");
                        steps[idx].classList.add("done");
                        idx += 1;
                        steps[idx].classList.add("active");
                    }
                }, 1800);
            });
        });
    }

    // 4. Interactive SVG Evidence Graph (dark glass theme)
    const graphData = parseJsonScript("evidence-graph-data");
    const svg = document.getElementById("evidence-graph-svg");
    const detail = document.getElementById("evidence-graph-detail");
    if (graphData && svg && detail) {
        const claims = graphData.nodes.filter((n) => n.type === "claim");
        const sources = graphData.nodes.filter((n) => n.type === "source");
        if (claims.length > 0 && sources.length > 0) {
            const rowGap = 64;
            const maxRows = Math.max(claims.length, sources.length);
            const height = Math.max(190, maxRows * rowGap + 40);
            const width = 860;
            const claimX = 145;
            const sourceX = 675;

            svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
            svg.setAttribute("height", String(height));

            const pos = {};
            claims.forEach((c, idx) => {
                pos[c.id] = { x: claimX, y: 38 + (idx + 0.5) * ((height - 60) / claims.length) };
            });
            sources.forEach((s, idx) => {
                pos[s.id] = { x: sourceX, y: 38 + (idx + 0.5) * ((height - 60) / sources.length) };
            });

            const svgNS = "http://www.w3.org/2000/svg";
            const make = (tag, attrs) => {
                const el = document.createElementNS(svgNS, tag);
                Object.entries(attrs).forEach(([k, v]) => el.setAttribute(k, String(v)));
                return el;
            };

            const colorMap = {
                supporting: "#10B981",
                contradicting: "#EF4444",
                neutral: "#8B5CF6",
            };
            const edgeEls = [];

            graphData.edges.forEach((edge) => {
                const p1 = pos[edge.from];
                const p2 = pos[edge.to];
                if (!p1 || !p2) return;
                const color = colorMap[edge.stance] || "#8B5CF6";
                const line = make("line", {
                    x1: p1.x + 80,
                    y1: p1.y,
                    x2: p2.x - 118,
                    y2: p2.y,
                    stroke: color,
                    "stroke-width": 2.6,
                    "stroke-opacity": 0.78,
                    style: "cursor:pointer; transition: stroke-width 0.15s, stroke-opacity 0.15s;",
                });
                line.addEventListener("mouseenter", () => {
                    line.setAttribute("stroke-width", "5");
                    line.setAttribute("stroke-opacity", "1");
                    detail.innerHTML =
                        `<strong>${esc(edge.stance.toUpperCase())}</strong> &mdash; ` +
                        `<a href="${esc(safeUrl(edge.source_url))}" target="_blank" rel="noopener noreferrer">${esc(edge.source_name)}</a><br>` +
                        `<em>Claim:</em> ${esc(edge.claim_text)}<br>` +
                        `<em>Snippet:</em> ${esc(edge.snippet)}`;
                });
                line.addEventListener("mouseleave", () => {
                    line.setAttribute("stroke-width", "2.6");
                    line.setAttribute("stroke-opacity", "0.78");
                });
                svg.appendChild(line);
                edgeEls.push({ el: line, from: edge.from, to: edge.to });
            });

            const highlightNode = (nodeId, html) => {
                edgeEls.forEach((e) => {
                    const match = e.from === nodeId || e.to === nodeId;
                    e.el.setAttribute("stroke-opacity", match ? "1" : "0.14");
                    e.el.setAttribute("stroke-width", match ? "4.5" : "2");
                });
                detail.innerHTML = html;
            };
            const resetEdges = () => {
                edgeEls.forEach((e) => {
                    e.el.setAttribute("stroke-opacity", "0.78");
                    e.el.setAttribute("stroke-width", "2.6");
                });
            };

            claims.forEach((c) => {
                const p = pos[c.id];
                const stroke =
                    c.verdict === "Supported"
                        ? "#10B981"
                        : c.verdict === "Contradicted"
                        ? "#EF4444"
                        : c.verdict === "Partially Supported"
                        ? "#F59E0B"
                        : "#8B5CF6";
                const g = make("g", { style: "cursor:pointer;" });
                g.appendChild(make("rect", { x: p.x - 125, y: p.y - 21, width: 205, height: 42, rx: 10, fill: "#111936", stroke, "stroke-width": 1.8 }));
                const t = make("text", { x: p.x - 22, y: p.y + 4, "text-anchor": "middle", "font-size": 12, "font-weight": 700, fill: "#F1F5F9" });
                t.textContent = `${c.label}: ${c.verdict.split(" ")[0]} (${c.confidence}%)`;
                g.appendChild(t);
                g.addEventListener("mouseenter", () => highlightNode(c.id, `<strong>${esc(c.label)} (${esc(c.verdict)}, ${esc(c.confidence)}%):</strong> ${esc(c.title)}`));
                g.addEventListener("mouseleave", resetEdges);
                svg.appendChild(g);
            });

            sources.forEach((s) => {
                const p = pos[s.id];
                const g = make("g", { style: "cursor:pointer;" });
                g.appendChild(make("rect", { x: p.x - 118, y: p.y - 21, width: 270, height: 42, rx: 10, fill: "#0F172A", stroke: "#38BDF8", "stroke-width": 1.4 }));
                const t = make("text", { x: p.x + 17, y: p.y + 4, "text-anchor": "middle", "font-size": 11.5, fill: "#E2E8F0" });
                t.textContent = `${s.label} (${s.credibility}%)`;
                g.appendChild(t);
                g.addEventListener("mouseenter", () =>
                    highlightNode(s.id, `<strong>${esc(s.title)}</strong> (${esc(s.date)} | Credibility: ${esc(s.credibility)}%) &mdash; <a href="${esc(safeUrl(s.url))}" target="_blank" rel="noopener noreferrer">Open source</a>`)
                );
                g.addEventListener("mouseleave", resetEdges);
                svg.appendChild(g);
            });
        }
    }

    // 5. Chart.js Global Dark Theme Defaults & Renderers
    if (typeof Chart !== "undefined") {
        Chart.defaults.color = "#CBD5E1";
        Chart.defaults.borderColor = "rgba(148, 163, 184, 0.14)";
        Chart.defaults.font.family = "'Plus Jakarta Sans', 'Inter', system-ui, sans-serif";

        const verdictColors = {
            Supported: "#10B981",
            "Partially Supported": "#F59E0B",
            Contradicted: "#EF4444",
            "Insufficient Evidence": "#8B5CF6",
        };

        // --- Verification Result Page Charts ---
        const resultData = parseJsonScript("result-chart-data");
        if (resultData) {
            // (a) Verdict Confidence Donut/Gauge Chart
            const confCanvas = document.getElementById("chart-confidence");
            if (confCanvas) {
                const score = Number(resultData.overall_score || 0);
                const ringColor =
                    score >= 75 ? "#10B981" : score >= 45 ? "#F59E0B" : resultData.overall_label === "Insufficient Evidence" ? "#8B5CF6" : "#EF4444";
                new Chart(confCanvas, {
                    type: "doughnut",
                    data: {
                        labels: ["Score", "Remaining"],
                        datasets: [{
                            data: [score, Math.max(0, 100 - score)],
                            backgroundColor: [ringColor, "rgba(148, 163, 184, 0.16)"],
                            borderWidth: 0,
                            hoverOffset: 4,
                        }],
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        cutout: "74%",
                        rotation: -135,
                        circumference: 270,
                        plugins: {
                            legend: { display: false },
                            tooltip: {
                                callbacks: {
                                    label: (ctx) => `${ctx.label}: ${ctx.parsed}%`,
                                },
                            },
                        },
                    },
                });
            }

            // (b) Source Breakdown Horizontal Stacked Bar Chart
            const srcCanvas = document.getElementById("chart-sources");
            if (srcCanvas && resultData.source_breakdown) {
                const sb = resultData.source_breakdown;
                new Chart(srcCanvas, {
                    type: "bar",
                    data: {
                        labels: sb.labels,
                        datasets: [
                            { label: "Supporting", data: sb.supporting, backgroundColor: "#10B981", borderRadius: 6 },
                            { label: "Contradicting", data: sb.contradicting, backgroundColor: "#EF4444", borderRadius: 6 },
                            { label: "Neutral", data: sb.neutral, backgroundColor: "#8B5CF6", borderRadius: 6 },
                        ],
                    },
                    options: {
                        indexAxis: "y",
                        responsive: true,
                        maintainAspectRatio: false,
                        scales: {
                            x: { stacked: true, beginAtZero: true, ticks: { precision: 0 } },
                            y: { stacked: true, grid: { display: false } },
                        },
                        plugins: {
                            legend: { position: "bottom", labels: { boxWidth: 12 } },
                        },
                    },
                });
            }

            // (c) Credibility vs. Recency Bar Chart
            const credCanvas = document.getElementById("chart-credibility");
            if (credCanvas && resultData.credibility_recency && resultData.credibility_recency.length > 0) {
                const items = resultData.credibility_recency;
                new Chart(credCanvas, {
                    type: "bar",
                    data: {
                        labels: items.map((i) => i.label),
                        datasets: [
                            { label: "Credibility %", data: items.map((i) => i.credibility), backgroundColor: "rgba(56, 189, 248, 0.85)", borderRadius: 6 },
                            { label: "Recency %", data: items.map((i) => i.recency), backgroundColor: "rgba(139, 92, 246, 0.85)", borderRadius: 6 },
                        ],
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        scales: {
                            y: { beginAtZero: true, max: 100 },
                            x: { grid: { display: false } },
                        },
                        plugins: {
                            legend: { position: "bottom", labels: { boxWidth: 12 } },
                        },
                    },
                });
            }
        }

        // --- History & Admin Analytics Charts ---
        const analyticsData = parseJsonScript("analytics-chart-data");
        if (analyticsData) {
            // (a) Verdict Distribution Doughnut Chart
            const distCanvas = document.getElementById("chart-verdict-dist");
            if (distCanvas && analyticsData.verdict_counts) {
                const vc = analyticsData.verdict_counts;
                const labels = ["Supported", "Partially Supported", "Contradicted", "Insufficient Evidence"];
                new Chart(distCanvas, {
                    type: "doughnut",
                    data: {
                        labels,
                        datasets: [{
                            data: labels.map((l) => vc[l] || 0),
                            backgroundColor: labels.map((l) => verdictColors[l]),
                            borderColor: "#0B1124",
                            borderWidth: 2,
                            hoverOffset: 8,
                        }],
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        cutout: "60%",
                        plugins: {
                            legend: { position: "bottom", labels: { boxWidth: 12, padding: 10 } },
                        },
                    },
                });
            }

            // (b) Verifications Over Time Smooth Area/Line Chart
            const timeCanvas = document.getElementById("chart-over-time");
            if (timeCanvas && analyticsData.over_time) {
                const ot = analyticsData.over_time;
                const ctx = timeCanvas.getContext("2d");
                const grad = ctx.createLinearGradient(0, 0, 0, 220);
                grad.addColorStop(0, "rgba(34, 211, 238, 0.48)");
                grad.addColorStop(1, "rgba(99, 102, 241, 0.02)");
                new Chart(ctx, {
                    type: "line",
                    data: {
                        labels: ot.labels.length ? ot.labels : ["Today"],
                        datasets: [{
                            label: "Verifications",
                            data: ot.counts.length ? ot.counts : [0],
                            borderColor: "#22D3EE",
                            backgroundColor: grad,
                            fill: true,
                            tension: 0.42,
                            pointBackgroundColor: "#8B5CF6",
                            pointBorderColor: "#fff",
                            pointBorderWidth: 2,
                            pointRadius: 4.5,
                        }],
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        scales: {
                            y: { beginAtZero: true, ticks: { precision: 0 } },
                            x: { grid: { display: false } },
                        },
                        plugins: { legend: { display: false } },
                    },
                });
            }

            // (c) Top Checked Domains Bar Chart colored by trust tier
            const domCanvas = document.getElementById("chart-top-domains");
            if (domCanvas && analyticsData.top_domains && analyticsData.top_domains.length > 0) {
                const td = analyticsData.top_domains;
                new Chart(domCanvas, {
                    type: "bar",
                    data: {
                        labels: td.map((d) => d.domain),
                        datasets: [{
                            label: "Citations",
                            data: td.map((d) => d.count),
                            backgroundColor: td.map((d) => d.color),
                            borderRadius: 7,
                        }],
                    },
                    options: {
                        indexAxis: "y",
                        responsive: true,
                        maintainAspectRatio: false,
                        scales: {
                            x: { beginAtZero: true, ticks: { precision: 0 } },
                            y: { grid: { display: false } },
                        },
                        plugins: {
                            legend: { display: false },
                            tooltip: {
                                callbacks: {
                                    afterLabel: (ctx) => `Tier: ${td[ctx.dataIndex].tier}`,
                                },
                            },
                        },
                    },
                });
            }
        }
    }
});
