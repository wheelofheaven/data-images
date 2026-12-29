// Evaluated only by the offline renderer. Wait for the real fonts and art,
// then fit the title between the label and the fixed wordmark.
async markup => {
    document.body.innerHTML = markup;
    const card = document.querySelector('.card');
    const bounds = card.querySelector('.bounds');
    const copy = card.querySelector('.copy');
    const title = copy.querySelector('h1');
    const detail = copy.querySelector('.detail');
    const label = card.querySelector('.label');
    const image = card.querySelector('.scene');
    const brand = card.querySelector('.brand');
    const style = getComputedStyle(card);
    const start = Number(style.getPropertyValue('--title'));
    const secondary = Number(style.getPropertyValue('--subtitle'));
    const rect = element => element.getBoundingClientRect();
    const isSource = card.classList.contains('source');
    // Keep lists of three short work titles together at the comma breaks.
    if (isSource && detail) {
        const parts = detail.textContent.split(', ');
        if (parts.length === 3 && parts.every(s => s.length >= 10 && s.length <= 26)) {
            detail.textContent = parts.join(',\n');
            detail.style.whiteSpace = 'pre-line';
        }
    }
    // Force layout before consulting FontFaceSet.ready on a reused page.
    rect(card);
    await Promise.all([image.decode(), document.fonts.ready]);
    if (!image.naturalWidth || [...document.fonts].some(face => face.status === 'error'))
        throw Error('A required font or image failed to load');

    function size(px) {
        title.style.fontSize = px + 'px';
        if (detail) {
            // A bibliographic subtitle may be much longer than the short title.
            const proportion = isSource ? .58 : secondary / start;
            detail.style.fontSize = Math.min(secondary, Math.max(34, Math.round(px * proportion))) + 'px';
        }
    }
    function fits() {
        return rect(copy).height <= rect(bounds).height &&
            title.scrollWidth <= bounds.clientWidth + 1 &&
            (!detail || detail.scrollWidth <= bounds.clientWidth + 1);
    }
    function fit() {
        let low = 34, high = start;
        size(high);
        if (fits()) return high;
        while (low < high) {
            const trial = Math.ceil((low + high) / 2);
            size(trial);
            if (fits()) low = trial;
            else high = trial - 1;
        }
        size(low);
        return low;
    }

    let pixels = fit();
    if (isSource && (pixels < 66 || !fits())) {
        card.classList.add('full');
        pixels = fit();
    }
    const area = rect(bounds);
    const logo = rect(brand);
    const text = rect(copy);
    const labelBox = label && rect(label);
    const overlaps = (a, b) => a.top < b.bottom && a.bottom > b.top &&
        a.right > b.left && a.left < b.right;
    const outside = r => r.left < 32 || r.right > 1168 || r.top < 26 || r.bottom > 606;
    if (!fits() || outside(text) || outside(logo) || overlaps(logo, text) ||
        text.top < area.top - 1 || text.bottom > area.bottom + 1 ||
        (labelBox && (outside(labelBox) || overlaps(labelBox, text))) ||
        (label && label.scrollWidth > label.clientWidth + 1) ||
        brand.querySelectorAll('svg path').length < 2) {
        throw Error('Content escaped its safe area: ' + title.textContent);
    }
    const glyph = card.querySelector('.sign svg');
    if (glyph && (!glyph.childElementCount || overlaps(rect(glyph), text)))
        throw Error('Missing or overlapping zodiac symbol');
    return {
        pixels, full: card.classList.contains('full'),
        logo: [logo.left, logo.top, logo.right, logo.bottom]
    };
}
