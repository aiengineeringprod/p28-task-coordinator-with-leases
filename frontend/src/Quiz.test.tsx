// @vitest-environment jsdom
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, test } from "vitest";
import Quiz, { firstTrack, tracks } from "./Quiz";
import { quizzes } from "./knowledge-data";

afterEach(cleanup);

test("every learning track has seven well-formed questions and at least four tracks", () => {
  expect(tracks.length).toBeGreaterThanOrEqual(4);
  for (const track of tracks) {
    expect(quizzes[track]).toHaveLength(7);
    for (const question of quizzes[track]) {
      expect(question.options).toHaveLength(3);
      expect([0, 1, 2]).toContain(question.correct);
      expect(question.explanation.length).toBeGreaterThan(20);
    }
  }
});

test("requires every answer, grades the selected track, and resets on track change", async () => {
  const user = userEvent.setup();
  render(<Quiz />);
  const grade = screen.getByRole("button", { name: "Check all 7 answers" });
  expect(grade.hasAttribute("disabled")).toBe(true);
  for (const question of quizzes[firstTrack]) {
    const article = screen.getByRole("heading", { name: question.prompt }).closest("article");
    if (!article) throw new Error("Question container is missing");
    await user.click(within(article).getByRole("button", {
      name: `${String.fromCharCode(65 + question.correct)} ${question.options[question.correct]}`,
    }));
  }
  await user.click(grade);
  expect(screen.getByRole("status").textContent).toContain("7 / 7 correct");
  await user.click(screen.getByRole("button", { name: tracks[1] }));
  expect(screen.queryByRole("status")).toBeNull();
  expect(screen.getByRole("button", { name: "Check all 7 answers" }).hasAttribute("disabled")).toBe(true);
});

test("does not grant credit for an incorrect answer", async () => {
  const user = userEvent.setup();
  render(<Quiz />);
  for (const question of quizzes[firstTrack]) {
    const wrong = (question.correct + 1) % 3;
    const article = screen.getByRole("heading", { name: question.prompt }).closest("article");
    if (!article) throw new Error("Question container is missing");
    await user.click(within(article).getByRole("button", {
      name: `${String.fromCharCode(65 + wrong)} ${question.options[wrong]}`,
    }));
  }
  await user.click(screen.getByRole("button", { name: "Check all 7 answers" }));
  expect(screen.getByRole("status").textContent).toContain("0 / 7 correct");
});
