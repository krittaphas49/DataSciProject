(function () {
    const dateFormat = new Intl.DateTimeFormat("en-GB", {
        day: "numeric", month: "short", year: "numeric", timeZone: "UTC"
    });

    function summarize(days, period, startDate, endDate, startHour, endHour, dateOptions, hourOptions) {
        const allDays = days === "All days";
        const customHours = period === "Custom interval";
        const first = allDays ? dateOptions[0].value : startDate;
        const last = allDays ? dateOptions[dateOptions.length - 1].value : endDate;
        const begin = customHours ? startHour : hourOptions[0].value;
        const finish = customHours ? endHour : hourOptions[hourOptions.length - 1].value;
        const times = String(begin).padStart(2, "0") + ":00–" + String(finish).padStart(2, "0") + ":59";
        const invalidHours = customHours && (allDays || first === last) && begin > finish;
        const windows = {
            "All hours": times, "Rush hour": "07:00–09:59 and 16:00–19:59",
            "Off-peak": "06:00–06:59, 10:00–15:59 and 20:00–21:59"
        };
        const dateText = first > last ? "Check date range" : dateFormat.formatRange(new Date(first), new Date(last));
        const hourText = invalidHours ? "Check hours" : (customHours || period === "All hours" ? times : period);
        const dateHint = first > last ? "Choose an end date on or after the start date." : (allDays ? "Full study week" : "");
        let hourHint = windows[period] + " daily · Bangkok time";
        if (customHours) {
            hourHint = invalidHours ? "Choose an end hour on or after the start hour."
                : (allDays ? "These hours repeat each day." : "From the first date and hour through the last date and hour.");
        }
        return [allDays, !customHours, dateText, hourText, dateHint, hourHint];
    }

    window.dash_clientside = window.dash_clientside || {};
    window.dash_clientside.mapFilters = { summarize };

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
