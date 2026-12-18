const entry = document.querySelector('#entry');
const sheet = entry.querySelector('table');
const bodyRows = sheet.tBodies[0];
const fields = entry.querySelector('fieldset');
const errorBox = entry.querySelector('#entryError');
const labels = ['P czysty','P mak','P sezam','P-Ż','P-O','Bor','Forma P-Ż','Forma P-O','Ż ziarna','Ż czysty','Makowiec','Sernik','Strucla','Ciasto pom.','Stollen','Panettone 300','Panettone 500'];
let bulk, products, day;

function openEntry(multiple) {
    if (!productsCache.length) return alert('Poczekaj na załadowanie produktów.');
    bulk = multiple;
    day = currentDeliveryDate;
    products = [...productsCache].sort((a,b) => offerNames.indexOf(a.name)-offerNames.indexOf(b.name));
    entry.classList.toggle('single', !bulk);
    entry.querySelector('#entryTitle').textContent = bulk ? 'Zamówienia zbiorcze' : 'Nowy klient';
    entry.querySelector('#entryDay').textContent = 'Odbiór ' + day;
    entry.querySelector('#entryHelp').textContent = bulk ?
        'Tab / Shift+Tab — między polami · ↑ ↓ — między klientami · Enter — następny klient. Puste wiersze pomijamy.' :
        'Wpisz ilości lub zostaw je puste, aby zapisać samego klienta.';
    errorBox.textContent = '';
    sheet.tHead.replaceChildren();
    sheet.tFoot.replaceChildren();
    bodyRows.replaceChildren();
    const header = sheet.tHead.insertRow();
    const footer = sheet.tFoot.insertRow();
    ['Imię i nazwisko','Telefon',...products.map(p => labels[offerNames.indexOf(p.name)] || p.name),'Notatki'].forEach((label,i) => {
        const th = document.createElement('th');
        th.textContent = label;
        th.title = products[i-2]?.name || label;
        header.append(th);
        footer.insertCell().textContent = i === 0 ? 'Razem' : '';
    });
    for (let n=0; n<(bulk ? 10 : 1); n++) addEntryRow();
    updateTotals();
    entry.showModal();
    bodyRows.querySelector('input').focus();
}

function addEntryRow() {
    const row = bodyRows.insertRow();
    row.dataset.nr = row.sectionRowIndex + 1;
    Array.from(sheet.tHead.rows[0].cells).forEach((th,i) => {
        const cell = row.insertCell();
        const label = document.createElement('label');
        label.textContent = th.title;
        const input = document.createElement('input');
        input.autocomplete = 'off';
        input.setAttribute('aria-label', th.title + ', wiersz ' + (row.sectionRowIndex+1));
        if (products[i-2]) {
            input.inputMode = 'numeric';
            input.pattern = '[0-9]+';
            input.maxLength = 6;
        } else if (i===1) input.type = 'tel';
        label.append(input);
        cell.append(label);
    });
    return row;
}

function readEntries() {
    return Array.from(bodyRows.rows, row => {
        const values = Array.from(row.querySelectorAll('input'), input => input.value.trim());
        const items = products.map((p,i) => ({product_id:p.id, quantity:Number(values[i+2])}))
            .filter(item => item.quantity !== 0);
        return {name:values[0], phone:values[1], notes:values.at(-1), items, row};
    }).filter(r => r.name || r.phone || r.notes || r.items.length);
}

function updateTotals() {
    const rows = readEntries();
    let count = 0, cost = 0;
    products.forEach((p,i) => {
        const qty = rows.reduce((sum,r) => sum + (r.items.find(it => it.product_id===p.id)?.quantity || 0),0);
        sheet.tFoot.rows[0].cells[i+2].textContent = qty;
        count += qty;
        cost += qty*p.price;
    });
    entry.querySelector('#entrySummary').textContent = (bulk ? 'Klienci: '+rows.length+' · ' : '') + count+' szt. · '+cost+' zł';
}
bodyRows.oninput = () => { errorBox.textContent = ''; updateTotals(); };
entry.querySelector('#moreRows').onclick = () => addEntryRow().querySelector('input').focus();
bodyRows.onkeydown = e => {
    if (!['ArrowDown','ArrowUp','Enter'].includes(e.key)) return;
    if (!bulk) { if (e.key==='Enter') e.preventDefault(); return; }
    e.preventDefault();
    const cell = e.target.closest('td');
    const next = cell.parentElement.sectionRowIndex + (e.key==='ArrowUp' ? -1 : 1);
    if (next < 0) return;
    const row = bodyRows.rows[next] || addEntryRow();
    row.cells[e.key==='Enter' ? 0 : cell.cellIndex].querySelector('input').focus();
};
entry.oncancel = e => {
    if (fields.disabled || (readEntries().length && !confirm('Porzucić niezapisane dane?'))) e.preventDefault();
};
entry.querySelector('#entryClose').onclick = () => {
    if (entry.dispatchEvent(new Event('cancel',{cancelable:true}))) entry.close();
};
entry.querySelector('form').onsubmit = async e => {
    e.preventDefault();
    if (fields.disabled) return;
    const rows = readEntries();
    if (!rows.length) { errorBox.textContent='Wpisz dane klienta.'; return; }
    for (const r of rows) {
        if (!r.name || !/\d/.test(r.phone) || (bulk && !r.items.length) || r.items.some(it => !Number.isInteger(it.quantity) || it.quantity<1 || it.quantity>100000)) {
            errorBox.textContent = 'Wiersz '+(r.row.sectionRowIndex+1)+': sprawdź imię, telefon i ilości produktów.';
            r.row.querySelector('input').focus();
            return;
        }
    }
    const clean = rows.map(({name,phone,notes,items,row}) => ({name,phone,notes,items,line:row.sectionRowIndex+1}));
    fields.disabled = true;
    try {
        await api(bulk ? '/customers/bulk' : '/customer/add', {
            method:'POST', headers:{'Content-Type':'application/json'},
            body:JSON.stringify({delivery_date:day,...(bulk ? {rows:clean} : clean[0])})
        });
        entry.close();
        loadCustomers();
        loadCustomerStatus();
        loadProducts();
        searchCustomers();
    } catch (err) {
        errorBox.textContent = err.message + ' Sprawdź listę przed ponownym zapisem.';
    } finally { fields.disabled = false; }
};
