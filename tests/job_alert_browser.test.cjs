const assert = require("node:assert/strict");
const { test } = require("node:test");
const { readJobPosting } = require("../scripts/browser/read_job_posting.js");

const options = {
  expectedUrl: "https://www.linkedin.com/jobs/view/1234/",
  expectedTitle: "Go Engineer",
  expectedCompany: "Example Ltd",
  rootSelector: ".posting",
  selectors: { title: ".title", company: ".company", description: ".description", location: ".place" },
};

function element(innerText, visibility = "visible") {
  return { innerText, visibility, getClientRects: () => [{}] };
}

function fixture({ description = "Build APIs in Go.", ambiguous = false } = {}) {
  const fullText = `Example Ltd\nGo Engineer\nRemote\n${description}`;
  const root = element(fullText + "\nMore jobs\nUnrelated country");
  const fields = {
    ".company": [element("Example Ltd")],
    ".title": [element("Go Engineer"), element("Hidden heading", "hidden")],
    ".description": [element(description)],
    ".place": [element("Unrelated country")],
  };
  if (ambiguous) fields[".description"].push(element("Other job"));
  root.querySelectorAll = (selector) => fields[selector];
  globalThis.document = { querySelectorAll: () => [root] };
  globalThis.location = { origin: "https://www.linkedin.com", pathname: "/jobs/view/1234/" };
  globalThis.getComputedStyle = (item) => item;
  return fullText;
}

test("capture keeps a continuous source excerpt and drops unrelated fields", () => {
  const postingText = fixture();
  const result = readJobPosting(options);
  assert.equal(result.status, "captured");
  assert.equal(result.posting_text, postingText);
  assert.equal(result.fields.description, "Build APIs in Go.");
  assert.equal(result.fields.location, null);
});

test("capture rejects other postings, loading shells and ambiguous descriptions", () => {
  fixture();
  assert.equal(readJobPosting({ ...options, expectedCompany: "Another Ltd" }).status, "identity_mismatch");
  assert.equal(
    readJobPosting({ ...options, expectedUrl: "https://www.linkedin.com/jobs/view/4321/" }).status,
    "different_page",
  );
  fixture({ description: "Loading…" });
  assert.equal(readJobPosting(options).status, "posting_incomplete");
  fixture({ ambiguous: true });
  assert.equal(readJobPosting(options).status, "posting_incomplete");
});
