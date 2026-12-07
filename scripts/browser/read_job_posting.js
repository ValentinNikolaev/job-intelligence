function readJobPosting({ expectedUrl, expectedTitle, expectedCompany, rootSelector, selectors }) {
  const cleanPath = (path) => path.replace(/\/$/, "");
  const expected = new URL(expectedUrl);
  if (!["www.linkedin.com", "linkedin.com", "arc.dev", "www.arc.dev"].includes(expected.hostname) ||
      location.origin !== expected.origin || cleanPath(location.pathname) !== cleanPath(expected.pathname)) {
    return { status: "different_page" };
  }

  function oneRenderedElement(parent, selector) {
    if (!selector) return null;
    const matches = [...parent.querySelectorAll(selector)].filter((element) => {
      const { visibility } = getComputedStyle(element);
      return visibility === "visible" && element.getClientRects().length > 0;
    });
    return matches.length === 1 ? matches[0] : null;
  }

  const root = oneRenderedElement(document, rootSelector);
  if (!root) return { status: "posting_unavailable" };

  const fields = Object.fromEntries(
    Object.entries(selectors).map(([field, selector]) => [
      field, oneRenderedElement(root, selector)?.innerText.trim() || null,
    ]),
  );
  if (!fields.title || !fields.company || !fields.description ||
      /^(?:loading\s*[.…]*|caricamento\s*[.…]*)$/i.test(fields.description)) {
    return { status: "posting_incomplete" };
  }

  const normalized = (text) => text.trim().replace(/\s+/g, " ");
  if (normalized(fields.title) !== normalized(expectedTitle) ||
      normalized(fields.company) !== normalized(expectedCompany)) {
    return { status: "identity_mismatch" };
  }

  const rendered = root.innerText;
  const titleAt = rendered.indexOf(fields.title);
  const companyAt = rendered.indexOf(fields.company);
  const descriptionAt = rendered.indexOf(fields.description, Math.max(titleAt, companyAt));
  if (titleAt < 0 || companyAt < 0 || descriptionAt < 0) {
    return { status: "posting_incomplete" };
  }
  const postingText = rendered.slice(Math.min(titleAt, companyAt), descriptionAt + fields.description.length);
  for (const [field, value] of Object.entries(fields)) {
    if (value && !postingText.includes(value)) fields[field] = null;
  }

  return { status: "captured", fields, posting_text: postingText };
}

if (typeof module !== "undefined") module.exports = { readJobPosting };
