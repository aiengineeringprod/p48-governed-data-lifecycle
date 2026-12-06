// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import App from "./App";

afterEach(cleanup);

it("renders the disconnected workspace and every Knowledge Base menu", () => {
  render(<App />);
  expect(screen.getByLabelText("API key")).toBeTruthy();
  for (const name of ["About this Project", "From the Book", "Code Explained", "Tools & Frameworks", "Term Glossary", "API Explorer"]) {
    expect(screen.getByRole("button", { name })).toBeTruthy();
  }
  expect(screen.getByRole("button", { name: "Check My Understanding" })).toBeTruthy();
});
