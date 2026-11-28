import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { DraftPanel } from "../components/DraftPanel";
import { Progress, stageIndex } from "../components/Progress";
import { canDecide } from "../lib/auth";
import type { Me } from "../lib/api";

describe("Progress", () => {
  it("orders stages as the pipeline runs them", () => {
    expect(stageIndex("screening")).toBe(0);
    expect(stageIndex("researching")).toBe(2);
    expect(stageIndex("finding_legal_aid")).toBe(stageIndex("verifying"));
    expect(stageIndex("completed")).toBe(6);
  });

  it("marks the running stage", () => {
    render(<Progress stage="analysing" />);
    expect(screen.getByText("Analysis").closest("li")?.getAttribute("aria-current")).toBe("step");
  });
});

describe("DraftPanel", () => {
  it("fills blanks live and counts what is left", () => {
    render(<DraftPanel english={"To [Employer Name], pay [Amount]."} hindi={null} />);
    expect(screen.getByText("2 blanks to fill")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Employer Name"), { target: { value: "ABC Ltd" } });
    expect(screen.getByText("ABC Ltd").tagName).toBe("MARK");
    expect(screen.getByText("1 blank to fill")).toBeTruthy();
  });

  it("is read-only in review", () => {
    render(<DraftPanel english={"To [Employer Name]"} hindi={"सेवा में [नाम]"} editable={false} />);
    expect(screen.queryByRole("textbox")).toBeNull();
    fireEvent.click(screen.getByRole("tab", { name: "हिंदी" }));
    expect(screen.getByText("[नाम]")).toBeTruthy();
  });
});

describe("canDecide (mirrors backend can_review)", () => {
  const me = (role: Me["role"], firm_id: string | null): Me => ({ id: "u1", name: "A", email: "a@b.in", role, firm_id });
  it("firm seniors and admins decide; associates do not", () => {
    expect(canDecide(me("senior", "f"), "u2")).toBe(true);
    expect(canDecide(me("admin", "f"), "u2")).toBe(true);
    expect(canDecide(me("associate", "f"), "u1")).toBe(false);
  });
  it("solo users decide only their own", () => {
    expect(canDecide(me("associate", null), "u1")).toBe(true);
    expect(canDecide(me("associate", null), "u2")).toBe(false);
  });
});

describe("DraftPanel saving filled blanks", () => {
  it("saves both languages with the blanks filled", async () => {
    const onSave = vi.fn(async (_en: string | null, _hi: string | null) => {});
    render(<DraftPanel english={"To [Employer Name]."} hindi={"सेवा में [नियोक्ता]"} onSave={onSave} />);
    fireEvent.change(screen.getByLabelText("Employer Name"), { target: { value: "ABC Ltd" } });
    fireEvent.click(screen.getByRole("tab", { name: "हिंदी" }));
    fireEvent.change(screen.getByLabelText("नियोक्ता"), { target: { value: "एबीसी लिमिटेड" } });
    fireEvent.click(screen.getByRole("button", { name: "Save filled draft" }));
    await waitFor(() => expect(onSave).toHaveBeenCalledWith("To ABC Ltd.", "सेवा में एबीसी लिमिटेड"));
    await waitFor(() => expect(screen.getByText(/The reviewer will see/)).toBeTruthy());
  });

  it("reports filled text to the reviewer page", () => {
    const onChange = vi.fn();
    render(<DraftPanel english={"Pay [Amount]"} hindi={null} onChange={onChange} />);
    fireEvent.change(screen.getByLabelText("Amount"), { target: { value: "Rs 50,000" } });
    expect(onChange).toHaveBeenLastCalledWith("Pay Rs 50,000", null);
    expect(screen.queryByRole("button", { name: "Save filled draft" })).toBeNull();
  });
});
