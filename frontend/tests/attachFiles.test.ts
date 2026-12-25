import assert from "node:assert/strict";
import test from "node:test";
import {
  pastedFiles,
  sortDocuments,
  sortFiles,
} from "../src/lib/attachFiles.ts";

const file = (name: string, type = "") => new File(["x"], name, { type });

test("files are sorted into images and documents", () => {
  const { accepted, refused } = sortFiles([
    file("photo.png", "image/png"),
    file("Report.PDF", "application/pdf"),
    file("notes.md"),
    file("music.mp3", "audio/mpeg"),
    file("logo.svg", "image/svg+xml"),
    file("A folder"),
  ]);
  assert.deepEqual(
    accepted.map(({ file, type }) => [file.name, type]),
    [
      ["photo.png", "image"],
      ["Report.PDF", "document"],
      ["notes.md", "document"],
    ],
  );
  assert.deepEqual(refused, ["music.mp3", "logo.svg", "A folder"]);
});

test("a paste adds files, but keeps the text of Word and Excel", () => {
  const paste = (...types: string[]) =>
    pastedFiles({
      types,
      files: [file("image.png", "image/png")] as unknown as FileList,
    }).length;
  assert.equal(paste("Files"), 1); // a screenshot
  assert.equal(paste("text/html", "Files"), 1); // an image of a web page
  assert.equal(paste("text/plain", "Files"), 1); // a file, with its name
  assert.equal(paste("text/plain", "text/html", "text/rtf", "Files"), 0);
});

test("a place for documents names the images it cannot take", () => {
  const { documents, refused } = sortDocuments([
    file("photo.png", "image/png"),
    file("notes.md"),
    file("music.mp3", "audio/mpeg"),
  ]);
  assert.deepEqual(
    documents.map(({ name }) => name),
    ["notes.md"],
  );
  assert.deepEqual(refused, ["photo.png", "music.mp3"]);
});
