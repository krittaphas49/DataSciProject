// The desktop sidebar and mobile disclosure share the same set of page links.
(() => {
    const toggle = () => document.getElementById("mobile-pages");
    function closeMenu(returnFocus = false) {
        const button = toggle();
        if (button?.getAttribute("aria-expanded") !== "true") return;
        button.setAttribute("aria-expanded", "false");
        if (returnFocus) button.focus();
    }
    document.addEventListener("click", event => {
        const breakdown = event.target.closest("#coverage-toggle");
        if (breakdown) {
            breakdown.setAttribute("aria-expanded", String(breakdown.getAttribute("aria-expanded") !== "true"));
        }
        const button = toggle();
        if (button && button.contains(event.target)) {
            button.setAttribute("aria-expanded", String(button.getAttribute("aria-expanded") !== "true"));
        } else if (event.target.closest("#dashboard-nav a")) {
            closeMenu();
            if (!event.ctrlKey && !event.metaKey && !event.shiftKey) {
                document.getElementById("page-title")?.focus({preventScroll: true});
            }
        } else if (!event.target.closest(".sidebar")) {
            closeMenu();
        }
    });
    document.addEventListener("keydown", event => {
        if (event.key === "Escape" && event.target.closest(".sidebar")) closeMenu(true);
    });
    document.addEventListener("focusin", event => {
        if (!event.target.closest(".sidebar")) closeMenu();
    });
    window.addEventListener("popstate", () => closeMenu());
    window.matchMedia("(max-width: 760px)").addEventListener("change", () => closeMenu());
})();

window.dash_clientside = window.dash_clientside || {};
window.dash_clientside.dashboardNavigation = {
    resetDates(clicks, preset) {
        if (!clicks) return;
        if (preset === "All days") {
            window.dash_clientside.set_props("study-date-slider", {value: 0});
        } else {
            window.dash_clientside.set_props("study-day-type", {value: "All days"});
        }
    },
    markPage(title) {
        document.title = title + " | Bangkok Traffic";
        const path = location.pathname.replace(/\/$/, "") || "/";
        for (const link of document.querySelectorAll("#dashboard-nav a")) {
            if (link.pathname === path) link.setAttribute("aria-current", "page");
            else if ((path === "/map/reports" && link.pathname === "/map") ||
                     (path === "/investigate" && link.pathname === "/")) link.setAttribute("aria-current", "location");
            else link.removeAttribute("aria-current");
        }
    }
};
