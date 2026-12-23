(() => {
    const article = document.querySelector('article');
    const preview = document.createElement('dialog');
    preview.style.cssText = 'padding:0;border:0;background:transparent';
    const full = document.createElement('img');
    full.style.cssText = 'display:block;max-width:94vw;max-height:92vh;object-fit:contain';
    preview.append(full);
    document.body.append(preview);
    preview.onclick = () => preview.close();
    let dragged = false;
    article.addEventListener('click', e => {
        if (dragged || !e.target.matches('img') || e.target.closest('a')) return;
        full.src = e.target.src;
        preview.showModal();
    });
    for (const track of article.querySelectorAll('[style*="overflow"]')) {
        if (!['auto', 'scroll'].includes(getComputedStyle(track).overflowX)) continue;
        let start;
        track.addEventListener('dragstart', e => e.preventDefault());
        track.onpointerdown = e => {
            dragged = false;
            if (e.pointerType !== 'mouse' || e.button !== 0) return;
            start = [e.clientX, track.scrollLeft, track.style.scrollSnapType];
        };
        track.onpointermove = e => {
            if (!start || !e.buttons) return;
            const diff = start[0] - e.clientX;
            if (Math.abs(diff) < 5) return;
            dragged = true;
            track.setPointerCapture(e.pointerId);
            track.style.scrollSnapType = 'none';
            track.scrollLeft = start[1] + diff;
        };
        track.onpointerup = track.onpointercancel = () => {
            if (start) track.style.scrollSnapType = start[2];
            start = null;
            setTimeout(() => { dragged = false; }, 0);
        };
        if (track.dataset.gallery && track.children.length > 1) {
            const controls = document.createElement('nav');
            controls.style.textAlign = 'center';
            for (const slide of track.children) {
                const button = document.createElement('button');
                button.textContent = String(controls.childElementCount + 1);
                button.onclick = () => slide.scrollIntoView({behavior:'smooth', block:'nearest', inline:'start'});
                controls.append(button);
            }
            track.after(controls);
            if (track.dataset.gallery === 'auto' && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
                setInterval(() => {
                    if (document.hidden || track.matches(':hover,:focus-within')) return;
                    const next = track.scrollLeft + track.clientWidth;
                    track.scrollTo({left: next >= track.scrollWidth - 1 ? 0 : next, behavior:'smooth'});
                }, 5000);
            }
        }
        track.tabIndex = 0;
        track.onkeydown = e => {
            if (['ArrowLeft', 'ArrowRight'].includes(e.key)) {
                e.preventDefault();
                track.scrollBy({left: track.clientWidth * (e.key === 'ArrowLeft' ? -1 : 1), behavior: 'smooth'});
            }
        };
    }
})();
