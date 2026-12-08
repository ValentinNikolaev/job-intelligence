// Read exact text bytes on stdin. The parser is supplied locally by the caller.
const crypto = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");

const packagePath = path.resolve(process.argv[2]);
const metadata = JSON.parse(fs.readFileSync(path.join(packagePath, "package.json"), "utf8"));
if (metadata.name !== "resume-parser-ats" || metadata.version !== "1.2.3") {
  throw new Error("This adapter requires the pinned resume-parser-ats@1.2.3 package");
}

const { parseResume } = require(path.join(packagePath, "dist/src/tools/parse-resume.js"));
const input = JSON.parse(fs.readFileSync(0, "utf8"));
const results = input.map((encoded) => {
  const bytes = Buffer.from(encoded, "base64");
  const parsed = parseResume({ rawText: bytes.toString("utf8").replace(/^\uFEFF/, "") });
  const result = {
    id: metadata.name,
    version: metadata.version,
    input_sha256: crypto.createHash("sha256").update(bytes).digest("hex"),
    success: parsed.success === true,
  };
  if (result.success) {
    const { profile, experience } = parsed.data;
    result.fields = {
      email: profile.email,
      phone: profile.phone,
      city: profile.location,
      roles: experience.map((row) => ({
        company: row.company, title: row.jobTitle, period: row.date,
      })),
    };
  }
  return result;
});
process.stdout.write(JSON.stringify(results));
