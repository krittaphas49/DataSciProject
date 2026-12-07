(function () {
    const dateFormat = new Intl.DateTimeFormat("en-GB", {
        day: "numeric", month: "short", year: "numeric", timeZone: "UTC"
    });

    function selectedHours(hours, days, dateWindow, swaps) {
        if (days === "Date range" && dateWindow[0] < dateWindow[1] && swaps % 2 === 1) {
            return [hours[1], hours[0]];
        }
        return hours;
    }

    function formatHours([start, end]) {
        const from = String(start).padStart(2, "0") + ":00";
        const through = String(end).padStart(2, "0") + ":59";
        return from + (start > end ? " → " : "–") + through;
    }

    function hourReadout(dragHours, hours, days, dateWindow, swaps) {
        return formatHours(selectedHours(dragHours ?? hours, days, dateWindow, swaps));
    }

    function summarize(days, period, dateWindow, hours, swaps, dates, minHour, maxHour) {
        const allDays = days !== "Date range";
        const customHours = period === "Custom interval";
        const first = dates[allDays ? 0 : dateWindow[0]];
        const last = dates[allDays ? dates.length - 1 : dateWindow[1]];
        const endpoints = customHours ? selectedHours(hours, days, dateWindow, swaps) : [minHour, maxHour];
        const times = formatHours(endpoints);
        const windows = {
            "All hours": times, "Rush hour": "07:00–09:59 and 16:00–19:59",
            "Off-peak": "06:00–06:59, 10:00–15:59 and 20:00–21:59"
        };
        const dateText = ["Weekdays", "Weekends"].includes(days) ? days : first > last ? "Check date range" : dateFormat.formatRange(new Date(first), new Date(last));
        const hourText = customHours || period === "All hours" ? times : period;
        const dateHint = first > last ? "Choose an end date on or after the start date." : (allDays ? (days === "All days" ? "Full study week" : dateFormat.formatRange(new Date(first), new Date(last))) : "");
        let hourHint = windows[period] + " daily · Bangkok time";
        if (customHours) {
            hourHint = allDays ? "These hours repeat each day." : (first === last ? "Bangkok time" :
                "From the first date and hour through the last date and hour.");
        }
        return [allDays, !customHours, dateText, hourText, dateHint, hourHint,
                !customHours || allDays || first === last, endpoints];
    }

    window.dash_clientside = window.dash_clientside || {};
    window.dash_clientside.mapFilters = { summarize, hourReadout };

    function closePopup(popup) {
        popup.open = false;
        popup.querySelector("summary").focus({ preventScroll: true });
    }

    function closeOutside(event) {
        for (const popup of document.querySelectorAll(".map-filter[open]")) {
            if (popup.contains(event.target)) continue;
            // A Dash dropdown's list can be mounted elsewhere in the document.
            const dropdown = popup.querySelector('[aria-haspopup="listbox"][aria-expanded="true"]');
            const list = dropdown && document.getElementById(dropdown.getAttribute("aria-controls"));
            if (!list || !list.contains(event.target)) popup.open = false;
        }
    }
    document.addEventListener("pointerdown", closeOutside);
    document.addEventListener("focusin", closeOutside);
    document.addEventListener("click", function (event) {
        const done = event.target.closest(".map-filter-done");
        if (done) closePopup(done.closest(".map-filter"));
    });
    document.addEventListener("keydown", function (event) {
        if (event.key !== "Escape" || event.defaultPrevented) return;
        const popup = event.target.closest(".map-filter[open]");
        if (popup && !popup.querySelector('[aria-expanded="true"]')) closePopup(popup);
    });
    window.addEventListener("popstate", function () {
        for (const popup of document.querySelectorAll(".map-filter[open]")) popup.open = false;
    });
})();
