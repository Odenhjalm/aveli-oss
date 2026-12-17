/** Read an action's response body while its browser document still exists. */
export async function readJsonResponseForAction(page, predicate, action) {
  const pending = page.waitForResponse(predicate);
  // Keep a rejection observed if the UI action fails before sending a request.
  pending.catch(() => {});
  await action();
  const response = await pending;
  const data = await response.json();
  return { response, data };
}
