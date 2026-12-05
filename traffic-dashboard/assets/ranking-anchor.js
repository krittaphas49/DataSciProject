// On a direct link, Dash mounts the charts after the browser's initial fragment scroll.
(() => {
    const targetsRanking = () => location.pathname.replace(/\/$/, "") === "/traffic" && location.hash === "#rank-page";
    if (!targetsRanking()) return;

    const observer = new MutationObserver(align);
    function align() {
        if (!targetsRanking()) {
            observer.disconnect();
            return;
        }
        const panel = document.getElementById("rank-page");
        if (!panel?.offsetHeight || !panel.querySelector("#ranking > *") ||
            !document.querySelector("#tp-heat table") || !document.querySelector("#tp-ranking > *")) return;
        observer.disconnect();
        requestAnimationFrame(() => {
            if (targetsRanking()) panel.scrollIntoView({block: "start"});
        });
    }
    observer.observe(document.documentElement, {childList: true, subtree: true, attributes: true, attributeFilter: ["hidden"]});
    align();
})();
