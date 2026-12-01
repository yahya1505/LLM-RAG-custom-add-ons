/** @odoo-module **/

import { Component, onWillStart, useEffect, useRef, useState } from "@odoo/owl";
import { loadBundle } from "@web/core/assets";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

class InventoryDashboard extends Component {
    static template = "textile_replenishment.InventoryDashboard";
    static props = { ...standardFieldProps };

    setup() {
        this.canvas = useRef("chart");
        this.orm = useService("orm");
        this.requestId = 0;
        this.state = useState({ selected: null, chartReady: false, answer: null, loading: false, question: "" });
        onWillStart(async () => {
            try {
                await loadBundle("web.chartjs_lib");
                this.state.chartReady = Boolean(window.Chart);
            } catch {
                this.state.chartReady = false;
            }
        });
        useEffect((raw, canvas) => {
            this.selectAlert(null);
            if (!raw || !canvas) {
                return;
            }
            const plan = JSON.parse(raw);
            const palette = ["#334155", "#0f766e", "#7c3aed"];
            const chart = new window.Chart(canvas, {
                type: "bar",
                data: {
                    labels: plan.dates,
                    datasets: [
                        { label: "Kebutuhan MO", data: plan.demand, backgroundColor: "#93c5fd", order: 2 },
                        { label: "Penerimaan Odoo", data: plan.receipts, backgroundColor: "#86efac", order: 2 },
                        ...plan.stocks.map((series, index) => ({
                            type: "line", label: `Stok akhir · ${series.label}`, data: series.values,
                            borderColor: palette[index], backgroundColor: palette[index], pointRadius: 4, order: 1,
                        })),
                        {
                            type: "line", label: "Peringatan kekurangan", showLine: false,
                            data: plan.shortages.map(value => value > 0 ? value : null),
                            backgroundColor: "#dc2626", borderColor: "#dc2626", pointRadius: 7,
                            pointStyle: "triangle", pointHitRadius: 12,
                        },
                    ],
                },
                options: {
                    responsive: true, maintainAspectRatio: false,
                    scales: { y: { beginAtZero: true, title: { display: true, text: "kg" } } },
                    onClick: (_event, points, currentChart) => {
                        const point = points.find(item => currentChart.data.datasets[item.datasetIndex].label === "Peringatan kekurangan");
                        if (point) {
                            this.selectAlert(point.index);
                        }
                    },
                },
            });
            return () => chart.destroy();
        }, () => [this.props.record.data[this.props.name], this.canvas.el]);
    }

    get plan() {
        const raw = this.props.record.data[this.props.name];
        return raw ? JSON.parse(raw) : null;
    }

    selectAlert(index) {
        this.requestId++;
        this.state.selected = index;
        this.state.answer = null;
        this.state.loading = false;
        this.state.question = "";
    }

    async explainAlert() {
        return this.requestExplanation(null);
    }

    async sendQuestion() {
        const question = this.state.question.trim();
        if (question) {
            return this.requestExplanation(question);
        }
    }

    async requestExplanation(question) {
        if (this.state.loading || this.state.selected === null) {
            return;
        }
        const date = this.plan.dates[this.state.selected];
        const requestId = ++this.requestId;
        this.state.loading = true;
        this.state.answer = null;
        try {
            const answer = await this.orm.call("textile.replenishment.wizard", "explain_dashboard_alert",
                [[this.props.record.resId], date, question]);
            if (requestId === this.requestId) {
                this.state.answer = answer;
            }
        } finally {
            if (requestId === this.requestId) {
                this.state.loading = false;
            }
        }
    }
}

registry.category("fields").add("textile_inventory_dashboard", {
    component: InventoryDashboard,
    supportedTypes: ["text"],
});
