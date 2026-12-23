// Copyright 2026 Tauric Research
// SPDX-License-Identifier: Apache-2.0
/** One setup step while it is up, whichever screen shows it: what its keys do, and what it draws. */
import { BACK, FlowCancelledError } from "./form-ui.js";
import { openPicker, pickerKey } from "./picker-state.js";
import { openQuestion, questionKey, questionPaste, } from "./question-state.js";
export function openStep(ask) {
    if (ask.kind === "question") {
        return {
            ask,
            question: openQuestion(ask.step.options, {
                ...(ask.step.start !== undefined ? { start: ask.step.start } : {}),
                ...(ask.step.initial ? { initial: ask.step.initial } : {}),
            }),
        };
    }
    return ask.kind === "pick"
        ? {
            ask,
            picker: openPicker(ask.step.options, ask.step.start, {
                deletable: ask.step.deleteConfirm !== undefined,
                filters: ask.step.filter === true,
            }),
        }
        : { ask };
}
/** The step after one key, or how it ended. */
export function stepKey(open, input, key) {
    const { ask } = open;
    if (ask.kind === "pick" && open.picker) {
        const result = pickerKey(open.picker, { input, key });
        return result.kind === "state" ? { open: { ask, picker: result.state } } : { ended: result };
    }
    if (ask.kind === "field") {
        const ended = ask.buffer.key(input, key);
        return ended ? { ended } : { open };
    }
    if (ask.kind === "question" && open.question) {
        const result = questionKey(open.question, { input, key });
        return result.kind === "state" ? { open: { ask, question: result.state } } : { ended: result };
    }
    return { open };
}
/** A paste into the step: kept by a field, ignored by a list. */
export function stepPaste(open, text) {
    if (open.ask.kind === "field")
        open.ask.buffer.paste(text);
    if (open.ask.kind === "question" && open.question)
        return { ...open, question: questionPaste(open.question, text) };
    return open;
}
/** What the step draws: never a field's value, only what it shows. */
export function stepView(open) {
    const { ask } = open;
    if (ask.kind === "question" && open.question) {
        return {
            title: ask.step.title,
            kind: "question",
            question: open.question,
            own: ask.step.own,
            ...(ask.step.header ? { header: ask.step.header } : {}),
            ...(ask.step.position ? { position: ask.step.position } : {}),
            ...(ask.step.esc ? { esc: ask.step.esc } : {}),
        };
    }
    if (ask.kind === "pick" && open.picker) {
        return {
            title: ask.step.title,
            kind: "pick",
            picker: open.picker,
            ...(ask.step.subtitle ? { subtitle: ask.step.subtitle } : {}),
            ...(ask.step.deleteConfirm ? { deleteConfirm: ask.step.deleteConfirm } : {}),
            ...(ask.step.esc ? { esc: ask.step.esc } : {}),
        };
    }
    return {
        title: ask.step.title,
        kind: "field",
        shown: ask.kind === "field" ? ask.buffer.shown() : { text: "", cursor: 0 },
        ...(ask.kind === "field" && ask.step.hint ? { hint: ask.step.hint } : {}),
    };
}
/** What a question's step gives its flow: the answer, else BACK; a cancel throws FlowCancelledError. */
export function questionResult(ended) {
    if (ended.kind === "cancel")
        throw new FlowCancelledError();
    return ended.kind === "answered" ? ended.answer : BACK;
}
/** What a list's step gives its flow: the id chosen, else BACK; a cancel throws FlowCancelledError. */
export function pickResult(ended) {
    if (ended.kind === "cancel")
        throw new FlowCancelledError();
    return ended.kind === "chosen" ? ended.id : BACK;
}
/**
 * What a field's step gives its flow: its buffer when submitted, else BACK; a cancel throws
 * FlowCancelledError. A field left without submitting is cleared.
 */
export function fieldResult(ended, buffer) {
    if (ended.kind === "submit")
        return buffer;
    buffer.clear();
    if (ended.kind === "cancel")
        throw new FlowCancelledError();
    return BACK;
}
//# sourceMappingURL=form-step.js.map