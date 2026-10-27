/** Resident Actions folder card: six resident-focused finance cards live inside it instead of loose on the grid. */
export const RESIDENT_ACTIONS_ID = "cap_fin_res_actions";
export const RESIDENT_ACTION_CAPS = ["cap_fin_11", "cap_fin_02", "cap_fin_review", "cap_fin_01", "cap_fin_03", "cap_fin_04"];
const CHILD = new Set(RESIDENT_ACTION_CAPS);

/** The folder takes the place of the first of its six cards in a saved order; the other five drop out. */
export const migrateOrder = (order) => {
  if (!Array.isArray(order) || !order.some((id) => CHILD.has(id))) return order;
  let placed = order.includes(RESIDENT_ACTIONS_ID);
  return order.flatMap((id) => {
    if (!CHILD.has(id)) return [id];
    if (placed) return [];
    placed = true;
    return [RESIDENT_ACTIONS_ID];
  });
};

export const isResidentActionChild = (id) => CHILD.has(id);

/** Main-grid view of cards: hide the six children; show the folder only if at least one child is allowed (never new access). */
export const groupResidentActions = (caps, allowed, notDeleted) => {
  const anyChild = caps.some((c) => CHILD.has(c.id) && allowed(c));
  return caps.filter((c) => (c.id === RESIDENT_ACTIONS_ID ? anyChild && notDeleted(c) : !CHILD.has(c.id) && allowed(c)));
};
