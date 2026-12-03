// @vitest-environment jsdom
import { cleanup, render, screen, within } from "@testing-library/react";
import { afterEach, expect, test } from "vitest";
import LifecycleTrack from "./LifecycleTrack";

afterEach(cleanup);

test("the track names the current station and marks a held dataset as blocked", () => {
  render(<LifecycleTrack stage="held" />);
  const track = screen.getByTestId("lifecycle-track");
  expect(track.getAttribute("aria-label")).toBe("Lifecycle stage: held");
  const stations = within(track).getAllByRole("listitem");
  expect(stations).toHaveLength(4);
  expect(stations[3].getAttribute("data-state")).toBe("blocked");
  expect(stations[3].getAttribute("aria-current")).toBe("step");
  expect(within(stations[3]).getByText("Hold active")).toBeTruthy();
});

test("a retained dataset shows three complete stations before the current one", () => {
  render(<LifecycleTrack stage="retained" />);
  const stations = screen.getAllByRole("listitem");
  expect(stations.map((station) => station.getAttribute("data-state"))).toEqual(["done", "done", "active", "pending"]);
});
