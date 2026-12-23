/** Esc on a step: the flow goes back one step. */
export const BACK = Symbol("back");
/** Ctrl+C on a step (or the app leaving): the flow ends, keeping only what it saved already. */
export class FlowCancelledError extends Error {
    name = "FlowCancelledError";
}
//# sourceMappingURL=form-ui.js.map