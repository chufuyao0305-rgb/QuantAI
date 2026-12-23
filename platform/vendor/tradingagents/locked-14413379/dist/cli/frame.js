export function frameRows({ rows, input, status, gap = true, below, answer = false, queue, }) {
    let free = Math.max(0, rows - 1);
    const take = (wanted) => {
        const granted = Math.max(0, Math.min(wanted, free));
        free -= granted;
        return granted;
    };
    const granted = { input: take(input), status: take(status ? 1 : 0), below: take(below) };
    const kept = take(answer ? 1 : 0);
    const queued = take(queue);
    return { ...granted, queue: queued, gap: take(gap ? 1 : 0), live: free + kept };
}
//# sourceMappingURL=frame.js.map