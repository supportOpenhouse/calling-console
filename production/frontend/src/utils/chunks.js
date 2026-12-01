// A start the user asks for (campaign create / plan / start / resume / redial, workflow run) is stopped by the
// backend when it needs more dials than the Bolna balance covers (409, code "over_budget": budget.confirm_chunks).
// This asks the user to split it into chunks; only a yes sends it again with chunked: true. `send(extra)` makes
// the request with `extra` merged into its body.
export async function startInChunks(send) {
  try {
    return await send({});
  } catch (err) {
    if (err.data?.code !== 'over_budget') throw err;
    const { chunks, affordable } = err.data.budget;
    const yes = window.confirm(`${err.message}\n\nSplit it into ${chunks} chunks of up to ${affordable.toLocaleString('en-IN')} dials and start?`);
    if (!yes) throw new Error(`Not started: more dials than the Bolna balance covers (${chunks} chunks needed).`);
    return send({ chunked: true });
  }
}
