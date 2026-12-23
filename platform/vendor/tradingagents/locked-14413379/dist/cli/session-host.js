export class SessionHost {
    session;
    constructor(session) {
        this.session = session;
    }
    get current() {
        return this.session;
    }
    ask(question, options) {
        return this.session.ask(question, options);
    }
    /** The session `open` gives, in place of this one, which is closed once the next is up. */
    async replaceWith(open) {
        const next = await open();
        const previous = this.session;
        this.session = next;
        await previous.close();
        return next;
    }
    close() {
        return this.session.close();
    }
}
//# sourceMappingURL=session-host.js.map