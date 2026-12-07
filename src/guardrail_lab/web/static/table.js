// Lights the row AND the column under the pointer (or holding keyboard focus) in every striped table,
// so a number can be read against both its row name and its column header (BAM, 2026-12-07). The row
// is lit by CSS (:hover, :focus-within); this script marks the column cells with .col-hot and the
// crossing cell with .cross. Listeners sit on the document, so tables htmx swaps in later work too.
(() => {
  const spans = (row) => {
    let col = 0;
    return [...row.cells].map((cell) => {
      const from = col;
      col += cell.colSpan || 1;
      return [cell, from, col];
    });
  };
  let lit = [];
  const clear = () => {
    for (const el of lit) el.classList.remove("col-hot", "cross");
    lit = [];
  };
  const light = (cell) => {
    clear();
    const table = cell.closest("table.striped");
    const mine = table && spans(cell.parentElement).find(([c]) => c === cell);
    if (!mine) return;
    const [, from, to] = mine;
    for (const row of table.rows) {
      // A row-wide label (such as "Start 2") is not part of any column.
      if (row.cells.length === 1 && row.cells[0].colSpan > 1 && row.parentElement.tagName === "TBODY") continue;
      for (const [c, start, end] of spans(row)) {
        if (start < to && end > from) {
          c.classList.add("col-hot");
          lit.push(c);
        }
      }
    }
    cell.classList.add("cross");
    lit.push(cell);
  };
  const follow = (event) => {
    const cell = event.target instanceof Element ? event.target.closest("table.striped :is(td, th)") : null;
    if (cell) light(cell);
    else clear();
  };
  document.addEventListener("pointerover", follow);
  document.addEventListener("focusin", follow);
  document.addEventListener("pointerout", (event) => {
    if (!event.relatedTarget) clear();
  });
})();
